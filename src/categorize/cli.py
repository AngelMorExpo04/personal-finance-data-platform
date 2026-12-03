"""Interfaz de línea de comandos para ejecutar la categorización de gastos (Fase 2).

Ejemplo de uso:
    python -m src.categorize.cli --backend auto
    python -m src.categorize.cli --backend sentence-transformers
"""

import argparse
import logging
import sys

from src.categorize.embedder import build_embedder
from src.categorize.repository import PgVectorCategorizationRepository
from src.categorize.service import CategorizationService
from src.config import get_settings


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gastos-categorize",
        description="Categoriza movimientos nuevos mediante reglas exactas y embeddings en pgvector.",
    )
    parser.add_argument(
        "--backend",
        choices=("auto", "sentence-transformers", "char-hash"),
        default="auto",
        help="Motor de embeddings a utilizar (por defecto: auto).",
    )
    parser.add_argument(
        "--database-url",
        type=str,
        default=None,
        help="URL de conexión a PostgreSQL (sobrescribe DATABASE_URL).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    )

    args = build_arg_parser().parse_args(argv)
    database_url = args.database_url or settings.database_url

    repo = PgVectorCategorizationRepository.from_url(database_url)
    embedder = build_embedder(
        backend=args.backend,
        model_name=settings.embedding_model_name,
    )
    service = CategorizationService(
        repository=repo,
        embedder=embedder,
        knn_neighbors=settings.knn_neighbors,
        auto_threshold=settings.auto_similarity_threshold,
        review_threshold=settings.review_similarity_threshold,
        cluster_threshold=settings.cluster_similarity_threshold,
    )

    summary = service.categorize_pending_transactions()
    print("\n=== Resumen de categorización ===")
    print(f"- Motor de embeddings : {embedder.model_name}")
    print(f"- Procesados          : {summary.processed}")
    print(f"- Por regla exacta    : {summary.categorized_by_rule}")
    print(f"- Por similitud IA    : {summary.categorized_by_similarity}")
    print(f"- Enviados a revisión : {summary.sent_to_review}")
    print(f"- Nuevas cat. prop.   : {summary.proposed_new_categories}")
    print(f"- Grupos (clústeres)  : {summary.clusters_created}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
