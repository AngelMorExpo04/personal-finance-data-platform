"""Punto de entrada del servidor MCP oficial en Python (Sección 11.2).

Expone las herramientas de solo lectura de `MCPFinanceTools` mediante `FastMCP`
(SDK oficial `mcp`). Funciona 100 % en local sin necesidad de un modelo de
lenguaje propio, listo para conectarse desde Claude Code, Cursor o cualquier
cliente compatible con MCP.

Ejemplo de ejecución (transporte stdio):
    python -m mcp_server.server
"""

import argparse
import sys

from src.config import get_settings

from mcp_server.tools import MCPFinanceTools, PostgresMCPFinanceRepository


def create_mcp_server(database_url: str | None = None):
    """Construye y registra todas las herramientas en una instancia `FastMCP`."""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise RuntimeError(
            "El SDK oficial de MCP no está instalado. Instálalo con: pip install '.[mcp]'"
        ) from exc

    settings = get_settings()
    repo = PostgresMCPFinanceRepository.from_url(database_url or settings.database_url)
    tools = MCPFinanceTools(repo)

    mcp = FastMCP(
        name="gestor-gastos-personales",
        instructions=(
            "Servidor MCP local de solo lectura para consultar gastos personales, "
            "categorías, suscripciones, anomalías, presupuestos y estado de ingesta."
        ),
    )

    @mcp.tool()
    def get_spend_by_category(start_date: str, end_date: str) -> dict:
        """Devuelve el gasto total y desglosado por categoría entre dos fechas (YYYY-MM-DD)."""
        return tools.get_spend_by_category(start_date=start_date, end_date=end_date)

    @mcp.tool()
    def get_recent_transactions(limit: int = 20, category: str | None = None) -> dict:
        """Devuelve las últimas transacciones registradas, opcionalmente filtradas por categoría."""
        return tools.get_recent_transactions(limit=limit, category=category)

    @mcp.tool()
    def get_detected_subscriptions() -> dict:
        """Lista las suscripciones y pagos recurrentes mensuales detectados por dbt."""
        return tools.get_detected_subscriptions()

    @mcp.tool()
    def get_pending_reviews(limit: int = 20) -> dict:
        """Muestra los gastos dudosos pendientes de confirmación en la cola de revisión."""
        return tools.get_pending_reviews(limit=limit)

    @mcp.tool()
    def get_last_ingestion_status() -> dict:
        """Devuelve el estado y las métricas de la última carga de CSV en PostgreSQL."""
        return tools.get_last_ingestion_status()

    @mcp.tool()
    def get_anomalies_and_budgets() -> dict:
        """Devuelve los gastos anómalos detectados y el seguimiento mensual de presupuestos."""
        return tools.get_anomalies_and_budgets()

    return mcp


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Servidor MCP local de finanzas personales.")
    parser.add_argument(
        "--transport",
        choices=("stdio", "sse"),
        default="stdio",
        help="Transporte MCP (stdio para clientes locales como Claude Code, sse para Docker).",
    )
    args = parser.parse_args(argv)

    server = create_mcp_server()
    server.run(transport=args.transport)
    return 0


if __name__ == "__main__":
    sys.exit(main())
