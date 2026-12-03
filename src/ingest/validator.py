"""Validación, normalización y generación de hash fila a fila.

Esta capa implementa el requisito RF3: si una fila del CSV viene malformada
(fecha imposible, importe corrupto, descripción vacía o importe igual a cero),
se captura el error y se registra como `RejectedRow` sin detener el resto del
fichero.
"""

from decimal import Decimal

from pydantic import ValidationError

from src.ingest.hasher import TransactionHasher
from src.ingest.models import ParsedRow, RejectedRow, ValidatedTransaction
from src.ingest.normalizer import normalize_description
from src.ingest.parsers.base import parse_flexible_date, parse_spanish_decimal


def validate_and_prepare_rows(
    parsed_rows: list[ParsedRow],
    source_file: str,
    bank_parser: str,
) -> tuple[list[ValidatedTransaction], list[RejectedRow]]:
    """Transforma filas crudas en transacciones validadas y filas rechazadas.

    Args:
        parsed_rows: Filas leídas por el parser bancario.
        source_file: Nombre del fichero CSV de origen (para trazabilidad).
        bank_parser: Identificador del parser utilizado.

    Returns:
        Tupla `(valid_transactions, rejected_rows)`.
    """
    hasher = TransactionHasher()
    valid_transactions: list[ValidatedTransaction] = []
    rejected_rows: list[RejectedRow] = []

    for row in parsed_rows:
        try:
            tx_date = parse_flexible_date(row.raw_date)
            amount = parse_spanish_decimal(row.raw_amount)

            balance: Decimal | None = None
            if row.raw_balance is not None and str(row.raw_balance).strip() != "":
                balance = parse_spanish_decimal(row.raw_balance)

            raw_desc = str(row.raw_description).strip() if row.raw_description is not None else ""
            if not raw_desc:
                raise ValueError("La descripción del movimiento está vacía.")

            normalized_desc = normalize_description(raw_desc)
            if not normalized_desc:
                raise ValueError("No se pudo obtener una descripción normalizada válida.")

            tx_hash = hasher.compute(
                transaction_date=tx_date,
                amount=amount,
                normalized_description=normalized_desc,
                balance=balance,
            )

            tx = ValidatedTransaction(
                transaction_hash=tx_hash,
                transaction_date=tx_date,
                raw_description=raw_desc,
                normalized_description=normalized_desc,
                amount=amount,
                balance=balance,
                source_file=source_file,
                bank_parser=bank_parser,
            )
            valid_transactions.append(tx)

        except (ValueError, ValidationError) as exc:
            rejected_rows.append(
                RejectedRow(
                    row_number=row.row_number,
                    source_file=source_file,
                    raw_payload=row.raw_payload,
                    error_reason=str(exc),
                )
            )

    return valid_transactions, rejected_rows
