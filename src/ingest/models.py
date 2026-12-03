"""Modelos de datos del pipeline de ingesta (validación de esquemas con Pydantic).

Separamos explícitamente tres estados por los que pasa un movimiento durante la
ingesta:
1. `ParsedRow`: fila recién extraída del CSV, todavía sin validar del todo.
2. `ValidatedTransaction`: movimiento limpio, normalizado, validado y con su
   hash determinista listo para insertarse en `raw.transactions`.
3. `RejectedRow`: fila que no superó la validación y va a cuarentena
   (`raw.rejected_rows`) sin interrumpir la carga del resto del fichero.
"""

from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ParsedRow(BaseModel):
    """Representa una fila cruda leída por un parser bancario antes de validarla."""

    row_number: int = Field(ge=1, description="Número de fila original en el CSV (1-indexed).")
    raw_date: Any = Field(description="Fecha tal como viene en el fichero.")
    raw_description: Any = Field(description="Concepto original del banco.")
    raw_amount: Any = Field(description="Importe tal como viene en el fichero.")
    raw_balance: Any = Field(default=None, description="Saldo opcional tras el movimiento.")
    raw_payload: dict[str, Any] = Field(
        default_factory=dict,
        description="Diccionario completo de la fila original para auditoría si se rechaza.",
    )


class ValidatedTransaction(BaseModel):
    """Movimiento bancario validado, normalizado y listo para cargarse en PostgreSQL."""

    model_config = ConfigDict(frozen=True)

    transaction_hash: str = Field(min_length=64, max_length=64)
    transaction_date: date
    raw_description: str = Field(min_length=1)
    normalized_description: str = Field(min_length=1)
    amount: Decimal
    balance: Decimal | None = None
    source_file: str = Field(min_length=1)
    bank_parser: str = Field(min_length=1)

    @field_validator("raw_description", "normalized_description")
    @classmethod
    def must_not_be_blank(cls, value: str) -> str:
        """Evita aceptar cadenas formadas únicamente por espacios en blanco."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("La descripción no puede estar vacía.")
        return cleaned

    @field_validator("amount")
    @classmethod
    def amount_must_not_be_zero(cls, value: Decimal) -> Decimal:
        """Un movimiento bancario real siempre tiene un importe distinto de cero."""
        if value == Decimal("0"):
            raise ValueError("El importe no puede ser 0.00.")
        return value.quantize(Decimal("0.01"))

    @field_validator("balance")
    @classmethod
    def normalize_balance_scale(cls, value: Decimal | None) -> Decimal | None:
        """Redondea el saldo a dos decimales cuando está presente."""
        if value is None:
            return None
        return value.quantize(Decimal("0.01"))


class RejectedRow(BaseModel):
    """Fila rechazada durante la validación, con trazabilidad del error."""

    row_number: int = Field(ge=1)
    source_file: str
    raw_payload: dict[str, Any]
    error_reason: str


class IngestionSummary(BaseModel):
    """Resumen final de una ejecución del pipeline sobre un fichero CSV."""

    run_id: int | None = None
    source_file: str
    bank_parser: str
    rows_read: int = 0
    rows_accepted: int = 0
    rows_rejected: int = 0
    rows_duplicated: int = 0
    status: str = "success"
    duration_ms: int = 0
    error_message: str | None = None
