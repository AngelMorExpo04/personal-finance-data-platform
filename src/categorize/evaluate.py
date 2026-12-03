"""Evaluación reproducible del clasificador y calibración de umbrales (Sección 8.3).

Mide la calidad real del clasificador híbrido (reglas exactas + vecinos por
embeddings) sobre un conjunto etiquetado de entre 100 y 200 gastos:
- Precisión automática (`precision_auto`): acierto sobre los gastos resueltos
  sin intervención humana (objetivo del proyecto: >= 95 %).
- Cobertura (`coverage`): porcentaje de gastos que se resuelven automáticamente.
- Tasa de revisión (`review_rate`): porcentaje enviado a la cola de revisión.

Además ejecuta un barrido de umbrales para recomendar el valor de
`auto_threshold` que maximiza la cobertura manteniendo la precisión >= 95 %,
y guarda el informe en `docs/evaluation_results.json`.
"""

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from src.categorize.decision import decide_from_neighbors
from src.categorize.embedder import BaseEmbedder, build_embedder
from src.categorize.models import NeighborMatch
from src.ingest.normalizer import normalize_description


@dataclass(frozen=True)
class EvaluationResult:
    """Métricas de calidad obtenidas para una pareja de umbrales concreta."""

    auto_threshold: float
    review_threshold: float
    total_evaluated: int
    auto_resolved: int
    auto_by_rule: int
    auto_by_similarity: int
    auto_correct: int
    auto_errors: int
    sent_to_review: int
    precision_auto: float
    coverage: float
    review_rate: float


def _cosine_top_k(
    query_vec: np.ndarray,
    ref_matrix: np.ndarray,
    ref_meta: list[tuple[int, str, int, str]],
    k: int,
) -> list[NeighborMatch]:
    """Busca los k vecinos más cercanos por similitud coseno en memoria."""
    if len(ref_meta) == 0:
        return []
    sims = ref_matrix @ query_vec
    top_indices = np.argsort(sims)[::-1][:k]
    return [
        NeighborMatch(
            merchant_id=ref_meta[idx][0],
            normalized_name=ref_meta[idx][1],
            category_id=ref_meta[idx][2],
            category_name=ref_meta[idx][3],
            similarity=float(sims[idx]),
        )
        for idx in top_indices
    ]


def evaluate_classifier(
    df: pd.DataFrame,
    embedder: BaseEmbedder,
    auto_threshold: float = 0.85,
    review_threshold: float = 0.65,
    k: int = 5,
    train_ratio: float = 0.5,
) -> EvaluationResult:
    """Evalúa el clasificador simulando un histórico ya confirmado y nuevos gastos.

    La partición se hace de forma determinista y estratificada por categoría
    para que todas las categorías tengan ejemplos conocidos antes de evaluar
    los movimientos nuevos.
    """
    working = df.copy()
    working["normalized"] = working["raw_description"].astype(str).map(normalize_description)

    # Mapeamos nombres de categoría a IDs enteros estables
    categories = sorted(working["true_category"].unique().tolist())
    cat_to_id = {name: idx + 1 for idx, name in enumerate(categories)}

    train_rows: list[pd.Series] = []
    test_rows: list[pd.Series] = []

    # Partición determinista estratificada por categoría (ej. 50 % histórico / 50 % test)
    for _, group in working.groupby("true_category", sort=True):
        split_idx = max(1, int(len(group) * train_ratio))
        train_rows.extend([row for _, row in group.iloc[:split_idx].iterrows()])
        test_rows.extend([row for _, row in group.iloc[split_idx:].iterrows()])

    # Construimos la "base de conocimiento" confirmada (comercios únicos del histórico)
    confirmed_merchants: dict[str, tuple[int, str]] = {}
    for row in train_rows:
        norm = str(row["normalized"])
        cat_name = str(row["true_category"])
        if norm not in confirmed_merchants:
            confirmed_merchants[norm] = (cat_to_id[cat_name], cat_name)

    ref_names = sorted(confirmed_merchants.keys())
    ref_vectors = embedder.embed_batch(ref_names)
    ref_matrix = np.asarray(ref_vectors, dtype=np.float64)
    ref_meta = [
        (idx + 1, name, confirmed_merchants[name][0], confirmed_merchants[name][1])
        for idx, name in enumerate(ref_names)
    ]

    # Precalculamos los embeddings de las descripciones de test
    test_norms = [str(row["normalized"]) for row in test_rows]
    test_vectors = embedder.embed_batch(test_norms)

    auto_by_rule = 0
    auto_by_similarity = 0
    auto_correct = 0
    auto_errors = 0
    sent_to_review = 0

    for row, norm, vec in zip(test_rows, test_norms, test_vectors, strict=True):
        true_cat = str(row["true_category"])

        # 1. Regla exacta sobre comercios ya confirmados
        if norm in confirmed_merchants:
            pred_cat = confirmed_merchants[norm][1]
            auto_by_rule += 1
            if pred_cat == true_cat:
                auto_correct += 1
            else:
                auto_errors += 1
            continue

        # 2. Vecinos más cercanos por similitud coseno + umbrales
        neighbors = _cosine_top_k(
            query_vec=np.asarray(vec, dtype=np.float64),
            ref_matrix=ref_matrix,
            ref_meta=ref_meta,
            k=k,
        )
        decision = decide_from_neighbors(
            normalized_merchant=norm,
            neighbors=neighbors,
            auto_threshold=auto_threshold,
            review_threshold=review_threshold,
        )

        if decision.status == "categorized":
            auto_by_similarity += 1
            if decision.category_name == true_cat:
                auto_correct += 1
            else:
                auto_errors += 1
        else:
            sent_to_review += 1

    total = len(test_rows)
    auto_resolved = auto_by_rule + auto_by_similarity
    precision_auto = round(auto_correct / auto_resolved, 4) if auto_resolved > 0 else 1.0
    coverage = round(auto_resolved / total, 4) if total > 0 else 0.0
    review_rate = round(sent_to_review / total, 4) if total > 0 else 0.0

    return EvaluationResult(
        auto_threshold=auto_threshold,
        review_threshold=review_threshold,
        total_evaluated=total,
        auto_resolved=auto_resolved,
        auto_by_rule=auto_by_rule,
        auto_by_similarity=auto_by_similarity,
        auto_correct=auto_correct,
        auto_errors=auto_errors,
        sent_to_review=sent_to_review,
        precision_auto=precision_auto,
        coverage=coverage,
        review_rate=review_rate,
    )


def calibrate_thresholds(
    df: pd.DataFrame,
    embedder: BaseEmbedder,
    target_precision: float = 0.95,
    review_threshold: float = 0.65,
    k: int = 5,
) -> dict:
    """Barre distintos umbrales automáticos y selecciona el mejor con precisión >= 95 %."""
    candidates = [0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90, 0.95]
    sweep: list[EvaluationResult] = []

    for threshold in candidates:
        effective_review = min(review_threshold, round(threshold - 0.10, 2))
        res = evaluate_classifier(
            df=df,
            embedder=embedder,
            auto_threshold=threshold,
            review_threshold=max(0.40, effective_review),
            k=k,
        )
        sweep.append(res)

    # Elegimos el umbral que maximiza la cobertura cumpliendo precision_auto >= target_precision
    valid = [r for r in sweep if r.precision_auto >= target_precision]
    best = max(valid, key=lambda r: (r.coverage, r.precision_auto)) if valid else sweep[-1]

    return {
        "embedder_model": embedder.model_name,
        "dataset_rows": len(df),
        "target_precision": target_precision,
        "recommended_auto_threshold": best.auto_threshold,
        "recommended_review_threshold": best.review_threshold,
        "best_metrics": asdict(best),
        "threshold_sweep": [asdict(r) for r in sweep],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="gastos-evaluate",
        description="Evalúa precisión y cobertura del clasificador sobre el conjunto etiquetado.",
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path("data/sample/labeled_transactions.csv"),
        help="Ruta al CSV etiquetado (columnas: raw_description, true_category).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("docs/evaluation_results.json"),
        help="Fichero JSON donde se guardarán las métricas reproducibles.",
    )
    parser.add_argument(
        "--backend",
        choices=("auto", "sentence-transformers", "char-hash"),
        default="auto",
        help="Motor de embeddings a evaluar.",
    )
    args = parser.parse_args(argv)

    df = pd.read_csv(args.dataset, sep=";", encoding="utf-8-sig")
    embedder = build_embedder(backend=args.backend)
    report = calibrate_thresholds(df=df, embedder=embedder)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    best = report["best_metrics"]
    print(f"\n=== Evaluación del clasificador ({report['embedder_model']}) ===")
    print(f"- Dataset etiquetado     : {report['dataset_rows']} movimientos")
    print(f"- Umbral recomendado     : {report['recommended_auto_threshold']:.2f}")
    print(f"- Precisión automática   : {best['precision_auto'] * 100:.2f} % (objetivo >= 95 %)")
    print(f"- Cobertura automática   : {best['coverage'] * 100:.2f} %")
    print(f"- Enviados a revisión    : {best['review_rate'] * 100:.2f} %")
    print(f"- Informe guardado en    : {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
