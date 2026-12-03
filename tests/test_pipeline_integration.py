"""Tests de flujo completo e integración contra PostgreSQL.

- `test_pipeline_idempotency_in_memory`: prueba el flujo completo `ingest_file`
  con un cargador en memoria (se ejecuta siempre, sin depender de Docker).
- `test_postgres_integration_idempotency_and_rejected_rows`: prueba real contra
  PostgreSQL + pgvector cuando existe la variable `TEST_DATABASE_URL` (por
  ejemplo en GitHub Actions CI o con `docker compose up -d db`).
"""

import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from src.ingest.loader import PostgresLoader
from src.ingest.models import IngestionSummary, RejectedRow, ValidatedTransaction
from src.ingest.pipeline import ingest_file


class InMemoryLoader(PostgresLoader):
    """Doble de prueba ligero que simula el ON CONFLICT de PostgreSQL en memoria."""

    def __init__(self) -> None:
        self.stored_hashes: set[str] = set()
        self.rejected: list[RejectedRow] = []
        self.runs: list[IngestionSummary] = []

    def load_batch(
        self,
        source_file: str,
        bank_parser: str,
        rows_read: int,
        valid_transactions: list[ValidatedTransaction],
        rejected_rows: list[RejectedRow],
    ) -> IngestionSummary:
        accepted = 0
        for tx in valid_transactions:
            if tx.transaction_hash not in self.stored_hashes:
                self.stored_hashes.add(tx.transaction_hash)
                accepted += 1

        duplicated = len(valid_transactions) - accepted
        self.rejected.extend(rejected_rows)
        status = "partial_success" if rejected_rows else "success"
        summary = IngestionSummary(
            run_id=len(self.runs) + 1,
            source_file=source_file,
            bank_parser=bank_parser,
            rows_read=rows_read,
            rows_accepted=accepted,
            rows_rejected=len(rejected_rows),
            rows_duplicated=duplicated,
            status=status,
            duration_ms=1,
        )
        self.runs.append(summary)
        return summary


def test_pipeline_idempotency_in_memory(tmp_path: Path) -> None:
    """Cargar dos veces el mismo fichero no debe duplicar movimientos."""
    csv_file = tmp_path / "enero.csv"
    csv_file.write_text(
        "Fecha;Concepto;Importe;Saldo\n"
        "02/01/2026;COMPRA TARJ. MERCADONA GRANADA;-35,40;964,60\n"
        "03/01/2026;COMPRA TARJ. SPOTIFY DUBLIN;-10,99;953,61\n"
        "bad_date;FILA ROTA;-5,00;948,61\n",
        encoding="utf-8",
    )

    loader = InMemoryLoader()

    first = ingest_file(csv_file, loader=loader, bank_parser="generic_es")
    assert first.rows_read == 3
    assert first.rows_accepted == 2
    assert first.rows_duplicated == 0
    assert first.rows_rejected == 1
    assert first.status == "partial_success"

    second = ingest_file(csv_file, loader=loader, bank_parser="generic_es")
    assert second.rows_read == 3
    assert second.rows_accepted == 0
    assert second.rows_duplicated == 2
    assert second.rows_rejected == 1
    assert len(loader.stored_hashes) == 2


@pytest.mark.integration
def test_postgres_integration_idempotency_and_rejected_rows(tmp_path: Path) -> None:
    """Prueba real contra PostgreSQL: esquema, idempotencia y auditoría."""
    db_url = os.getenv("TEST_DATABASE_URL")
    if not db_url:
        pytest.skip("TEST_DATABASE_URL no está configurada; se omite el test de integración.")

    engine = create_engine(db_url)
    # Limpiamos las tablas antes de la prueba para aislar el test
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE raw.rejected_rows, raw.transactions, app.ingestion_runs RESTART IDENTITY CASCADE"
            )
        )

    csv_file = tmp_path / "integracion.csv"
    csv_file.write_text(
        "Fecha operación;Concepto;Importe;Saldo\n"
        "10/01/2026;COMPRA TARJ. 4548****1234 MERCADONA GRANADA;-50,25;1.949,75\n"
        "11/01/2026;COMPRA TARJ. NETFLIX.COM AMSTERDAM;-12,99;1.936,76\n"
        "invalida;MOVIMIENTO CORRUPTO;-9,99;1.926,77\n",
        encoding="utf-8-sig",
    )

    loader = PostgresLoader(engine)
    first = ingest_file(csv_file, loader=loader, bank_parser="generic_es")
    second = ingest_file(csv_file, loader=loader, bank_parser="generic_es")

    assert first.rows_accepted == 2
    assert first.rows_rejected == 1
    assert first.rows_duplicated == 0
    assert first.status == "partial_success"

    assert second.rows_accepted == 0
    assert second.rows_duplicated == 2
    assert second.rows_rejected == 1

    with engine.connect() as conn:
        total_raw = conn.execute(text("SELECT COUNT(*) FROM raw.transactions")).scalar_one()
        total_runs = conn.execute(text("SELECT COUNT(*) FROM app.ingestion_runs")).scalar_one()
        total_rejected = conn.execute(text("SELECT COUNT(*) FROM raw.rejected_rows")).scalar_one()

    assert total_raw == 2
    assert total_runs == 2
    assert total_rejected == 2
