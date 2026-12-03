"""Definiciones de Dagster: assets por etapa, sensor de `inbox/` y schedule mensual.

Flujo completo orquestado (Sección 10 de la especificación técnica):
1. `inbox_csv_sensor`: vigila `inbox/` cada 30 s. Cuando aparece un CSV nuevo o
   modificado, dispara `full_pipeline_job`.
2. Assets encadenados (con reintentos en caso de fallo transitorio):
      raw_transactions_ingested
                │
                ▼
      categorized_transactions
                │
                ▼
         analytics_marts          (preparado para dbt build en Fase 4)
                │
                ▼
      monthly_summary_notification
3. `monthly_reminder_schedule`: se ejecuta los días 1, 3 y 7 de cada mes a las
   09:00 (`Europe/Madrid`). Comprueba si ya existen datos del mes anterior y
   solo envía aviso si faltan.
"""

import shutil
import subprocess
from datetime import date

from dagster import (
    AssetExecutionContext,
    AssetSelection,
    Definitions,
    MaterializeResult,
    OpExecutionContext,
    RetryPolicy,
    RunRequest,
    ScheduleDefinition,
    SensorEvaluationContext,
    SkipReason,
    asset,
    define_asset_job,
    job,
    op,
    sensor,
)
from src.categorize.embedder import build_embedder
from src.categorize.repository import PgVectorCategorizationRepository
from src.categorize.service import CategorizationService
from src.config import get_settings
from src.ingest.loader import PostgresLoader
from src.ingest.pipeline import ingest_directory
from src.notify.repository import NotificationRepository
from src.notify.service import NotificationService, build_notifiers_from_settings

from orchestration.logic import scan_inbox_for_new_csvs

# Política de reintentos para absorber fallos temporales de red o base de datos
DEFAULT_RETRY_POLICY = RetryPolicy(max_retries=2, delay=10)


# ==============================================================================
# ASSETS DEL PIPELINE PRINCIPAL (1 asset por etapa)
# ==============================================================================


@asset(
    group_name="gastos_pipeline",
    retry_policy=DEFAULT_RETRY_POLICY,
    description="Ingesta los ficheros CSV de inbox/ en raw.transactions con hash anti-duplicados.",
)
def raw_transactions_ingested(context: AssetExecutionContext) -> MaterializeResult:
    settings = get_settings()
    loader = PostgresLoader.from_url(settings.database_url)
    summaries = ingest_directory(
        directory=settings.inbox_dir,
        loader=loader,
        bank_parser=settings.default_bank_parser,
    )

    total_read = sum(s.rows_read for s in summaries)
    total_accepted = sum(s.rows_accepted for s in summaries)
    total_duplicated = sum(s.rows_duplicated for s in summaries)
    total_rejected = sum(s.rows_rejected for s in summaries)

    context.log.info(
        "Ingesta completada: ficheros=%d, leídas=%d, insertadas=%d, duplicadas=%d, rechazadas=%d",
        len(summaries),
        total_read,
        total_accepted,
        total_duplicated,
        total_rejected,
    )
    return MaterializeResult(
        metadata={
            "files_processed": len(summaries),
            "rows_read": total_read,
            "rows_accepted": total_accepted,
            "rows_duplicated": total_duplicated,
            "rows_rejected": total_rejected,
        }
    )


@asset(
    group_name="gastos_pipeline",
    deps=[raw_transactions_ingested],
    retry_policy=DEFAULT_RETRY_POLICY,
    description="Categoriza movimientos nuevos con reglas exactas y vecinos en pgvector.",
)
def categorized_transactions(context: AssetExecutionContext) -> MaterializeResult:
    settings = get_settings()
    repo = PgVectorCategorizationRepository.from_url(settings.database_url)
    embedder = build_embedder(
        backend="auto",
        model_name=settings.embedding_model_name,
    )
    service = CategorizationService(
        repository=repo,
        embedder=embedder,
        knn_neighbors=settings.knn_neighbors,
        auto_threshold=settings.auto_similarity_threshold,
        review_threshold=settings.review_similarity_threshold,
        cluster_threshold=settings.cluster_similarity_threshold,
    )
    summary = service.categorize_pending_transactions()

    context.log.info("Categorización finalizada: %s", summary.model_dump())
    return MaterializeResult(metadata=summary.model_dump())


@asset(
    group_name="gastos_pipeline",
    deps=[categorized_transactions],
    retry_policy=DEFAULT_RETRY_POLICY,
    description="Construye los modelos staging y marts y ejecuta los tests de dbt.",
)
def analytics_marts(context: AssetExecutionContext) -> MaterializeResult:
    dbt_bin = shutil.which("dbt")
    if dbt_bin is None:
        context.log.warning(
            "El binario `dbt` no está instalado en este contenedor; ejecuta el servicio `dbt` en Docker Compose."
        )
        return MaterializeResult(metadata={"dbt_status": "skipped_no_binary"})

    completed = subprocess.run(
        [dbt_bin, "build", "--project-dir", "dbt", "--profiles-dir", "dbt"],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"dbt build falló:\n{completed.stdout}\n{completed.stderr}")

    context.log.info("dbt build completado correctamente.")
    return MaterializeResult(metadata={"dbt_status": "success"})


@asset(
    group_name="gastos_pipeline",
    deps=[analytics_marts],
    retry_policy=DEFAULT_RETRY_POLICY,
    description="Envía el resumen mensual tras la carga y lo registra en app.notifications_log.",
)
def monthly_summary_notification(context: AssetExecutionContext) -> MaterializeResult:
    settings = get_settings()
    repo = NotificationRepository.from_url(settings.database_url)
    service = NotificationService(
        repository=repo,
        notifiers=build_notifiers_from_settings(settings),
    )
    results = service.send_monthly_summary()
    sent_count = sum(1 for r in results if r.status == "sent")
    failed_count = sum(1 for r in results if r.status == "failed")

    context.log.info(
        "Resumen mensual procesado: enviados=%d, fallidos=%d", sent_count, failed_count
    )
    return MaterializeResult(
        metadata={"channels_sent": sent_count, "channels_failed": failed_count}
    )


# Job que materializa las 4 etapas en orden
full_pipeline_job = define_asset_job(
    name="full_pipeline_job",
    selection=AssetSelection.groups("gastos_pipeline"),
)


# ==============================================================================
# SENSOR DE LA CARPETA inbox/
# ==============================================================================


@sensor(
    job=full_pipeline_job,
    minimum_interval_seconds=30,
    description="Vigila la carpeta inbox/ y lanza el pipeline cuando aparece un CSV nuevo.",
)
def inbox_csv_sensor(context: SensorEvaluationContext):
    settings = get_settings()
    changed_files, new_cursor = scan_inbox_for_new_csvs(
        inbox_dir=settings.inbox_dir,
        cursor_json=context.cursor,
    )
    context.update_cursor(new_cursor)

    if not changed_files:
        return SkipReason(f"Sin nuevos ficheros CSV en {settings.inbox_dir}.")

    file_names = ", ".join(f.name for f in changed_files)
    run_key = f"inbox-{hash(new_cursor)}"
    context.log.info("Detectados CSV nuevos/modificados en inbox/: %s", file_names)
    return RunRequest(
        run_key=run_key,
        tags={"trigger": "inbox_csv_sensor", "files": file_names},
    )


# ==============================================================================
# JOB Y SCHEDULE DE AVISO MENSUAL (días 1, 3 y 7 a las 09:00)
# ==============================================================================


@op(
    retry_policy=DEFAULT_RETRY_POLICY,
    description="Comprueba si hay datos del mes anterior y avisa solo si faltan.",
)
def check_and_send_monthly_reminder_op(context: OpExecutionContext) -> bool:
    settings = get_settings()
    repo = NotificationRepository.from_url(settings.database_url)
    service = NotificationService(
        repository=repo,
        notifiers=build_notifiers_from_settings(settings),
    )
    sent, results = service.check_and_send_monthly_reminder(today=date.today())
    if not sent:
        context.log.info("Ya existen datos del mes anterior; no se envía recordatorio.")
    else:
        context.log.info("Recordatorio mensual enviado: %s", [r.model_dump() for r in results])
    return sent


@job(description="Comprobación mensual de carga pendiente y envío de recordatorio.")
def monthly_reminder_job():
    check_and_send_monthly_reminder_op()


monthly_reminder_schedule = ScheduleDefinition(
    job=monthly_reminder_job,
    cron_schedule="0 9 1,3,7 * *",
    execution_timezone="Europe/Madrid",
    description="Día 1 a las 09:00 (y reintentos los días 3 y 7 si aún faltan los datos del mes anterior).",
)


# Punto de entrada único que carga Dagster al arrancar
defs = Definitions(
    assets=[
        raw_transactions_ingested,
        categorized_transactions,
        analytics_marts,
        monthly_summary_notification,
    ],
    jobs=[full_pipeline_job, monthly_reminder_job],
    sensors=[inbox_csv_sensor],
    schedules=[monthly_reminder_schedule],
)
