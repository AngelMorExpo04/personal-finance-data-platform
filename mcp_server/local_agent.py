"""Agente conversacional local opcional con Ollama sobre las herramientas MCP (Sección 11.3).

Responde preguntas en lenguaje natural en español ("¿cuánto he gastado este mes?",
"¿qué suscripciones tengo?", "¿hay gastos pendientes?") ejecutando primero la
herramienta de solo lectura adecuada de `MCPFinanceTools` y redactando después
una respuesta clara apoyada únicamente en los datos reales recuperados (RAG
estructurado sobre SQL, 100 % en local con Ollama).

Si Ollama no está encendido o el equipo tiene poca RAM, el agente ofrece un modo
determinista (`use_ollama=False`) que devuelve el resumen sin invocar ningún LLM.
"""

import argparse
import calendar
import json
import sys
from datetime import date
from typing import Any
from urllib import request

from src.config import get_settings

from mcp_server.tools import MCPFinanceTools, PostgresMCPFinanceRepository


def select_tool_for_question(
    question: str,
    today: date | None = None,
) -> tuple[str, dict[str, Any]]:
    """Elige la herramienta MCP más adecuada para responder una pregunta en español."""
    q = question.strip().lower()
    ref = today or date.today()
    first_day = date(ref.year, ref.month, 1)
    last_day = date(ref.year, ref.month, calendar.monthrange(ref.year, ref.month)[1])

    if any(word in q for word in ("suscripci", "recurrente", "mensualidad", "netflix", "spotify")):
        return "get_detected_subscriptions", {}

    if any(word in q for word in ("pendiente", "revisi", "dudoso", "cola")):
        return "get_pending_reviews", {"limit": 20}

    if any(word in q for word in ("ultima carga", "última carga", "ingesta", "pipeline")):
        return "get_last_ingestion_status", {}

    if any(word in q for word in ("anomali", "anomalí", "raro", "presupuesto", "alerta")):
        return "get_anomalies_and_budgets", {}

    if any(word in q for word in ("ultim", "últim", "movimiento", "transacci")):
        return "get_recent_transactions", {"limit": 15}

    # Por defecto: desglose de gasto por categoría del mes en curso
    return (
        "get_spend_by_category",
        {"start_date": first_day.isoformat(), "end_date": last_day.isoformat()},
    )


def _call_ollama(
    ollama_url: str,
    model: str,
    question: str,
    tool_name: str,
    tool_result: dict[str, Any],
) -> str:
    """Solicita a Ollama en local que redacte una respuesta fiel a los datos JSON."""
    payload = {
        "model": model,
        "stream": False,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Eres un asistente local de finanzas personales. Responde en español "
                    "de forma breve, clara y estrictamente fiel a los datos JSON proporcionados. "
                    "No inventes cifras ni des asesoramiento financiero."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Pregunta del usuario: {question}\n"
                    f"Herramienta consultada: {tool_name}\n"
                    f"Datos reales:\n{json.dumps(tool_result, ensure_ascii=False, indent=2)}"
                ),
            },
        ],
    }
    endpoint = ollama_url.rstrip("/") + "/api/chat"
    req = request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with request.urlopen(req, timeout=60) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    return str(body.get("message", {}).get("content", "")).strip()


def answer_question(
    question: str,
    tools: MCPFinanceTools,
    use_ollama: bool = False,
    ollama_url: str = "http://localhost:11434",
    ollama_model: str = "llama3.2:3b",
    today: date | None = None,
) -> dict[str, Any]:
    """Ejecuta el flujo pregunta -> herramienta MCP -> respuesta en español."""
    tool_name, tool_args = select_tool_for_question(question, today=today)
    tool_fn = getattr(tools, tool_name)
    tool_result = tool_fn(**tool_args)

    if use_ollama:
        answer_text = _call_ollama(
            ollama_url=ollama_url,
            model=ollama_model,
            question=question,
            tool_name=tool_name,
            tool_result=tool_result,
        )
    else:
        answer_text = (
            f"Consulta resuelta con `{tool_name}` (modo local sin LLM):\n"
            f"{json.dumps(tool_result, ensure_ascii=False, indent=2)}"
        )

    return {
        "question": question,
        "tool_used": tool_name,
        "tool_args": tool_args,
        "data": tool_result,
        "answer": answer_text,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Agente local opcional sobre las herramientas del servidor MCP."
    )
    parser.add_argument("question", type=str, help="Pregunta en español sobre tus gastos.")
    parser.add_argument(
        "--ollama",
        action="store_true",
        help="Redacta la respuesta con un modelo local en Ollama (http://localhost:11434).",
    )
    parser.add_argument("--ollama-url", default="http://localhost:11434")
    parser.add_argument("--ollama-model", default="llama3.2:3b")
    args = parser.parse_args(argv)

    settings = get_settings()
    repo = PostgresMCPFinanceRepository.from_url(settings.database_url)
    tools = MCPFinanceTools(repo)

    response = answer_question(
        question=args.question,
        tools=tools,
        use_ollama=args.ollama,
        ollama_url=args.ollama_url,
        ollama_model=args.ollama_model,
    )
    print(response["answer"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
