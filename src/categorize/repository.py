"""Repositorio PostgreSQL + pgvector para categorización, vecinos y aprendizaje.

Concentra todas las consultas SQL de la Fase 2:
- Lectura de movimientos nuevos de `raw.transactions` aún no procesados.
- Consulta de reglas exactas en `app.merchants`.
- Almacenamiento y búsqueda vectorial de vecinos más cercanos en `app.embeddings`
  aprovechando el operador de distancia coseno `<=>` y el índice HNSW de pgvector.
- Gestión de la cola de revisión (`app.review_queue`) y realimentación del
  aprendizaje cada vez que el usuario confirma, corrige o crea una categoría.
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from src.categorize.bootstrap import BOOTSTRAP_MERCHANTS
from src.categorize.embedder import BaseEmbedder, format_pgvector
from src.categorize.models import (
    CategorizationDecision,
    NeighborMatch,
    PendingReviewItem,
)


class PgVectorCategorizationRepository:
    """Acceso a datos de categorización y búsqueda vectorial sobre PostgreSQL."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @classmethod
    def from_url(cls, database_url: str) -> "PgVectorCategorizationRepository":
        engine = create_engine(database_url, pool_pre_ping=True)
        return cls(engine)

    def fetch_unprocessed_raw_transactions(self) -> list[dict[str, Any]]:
        """Devuelve los movimientos de `raw.transactions` que aún no están en `app.transactions`."""
        sql = text(
            """
            SELECT
                r.id AS raw_transaction_id,
                r.transaction_date,
                r.raw_description,
                r.normalized_description,
                r.amount,
                r.balance
            FROM raw.transactions r
            LEFT JOIN app.transactions a ON a.raw_transaction_id = r.id
            WHERE a.id IS NULL
            ORDER BY r.transaction_date ASC, r.id ASC
            """
        )
        with self.engine.connect() as conn:
            rows = conn.execute(sql).mappings().all()
        return [dict(r) for r in rows]

    def get_or_create_merchant(self, normalized_name: str, display_name: str) -> dict[str, Any]:
        """Obtiene un comercio existente o lo crea sin confirmar si es nuevo."""
        insert_sql = text(
            """
            INSERT INTO app.merchants (normalized_name, display_name)
            VALUES (:normalized_name, :display_name)
            ON CONFLICT (normalized_name) DO NOTHING
            """
        )
        select_sql = text(
            """
            SELECT
                m.id AS merchant_id,
                m.normalized_name,
                m.display_name,
                m.category_id,
                c.name AS category_name,
                m.is_confirmed
            FROM app.merchants m
            LEFT JOIN app.categories c ON c.id = m.category_id
            WHERE m.normalized_name = :normalized_name
            """
        )
        with self.engine.begin() as conn:
            conn.execute(
                insert_sql,
                {"normalized_name": normalized_name, "display_name": display_name},
            )
            row = conn.execute(select_sql, {"normalized_name": normalized_name}).mappings().one()
        return dict(row)

    def upsert_embedding(
        self,
        merchant_id: int,
        normalized_text: str,
        embedding: list[float],
        model_name: str,
    ) -> None:
        """Guarda o actualiza el vector de 384 dimensiones de un comercio en `app.embeddings`."""
        sql = text(
            """
            INSERT INTO app.embeddings (merchant_id, normalized_text, embedding, model_name)
            VALUES (:merchant_id, :normalized_text, CAST(:embedding AS vector), :model_name)
            ON CONFLICT (merchant_id) DO UPDATE
            SET normalized_text = EXCLUDED.normalized_text,
                embedding = EXCLUDED.embedding,
                model_name = EXCLUDED.model_name
            """
        )
        with self.engine.begin() as conn:
            conn.execute(
                sql,
                {
                    "merchant_id": merchant_id,
                    "normalized_text": normalized_text,
                    "embedding": format_pgvector(embedding),
                    "model_name": model_name,
                },
            )

    def find_nearest_neighbors(
        self,
        embedding: list[float],
        k: int = 5,
        exclude_merchant_id: int | None = None,
    ) -> list[NeighborMatch]:
        """Busca los k comercios confirmados más cercanos por similitud coseno en pgvector.

        En pgvector, `<=>` calcula la distancia coseno (`1 - similitud_coseno`),
        por lo que `1 - (e.embedding <=> query)` nos devuelve la similitud directa.
        """
        sql = text(
            """
            SELECT
                m.id AS merchant_id,
                m.normalized_name,
                c.id AS category_id,
                c.name AS category_name,
                (1.0 - (e.embedding <=> CAST(:query_vec AS vector))) AS similarity
            FROM app.embeddings e
            JOIN app.merchants m ON m.id = e.merchant_id
            JOIN app.categories c ON c.id = m.category_id
            WHERE m.is_confirmed = TRUE
              AND m.category_id IS NOT NULL
              AND (:exclude_id IS NULL OR m.id <> :exclude_id)
            ORDER BY e.embedding <=> CAST(:query_vec AS vector) ASC
            LIMIT :k
            """
        )
        with self.engine.connect() as conn:
            rows = (
                conn.execute(
                    sql,
                    {
                        "query_vec": format_pgvector(embedding),
                        "exclude_id": exclude_merchant_id,
                        "k": k,
                    },
                )
                .mappings()
                .all()
            )

        return [
            NeighborMatch(
                merchant_id=int(r["merchant_id"]),
                normalized_name=str(r["normalized_name"]),
                category_id=int(r["category_id"]),
                category_name=str(r["category_name"]),
                similarity=max(-1.0, min(1.0, float(r["similarity"]))),
            )
            for r in rows
        ]

    def save_categorized_transaction(
        self,
        raw_tx: dict[str, Any],
        merchant_id: int,
        decision: CategorizationDecision,
    ) -> int:
        """Persiste la transacción en `app.transactions` y, si es dudosa, en `app.review_queue`."""
        insert_tx_sql = text(
            """
            INSERT INTO app.transactions (
                raw_transaction_id,
                transaction_date,
                amount,
                balance,
                merchant_id,
                category_id,
                category_source,
                confidence,
                status
            )
            VALUES (
                :raw_transaction_id,
                :transaction_date,
                :amount,
                :balance,
                :merchant_id,
                :category_id,
                :category_source,
                :confidence,
                :status
            )
            ON CONFLICT (raw_transaction_id) DO NOTHING
            RETURNING id
            """
        )
        insert_review_sql = text(
            """
            INSERT INTO app.review_queue (
                transaction_id,
                proposed_category_id,
                proposed_new_category,
                similarity_score,
                user_decision
            )
            VALUES (
                :transaction_id,
                :proposed_category_id,
                :proposed_new_category,
                :similarity_score,
                'pending'
            )
            ON CONFLICT (transaction_id) DO NOTHING
            """
        )

        with self.engine.begin() as conn:
            tx_id = conn.execute(
                insert_tx_sql,
                {
                    "raw_transaction_id": raw_tx["raw_transaction_id"],
                    "transaction_date": raw_tx["transaction_date"],
                    "amount": raw_tx["amount"],
                    "balance": raw_tx["balance"],
                    "merchant_id": merchant_id,
                    "category_id": decision.category_id,
                    "category_source": decision.category_source,
                    "confidence": decision.confidence,
                    "status": decision.status,
                },
            ).scalar_one_or_none()

            if tx_id is not None and decision.status == "pending":
                conn.execute(
                    insert_review_sql,
                    {
                        "transaction_id": int(tx_id),
                        "proposed_category_id": decision.proposed_category_id,
                        "proposed_new_category": decision.proposed_new_category,
                        "similarity_score": decision.confidence,
                    },
                )

        return int(tx_id) if tx_id is not None else -1

    def fetch_pending_embeddings(self) -> dict[int, list[float]]:
        """Recupera los embeddings de los elementos actualmente pendientes en `app.review_queue`."""
        sql = text(
            """
            SELECT rq.id AS review_id, e.embedding::text AS embedding_text
            FROM app.review_queue rq
            JOIN app.transactions t ON t.id = rq.transaction_id
            JOIN app.embeddings e ON e.merchant_id = t.merchant_id
            WHERE rq.user_decision = 'pending'
            """
        )
        with self.engine.connect() as conn:
            rows = conn.execute(sql).mappings().all()

        result: dict[int, list[float]] = {}
        for row in rows:
            raw_vec = str(row["embedding_text"]).strip("[]")
            if raw_vec:
                result[int(row["review_id"])] = [float(x) for x in raw_vec.split(",")]
        return result

    def update_review_clusters(self, cluster_by_review_id: dict[int, int]) -> None:
        """Asigna `cluster_id` a cada fila pendiente en `app.review_queue`."""
        if not cluster_by_review_id:
            return
        sql = text(
            """
            UPDATE app.review_queue
            SET cluster_id = :cluster_id
            WHERE id = :review_id
            """
        )
        with self.engine.begin() as conn:
            conn.execute(
                sql,
                [
                    {"review_id": rid, "cluster_id": cid}
                    for rid, cid in cluster_by_review_id.items()
                ],
            )

    def list_categories(self) -> list[dict[str, Any]]:
        """Devuelve el catálogo completo de categorías ordenado alfabéticamente."""
        sql = text("SELECT id, name, origin, description FROM app.categories ORDER BY name ASC")
        with self.engine.connect() as conn:
            return [dict(r) for r in conn.execute(sql).mappings().all()]

    def get_dashboard_kpis(self) -> dict[str, int | float]:
        """Calcula indicadores rápidos de estado para la cabecera del dashboard."""
        sql = text(
            """
            SELECT
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE status = 'categorized') AS categorized,
                COUNT(*) FILTER (WHERE status = 'pending') AS pending,
                COUNT(*) FILTER (WHERE category_source = 'rule') AS by_rule,
                COUNT(*) FILTER (WHERE category_source = 'similarity') AS by_similarity,
                COUNT(*) FILTER (WHERE category_source = 'manual') AS by_manual
            FROM app.transactions
            """
        )
        with self.engine.connect() as conn:
            row = conn.execute(sql).mappings().one()

        total = int(row["total"])
        categorized = int(row["categorized"])
        coverage = round((categorized / total) * 100.0, 1) if total > 0 else 0.0
        return {
            "total": total,
            "categorized": categorized,
            "pending": int(row["pending"]),
            "by_rule": int(row["by_rule"]),
            "by_similarity": int(row["by_similarity"]),
            "by_manual": int(row["by_manual"]),
            "coverage_pct": coverage,
        }

    def list_pending_reviews(self) -> list[PendingReviewItem]:
        """Devuelve la cola de revisión pendiente ordenada por grupo (clúster) y fecha."""
        sql = text(
            """
            SELECT
                rq.id AS review_id,
                t.id AS transaction_id,
                t.transaction_date,
                t.amount,
                r.raw_description,
                m.normalized_name AS normalized_merchant,
                m.id AS merchant_id,
                rq.proposed_category_id,
                pc.name AS proposed_category_name,
                rq.proposed_new_category,
                rq.similarity_score,
                rq.cluster_id
            FROM app.review_queue rq
            JOIN app.transactions t ON t.id = rq.transaction_id
            JOIN raw.transactions r ON r.id = t.raw_transaction_id
            JOIN app.merchants m ON m.id = t.merchant_id
            LEFT JOIN app.categories pc ON pc.id = rq.proposed_category_id
            WHERE rq.user_decision = 'pending'
            ORDER BY rq.cluster_id ASC NULLS LAST, t.transaction_date DESC, rq.id ASC
            """
        )
        with self.engine.connect() as conn:
            rows = conn.execute(sql).mappings().all()

        return [
            PendingReviewItem(
                review_id=int(r["review_id"]),
                transaction_id=int(r["transaction_id"]),
                transaction_date=r["transaction_date"],
                amount=Decimal(str(r["amount"])),
                raw_description=str(r["raw_description"]),
                normalized_merchant=str(r["normalized_merchant"]),
                merchant_id=int(r["merchant_id"]),
                proposed_category_id=(
                    int(r["proposed_category_id"])
                    if r["proposed_category_id"] is not None
                    else None
                ),
                proposed_category_name=r["proposed_category_name"],
                proposed_new_category=r["proposed_new_category"],
                similarity_score=(
                    float(r["similarity_score"]) if r["similarity_score"] is not None else None
                ),
                cluster_id=int(r["cluster_id"]) if r["cluster_id"] is not None else None,
            )
            for r in rows
        ]

    def resolve_review_item(
        self,
        review_id: int,
        user_decision: str,
        category_id: int | None = None,
        new_category_name: str | None = None,
        apply_to_cluster: bool = False,
    ) -> int:
        """Aplica la decisión humana y realimenta el aprendizaje del clasificador (RF7).

        1. Si el usuario crea una categoría nueva, se inserta en `app.categories`.
        2. Se confirma la categoría del comercio en `app.merchants` (`is_confirmed = TRUE`),
           convirtiéndolo en regla exacta y en nuevo vecino etiquetado para `pgvector`.
        3. Se actualizan todas las transacciones pendientes del comercio (y de todo el
           clúster si `apply_to_cluster=True`) y se cierra su entrada en `app.review_queue`.

        Returns:
            Número de elementos de `app.review_queue` resueltos en esta acción.
        """
        now = datetime.now(UTC)

        with self.engine.begin() as conn:
            # 1. Creamos la categoría si el usuario ha elegido crear una nueva
            resolved_cat_id = category_id
            if new_category_name and new_category_name.strip():
                clean_name = new_category_name.strip()
                conn.execute(
                    text(
                        """
                        INSERT INTO app.categories (name, origin, description)
                        VALUES (:name, 'user', 'Categoría creada desde la cola de revisión')
                        ON CONFLICT (name) DO NOTHING
                        """
                    ),
                    {"name": clean_name},
                )
                resolved_cat_id = int(
                    conn.execute(
                        text("SELECT id FROM app.categories WHERE name = :name"),
                        {"name": clean_name},
                    ).scalar_one()
                )

            if resolved_cat_id is None:
                raise ValueError("Debe indicarse una categoría existente o un nombre nuevo.")

            # 2. Obtenemos los datos del elemento de revisión objetivo
            target = (
                conn.execute(
                    text(
                        """
                        SELECT rq.id AS review_id, rq.cluster_id, t.merchant_id
                        FROM app.review_queue rq
                        JOIN app.transactions t ON t.id = rq.transaction_id
                        WHERE rq.id = :review_id
                        """
                    ),
                    {"review_id": review_id},
                )
                .mappings()
                .one()
            )

            # Seleccionamos todos los pendientes afectados: mismo comercio o mismo clúster
            if apply_to_cluster and target["cluster_id"] is not None:
                affected = (
                    conn.execute(
                        text(
                            """
                            SELECT rq.id AS review_id, rq.transaction_id, t.merchant_id
                            FROM app.review_queue rq
                            JOIN app.transactions t ON t.id = rq.transaction_id
                            WHERE rq.user_decision = 'pending'
                              AND (rq.cluster_id = :cluster_id OR t.merchant_id = :merchant_id)
                            """
                        ),
                        {
                            "cluster_id": target["cluster_id"],
                            "merchant_id": target["merchant_id"],
                        },
                    )
                    .mappings()
                    .all()
                )
            else:
                affected = (
                    conn.execute(
                        text(
                            """
                            SELECT rq.id AS review_id, rq.transaction_id, t.merchant_id
                            FROM app.review_queue rq
                            JOIN app.transactions t ON t.id = rq.transaction_id
                            WHERE rq.user_decision = 'pending'
                              AND t.merchant_id = :merchant_id
                            """
                        ),
                        {"merchant_id": target["merchant_id"]},
                    )
                    .mappings()
                    .all()
                )

            merchant_ids = sorted({int(r["merchant_id"]) for r in affected})
            tx_ids = [int(r["transaction_id"]) for r in affected]
            review_ids = [int(r["review_id"]) for r in affected]

            # 3. Aprendizaje: confirmamos el/los comercios en app.merchants
            for mid in merchant_ids:
                conn.execute(
                    text(
                        """
                        UPDATE app.merchants
                        SET category_id = :category_id,
                            is_confirmed = TRUE,
                            updated_at = :now
                        WHERE id = :merchant_id
                        """
                    ),
                    {"category_id": resolved_cat_id, "now": now, "merchant_id": mid},
                )

            # 4. Actualizamos las transacciones y cerramos la cola de revisión
            for tid in tx_ids:
                conn.execute(
                    text(
                        """
                        UPDATE app.transactions
                        SET category_id = :category_id,
                            category_source = 'manual',
                            confidence = 1.0,
                            status = 'categorized',
                            updated_at = :now
                        WHERE id = :tx_id
                        """
                    ),
                    {"category_id": resolved_cat_id, "now": now, "tx_id": tid},
                )

            for rid in review_ids:
                conn.execute(
                    text(
                        """
                        UPDATE app.review_queue
                        SET user_decision = :decision,
                            resolved_category_id = :category_id,
                            resolved_at = :now
                        WHERE id = :review_id
                        """
                    ),
                    {
                        "decision": user_decision,
                        "category_id": resolved_cat_id,
                        "now": now,
                        "review_id": rid,
                    },
                )

        return len(review_ids)

    def seed_bootstrap_merchants(self, embedder: BaseEmbedder) -> int:
        """Inserta comercios frecuentes de España como ejemplos confirmados iniciales.

        No sobrescribe ningún comercio que el usuario ya haya confirmado o editado.
        Devuelve cuántos comercios semilla nuevos se han confirmado.
        """
        categories = {c["name"]: int(c["id"]) for c in self.list_categories()}
        inserted = 0

        for normalized_name, display_name, category_name in BOOTSTRAP_MERCHANTS:
            cat_id = categories.get(category_name)
            if cat_id is None:
                continue

            merchant = self.get_or_create_merchant(normalized_name, display_name)
            merchant_id = int(merchant["merchant_id"])

            if not merchant["is_confirmed"]:
                with self.engine.begin() as conn:
                    conn.execute(
                        text(
                            """
                            UPDATE app.merchants
                            SET category_id = :cat_id,
                                is_confirmed = TRUE,
                                updated_at = :now
                            WHERE id = :merchant_id
                              AND is_confirmed = FALSE
                            """
                        ),
                        {
                            "cat_id": cat_id,
                            "now": datetime.now(UTC),
                            "merchant_id": merchant_id,
                        },
                    )
                inserted += 1

            vector = embedder.embed(normalized_name)
            self.upsert_embedding(
                merchant_id=merchant_id,
                normalized_text=normalized_name,
                embedding=vector,
                model_name=embedder.model_name,
            )

        return inserted

    def fetch_pending_for_recategorization(self) -> list[dict[str, Any]]:
        """Obtiene todas las transacciones aún pendientes en `app.review_queue`."""
        sql = text(
            """
            SELECT
                rq.id AS review_id,
                t.id AS transaction_id,
                t.merchant_id,
                m.normalized_name,
                m.category_id AS merchant_category_id,
                c.name AS merchant_category_name,
                m.is_confirmed
            FROM app.review_queue rq
            JOIN app.transactions t ON t.id = rq.transaction_id
            JOIN app.merchants m ON m.id = t.merchant_id
            LEFT JOIN app.categories c ON c.id = m.category_id
            WHERE rq.user_decision = 'pending'
              AND t.status = 'pending'
            ORDER BY rq.id ASC
            """
        )
        with self.engine.connect() as conn:
            return [dict(r) for r in conn.execute(sql).mappings().all()]

    def apply_recategorization_decision(
        self,
        transaction_id: int,
        review_id: int,
        decision: CategorizationDecision,
    ) -> None:
        """Actualiza una transacción pendiente tras re-evaluarla con nuevo conocimiento."""
        now = datetime.now(UTC)
        with self.engine.begin() as conn:
            if decision.status == "categorized":
                conn.execute(
                    text(
                        """
                        UPDATE app.transactions
                        SET category_id = :category_id,
                            category_source = :category_source,
                            confidence = :confidence,
                            status = 'categorized',
                            updated_at = :now
                        WHERE id = :transaction_id
                        """
                    ),
                    {
                        "category_id": decision.category_id,
                        "category_source": decision.category_source,
                        "confidence": decision.confidence,
                        "now": now,
                        "transaction_id": transaction_id,
                    },
                )
                conn.execute(
                    text(
                        """
                        UPDATE app.review_queue
                        SET user_decision = 'confirmed',
                            resolved_category_id = :category_id,
                            similarity_score = :confidence,
                            resolved_at = :now
                        WHERE id = :review_id
                        """
                    ),
                    {
                        "category_id": decision.category_id,
                        "confidence": decision.confidence,
                        "now": now,
                        "review_id": review_id,
                    },
                )
            else:
                conn.execute(
                    text(
                        """
                        UPDATE app.review_queue
                        SET proposed_category_id = :proposed_category_id,
                            proposed_new_category = :proposed_new_category,
                            similarity_score = :confidence
                        WHERE id = :review_id
                        """
                    ),
                    {
                        "proposed_category_id": decision.proposed_category_id,
                        "proposed_new_category": decision.proposed_new_category,
                        "confidence": decision.confidence,
                        "review_id": review_id,
                    },
                )
