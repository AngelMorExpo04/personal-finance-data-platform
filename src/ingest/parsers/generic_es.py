"""Parser genérico para extractos CSV de bancos españoles.

Detecta automáticamente:
- Codificación (`utf-8-sig`, `utf-8`, `latin-1`).
- Separador de columnas (`;` o `,`).
- Nombres habituales de columnas en español e inglés (por ejemplo,
  `Fecha` / `Fecha operación` / `F. Valor`, `Concepto` / `Descripción`,
  `Importe` / `Cantidad`, `Saldo` / `Saldo disponible`).
"""

import csv
from pathlib import Path
from typing import Any

import pandas as pd

from src.ingest.models import ParsedRow
from src.ingest.normalizer import strip_accents
from src.ingest.parsers.base import BaseBankParser

# Mapa de posibles cabeceras (en minúsculas y sin acentos) hacia nuestros
# cuatro campos lógicos estándar.
COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "date": (
        "fecha",
        "fecha operacion",
        "fecha de operacion",
        "f. operacion",
        "fecha valor",
        "f. valor",
        "date",
        "transaction_date",
    ),
    "description": (
        "concepto",
        "descripcion",
        "movimiento",
        "comercio",
        "detalle",
        "description",
        "raw_description",
    ),
    "amount": (
        "importe",
        "importe (eur)",
        "cantidad",
        "monto",
        "amount",
    ),
    "balance": (
        "saldo",
        "saldo (eur)",
        "saldo disponible",
        "saldo posterior",
        "balance",
    ),
}


class GenericSpanishBankParser(BaseBankParser):
    """Parser flexible capaz de leer la mayoría de CSV bancarios españoles."""

    name: str = "generic_es"

    def _detect_encoding_and_delimiter(self, file_path: Path) -> tuple[str, str]:
        """Intenta identificar la codificación y el delimitador mirando las primeras líneas."""
        sample_text = ""
        chosen_encoding = "utf-8-sig"

        for encoding in ("utf-8-sig", "utf-8", "latin-1"):
            try:
                sample_text = file_path.read_text(encoding=encoding)[:4096]
                chosen_encoding = encoding
                break
            except UnicodeDecodeError:
                continue

        # Usamos csv.Sniffer sobre la muestra; si falla, recurrimos a contar ';' vs ','
        try:
            dialect = csv.Sniffer().sniff(sample_text, delimiters=";,|\t")
            delimiter = dialect.delimiter
        except csv.Error:
            first_line = sample_text.splitlines()[0] if sample_text else ""
            delimiter = ";" if first_line.count(";") >= first_line.count(",") else ","

        return chosen_encoding, delimiter

    def _resolve_columns(self, columns: list[str]) -> dict[str, str | None]:
        """Relaciona las columnas reales del CSV con nuestros cuatro campos lógicos."""
        normalized_map = {strip_accents(col).strip().lower(): col for col in columns}

        resolved: dict[str, str | None] = {
            "date": None,
            "description": None,
            "amount": None,
            "balance": None,
        }

        for logical_name, aliases in COLUMN_ALIASES.items():
            for alias in aliases:
                if alias in normalized_map:
                    resolved[logical_name] = normalized_map[alias]
                    break

        missing = [k for k in ("date", "description", "amount") if resolved[k] is None]
        if missing:
            raise ValueError(
                f"Faltan columnas obligatorias en el CSV ({', '.join(missing)}). "
                f"Columnas encontradas: {list(columns)}"
            )

        return resolved

    def parse(self, file_path: Path) -> list[ParsedRow]:
        """Lee el CSV completo con pandas y lo convierte en filas `ParsedRow`."""
        if not file_path.exists():
            raise FileNotFoundError(f"No se encontró el fichero CSV: {file_path}")

        encoding, delimiter = self._detect_encoding_and_delimiter(file_path)

        # Leemos todo como texto (`dtype=str`) para que pandas no altere fechas
        # ni importes antes de que nuestra capa de validación los inspeccione.
        df = pd.read_csv(
            file_path,
            sep=delimiter,
            encoding=encoding,
            dtype=str,
            keep_default_na=False,
        )

        # Eliminamos filas completamente en blanco que muchos bancos dejan al final
        df = df.dropna(how="all")
        if df.empty:
            return []

        col_map = self._resolve_columns(list(df.columns))
        date_col = col_map["date"]
        desc_col = col_map["description"]
        amount_col = col_map["amount"]
        balance_col = col_map["balance"]

        parsed_rows: list[ParsedRow] = []
        # +2 porque la fila 1 es la cabecera del CSV y los índices de pandas empiezan en 0
        for idx, row in df.iterrows():
            raw_dict: dict[str, Any] = {str(k): str(v) for k, v in row.to_dict().items()}
            # Saltamos líneas donde todas las celdas sean cadenas vacías
            if not any(val.strip() for val in raw_dict.values()):
                continue

            raw_balance = raw_dict.get(balance_col, "").strip() if balance_col else None
            if raw_balance == "":
                raw_balance = None

            parsed_rows.append(
                ParsedRow(
                    row_number=int(idx) + 2,
                    raw_date=raw_dict[date_col],
                    raw_description=raw_dict[desc_col],
                    raw_amount=raw_dict[amount_col],
                    raw_balance=raw_balance,
                    raw_payload=raw_dict,
                )
            )

        return parsed_rows
