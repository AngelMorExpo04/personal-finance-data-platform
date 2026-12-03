"""Tests unitarios para el servidor MCP y el agente local opcional (Fase 5)."""

from datetime import date
from typing import Any

import pytest
from mcp_server.local_agent import answer_question, select_tool_for_question
from mcp_server.tools import MCPFinanceTools


class FakeMCPRepo:
    """Repositorio en memoria que simula las vistas y tablas consultadas por MCP."""

    def spend_by_category(self, start_date: date, end_date: date) -> list[dict[str, Any]]:
        return [
            {"category_name": "Vivienda", "total_spent": 480.0, "transaction_count": 1},
            {"category_name": "Supermercado", "total_spent": 165.4, "transaction_count": 4},
        ]

    def recent_transactions(
        self, limit: int = 20, category: str | None = None
    ) -> list[dict[str, Any]]:
        rows = [
            {
                "transaction_date": "2026-02-20",
                "merchant": "mercadona",
                "category": "Supermercado",
                "amount": -42.5,
                "status": "categorized",
            },
            {
                "transaction_date": "2026-02-18",
                "merchant": "spotify",
                "category": "Suscripciones",
                "amount": -10.99,
                "status": "categorized",
            },
        ]
        if category:
            rows = [r for r in rows if r["category"].lower() == category.lower()]
        return rows[:limit]

    def detected_subscriptions(self) -> list[dict[str, Any]]:
        return [
            {
                "merchant_name": "spotify",
                "category_name": "Suscripciones",
                "charge_count": 3,
                "avg_amount": 10.99,
                "estimated_annual_cost": 131.88,
            },
            {
                "merchant_name": "netflix com",
                "category_name": "Suscripciones",
                "charge_count": 3,
                "avg_amount": 12.99,
                "estimated_annual_cost": 155.88,
            },
        ]

    def pending_reviews(self, limit: int = 20) -> list[dict[str, Any]]:
        return [
            {
                "review_id": 1,
                "transaction_date": "2026-02-21",
                "merchant": "veterinaria mascota",
                "amount": -38.0,
                "proposed_category": None,
                "proposed_new_category": "Veterinaria Mascota",
                "similarity_score": 0.41,
                "cluster_id": 1,
            }
        ][:limit]

    def last_ingestion_status(self) -> dict[str, Any] | None:
        return {
            "run_id": 7,
            "source_file": "extracto_febrero.csv",
            "rows_read": 42,
            "rows_accepted": 42,
            "rows_duplicated": 0,
            "rows_rejected": 0,
            "status": "success",
            "duration_ms": 95,
        }

    def anomalies_and_budgets(self) -> dict[str, list[dict[str, Any]]]:
        return {
            "anomalies": [
                {
                    "transaction_date": "2026-02-15",
                    "merchant_name": "pc componentes",
                    "category_name": "Compras",
                    "expense_amount": 320.0,
                    "z_score": 2.65,
                    "anomaly_reason": "both",
                }
            ],
            "budgets": [
                {
                    "month_start": "2026-02-01",
                    "category_name": "Supermercado",
                    "monthly_limit": 200.0,
                    "spent_amount": 165.4,
                    "pct_used": 82.7,
                    "alert_status": "warning",
                }
            ],
        }


def test_mcp_tools_return_structured_financial_data() -> None:
    """Comprueba todas las herramientas expuestas por `MCPFinanceTools`."""
    tools = MCPFinanceTools(FakeMCPRepo())

    spend = tools.get_spend_by_category("2026-02-01", "2026-02-28")
    assert spend["total_spent"] == 645.4
    assert len(spend["categories"]) == 2

    recent = tools.get_recent_transactions(limit=5, category="Supermercado")
    assert recent["count"] == 1
    assert recent["transactions"][0]["merchant"] == "mercadona"

    subs = tools.get_detected_subscriptions()
    assert subs["count"] == 2
    assert subs["estimated_annual_total"] == 287.76

    pending = tools.get_pending_reviews()
    assert pending["pending_count"] == 1

    last_run = tools.get_last_ingestion_status()
    assert last_run["has_runs"] is True
    assert last_run["last_run"]["status"] == "success"

    alerts = tools.get_anomalies_and_budgets()
    assert alerts["anomalies_count"] == 1
    assert alerts["budgets_count"] == 1


def test_mcp_spend_by_category_rejects_inverted_dates() -> None:
    """Si start_date > end_date, la herramienta falla con un mensaje claro."""
    tools = MCPFinanceTools(FakeMCPRepo())
    with pytest.raises(ValueError, match="start_date"):
        tools.get_spend_by_category("2026-03-01", "2026-02-01")


def test_local_agent_routes_spanish_questions_to_correct_mcp_tool() -> None:
    """El agente local elige la herramienta MCP adecuada para cada tipo de pregunta."""
    ref = date(2026, 2, 15)

    assert select_tool_for_question("¿Qué suscripciones tengo activas?", ref)[0] == (
        "get_detected_subscriptions"
    )
    assert select_tool_for_question("¿Hay gastos pendientes de revisión?", ref)[0] == (
        "get_pending_reviews"
    )
    assert select_tool_for_question("¿Cómo fue la última carga de datos?", ref)[0] == (
        "get_last_ingestion_status"
    )
    assert select_tool_for_question("¿Tengo alertas de presupuesto o anomalías?", ref)[0] == (
        "get_anomalies_and_budgets"
    )
    assert select_tool_for_question("¿Cuánto he gastado este mes por categoría?", ref)[0] == (
        "get_spend_by_category"
    )

    tools = MCPFinanceTools(FakeMCPRepo())
    reply = answer_question(
        question="¿Qué suscripciones tengo?",
        tools=tools,
        use_ollama=False,
        today=ref,
    )
    assert reply["tool_used"] == "get_detected_subscriptions"
    assert reply["data"]["count"] == 2
