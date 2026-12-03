"""Lógica de decisión por vecinos más cercanos, voto ponderado y umbrales.

Este módulo implementa exactamente las reglas de la Sección 8.2 de la
especificación técnica:
1. Entre los k vecinos más cercanos (k = 5), la categoría candidata se elige
   por voto ponderado por similitud coseno.
2. La decisión final depende de la similitud máxima observada:
   - >= 0,85: asignación automática (`category_source='similarity'`).
   - Entre 0,65 y 0,85: queda pendiente con categoría propuesta para confirmar.
   - < 0,65 (o sin vecinos): queda pendiente y propone crear una categoría nueva.
"""

from collections import defaultdict

from src.categorize.models import CategorizationDecision, NeighborMatch

# Palabras genéricas que no aportan valor al proponer un nombre de categoría nueva
STOPWORDS_CATEGORY: frozenset[str] = frozenset(
    {
        "de",
        "del",
        "la",
        "el",
        "los",
        "las",
        "y",
        "en",
        "a",
        "con",
        "para",
        "por",
        "comercio",
        "pago",
        "compra",
    }
)


def suggest_new_category_name(normalized_merchant: str) -> str:
    """Propone un nombre legible para una nueva categoría a partir del comercio.

    Ejemplo:
        "veterinaria mascota feliz" -> "Veterinaria Mascota"
    """
    tokens = [
        tok
        for tok in normalized_merchant.strip().lower().split()
        if tok not in STOPWORDS_CATEGORY and not tok.isdigit()
    ]
    if not tokens:
        return "Otros gastos"

    # Tomamos como máximo las dos primeras palabras significativas en Title Case
    selected = tokens[:2]
    return " ".join(word.capitalize() for word in selected)


def weighted_category_vote(neighbors: list[NeighborMatch]) -> tuple[int, str, float]:
    """Elige la categoría ganadora ponderando cada vecino por su similitud coseno.

    Returns:
        Tupla `(category_id, category_name, max_similarity_of_winner)`.
    """
    scores: dict[int, float] = defaultdict(float)
    names: dict[int, str] = {}
    max_sim_by_cat: dict[int, float] = {}

    for match in neighbors:
        # Solo sumamos similitudes positivas para evitar que vecinos muy lejanos
        # distorsionen el voto.
        weight = max(0.0, float(match.similarity))
        scores[match.category_id] += weight
        names[match.category_id] = match.category_name
        prev_max = max_sim_by_cat.get(match.category_id, 0.0)
        max_sim_by_cat[match.category_id] = max(prev_max, weight)

    # Ganador por mayor suma ponderada; en caso de empate, mayor similitud máxima
    winner_id = max(
        scores.keys(),
        key=lambda cid: (scores[cid], max_sim_by_cat[cid]),
    )
    return winner_id, names[winner_id], round(max_sim_by_cat[winner_id], 4)


def decide_from_neighbors(
    normalized_merchant: str,
    neighbors: list[NeighborMatch],
    auto_threshold: float = 0.85,
    review_threshold: float = 0.65,
) -> CategorizationDecision:
    """Aplica los umbrales de confianza sobre los vecinos recuperados en pgvector.

    Si el sistema no tiene suficiente evidencia (< review_threshold), nunca
    inventa una categoría existente: deja el gasto pendiente y sugiere crear
    una nueva categoría.
    """
    if not neighbors:
        return CategorizationDecision(
            status="pending",
            confidence=0.0,
            proposed_new_category=suggest_new_category_name(normalized_merchant),
        )

    winner_id, winner_name, max_similarity = weighted_category_vote(neighbors)
    global_max_sim = round(max(max(0.0, n.similarity) for n in neighbors), 4)
    effective_sim = min(1.0, max(max_similarity, global_max_sim))

    if effective_sim >= auto_threshold:
        return CategorizationDecision(
            status="categorized",
            category_id=winner_id,
            category_name=winner_name,
            category_source="similarity",
            confidence=effective_sim,
        )

    if effective_sim >= review_threshold:
        return CategorizationDecision(
            status="pending",
            confidence=effective_sim,
            proposed_category_id=winner_id,
            proposed_category_name=winner_name,
        )

    return CategorizationDecision(
        status="pending",
        confidence=effective_sim,
        proposed_new_category=suggest_new_category_name(normalized_merchant),
    )
