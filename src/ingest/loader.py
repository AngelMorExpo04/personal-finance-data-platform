"""Capa de carga en PostgreSQL con idempotencia y registro de ejecuciones.

Se encarga de tres responsabilidades:
1. Registrar el inicio y fin de cada ejecución en `app.ingestion_runs`
   (observabilidad).
2. Insertar los movimientos válidos en `raw.transactions` ignorando cualquier
   duplicado mediante `ON CONFLICT (transaction_hash) DO NOTHING`.
3. Guardar en `raw.rejected_rows` las filas que no pasaron la validación para
   poder auditarlas sin perder ningún rastro.
"""

import json
import logging
import time
from datetime import UTC, datetime

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from src.ingest.models import IngestionSummary, RejectedRow, ValidatedTransaction

logger = logging.getLogger(__name__)


class PostgresLoader:
    """Gestiona la escritura segura e idempotente de lotes en PostgreSQL."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @classmethod
    def from_url(cls, database_url: str) -> "PostgresLoader":
        """Crea un cargador a partir de una cadena de conexión SQLAlchemy."""
        engine = create_engine(database_url, pool_pre_ping=True)
        return cls(engine)

    def load_batch(
        self,
        source_file: str,
        bank_parser: str,
        rows_read: int,
        valid_transactions: list[ValidatedTransaction],
        rejected_rows: list[RejectedRow],
    ) -> IngestionSummary:
        """Carga un fichero ya parseado y validado dentro de PostgreSQL.

        Todo el lote de datos se ejecuta de forma transaccional; si ocurre un
        error inesperado en base de datos, el estado de la ejecución queda
        anotado como `failed` en `app.ingestion_runs`.
        """
        start_monotonic = time.monotonic()
        run_id = self._start_run(source_file=source_file, bank_parser=bank_parser)

        try:
            inserted_count = 0
            with self.engine.begin() as conn:
                if valid_transactions:
                    insert_tx_sql = text(
                        """
                        INSERT INTO raw.transactions (
                            transaction_hash,
                            transaction_date,
                            raw_description,
                            normalized_description,
                            amount,
                            balance,
                            source_file,
                            bank_parser,
                            ingestion_run_id
                        )
                        VALUES (
                            :transaction_hash,
                            :transaction_date,
                            :raw_description,
                            :normalized_description,
                            :amount,
                            :balance,
                            :source_file,
                            :bank_parser,
                            :ingestion_run_id
                        )
                        ON CONFLICT (transaction_hash) DO NOTHING
                        RETURNING id
                        """
                    )

                    # Insertamos fila a fila dentro de la misma transacción para
                    # contar con total precisión cuántas eran nuevas vs duplicadas.
                    for tx in valid_transactions:
                        result = conn.execute(
                            insert_tx_sql,
                            {
                                "transaction_hash": tx.transaction_hash,
                                "transaction_date": tx.transaction_date,
                                "raw_description": tx.raw_description,
                                "normalized_description": tx.normalized_description,
                                "amount": tx.amount,
                                "balance": tx.balance,
                                "source_file": tx.source_file,
                                "bank_parser": tx.bank_parser,
                                "ingestion_run_id": run_id,
                            },
                        )
                        if result.scalar_one_or_none() is not None:
                            inserted_count += 1

                if rejected_rows:
                    insert_rejected_sql = text(
                        """
                        INSERT INTO raw.rejected_rows (
                            ingestion_run_id,
                            source_file,
                            row_number,
                            raw_payload,
                            error_reason
                        )
                        VALUES (
                            :ingestion_run_id,
                            :source_file,
                            :row_number,
                            CAST(:raw_payload AS jsonb),
                            :error_reason
                        )
                        """
                    )
                    conn.execute(
                        insert_rejected_sql,
                        [
                            {
                                "ingestion_run_id": run_id,
                                "source_file": row.source_file,
                                "row_number": row.row_number,
                                "raw_payload": json.dumps(row.raw_payload, ensure_ascii=False),
                                "error_reason": row.error_reason,
                            }
                            for row in rejected_rows
                        ],
                    )

            rows_duplicated = len(valid_transactions) - inserted_count
            rows_rejected = len(rejected_rows)
            duration_ms = int((time.monotonic() - start_monotonic) * 1000)
            status = "partial_success" if rows_rejected > 0 else "success"

            self._finish_run(
                run_id=run_id,
                rows_read=rows_read,
                rows_accepted=inserted_count,
                rows_rejected=rows_rejected,
                rows_duplicated=rows_duplicated,
                status=status,
                duration_ms=duration_ms,
                error_message=None,
            )

            return IngestionSummary(
                run_id=run_id,
                source_file=source_file,
                bank_parser=bank_parser,
                rows_read=rows_read,
                rows_accepted=inserted_count,
                rows_rejected=rows_rejected,
                rows_duplicated=rows_duplicated,
                status=status,
                duration_ms=duration_ms,
            )

        except Exception as exc:
            duration_ms = int((time.monotonic() - start_monotonic) * 1000)
            logger.exception("Error inesperado durante la carga de %s", source_file)
            self._finish_run(
                run_id=run_id,
                rows_read=rows_read,
                rows_accepted=0,
                rows_rejected=len(rejected_rows),
                rows_duplicated=0,
                status="failed",
                duration_ms=duration_ms,
                error_message=str(exc),
            )
            raise

    def _start_run(self, source_file: str, bank_parser: str) -> int:
        """Abre un nuevo registro en `app.ingestion_runs` con estado `running`."""
        sql = text(
            """
            INSERT INTO app.ingestion_runs (source_file, bank_parser, status, started_at)
            VALUES (:source_file, :bank_parser, 'running', :started_at)
            RETURNING id
            """
        )
        with self.engine.begin() as conn:
            run_id = conn.execute(
                sql,
                {
                    "source_file": source_file,
                    "bank_parser": bank_parser,
                    "started_at": datetime.now(UTC),
                },
            ).scalar_one()
        return int(run_id)

    def _finish_run(
        self,
        run_id: int,
        rows_read: int,
        rows_accepted: int,
        rows_rejected: int,
        rows_duplicated: int,
        status: str,
        duration_ms: int,
        error_message: str | None,
    ) -> None:
        """Actualiza las métricas y estado final del registro en `app.ingestion_runs`."""
        sql = text(
            """
            UPDATE app.ingestion_runs
            SET rows_read = :rows_read,
                rows_accepted = :rows_accepted,
                rows_rejected = :rows_rejected,
                rows_duplicated = :rows_duplicated,
                status = :status,
                error_message = :error_message,
                duration_ms = :duration_ms,
                finished_at = :finished_at
            WHERE id = :run_id
            """
        )
        with self.engine.begin() as conn:
            conn.execute(
                sql,
                {
                    "run_id": run_id,
                    "rows_read": rows_read,
                    "rows_accepted": rows_accepted,
                    "rows_rejected": rows_rejected,
                    "rows_duplicated": rows_duplicated,
                    "status": status,
                    "error_message": error_message,
                    "duration_ms": duration_ms,
                    "finished_at": datetime.now(UTC),
                },
            )
