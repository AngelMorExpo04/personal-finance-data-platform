"""Cálculo de identificadores únicos (hash anti-duplicados) para movimientos.

El objetivo es garantizar que el pipeline sea 100 % idempotente:
- Si el usuario carga el mismo CSV dos veces, ningún movimiento se duplica.
- Si dos CSV de meses distintos tienen días solapados, los movimientos repetidos
  generan exactamente el mismo hash y PostgreSQL los ignora con ON CONFLICT.
- Si un banco NO incluye columna de saldo y el usuario paga dos cafés idénticos
  el mismo día en el mismo sitio, un contador de ocurrencia dentro del fichero
  distingue el 1.º del 2.º sin romper la idempotencia al recargar ese fichero.
"""

import hashlib
from collections import Counter
from datetime import date
from decimal import Decimal


class TransactionHasher:
    """Generador determinista de hashes SHA-256 para un lote de movimientos."""

    def __init__(self) -> None:
        # Solo se utiliza cuando el banco no proporciona el campo `balance`.
        # Cuenta cuántas veces aparece la misma combinación (fecha, importe, comercio)
        # dentro del mismo fichero/lote.
        self._no_balance_counter: Counter[tuple[str, str, str]] = Counter()

    def compute(
        self,
        transaction_date: date,
        amount: Decimal,
        normalized_description: str,
        balance: Decimal | None = None,
    ) -> str:
        """Calcula el hash SHA-256 estable de un movimiento bancario.

        Args:
            transaction_date: Fecha del movimiento.
            amount: Importe exacto (negativo para gastos, positivo para ingresos).
            normalized_description: Nombre limpio del comercio.
            balance: Saldo posterior al movimiento, si el banco lo facilita.

        Returns:
            Cadena hexadecimal SHA-256 de 64 caracteres.
        """
        date_str = transaction_date.isoformat()
        amount_str = f"{amount.quantize(Decimal('0.01')):.2f}"
        desc_str = normalized_description.strip().lower()

        if balance is not None:
            balance_str = f"{balance.quantize(Decimal('0.01')):.2f}"
            canonical = f"{date_str}|{amount_str}|{desc_str}|{balance_str}"
        else:
            # Sin saldo, diferenciamos movimientos idénticos del mismo día
            # añadiendo su número de orden (1, 2, 3...) dentro del lote.
            key = (date_str, amount_str, desc_str)
            self._no_balance_counter[key] += 1
            occurrence = self._no_balance_counter[key]
            canonical = f"{date_str}|{amount_str}|{desc_str}|no_balance#{occurrence}"

        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
