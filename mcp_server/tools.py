"""Herramientas de consulta de datos financieros expuestas por el servidor MCP.

Separamos la lógica de consulta (`MCPFinanceTools`) del transporte MCP
(`server.py`) por dos razones:
1. Permite probar cada herramienta con `pytest` de forma rápida y determinista.
2. Permite reutilizar exactamente las mismas herramientas tanto desde clientes
   MCP externos (Claude Code, Cursor, etc.) como desde el agente local opcional
   con Ollama (`local_agent.py`).

Todas las herramientas son estrictamente de SOLO LECTURA: ningún asistente de IA
puede modificar ni borrar datos bancarios.
"""

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError


def _serialize_row(row: dict[str, Any]) -> dict[str, Any]:
    """Convierte tipos Decimal y date/datetime a tipos JSON-compatibles."""
    clean: dict[str, Any] = {}
    for key, val in row.items():
        if isinstance(val, Decimal):
            clean[key] = float(val)
        elif hasattr(val, "isoformat"):
            clean[key] = val.isoformat()
        else:
            clean[key] = val
    return clean


class PostgresMCPFinanceRepository:
    """Consultas SQL de solo lectura sobre `marts`, `app` y `raw` para el servidor MCP."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @classmethod
    def from_url(cls, database_url: str) -> "PostgresMCPFinanceRepository":
        return cls(create_engine(database_url, pool_pre_ping=True))

    def _query_all(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        try:
            with self.engine.connect() as conn:
                rows = conn.execute(text(sql), params or {}).mappings().all()
            return [_serialize_row(dict(r)) for r in rows]
        except SQLAlchemyError:
            return []

    def spend_by_category(self, start_date: date, end_date: date) -> list[dict[str, Any]]:
        return self._query_all(
            """
            SELECT
                COALESCE(c.name, 'Sin categorizar') AS category_name,
                ROUND(SUM(ABS(r.amount))::numeric, 2) AS total_spent,
                COUNT(*)::int AS transaction_count
            FROM raw.transactions r
            LEFT JOIN app.transactions t ON t.raw_transaction_id = r.id
            LEFT JOIN app.categories c ON c.id = t.category_id
            WHERE r.amount < 0
              AND r.transaction_date BETWEEN :start_date AND :end_date
            GROUP BY COALESCE(c.name, 'Sin categorizar')
            ORDER BY total_spent DESC
            """,
            {"start_date": start_date, "end_date": end_date},
        )

    def recent_transactions(
        self, limit: int = 20, category: str | None = None
    ) -> list[dict[str, Any]]:
        return self._query_all(
            """
            SELECT
                r.transaction_date,
                COALESCE(m.normalized_name, r.normalized_description) AS merchant,
                COALESCE(c.name, 'Sin categorizar') AS category,
                r.amount,
                COALESCE(t.status, 'pending') AS status
            FROM raw.transactions r
            LEFT JOIN app.transactions t ON t.raw_transaction_id = r.id
            LEFT JOIN app.merchants m ON m.id = t.merchant_id
            LEFT JOIN app.categories c ON c.id = t.category_id
            WHERE (:category IS NULL OR LOWER(COALESCE(c.name, '')) = LOWER(:category))
            ORDER BY r.transaction_date DESC, r.id DESC
            LIMIT :limit
            """,
            {"limit": limit, "category": category},
        )

    def detected_subscriptions(self) -> list[dict[str, Any]]:
        return self._query_all(
            """
            SELECT
                merchant_name,
                category_name,
                charge_count,
                avg_amount,
                avg_days_between_charges,
                last_charge_date,
                estimated_next_charge_date,
                estimated_annual_cost
            FROM marts.mart_subscriptions
            ORDER BY estimated_annual_cost DESC
            """
        )

    def pending_reviews(self, limit: int = 20) -> list[dict[str, Any]]:
        return self._query_all(
            """
            SELECT
                rq.id AS review_id,
                t.transaction_date,
                m.normalized_name AS merchant,
                t.amount,
                pc.name AS proposed_category,
                rq.proposed_new_category,
                rq.similarity_score,
                rq.cluster_id
            FROM app.review_queue rq
            JOIN app.transactions t ON t.id = rq.transaction_id
            JOIN app.merchants m ON m.id = t.merchant_id
            LEFT JOIN app.categories pc ON pc.id = rq.proposed_category_id
            WHERE rq.user_decision = 'pending'
            ORDER BY t.transaction_date DESC, rq.id ASC
            LIMIT :limit
            """,
            {"limit": limit},
        )

    def last_ingestion_status(self) -> dict[str, Any] | None:
        rows = self._query_all(
            """
            SELECT
                id AS run_id,
                source_file,
                bank_parser,
                rows_read,
                rows_accepted,
                rows_duplicated,
                rows_rejected,
                status,
                duration_ms,
                started_at,
                finished_at
            FROM app.ingestion_runs
            ORDER BY started_at DESC
            LIMIT 1
            """
        )
        return rows[0] if rows else None

    def anomalies_and_budgets(self) -> dict[str, list[dict[str, Any]]]:
        anomalies = self._query_all(
            """
            SELECT transaction_date, merchant_name, category_name,
                   expense_amount, category_mean, z_score, anomaly_reason
            FROM marts.mart_anomalies
            ORDER BY transaction_date DESC
            LIMIT 15
            """
        )
        budgets = self._query_all(
            """
            SELECT month_start, category_name, monthly_limit,
                   spent_amount, pct_used, alert_status
            FROM marts.mart_budget_status
            ORDER BY month_start DESC, pct_used DESC
            LIMIT 20
            """
        )
        return {"anomalies": anomalies, "budgets": budgets}


class MCPFinanceTools:
    """Fachada de alto nivel con validaciones claras para cada herramienta MCP."""

    def __init__(self, repository: PostgresMCPFinanceRepository) -> None:
        self.repository = repository

    def get_spend_by_category(self, start_date: str, end_date: str) -> dict[str, Any]:
        """Devuelve el gasto total y por categoría entre dos fechas ISO (YYYY-MM-DD)."""
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
        if start > end:
            raise ValueError("start_date no puede ser posterior a end_date.")

        rows = self.repository.spend_by_category(start, end)
        total = round(sum(float(r["total_spent"]) for r in rows), 2)
        return {
            "period": {"start_date": start_date, "end_date": end_date},
            "total_spent": total,
            "categories": rows,
        }

    def get_recent_transactions(
        self, limit: int = 20, category: str | None = None
    ) -> dict[str, Any]:
        """Devuelve las últimas transacciones (entre 1 y 100), filtrables por categoría."""
        safe_limit = max(1, min(int(limit), 100))
        rows = self.repository.recent_transactions(limit=safe_limit, category=category)
        return {
            "count": len(rows),
            "category_filter": category,
            "transactions": rows,
        }

    def get_detected_subscriptions(self) -> dict[str, Any]:
        """Lista las suscripciones recurrentes detectadas y su coste anual total."""
        rows = self.repository.detected_subscriptions()
        annual_total = round(sum(float(r.get("estimated_annual_cost", 0.0)) for r in rows), 2)
        return {
            "count": len(rows),
            "estimated_annual_total": annual_total,
            "subscriptions": rows,
        }

    def get_pending_reviews(self, limit: int = 20) -> dict[str, Any]:
        """Devuelve los gastos pendientes en la cola de revisión humana."""
        safe_limit = max(1, min(int(limit), 100))
        rows = self.repository.pending_reviews(limit=safe_limit)
        return {
            "pending_count": len(rows),
            "items": rows,
        }

    def get_last_ingestion_status(self) -> dict[str, Any]:
        """Devuelve el resultado y métricas de la última ejecución del pipeline ETL."""
        last_run = self.repository.last_ingestion_status()
        if last_run is None:
            return {"has_runs": False, "message": "Todavía no se ha ejecutado ninguna ingesta."}
        return {"has_runs": True, "last_run": last_run}

    def get_anomalies_and_budgets(self) -> dict[str, Any]:
        """Devuelve las alertas recientes de gastos anómalos y el estado de presupuestos."""
        data = self.repository.anomalies_and_budgets()
        return {
            "anomalies_count": len(data["anomalies"]),
            "budgets_count": len(data["budgets"]),
            **data,
        }
