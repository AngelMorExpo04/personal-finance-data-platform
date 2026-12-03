"""Panel web amigable en Streamlit para gestionar tus finanzas personales en local.

Pensado para cualquier persona (sin necesidad de saber de programación ni de
bases de datos):
- Pestaña «Subir extractos»: arrastra tus archivos CSV del banco y procésalos
  en un clic (ingesta sin duplicados + categorización IA + actualización de
  estadísticas).
- Pestaña «Resumen y ahorro»: ingresos, gastos, ahorro de cada mes, tasa de
  ahorro, previsión a fin de mes y gráficos claros.
- Pestaña «Revisar gastos»: enseña al sistema los gastos que no reconoció para
  que no vuelva a preguntarte por ellos.
- Pestaña «Suscripciones y alertas»: pagos mensuales recurrentes y gastos
  inusualmente altos.
- Pestaña «Presupuestos y hábitos»: límites mensuales por categoría y en qué
  días o épocas gastas más.
"""

import calendar
import shutil
import subprocess
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

import pandas as pd
import streamlit as st
from src.categorize.embedder import build_embedder
from src.categorize.models import PendingReviewItem
from src.categorize.repository import PgVectorCategorizationRepository
from src.categorize.service import CategorizationService
from src.config import get_settings
from src.ingest.loader import PostgresLoader
from src.ingest.pipeline import ingest_directory, ingest_file
from src.stats.forecast import forecast_month_end_spend
from src.stats.repository import AnalyticsRepository


def _run_dbt_build() -> tuple[bool, str]:
    """Ejecuta `dbt build` para recalcular suscripciones, anomalías, presupuestos y ahorro."""
    dbt_bin = shutil.which("dbt")
    if dbt_bin is None:
        return False, "dbt no está instalado en este contenedor."
    proc = subprocess.run(
        [dbt_bin, "build", "--project-dir", "dbt", "--profiles-dir", "dbt"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0:
        return True, "Estadísticas y alertas actualizadas correctamente."
    return False, (proc.stdout[-1200:] + "\n" + proc.stderr[-800:]).strip()


def _safe_filename(original_name: str) -> str:
    """Limpia el nombre del archivo subido para evitar rutas peligrosas."""
    name = Path(original_name).name.strip()
    if not name.lower().endswith(".csv"):
        name += ".csv"
    return name


def _render_upload_tab(
    cat_repo: PgVectorCategorizationRepository,
    active_embedder,
    auto_th: float,
    review_th: float,
) -> None:
    """Pestaña de carga intuitiva tipo web: arrastrar y soltar CSVs del banco."""
    settings = get_settings()

    st.subheader("Sube los movimientos de tu banco")
    st.write(
        "Arrastra aquí uno o varios archivos **CSV** descargados de tu banco. "
        "Se guardarán automáticamente en tu carpeta local `inbox/`, se añadirán "
        "sin duplicar nada y la IA los clasificará al instante."
    )

    with st.expander("¿Cómo consigo el archivo CSV de mi banco?", expanded=False):
        st.markdown(
            """
            1. Entra en la web o app de tu banco y ve a **Movimientos** de tu cuenta o tarjeta.
            2. Selecciona el rango de fechas que quieras (puedes bajar **un mes o varios meses de golpe**).
            3. Pulsa **Exportar / Descargar** y elige formato **CSV**.
               *(Si tu banco solo descarga Excel `.xlsx`, ábrelo en Excel y dale a **Guardar como → CSV UTF-8**)*.
            4. Arrastra el archivo al recuadro de abajo. **Tus datos nunca salen de tu ordenador.**
            """
        )

    uploaded_files = st.file_uploader(
        "Arrastra tus archivos CSV aquí o pulsa para buscarlos",
        type=["csv"],
        accept_multiple_files=True,
        help="Puedes subir varios meses a la vez. Si repites un archivo, los duplicados se ignoran automáticamente.",
    )

    col_opt1, col_opt2 = st.columns(2)
    auto_seed = col_opt1.checkbox(
        "Usar comercios habituales de España para clasificar automáticamente",
        value=True,
        help="Ayuda a reconocer al instante Mercadona, Lidl, Spotify, Netflix, Repsol, Farmacia, Bizum, etc.",
    )
    auto_dbt = col_opt2.checkbox(
        "Actualizar automáticamente suscripciones, alertas y ahorro",
        value=True,
        help="Recalcula todas las estadísticas al terminar de subir el archivo.",
    )

    if uploaded_files:
        if st.button(
            f"Subir y procesar {len(uploaded_files)} archivo(s)",
            type="primary",
            use_container_width=True,
        ):
            inbox_dir = settings.inbox_dir
            inbox_dir.mkdir(parents=True, exist_ok=True)
            loader = PostgresLoader.from_url(settings.database_url)

            total_accepted = 0
            total_duplicated = 0
            total_rejected = 0
            errors: list[str] = []

            with st.status("Procesando tus movimientos...", expanded=True) as status:
                # 1. Guardar archivos en inbox/ e ingestarlos
                for uf in uploaded_files:
                    target_path = inbox_dir / _safe_filename(uf.name)
                    target_path.write_bytes(uf.getvalue())
                    st.write(f"Guardado `{target_path.name}` en `inbox/`.")
                    try:
                        summary = ingest_file(
                            file_path=target_path,
                            loader=loader,
                            bank_parser=settings.default_bank_parser,
                        )
                        total_accepted += summary.rows_accepted
                        total_duplicated += summary.rows_duplicated
                        total_rejected += summary.rows_rejected
                    except Exception as exc:
                        errors.append(f"`{target_path.name}`: {exc}")

                if errors:
                    for err in errors:
                        st.error(f"No se pudo leer {err}")

                # 2. Categorizar automáticamente
                st.write("Clasificando gastos con IA en local...")
                if auto_seed:
                    cat_repo.seed_bootstrap_merchants(active_embedder)

                service = CategorizationService(
                    repository=cat_repo,
                    embedder=active_embedder,
                    knn_neighbors=settings.knn_neighbors,
                    auto_threshold=auto_th,
                    review_threshold=max(0.30, review_th),
                    cluster_threshold=settings.cluster_similarity_threshold,
                )
                s_new = service.categorize_pending_transactions()
                s_re = service.recategorize_pending_reviews()
                auto_cat = (
                    s_new.categorized_by_rule
                    + s_new.categorized_by_similarity
                    + s_re.categorized_by_rule
                    + s_re.categorized_by_similarity
                )

                # 3. Recalcular marts analíticos
                if auto_dbt:
                    st.write("Actualizando gráficos de ahorro, suscripciones y alertas...")
                    ok_dbt, msg_dbt = _run_dbt_build()
                    if not ok_dbt:
                        st.warning(f"Aviso al actualizar estadísticas: {msg_dbt}")

                status.update(label="¡Proceso completado!", state="complete", expanded=False)

            st.success(
                f"Listo: **+{total_accepted} movimientos nuevos** añadidos "
                f"({total_duplicated} duplicados ignorados, {total_rejected} filas inválidas). "
                f"Clasificados automáticamente: **{auto_cat}**."
            )
            st.balloons()

    st.divider()
    st.subheader("Archivos guardados en tu carpeta local `inbox/`")
    inbox_files = sorted(settings.inbox_dir.glob("*.csv")) if settings.inbox_dir.exists() else []
    if not inbox_files:
        st.caption("Todavía no hay ningún CSV en `inbox/`. Arrastra uno arriba para empezar.")
    else:
        rows = [
            {
                "Archivo": f.name,
                "Tamaño (KB)": round(f.stat().st_size / 1024, 1),
            }
            for f in inbox_files
        ]
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)


def _render_review_card(
    item: PendingReviewItem,
    categories: list[dict],
    cluster_size: int,
    repo: PgVectorCategorizationRepository,
) -> None:
    """Dibuja la tarjeta interactiva de un gasto pendiente de revisión."""
    cat_options = {cat["name"]: int(cat["id"]) for cat in categories}
    cat_names = list(cat_options.keys())

    with st.container(border=True):
        col_info, col_actions = st.columns([3, 2])

        with col_info:
            st.markdown(f"### {item.normalized_merchant.title()}")
            st.caption(
                f"Fecha: `{item.transaction_date}` · Texto del banco: {item.raw_description}"
            )
            st.markdown(f"**Importe:** `{item.amount:.2f} €`")

            sim_pct = (item.similarity_score or 0.0) * 100.0
            if item.proposed_category_name:
                st.info(
                    f"Sugerencia de la IA: **{item.proposed_category_name}** "
                    f"(parecido del {sim_pct:.0f} %)"
                )
            elif item.proposed_new_category:
                st.warning(
                    f"No se parece a tus gastos anteriores ({sim_pct:.0f} %). "
                    f"Puedes crear la categoría **{item.proposed_new_category}** o elegir una existente."
                )
            else:
                st.warning(
                    "Gasto nuevo. Elige a qué categoría pertenece para que la IA lo aprenda."
                )

        with col_actions:
            apply_cluster = False
            if cluster_size > 1 and item.cluster_id is not None:
                apply_cluster = st.checkbox(
                    f"Aplicar también a los {cluster_size} gastos parecidos de este grupo",
                    value=True,
                    key=f"cluster_{item.review_id}",
                )

            if item.proposed_category_id is not None and item.proposed_category_name:
                if st.button(
                    f"Confirmar «{item.proposed_category_name}»",
                    key=f"confirm_{item.review_id}",
                    type="primary",
                    use_container_width=True,
                ):
                    resolved = repo.resolve_review_item(
                        review_id=item.review_id,
                        user_decision="confirmed",
                        category_id=item.proposed_category_id,
                        apply_to_cluster=apply_cluster,
                    )
                    st.success(f"¡Aprendido! Aplicado a {resolved} gasto(s).")
                    st.rerun()

            default_idx = (
                cat_names.index(item.proposed_category_name)
                if item.proposed_category_name in cat_names
                else 0
            )
            chosen_cat = st.selectbox(
                "O elige otra categoría",
                options=cat_names,
                index=default_idx,
                key=f"select_{item.review_id}",
            )
            if st.button(
                "Guardar categoría elegida",
                key=f"correct_{item.review_id}",
                use_container_width=True,
            ):
                resolved = repo.resolve_review_item(
                    review_id=item.review_id,
                    user_decision="corrected",
                    category_id=cat_options[chosen_cat],
                    apply_to_cluster=apply_cluster,
                )
                st.success(f"Guardado en «{chosen_cat}» ({resolved} gasto/s).")
                st.rerun()

            with st.expander("Crear categoría nueva"):
                new_cat_name = st.text_input(
                    "Nombre de la categoría",
                    value=item.proposed_new_category or "",
                    key=f"new_cat_{item.review_id}",
                )
                if st.button(
                    "Crear y asignar",
                    key=f"create_{item.review_id}",
                    use_container_width=True,
                ):
                    if not new_cat_name.strip():
                        st.error("Escribe un nombre para la categoría nueva.")
                    else:
                        resolved = repo.resolve_review_item(
                            review_id=item.review_id,
                            user_decision="new_category",
                            new_category_name=new_cat_name.strip(),
                            apply_to_cluster=apply_cluster,
                        )
                        st.success(
                            f"Categoría «{new_cat_name.strip()}» creada y aplicada ({resolved} gasto/s)."
                        )
                        st.rerun()


def _render_overview_tab(analytics: AnalyticsRepository) -> None:
    """Pestaña 1: vista clara de ingresos, gastos, ahorro mensual y previsión."""
    df_spend = analytics.fetch_monthly_category_spend()
    df_cashflow = analytics.fetch_monthly_cashflow()
    if df_spend.empty and df_cashflow.empty:
        st.info(
            "Todavía no hay datos cargados. Ve a la pestaña **«Subir extractos»** y "
            "arrastra el CSV de tu banco para ver tu resumen al instante."
        )
        return

    st.caption(
        "Aquí ves cuánto dinero entró, cuánto gastaste y cuánto lograste ahorrar cada mes, "
        "junto con el desglose por categoría y una estimación de cómo cerrarás el mes."
    )

    months = (
        sorted(df_cashflow["month_start"].unique().tolist(), reverse=True)
        if not df_cashflow.empty
        else sorted(df_spend["month_start"].unique().tolist(), reverse=True)
    )
    selected_month = st.selectbox("Elige el mes que quieres consultar", options=months, index=0)

    month_df = (
        df_spend[df_spend["month_start"] == selected_month] if not df_spend.empty else df_spend
    )
    monthly_totals = (
        df_spend.groupby("month_start", as_index=False)["total_spent"]
        .sum()
        .sort_values("month_start")
        if not df_spend.empty
        else df_cashflow[["month_start", "total_spent"]].sort_values("month_start")
    )

    month_income = 0.0
    month_spent = float(month_df["total_spent"].sum()) if not month_df.empty else 0.0
    month_savings = 0.0
    savings_rate_label = "Sin ingresos este mes"
    if not df_cashflow.empty:
        cf_row = df_cashflow[df_cashflow["month_start"] == selected_month]
        if not cf_row.empty:
            month_income = float(cf_row.iloc[0]["total_income"])
            month_spent = float(cf_row.iloc[0]["total_spent"])
            month_savings = float(cf_row.iloc[0]["net_savings"])
            rate_val = cf_row.iloc[0]["savings_rate_pct"]
            if rate_val is not None and not pd.isna(rate_val):
                savings_rate_label = f"{float(rate_val):.1f} % ahorrado"

    latest_month = monthly_totals.iloc[-1]
    latest_spent = float(latest_month["total_spent"])
    historical = [float(x) for x in monthly_totals["total_spent"].iloc[:-1].tolist()]
    today = date.today()
    days_in_month = calendar.monthrange(today.year, today.month)[1]
    forecast = forecast_month_end_spend(
        spent_to_date=latest_spent,
        day_of_month=today.day,
        days_in_month=days_in_month,
        historical_monthly_totals=historical,
    )

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Ingresos del mes", f"{month_income:.2f} €")
    c2.metric("Gasto del mes", f"{month_spent:.2f} €")
    c3.metric("Ahorro del mes", f"{month_savings:+.2f} €", savings_rate_label)
    c4.metric(
        "Estimación fin de mes",
        f"{forecast.recommended_forecast:.2f} €",
        help="Cálculo que combina lo gastado este mes con tu ritmo habitual de meses anteriores.",
    )

    col_left, col_right = st.columns(2)
    with col_left:
        st.subheader("¿En qué se ha ido el dinero?")
        if not month_df.empty:
            st.bar_chart(month_df.set_index("category_name")["total_spent"])
    with col_right:
        st.subheader("Ahorro de cada mes (€)")
        if not df_cashflow.empty:
            cf_sorted = df_cashflow.sort_values("month_start")
            st.bar_chart(cf_sorted.set_index("month_start")["net_savings"])

    st.subheader("Evolución mensual: ingresos, gastos y ahorro")
    if not df_cashflow.empty:
        cf_chart = df_cashflow.sort_values("month_start").rename(
            columns={
                "total_income": "Ingresos (€)",
                "total_spent": "Gastos (€)",
                "net_savings": "Ahorro (€)",
            }
        )
        st.line_chart(
            cf_chart.set_index("month_start")[["Ingresos (€)", "Gastos (€)", "Ahorro (€)"]]
        )

        with st.expander("Ver tabla completa de ahorro mes a mes", expanded=False):
            pretty_cf = df_cashflow.rename(
                columns={
                    "month_start": "Mes",
                    "total_income": "Ingresos (€)",
                    "total_spent": "Gastos (€)",
                    "net_savings": "Ahorro neto (€)",
                    "savings_rate_pct": "Tasa ahorro (%)",
                    "cumulative_savings": "Ahorro acumulado (€)",
                    "transaction_count": "Movimientos",
                }
            )
            st.dataframe(pretty_cf, use_container_width=True, hide_index=True)

    with st.expander("Ver detalle por categoría del mes seleccionado", expanded=False):
        pretty_spend = month_df.rename(
            columns={
                "month_start": "Mes",
                "category_name": "Categoría",
                "total_spent": "Gasto (€)",
                "transaction_count": "Movimientos",
                "avg_ticket": "Ticket medio (€)",
                "prev_month_spent": "Mes anterior (€)",
                "historical_avg_spent": "Media histórica (€)",
            }
        )
        st.dataframe(pretty_spend, use_container_width=True, hide_index=True)


def _render_subscriptions_and_anomalies_tab(analytics: AnalyticsRepository) -> None:
    """Pestaña 4: suscripciones recurrentes y gastos inusualmente altos."""
    st.subheader("Suscripciones y pagos mensuales detectados")
    st.caption(
        "El sistema detecta automáticamente cobros que se repiten cada mes con un importe parecido "
        "(como streaming, gimnasio, internet o teléfono) para que ninguna suscripción pase desapercibida."
    )
    df_subs = analytics.fetch_subscriptions()
    if df_subs.empty:
        st.info(
            "Aún no hay suscripciones detectadas. Necesitas al menos 2 meses de movimientos "
            "y pulsar «Recalcular estadísticas» en la barra izquierda."
        )
    else:
        annual_total = float(df_subs["estimated_annual_cost"].sum())
        st.metric("Coste anual estimado en suscripciones", f"{annual_total:.2f} €/año")
        pretty_subs = df_subs.rename(
            columns={
                "merchant_name": "Comercio",
                "category_name": "Categoría",
                "charge_count": "Cobros detectados",
                "avg_amount": "Importe medio (€)",
                "avg_days_between_charges": "Cada (días)",
                "last_charge_date": "Último cobro",
                "estimated_next_charge_date": "Próximo cobro aprox.",
                "estimated_annual_cost": "Coste anual (€)",
            }
        )
        st.dataframe(pretty_subs, use_container_width=True, hide_index=True)

    st.divider()
    st.subheader("Gastos fuera de lo normal (alertas)")
    st.caption(
        "Movimientos cuyo importe es mucho más alto de lo que sueles gastar en esa misma categoría."
    )
    df_anom = analytics.fetch_anomalies()
    if df_anom.empty:
        st.success("Todo en orden: no se han detectado gastos anómalos.")
    else:
        pretty_anom = df_anom.rename(
            columns={
                "transaction_date": "Fecha",
                "merchant_name": "Comercio",
                "category_name": "Categoría",
                "expense_amount": "Importe (€)",
                "category_mean": "Media habitual (€)",
                "z_score": "Desviación (z-score)",
                "iqr_upper_fence": "Límite normal (€)",
                "anomaly_reason": "Motivo",
            }
        )
        st.dataframe(pretty_anom, use_container_width=True, hide_index=True)


def _render_budgets_and_patterns_tab(
    analytics: AnalyticsRepository,
    categories: list[dict],
) -> None:
    """Pestaña 5: límites mensuales por categoría y hábitos de gasto."""
    st.subheader("Presupuestos mensuales")
    st.caption(
        "Fija un tope mensual para las categorías que quieras controlar (por ejemplo, Restauración o Compras) "
        "y te avisaremos cuando te acerques al límite."
    )
    cat_map = {c["name"]: int(c["id"]) for c in categories}

    with st.form("budget_form"):
        f1, f2, f3 = st.columns(3)
        cat_name = f1.selectbox("Categoría", options=list(cat_map.keys()))
        monthly_limit = f2.number_input("Tope mensual (€)", min_value=10.0, value=200.0, step=10.0)
        alert_pct = f3.slider("Avisarme al alcanzar el (%)", min_value=50, max_value=100, value=80)
        if st.form_submit_button("Guardar presupuesto", type="primary"):
            analytics.upsert_budget(
                category_id=cat_map[cat_name],
                monthly_limit=Decimal(str(monthly_limit)),
                alert_threshold=Decimal(str(alert_pct / 100.0)),
            )
            _run_dbt_build()
            st.success(f"Presupuesto de «{cat_name}» guardado ({monthly_limit:.2f} €/mes).")
            st.rerun()

    df_budgets = analytics.fetch_budget_status()
    if not df_budgets.empty:
        pretty_b = df_budgets.rename(
            columns={
                "month_start": "Mes",
                "category_name": "Categoría",
                "monthly_limit": "Tope (€)",
                "spent_amount": "Gastado (€)",
                "remaining_amount": "Disponible (€)",
                "pct_used": "Consumido (%)",
                "alert_status": "Estado",
            }
        )
        st.dataframe(
            pretty_b[
                [
                    "Mes",
                    "Categoría",
                    "Tope (€)",
                    "Gastado (€)",
                    "Disponible (€)",
                    "Consumido (%)",
                    "Estado",
                ]
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("Todavía no has configurado ningún presupuesto. Crea uno arriba en 5 segundos.")

    st.divider()
    st.subheader("¿Qué días de la semana gastas más?")
    st.caption(
        "Te ayuda a detectar si concentras tus gastos en fines de semana o en épocas de exámenes/vacaciones."
    )
    df_patterns = analytics.fetch_spending_patterns()
    if df_patterns.empty:
        st.info(
            "Pulsa «Recalcular estadísticas» en la barra izquierda para ver tus patrones de gasto."
        )
    else:
        by_day = df_patterns.groupby("day_of_week_name", as_index=False)["total_spent"].sum()
        st.bar_chart(by_day.set_index("day_of_week_name")["total_spent"])


def main() -> None:
    """Punto de entrada de la aplicación Streamlit."""
    st.set_page_config(
        page_title="Mis Finanzas Locales con IA",
        page_icon="💳",
        layout="wide",
    )

    settings = get_settings()
    cat_repo = PgVectorCategorizationRepository.from_url(settings.database_url)
    analytics_repo = AnalyticsRepository.from_url(settings.database_url)

    st.title("Mis Finanzas Personales")
    st.caption("Panel privado 100 % local en tu equipo · Ningún dato bancario se envía a internet")

    with st.expander("¿Primera vez aquí? Guía rápida en 3 pasos", expanded=False):
        st.markdown(
            """
            1. **Sube tu extracto:** entra en la pestaña **«Subir extractos»** y arrastra el archivo CSV de tu banco.
            2. **Enseña a la IA (solo los dudosos):** entra en **«Revisar gastos»** y confirma o elige la categoría de los comercios nuevos. La IA los memoriza para siempre.
            3. **Consulta tu mes:** mira en **«Resumen y ahorro»** cuánto ahorras cada mes, tus suscripciones y tus presupuestos.
            """
        )

    active_embedder = build_embedder(
        backend="auto",
        model_name=settings.embedding_model_name,
    )
    default_auto = (
        0.60
        if active_embedder.model_name.startswith("char-ngram")
        else settings.auto_similarity_threshold
    )
    default_review = (
        0.40
        if active_embedder.model_name.startswith("char-ngram")
        else settings.review_similarity_threshold
    )

    with st.sidebar:
        st.header("Acciones rápidas")

        if st.button(
            "Clasificar con comercios habituales",
            type="primary",
            use_container_width=True,
            help="Carga ~75 comercios frecuentes en España y clasifica automáticamente tus gastos.",
        ):
            with st.spinner("Clasificando tus gastos..."):
                seeded = cat_repo.seed_bootstrap_merchants(active_embedder)
                service = CategorizationService(
                    repository=cat_repo,
                    embedder=active_embedder,
                    knn_neighbors=settings.knn_neighbors,
                    auto_threshold=default_auto,
                    review_threshold=max(0.30, default_review),
                    cluster_threshold=settings.cluster_similarity_threshold,
                )
                s_new = service.categorize_pending_transactions()
                s_re = service.recategorize_pending_reviews()
            total_cat = (
                s_new.categorized_by_rule
                + s_new.categorized_by_similarity
                + s_re.categorized_by_rule
                + s_re.categorized_by_similarity
            )
            st.success(f"¡Hecho! +{seeded} comercios base · {total_cat} gastos clasificados.")
            st.rerun()

        if st.button(
            "Aplicar lo aprendido a pendientes",
            use_container_width=True,
            help="Vuelve a revisar los gastos pendientes usando las categorías que acabas de confirmar.",
        ):
            with st.spinner("Aplicando lo aprendido..."):
                service = CategorizationService(
                    repository=cat_repo,
                    embedder=active_embedder,
                    knn_neighbors=settings.knn_neighbors,
                    auto_threshold=default_auto,
                    review_threshold=max(0.30, default_review),
                    cluster_threshold=settings.cluster_similarity_threshold,
                )
                s_new = service.categorize_pending_transactions()
                s_re = service.recategorize_pending_reviews()
            resolved = (
                s_new.categorized_by_rule
                + s_new.categorized_by_similarity
                + s_re.categorized_by_rule
                + s_re.categorized_by_similarity
            )
            st.success(f"Re-evaluados: {s_re.processed} · Resueltos ahora: {resolved}")
            st.rerun()

        if st.button(
            "Recalcular estadísticas y alertas",
            use_container_width=True,
            help="Actualiza suscripciones, anomalías, presupuestos y ahorro mensual (ejecuta dbt build).",
        ):
            with st.spinner("Recalculando estadísticas..."):
                ok, msg = _run_dbt_build()
            if ok:
                st.success(msg)
                st.rerun()
            else:
                st.error(msg)

        if st.button(
            "Leer archivos nuevos de inbox/",
            use_container_width=True,
            help="Si copiaste manualmente un CSV en la carpeta inbox/, pulsa aquí para cargarlo.",
        ):
            with st.spinner("Leyendo carpeta inbox/..."):
                loader = PostgresLoader.from_url(settings.database_url)
                summaries = ingest_directory(
                    directory=settings.inbox_dir,
                    loader=loader,
                    bank_parser=settings.default_bank_parser,
                )
            if not summaries:
                st.info("No hay archivos CSV nuevos en `inbox/`.")
            else:
                acc = sum(s.rows_accepted for s in summaries)
                dup = sum(s.rows_duplicated for s in summaries)
                st.success(f"Añadidos +{acc} movimientos nuevos ({dup} duplicados ignorados).")
                st.rerun()

        st.divider()
        with st.expander("Ajustes avanzados (IA)", expanded=False):
            auto_th = st.slider(
                "Nivel de exigencia automática",
                min_value=0.45,
                max_value=0.95,
                value=float(default_auto),
                step=0.05,
                help="Cuanto más alto, más seguro estará el sistema antes de asignar una categoría sin preguntarte.",
            )
            review_th = min(auto_th - 0.10, float(default_review))
            st.caption(f"Motor IA: `{active_embedder.model_name}`")
            st.caption(f"Vecinos consultados (k-NN): `{settings.knn_neighbors}`")
            st.caption(f"Umbral automático: `>= {auto_th:.2f}`")

    kpis = cat_repo.get_dashboard_kpis()
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Movimientos cargados", kpis["total"])
    m2.metric("Ya clasificados", kpis["categorized"], f"{kpis['coverage_pct']} % del total")
    m3.metric("Por revisar", kpis["pending"])
    m4.metric(
        "Clasificados automáticamente",
        kpis["by_rule"] + kpis["by_similarity"],
        f"Regla exacta: {kpis['by_rule']} · IA: {kpis['by_similarity']}",
    )

    categories = cat_repo.list_categories()

    tab_overview, tab_upload, tab_review, tab_subs, tab_budgets = st.tabs(
        [
            "Resumen y ahorro",
            "Subir extractos",
            f"Revisar gastos ({kpis['pending']})",
            "Suscripciones y alertas",
            "Presupuestos y hábitos",
        ]
    )

    with tab_overview:
        _render_overview_tab(analytics_repo)

    with tab_upload:
        _render_upload_tab(cat_repo, active_embedder, auto_th, review_th)

    with tab_review:
        st.caption(
            "Aquí aparecen solo los gastos sobre los que la IA no está 100 % segura. "
            "Cuando confirmas o corriges uno, el sistema lo memoriza para futuras cargas."
        )
        pending_items = cat_repo.list_pending_reviews()
        if not pending_items:
            st.success("¡Genial! No tienes ningún gasto pendiente por revisar.")
        else:
            grouped: dict[int | None, list[PendingReviewItem]] = defaultdict(list)
            for item in pending_items:
                grouped[item.cluster_id].append(item)
            for cluster_id, items in grouped.items():
                if cluster_id is not None and len(items) > 1:
                    st.markdown(f"#### Grupo #{cluster_id} ({len(items)} gastos parecidos)")
                for item in items:
                    _render_review_card(item, categories, len(items), cat_repo)

    with tab_subs:
        _render_subscriptions_and_anomalies_tab(analytics_repo)

    with tab_budgets:
        _render_budgets_and_patterns_tab(analytics_repo, categories)


if __name__ == "__main__":
    main()
