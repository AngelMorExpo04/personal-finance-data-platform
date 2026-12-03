"""Servicio orquestador de categorización automática con IA (Fase 2).

Une todas las piezas de la Sección 8.2:
1. Regla exacta: si el comercio ya está confirmado en `app.merchants`, se
   asigna su categoría con confianza 1,0 sin necesidad de buscar vecinos.
2. Embeddings + vecinos en `pgvector`: si es nuevo, genera su embedding de 384
   dimensiones, lo guarda en `app.embeddings` y busca los k = 5 vecinos más
   cercanos entre los comercios ya confirmados.
3. Decisión por umbrales (>= 0,85 automático, [0,65, 0,85) pendiente con
   propuesta, < 0,65 pendiente sugiriendo nueva categoría).
4. Agrupación (clustering) de los gastos pendientes similares para resolverlos
   en lote desde Streamlit.
"""

import logging

from src.categorize.clustering import cluster_pending_items
from src.categorize.decision import decide_from_neighbors
from src.categorize.embedder import BaseEmbedder
from src.categorize.models import CategorizationDecision, CategorizationSummary
from src.categorize.repository import PgVectorCategorizationRepository

logger = logging.getLogger(__name__)


class CategorizationService:
    """Ejecuta la categorización híbrida (reglas + embeddings) sobre movimientos nuevos."""

    def __init__(
        self,
        repository: PgVectorCategorizationRepository,
        embedder: BaseEmbedder,
        knn_neighbors: int = 5,
        auto_threshold: float = 0.85,
        review_threshold: float = 0.65,
        cluster_threshold: float = 0.80,
    ) -> None:
        self.repository = repository
        self.embedder = embedder
        self.knn_neighbors = knn_neighbors
        self.auto_threshold = auto_threshold
        self.review_threshold = review_threshold
        self.cluster_threshold = cluster_threshold

    def categorize_pending_transactions(self) -> CategorizationSummary:
        """Procesa todos los movimientos de `raw.transactions` aún no categorizados."""
        raw_rows = self.repository.fetch_unprocessed_raw_transactions()
        summary = CategorizationSummary()

        if not raw_rows:
            logger.info("No hay movimientos nuevos pendientes de categorizar.")
            return summary

        logger.info("Categorizando %d movimientos nuevos...", len(raw_rows))

        for raw_tx in raw_rows:
            normalized_name = str(raw_tx["normalized_description"]).strip().lower()
            display_name = normalized_name.title()

            merchant = self.repository.get_or_create_merchant(
                normalized_name=normalized_name,
                display_name=display_name,
            )
            merchant_id = int(merchant["merchant_id"])

            # Paso 1: Regla exacta si el comercio ya fue confirmado previamente
            if merchant["is_confirmed"] and merchant["category_id"] is not None:
                decision = CategorizationDecision(
                    status="categorized",
                    category_id=int(merchant["category_id"]),
                    category_name=str(merchant["category_name"]),
                    category_source="rule",
                    confidence=1.0,
                )
                summary.categorized_by_rule += 1
            else:
                # Paso 2: Generar embedding, guardarlo y buscar k vecinos en pgvector
                vector = self.embedder.embed(normalized_name)
                self.repository.upsert_embedding(
                    merchant_id=merchant_id,
                    normalized_text=normalized_name,
                    embedding=vector,
                    model_name=self.embedder.model_name,
                )

                neighbors = self.repository.find_nearest_neighbors(
                    embedding=vector,
                    k=self.knn_neighbors,
                    exclude_merchant_id=merchant_id,
                )

                # Paso 3: Decisión por voto ponderado y umbrales
                decision = decide_from_neighbors(
                    normalized_merchant=normalized_name,
                    neighbors=neighbors,
                    auto_threshold=self.auto_threshold,
                    review_threshold=self.review_threshold,
                )

                if decision.status == "categorized":
                    summary.categorized_by_similarity += 1
                else:
                    summary.sent_to_review += 1
                    if decision.proposed_new_category is not None:
                        summary.proposed_new_categories += 1

            self.repository.save_categorized_transaction(
                raw_tx=raw_tx,
                merchant_id=merchant_id,
                decision=decision,
            )
            summary.processed += 1

        # Paso 4: Agrupamos los pendientes similares en la cola de revisión
        pending_embeddings = self.repository.fetch_pending_embeddings()
        if pending_embeddings:
            clusters = cluster_pending_items(
                embeddings_by_id=pending_embeddings,
                similarity_threshold=self.cluster_threshold,
            )
            self.repository.update_review_clusters(clusters)
            summary.clusters_created = len(set(clusters.values()))

        logger.info(
            "Categorización finalizada: procesados=%d, regla=%d, similitud=%d, "
            "revisión=%d (nuevas_cat=%d), grupos=%d",
            summary.processed,
            summary.categorized_by_rule,
            summary.categorized_by_similarity,
            summary.sent_to_review,
            summary.proposed_new_categories,
            summary.clusters_created,
        )
        return summary

    def recategorize_pending_reviews(self) -> CategorizationSummary:
        """Re-evalúa todos los gastos que siguen pendientes aprovechando lo aprendido.

        Muy útil tras cargar la semilla inicial de comercios o después de que
        el usuario haya confirmado varios comercios en la cola de revisión.
        """
        pending_rows = self.repository.fetch_pending_for_recategorization()
        summary = CategorizationSummary()

        for row in pending_rows:
            normalized_name = str(row["normalized_name"]).strip().lower()
            merchant_id = int(row["merchant_id"])

            if row["is_confirmed"] and row["merchant_category_id"] is not None:
                decision = CategorizationDecision(
                    status="categorized",
                    category_id=int(row["merchant_category_id"]),
                    category_name=str(row["merchant_category_name"]),
                    category_source="rule",
                    confidence=1.0,
                )
                summary.categorized_by_rule += 1
            else:
                vector = self.embedder.embed(normalized_name)
                self.repository.upsert_embedding(
                    merchant_id=merchant_id,
                    normalized_text=normalized_name,
                    embedding=vector,
                    model_name=self.embedder.model_name,
                )
                neighbors = self.repository.find_nearest_neighbors(
                    embedding=vector,
                    k=self.knn_neighbors,
                    exclude_merchant_id=merchant_id,
                )
                decision = decide_from_neighbors(
                    normalized_merchant=normalized_name,
                    neighbors=neighbors,
                    auto_threshold=self.auto_threshold,
                    review_threshold=self.review_threshold,
                )
                if decision.status == "categorized":
                    summary.categorized_by_similarity += 1
                else:
                    summary.sent_to_review += 1
                    if decision.proposed_new_category is not None:
                        summary.proposed_new_categories += 1

            self.repository.apply_recategorization_decision(
                transaction_id=int(row["transaction_id"]),
                review_id=int(row["review_id"]),
                decision=decision,
            )
            summary.processed += 1

        pending_embeddings = self.repository.fetch_pending_embeddings()
        if pending_embeddings:
            clusters = cluster_pending_items(
                embeddings_by_id=pending_embeddings,
                similarity_threshold=self.cluster_threshold,
            )
            self.repository.update_review_clusters(clusters)
            summary.clusters_created = len(set(clusters.values()))

        return summary
