"""Tests unitarios para la normalización de descripciones de comercios (RF2)."""

import pytest
from src.ingest.normalizer import normalize_description, strip_accents


@pytest.mark.parametrize(
    ("raw_text", "expected"),
    [
        (
            "COMPRA TARJ. 4548****1234 MERCADONA S.A. 14/01/2026 GRANADA",
            "mercadona",
        ),
        (
            "PAGO CON TARJETA MERCADONA GRANADA REF 938472",
            "mercadona",
        ),
        (
            "COMPRA TARJ. APPLE PAY LIDL SUPERMERCADOS S.A.U. ES",
            "lidl supermercados",
        ),
        (
            "COMPRA TARJ. 4548****1234 SPOTIFY P884122 DUBLIN",
            "spotify p884122",
        ),
        (
            "ADEUDO SEPA ALQUILER VIVIENDA GRANADA",
            "alquiler vivienda",
        ),
        (
            "RECIBO ENDESA ENERGÍA S.A.U.",
            "endesa energia",
        ),
        (
            "BIZUM ENVIADO A CARLOS CENA",
            "carlos cena",
        ),
        (
            "COMPRA TARJ. CAFETERÍA LA ESQUINA 03/02/2026 GRANADA",
            "cafeteria la esquina",
        ),
    ],
)
def test_normalize_description_removes_bank_noise(raw_text: str, expected: str) -> None:
    """Comprueba que prefijos, tarjetas, fechas, referencias, acentos y ciudades se limpian."""
    assert normalize_description(raw_text) == expected


def test_strip_accents_removes_spanish_diacritics() -> None:
    """Asegura que tildes y diéresis se normalizan correctamente."""
    assert strip_accents("Restauración y Café Pingüino") == "Restauracion y Cafe Pinguino"


def test_normalize_description_handles_empty_and_extreme_inputs() -> None:
    """Si la entrada está vacía devuelve cadena vacía; si solo son dígitos no pierde el dato."""
    assert normalize_description("") == ""
    assert normalize_description("   ") == ""
    # Salvaguarda cuando todo el texto original eran números
    assert normalize_description("99887766") == "99887766"
