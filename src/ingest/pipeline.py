"""Orquestador del pipeline ETL de ingesta (Extracción -> Transformación -> Carga).

Une en una interfaz sencilla las tres etapas de la Fase 1:
1. Extracción: lee el CSV usando el parser específico del banco.
2. Transformación inicial: normaliza comercios, valida tipos y calcula hashes.
3. Carga: persiste en PostgreSQL evitando duplicados y registrando métricas.
"""

import logging
from pathlib import Path

from src.ingest.loader import PostgresLoader
from src.ingest.models import IngestionSummary
from src.ingest.parsers import get_parser
from src.ingest.validator import validate_and_prepare_rows

logger = logging.getLogger(__name__)


def ingest_file(
    file_path: Path,
    loader: PostgresLoader,
    bank_parser: str = "generic_es",
) -> IngestionSummary:
    """Ejecuta el pipeline ETL completo sobre un único fichero CSV."""
    parser = get_parser(bank_parser)
    logger.info("Iniciando ingesta de '%s' con parser '%s'", file_path.name, parser.name)

    # 1. Extracción
    parsed_rows = parser.parse(file_path)

    # 2. Transformación inicial (normalización, validación y hash)
    valid_transactions, rejected_rows = validate_and_prepare_rows(
        parsed_rows=parsed_rows,
        source_file=file_path.name,
        bank_parser=parser.name,
    )

    # 3. Carga en PostgreSQL con idempotencia y observabilidad
    summary = loader.load_batch(
        source_file=file_path.name,
        bank_parser=parser.name,
        rows_read=len(parsed_rows),
        valid_transactions=valid_transactions,
        rejected_rows=rejected_rows,
    )

    logger.info(
        "Ingesta finalizada (%s): leídas=%d, insertadas=%d, duplicadas=%d, rechazadas=%d (%d ms)",
        summary.status,
        summary.rows_read,
        summary.rows_accepted,
        summary.rows_duplicated,
        summary.rows_rejected,
        summary.duration_ms,
    )
    return summary


def ingest_directory(
    directory: Path,
    loader: PostgresLoader,
    bank_parser: str = "generic_es",
) -> list[IngestionSummary]:
    """Procesa en orden alfabético todos los ficheros `.csv` de una carpeta."""
    if not directory.exists() or not directory.is_dir():
        raise FileNotFoundError(f"La carpeta de entrada no existe: {directory}")

    csv_files = sorted(directory.glob("*.csv"))
    if not csv_files:
        logger.warning("No se encontraron ficheros CSV en '%s'.", directory)
        return []

    summaries: list[IngestionSummary] = []
    for csv_file in csv_files:
        summary = ingest_file(csv_file, loader=loader, bank_parser=bank_parser)
        summaries.append(summary)

    return summaries
