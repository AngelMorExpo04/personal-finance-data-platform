"""Agrupación (clustering) de gastos pendientes similares para revisión en lote.

Cuando aparecen varios comercios nuevos pero muy parecidos entre sí (por
ejemplo, "cafeteria sol", "cafeteria luna" o distintas estaciones de servicio),
agruparlos por similitud coseno permite al usuario asignarles categoría de una
sola vez desde el dashboard en lugar de repetir la misma acción cinco veces.
"""

import numpy as np


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Calcula la similitud coseno entre dos vectores en el rango [-1, 1]."""
    a = np.asarray(vec_a, dtype=np.float64)
    b = np.asarray(vec_b, dtype=np.float64)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)


def cluster_pending_items(
    embeddings_by_id: dict[int, list[float]],
    similarity_threshold: float = 0.80,
) -> dict[int, int]:
    """Agrupa elementos pendientes cuya similitud coseno supera el umbral.

    Utiliza componentes conexas mediante Union-Find (rápido, determinista y sin
    necesidad de fijar de antemano el número de clústeres como en k-means).

    Args:
        embeddings_by_id: Diccionario `{item_id: vector_embedding}`.
        similarity_threshold: Similitud mínima para unir dos pendientes en el
            mismo grupo.

    Returns:
        Diccionario `{item_id: cluster_id}` (enteros empezando en 1).
    """
    item_ids = sorted(embeddings_by_id.keys())
    if not item_ids:
        return {}

    parent = {item_id: item_id for item_id in item_ids}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        root_a, root_b = find(a), find(b)
        if root_a != root_b:
            # Mantenemos siempre el menor id como representante para determinismo
            if root_a < root_b:
                parent[root_b] = root_a
            else:
                parent[root_a] = root_b

    # Comparamos todos los pares de pendientes (el tamaño de la cola de revisión
    # es pequeño, normalmente decenas de elementos, por lo que O(n^2) es instantáneo).
    n = len(item_ids)
    matrix = np.asarray([embeddings_by_id[i] for i in item_ids], dtype=np.float64)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    safe_norms = np.where(norms == 0.0, 1.0, norms)
    normalized = matrix / safe_norms
    sim_matrix = normalized @ normalized.T

    for i in range(n):
        for j in range(i + 1, n):
            if float(sim_matrix[i, j]) >= similarity_threshold:
                union(item_ids[i], item_ids[j])

    # Reasignamos identificadores consecutivos 1, 2, 3... por orden de aparición
    root_to_cluster: dict[int, int] = {}
    clusters: dict[int, int] = {}
    next_cluster_id = 1

    for item_id in item_ids:
        root = find(item_id)
        if root not in root_to_cluster:
            root_to_cluster[root] = next_cluster_id
            next_cluster_id += 1
        clusters[item_id] = root_to_cluster[root]

    return clusters
