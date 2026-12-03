"""Tests unitarios para el hash determinista anti-duplicados (RF4 y Sección 7.2)."""

from datetime import date
from decimal import Decimal

from src.ingest.hasher import TransactionHasher


def test_hash_is_deterministic_with_balance() -> None:
    """Dos ejecuciones independientes con los mismos datos generan el mismo hash."""
    h1 = TransactionHasher().compute(
        transaction_date=date(2026, 1, 14),
        amount=Decimal("-42.50"),
        normalized_description="mercadona",
        balance=Decimal("1250.30"),
    )
    h2 = TransactionHasher().compute(
        transaction_date=date(2026, 1, 14),
        amount=Decimal("-42.5"),
        normalized_description="  MERCADONA ",
        balance=Decimal("1250.3"),
    )
    assert h1 == h2
    assert len(h1) == 64


def test_hash_changes_when_any_field_differs() -> None:
    """Cambiar fecha, importe, descripción o saldo debe producir un hash distinto."""
    base = TransactionHasher().compute(
        date(2026, 1, 14), Decimal("-10.00"), "mercadona", Decimal("500.00")
    )
    diff_date = TransactionHasher().compute(
        date(2026, 1, 15), Decimal("-10.00"), "mercadona", Decimal("500.00")
    )
    diff_amount = TransactionHasher().compute(
        date(2026, 1, 14), Decimal("-10.01"), "mercadona", Decimal("500.00")
    )
    diff_desc = TransactionHasher().compute(
        date(2026, 1, 14), Decimal("-10.00"), "lidl", Decimal("500.00")
    )
    diff_balance = TransactionHasher().compute(
        date(2026, 1, 14), Decimal("-10.00"), "mercadona", Decimal("490.00")
    )

    assert len({base, diff_date, diff_amount, diff_desc, diff_balance}) == 5


def test_same_day_identical_transactions_without_balance_get_distinct_hashes() -> None:
    """Sin saldo, dos cafés idénticos el mismo día reciben hashes distintos (#1 y #2),
    pero volver a cargar ese mismo fichero produce exactamente los mismos dos hashes.
    """
    first_load = TransactionHasher()
    coffee_1 = first_load.compute(date(2026, 2, 3), Decimal("-1.80"), "cafeteria la esquina", None)
    coffee_2 = first_load.compute(date(2026, 2, 3), Decimal("-1.80"), "cafeteria la esquina", None)

    assert coffee_1 != coffee_2

    # Al recargar el mismo CSV, un nuevo hasher reproduce los mismos dos hashes
    second_load = TransactionHasher()
    reload_1 = second_load.compute(date(2026, 2, 3), Decimal("-1.80"), "cafeteria la esquina", None)
    reload_2 = second_load.compute(date(2026, 2, 3), Decimal("-1.80"), "cafeteria la esquina", None)

    assert (coffee_1, coffee_2) == (reload_1, reload_2)
