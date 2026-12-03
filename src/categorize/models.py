"""Modelos de datos del motor de categorización con IA (Fase 2).

Definimos estructuras explícitas e inmutables para cada pieza del flujo:
- `NeighborMatch`: un vecino recuperado por similitud coseno en `pgvector`.
- `CategorizationDecision`: el veredicto del algoritmo (automático por regla,
  automático por similitud, pendiente con propuesta o pendiente con nueva
  categoría sugerida).
- `PendingReviewItem`: elemento listo para mostrarse en el dashboard Streamlit.
- `CategorizationSummary`: resumen de una ejecución completa de categorización.
"""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class NeighborMatch(BaseModel):
    """Comercio ya categorizado recuperado como vecino cercano en `pgvector`."""

    model_config = ConfigDict(frozen=True)

    merchant_id: int
    normalized_name: str
    category_id: int
    category_name: str
    similarity: float = Field(ge=-1.0, le=1.0)


class CategorizationDecision(BaseModel):
    """Resultado de aplicar las reglas y umbrales sobre un comercio."""

    model_config = ConfigDict(frozen=True)

    status: Literal["categorized", "pending"]
    category_id: int | None = None
    category_name: str | None = None
    category_source: Literal["rule", "similarity", "manual"] | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    proposed_category_id: int | None = None
    proposed_category_name: str | None = None
    proposed_new_category: str | None = None


class PendingReviewItem(BaseModel):
    """Elemento de `app.review_queue` listo para revisarse en Streamlit."""

    review_id: int
    transaction_id: int
    transaction_date: date
    amount: Decimal
    raw_description: str
    normalized_merchant: str
    merchant_id: int
    proposed_category_id: int | None = None
    proposed_category_name: str | None = None
    proposed_new_category: str | None = None
    similarity_score: float | None = None
    cluster_id: int | None = None


class CategorizationSummary(BaseModel):
    """Métricas agregadas tras categorizar un lote de movimientos pendientes."""

    processed: int = 0
    categorized_by_rule: int = 0
    categorized_by_similarity: int = 0
    sent_to_review: int = 0
    proposed_new_categories: int = 0
    clusters_created: int = 0
