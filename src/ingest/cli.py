"""Interfaz de línea de comandos (CLI) para ejecutar la ingesta manualmente o en Docker.

Ejemplos de uso:
    python -m src.ingest.cli --dir data/sample --parser generic_es
    python -m src.ingest.cli --file inbox/extracto_enero.csv --parser generic_es
"""

import argparse
import logging
import sys
from pathlib import Path

from src.config import get_settings
from src.ingest.loader import PostgresLoader
from src.ingest.pipeline import ingest_directory, ingest_file


def build_arg_parser() -> argparse.ArgumentParser:
    """Define los argumentos aceptados por el comando de ingesta."""
    parser = argparse.ArgumentParser(
        prog="gastos-ingest",
        description="Pipeline ETL de ingesta de movimientos bancarios en PostgreSQL.",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--file",
        type=Path,
        help="Ruta a un fichero CSV concreto que se desea ingestar.",
    )
    group.add_argument(
        "--dir",
        type=Path,
        help="Carpeta que contiene uno o varios ficheros CSV (ej. inbox/ o data/sample/).",
    )
    parser.add_argument(
        "--parser",
        type=str,
        default=None,
        help="Nombre del parser bancario a utilizar (por defecto: generic_es).",
    )
    parser.add_argument(
        "--database-url",
        type=str,
        default=None,
        help="URL de conexión a PostgreSQL (sobrescribe DATABASE_URL).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada principal de la CLI."""
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    )

    args = build_arg_parser().parse_args(argv)
    database_url = args.database_url or settings.database_url
    bank_parser = args.parser or settings.default_bank_parser

    loader = PostgresLoader.from_url(database_url)

    if args.file is not None:
        summaries = [ingest_file(args.file, loader=loader, bank_parser=bank_parser)]
    else:
        summaries = ingest_directory(args.dir, loader=loader, bank_parser=bank_parser)

    if not summaries:
        print("No se procesó ningún fichero CSV.")
        return 0

    print("\n=== Resumen de ingesta ===")
    for s in summaries:
        print(
            f"- {s.source_file} [{s.status}] -> "
            f"leídas={s.rows_read}, insertadas={s.rows_accepted}, "
            f"duplicadas={s.rows_duplicated}, rechazadas={s.rows_rejected} "
            f"({s.duration_ms} ms)"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
