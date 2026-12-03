"""Tests unitarios para parsers bancarios, conversión de tipos y validación (RF1, RF3)."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from src.ingest.parsers import get_parser
from src.ingest.parsers.base import parse_flexible_date, parse_spanish_decimal
from src.ingest.validator import validate_and_prepare_rows


@pytest.mark.parametrize(
    ("raw_val", "expected"),
    [
        ("-1.234,56 €", Decimal("-1234.56")),
        ("-45,20", Decimal("-45.20")),
        ("+1250.00", Decimal("1250.00")),
        ("1,234.56 EUR", Decimal("1234.56")),
        ("0,00", Decimal("0.00")),
    ],
)
def test_parse_spanish_decimal(raw_val: str, expected: Decimal) -> None:
    """Verifica el parseo de importes en formato español e inglés."""
    assert parse_spanish_decimal(raw_val) == expected


@pytest.mark.parametrize(
    ("raw_val", "expected"),
    [
        ("14/01/2026", date(2026, 1, 14)),
        ("2026-01-14", date(2026, 1, 14)),
        ("14-01-2026", date(2026, 1, 14)),
        ("2026-01-14 09:30:00", date(2026, 1, 14)),
    ],
)
def test_parse_flexible_date(raw_val: str, expected: date) -> None:
    """Verifica el parseo de fechas habituales en extractos bancarios."""
    assert parse_flexible_date(raw_val) == expected


def test_generic_parser_and_validator_quarantine_bad_rows(tmp_path: Path) -> None:
    """Una fila corrupta se rechaza sin detener la carga de las filas válidas (RF3)."""
    csv_file = tmp_path / "extracto_mixto.csv"
    csv_file.write_text(
        "Fecha operación;Concepto;Importe;Saldo\n"
        "14/01/2026;COMPRA TARJ. 4548****1234 MERCADONA S.A. GRANADA;-42,50;1.200,00\n"
        "fecha_rota;COMPRA TARJ. LIDL;-15,00;1.185,00\n"
        "15/01/2026;COMPRA TARJ. CAFETERIA CENTRAL;no_es_numero;1.180,00\n"
        "16/01/2026;;-10,00;1.170,00\n"
        "17/01/2026;COMPRA TARJ. SPOTIFY DUBLIN;-10,99;1.159,01\n",
        encoding="utf-8-sig",
    )

    parser = get_parser("generic_es")
    parsed_rows = parser.parse(csv_file)
    assert len(parsed_rows) == 5

    valid, rejected = validate_and_prepare_rows(
        parsed_rows=parsed_rows,
        source_file=csv_file.name,
        bank_parser=parser.name,
    )

    assert len(valid) == 2
    assert len(rejected) == 3
    assert valid[0].normalized_description == "mercadona"
    assert valid[0].amount == Decimal("-42.50")
    assert valid[0].balance == Decimal("1200.00")
    assert valid[1].normalized_description == "spotify"
    assert [r.row_number for r in rejected] == [3, 4, 5]


def test_generic_parser_raises_on_missing_required_columns(tmp_path: Path) -> None:
    """Si el CSV no contiene las columnas mínimas, el parser falla con un error claro."""
    bad_csv = tmp_path / "sin_importe.csv"
    bad_csv.write_text("Fecha,Concepto\n01/01/2026,MERCADONA\n", encoding="utf-8")

    parser = get_parser("generic_es")
    with pytest.raises(ValueError, match="Faltan columnas obligatorias"):
        parser.parse(bad_csv)


def test_sample_synthetic_csv_parses_cleanly() -> None:
    """El dataset sintético incluido en data/sample/ debe validarse sin errores."""
    sample_path = Path("data/sample/movimientos_sinteticos_2026_01.csv")
    assert sample_path.exists()

    parser = get_parser("generic_es")
    parsed_rows = parser.parse(sample_path)
    valid, rejected = validate_and_prepare_rows(
        parsed_rows=parsed_rows,
        source_file=sample_path.name,
        bank_parser=parser.name,
    )

    assert len(parsed_rows) > 100
    assert len(rejected) == 0
    assert len(valid) == len(parsed_rows)
