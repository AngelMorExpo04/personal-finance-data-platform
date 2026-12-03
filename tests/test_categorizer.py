"""Tests unitarios, de aprendizaje y de regresión del clasificador IA (Fase 2)."""

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
from src.categorize.clustering import cluster_pending_items, cosine_similarity
from src.categorize.decision import (
    decide_from_neighbors,
    suggest_new_category_name,
    weighted_category_vote,
)
from src.categorize.embedder import CharNgramHashEmbedder
from src.categorize.evaluate import evaluate_classifier
from src.categorize.models import CategorizationDecision, NeighborMatch
from src.categorize.service import CategorizationService


def test_decide_auto_when_similarity_above_auto_threshold() -> None:
    """Similitud >= 0,85 asigna la categoría automáticamente (fuente: similarity)."""
    neighbors = [
        NeighborMatch(
            merchant_id=1,
            normalized_name="mercadona",
            category_id=1,
            category_name="Supermercado",
            similarity=0.91,
        ),
        NeighborMatch(
            merchant_id=2,
            normalized_name="lidl",
            category_id=1,
            category_name="Supermercado",
            similarity=0.78,
        ),
    ]
    decision = decide_from_neighbors("mercadona express", neighbors)
    assert decision.status == "categorized"
    assert decision.category_id == 1
    assert decision.category_name == "Supermercado"
    assert decision.category_source == "similarity"
    assert decision.confidence >= 0.85


def test_decide_review_with_proposal_in_middle_band() -> None:
    """Similitud entre 0,65 y 0,85 deja el gasto pendiente proponiendo la categoría."""
    neighbors = [
        NeighborMatch(
            merchant_id=3,
            normalized_name="cafeteria central",
            category_id=2,
            category_name="Restauración",
            similarity=0.74,
        )
    ]
    decision = decide_from_neighbors("cafeteria del campus", neighbors)
    assert decision.status == "pending"
    assert decision.category_id is None
    assert decision.proposed_category_id == 2
    assert decision.proposed_category_name == "Restauración"
    assert decision.proposed_new_category is None


def test_decide_new_category_when_similarity_below_review_threshold() -> None:
    """Similitud < 0,65 nunca inventa: deja pendiente y sugiere categoría nueva."""
    neighbors = [
        NeighborMatch(
            merchant_id=4,
            normalized_name="mercadona",
            category_id=1,
            category_name="Supermercado",
            similarity=0.32,
        )
    ]
    decision = decide_from_neighbors("veterinaria mascota feliz", neighbors)
    assert decision.status == "pending"
    assert decision.proposed_category_id is None
    assert decision.proposed_new_category == "Veterinaria Mascota"


def test_decide_without_neighbors_proposes_new_category() -> None:
    """En arranque en frío (sin vecinos confirmados), propone nueva categoría."""
    decision = decide_from_neighbors("peluqueria estilo", [])
    assert decision.status == "pending"
    assert decision.confidence == 0.0
    assert decision.proposed_new_category == "Peluqueria Estilo"


def test_weighted_category_vote_prefers_higher_combined_weight() -> None:
    """El voto ponderado suma similitudes por categoría en lugar de mirar solo el 1.º."""
    neighbors = [
        NeighborMatch(
            merchant_id=1,
            normalized_name="a",
            category_id=10,
            category_name="Compras",
            similarity=0.80,
        ),
        NeighborMatch(
            merchant_id=2,
            normalized_name="b",
            category_id=20,
            category_name="Restauración",
            similarity=0.75,
        ),
        NeighborMatch(
            merchant_id=3,
            normalized_name="c",
            category_id=20,
            category_name="Restauración",
            similarity=0.72,
        ),
    ]
    winner_id, winner_name, _ = weighted_category_vote(neighbors)
    assert winner_id == 20
    assert winner_name == "Restauración"


def test_suggest_new_category_name_filters_stopwords() -> None:
    """El generador de nombres omite preposiciones y artículos sueltos."""
    assert suggest_new_category_name("tienda de mascotas el bosque") == "Tienda Mascotas"
    assert suggest_new_category_name("   ") == "Otros gastos"


def test_cluster_pending_items_groups_similar_merchants() -> None:
    """Pendientes con embeddings parecidos comparten `cluster_id`; distintos se separan."""
    embedder = CharNgramHashEmbedder()
    vecs = {
        1: embedder.embed("cafeteria la esquina"),
        2: embedder.embed("cafeteria la esquina centro"),
        3: embedder.embed("farmacia san jose"),
    }
    clusters = cluster_pending_items(vecs, similarity_threshold=0.60)
    assert clusters[1] == clusters[2]
    assert clusters[3] != clusters[1]


class InMemoryCategorizationRepo:
    """Repositorio en memoria que simula el ciclo completo de categorización y aprendizaje."""

    def __init__(self) -> None:
        self.raw_queue: list[dict[str, Any]] = []
        self.merchants: dict[str, dict[str, Any]] = {}
        self.embeddings: dict[int, list[float]] = {}
        self.transactions: list[dict[str, Any]] = []
        self.review_queue: list[dict[str, Any]] = []
        self.clusters: dict[int, int] = {}

    def fetch_unprocessed_raw_transactions(self) -> list[dict[str, Any]]:
        processed_ids = {t["raw_transaction_id"] for t in self.transactions}
        return [r for r in self.raw_queue if r["raw_transaction_id"] not in processed_ids]

    def get_or_create_merchant(self, normalized_name: str, display_name: str) -> dict[str, Any]:
        if normalized_name not in self.merchants:
            self.merchants[normalized_name] = {
                "merchant_id": len(self.merchants) + 1,
                "normalized_name": normalized_name,
                "display_name": display_name,
                "category_id": None,
                "category_name": None,
                "is_confirmed": False,
            }
        return self.merchants[normalized_name]

    def upsert_embedding(
        self, merchant_id: int, normalized_text: str, embedding: list[float], model_name: str
    ) -> None:
        self.embeddings[merchant_id] = embedding

    def find_nearest_neighbors(
        self, embedding: list[float], k: int = 5, exclude_merchant_id: int | None = None
    ) -> list[NeighborMatch]:
        matches: list[NeighborMatch] = []
        for m in self.merchants.values():
            if not m["is_confirmed"] or m["category_id"] is None:
                continue
            if exclude_merchant_id is not None and m["merchant_id"] == exclude_merchant_id:
                continue
            ref_vec = self.embeddings.get(m["merchant_id"])
            if ref_vec is None:
                continue
            sim = cosine_similarity(embedding, ref_vec)
            matches.append(
                NeighborMatch(
                    merchant_id=m["merchant_id"],
                    normalized_name=m["normalized_name"],
                    category_id=m["category_id"],
                    category_name=m["category_name"],
                    similarity=sim,
                )
            )
        matches.sort(key=lambda x: x.similarity, reverse=True)
        return matches[:k]

    def save_categorized_transaction(
        self, raw_tx: dict[str, Any], merchant_id: int, decision: CategorizationDecision
    ) -> int:
        tx_id = len(self.transactions) + 1
        self.transactions.append(
            {
                "id": tx_id,
                "raw_transaction_id": raw_tx["raw_transaction_id"],
                "merchant_id": merchant_id,
                "decision": decision,
            }
        )
        if decision.status == "pending":
            self.review_queue.append(
                {"review_id": len(self.review_queue) + 1, "merchant_id": merchant_id}
            )
        return tx_id

    def fetch_pending_embeddings(self) -> dict[int, list[float]]:
        return {
            item["review_id"]: self.embeddings[item["merchant_id"]]
            for item in self.review_queue
            if item["merchant_id"] in self.embeddings
        }

    def update_review_clusters(self, cluster_by_review_id: dict[int, int]) -> None:
        self.clusters.update(cluster_by_review_id)

    def confirm_merchant(self, normalized_name: str, category_id: int, category_name: str) -> None:
        """Simula la confirmación manual del usuario desde Streamlit (RF7)."""
        m = self.merchants[normalized_name]
        m["is_confirmed"] = True
        m["category_id"] = category_id
        m["category_name"] = category_name


def test_manual_correction_is_learned_for_next_categorization() -> None:
    """Criterio de aceptación: una corrección manual se refleja en las siguientes cargas."""
    repo = InMemoryCategorizationRepo()
    embedder = CharNgramHashEmbedder()
    service = CategorizationService(repository=repo, embedder=embedder)

    # 1.ª carga: comercio desconocido -> debe ir a cola de revisión
    repo.raw_queue.append(
        {
            "raw_transaction_id": 1,
            "transaction_date": date(2026, 1, 10),
            "raw_description": "COMPRA TARJ. MERCADONA GRANADA",
            "normalized_description": "mercadona",
            "amount": Decimal("-45.00"),
            "balance": Decimal("1000.00"),
        }
    )
    first_summary = service.categorize_pending_transactions()
    assert first_summary.sent_to_review == 1
    assert first_summary.categorized_by_rule == 0

    # Usuario confirma "mercadona" como "Supermercado"
    repo.confirm_merchant("mercadona", category_id=1, category_name="Supermercado")

    # 2.ª carga: llega un nuevo gasto de "mercadona" -> debe resolverse por regla exacta
    repo.raw_queue.append(
        {
            "raw_transaction_id": 2,
            "transaction_date": date(2026, 1, 20),
            "raw_description": "PAGO CON TARJETA MERCADONA S.A.",
            "normalized_description": "mercadona",
            "amount": Decimal("-32.10"),
            "balance": Decimal("967.90"),
        }
    )
    second_summary = service.categorize_pending_transactions()
    assert second_summary.processed == 1
    assert second_summary.categorized_by_rule == 1
    assert second_summary.sent_to_review == 0
    assert repo.transactions[-1]["decision"].category_source == "rule"
    assert repo.transactions[-1]["decision"].confidence == 1.0


def test_classifier_regression_on_labeled_dataset() -> None:
    """Test de regresión (Sección 13): precisión automática >= 95 % sobre el dataset etiquetado."""
    dataset_path = Path("data/sample/labeled_transactions.csv")
    assert dataset_path.exists()

    df = pd.read_csv(dataset_path, sep=";", encoding="utf-8-sig")
    assert 100 <= len(df) <= 200

    embedder = CharNgramHashEmbedder()
    result = evaluate_classifier(
        df=df,
        embedder=embedder,
        auto_threshold=0.55,
        review_threshold=0.45,
        k=5,
    )
    assert result.precision_auto >= 0.95
    assert result.coverage >= 0.45
