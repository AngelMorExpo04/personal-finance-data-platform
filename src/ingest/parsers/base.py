"""Interfaz base y utilidades comunes para parsers de extractos bancarios.

Cada banco exporta los CSV con columnas, separadores, codificaciones y formatos
de fecha/importe distintos. Aislar cada formato detrás de `BaseBankParser`
permite añadir bancos nuevos (BBVA, Santander, CaixaBank, ING, Revolut...) sin
tocar ni una línea del resto del pipeline.
"""

import re
from abc import ABC, abstractmethod
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from src.ingest.models import ParsedRow

# Formatos de fecha habituales en extractos bancarios españoles e internacionales
DATE_FORMATS: tuple[str, ...] = (
    "%d/%m/%Y",
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d/%m/%y",
    "%Y/%m/%d",
)


def parse_flexible_date(value: object) -> date:
    """Convierte una fecha en texto o `date` a objeto `datetime.date`.

    Lanza `ValueError` con un mensaje claro si el valor está vacío o no encaja
    en ningún formato soportado.
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value

    if value is None:
        raise ValueError("La fecha está vacía.")

    text = str(value).strip()
    if not text or text.lower() in {"nan", "nat", "none"}:
        raise ValueError("La fecha está vacía.")

    # Si viene con hora pegada (ej. "2026-01-15 14:32:00"), nos quedamos con la fecha
    date_part = text.split()[0]
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(date_part, fmt).date()
        except ValueError:
            continue

    raise ValueError(f"Formato de fecha no reconocido: '{text}'.")


def parse_spanish_decimal(value: object) -> Decimal:
    """Convierte un importe bancario (formato español o inglés) a `Decimal`.

    Ejemplos soportados:
    - "-1.234,56 €" -> Decimal("-1234.56")
    - "-45,20"      -> Decimal("-45.20")
    - "+1250.00"    -> Decimal("1250.00")
    - "-1,234.56"   -> Decimal("-1234.56")
    """
    if isinstance(value, Decimal):
        return value
    if value is None:
        raise ValueError("El valor numérico está vacío.")

    text = str(value).strip()
    if not text or text.lower() in {"nan", "none"}:
        raise ValueError("El valor numérico está vacío.")

    # Quitamos símbolos de moneda y espacios (incluidos espacios duros)
    text = re.sub(r"[€$£\s\u00a0]", "", text)
    # Quitamos cualquier palabra de divisa tipo EUR o USD
    text = re.sub(r"(?:EUR|USD|GBP)$", "", text, flags=re.IGNORECASE)

    # Detectamos si usa coma decimal (formato español) o punto decimal (inglés)
    if "," in text and "." in text:
        # El último separador indica cuál es el decimal
        if text.rfind(",") > text.rfind("."):
            # Ejemplo: "1.234,56" -> quitamos puntos de miles y cambiamos coma a punto
            text = text.replace(".", "").replace(",", ".")
        else:
            # Ejemplo: "1,234.56" -> quitamos comas de miles
            text = text.replace(",", "")
    elif "," in text:
        # Ejemplo: "-45,20" -> coma decimal
        text = text.replace(",", ".")

    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"Importe no numérico: '{value}'.") from exc


class BaseBankParser(ABC):
    """Contrato común que debe implementar cualquier parser de un banco."""

    name: str = "base"

    @abstractmethod
    def parse(self, file_path: Path) -> list[ParsedRow]:
        """Lee un fichero CSV y devuelve la lista de filas crudas (`ParsedRow`)."""
