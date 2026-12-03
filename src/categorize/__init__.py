"""Subpaquete de categorización con IA (Fase 2): embeddings, vecinos, umbrales y evaluación."""

from src.categorize.clustering import cluster_pending_items
from src.categorize.decision import decide_from_neighbors, suggest_new_category_name
from src.categorize.embedder import BaseEmbedder, CharNgramHashEmbedder, build_embedder

__all__ = [
    "BaseEmbedder",
    "CharNgramHashEmbedder",
    "build_embedder",
    "cluster_pending_items",
    "decide_from_neighbors",
    "suggest_new_category_name",
]
