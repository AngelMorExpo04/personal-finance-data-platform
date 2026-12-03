"""Generación de embeddings en local para descripciones de comercios.

En producción utilizamos `sentence-transformers` en CPU con el modelo
multilingüe ligero `paraphrase-multilingual-MiniLM-L12-v2` (384 dimensiones),
tal como marca la especificación técnica. No llama a ninguna API externa y
funciona 100 % sin conexión una vez descargados los pesos en caché local.

Además incluimos un embedder determinista basado en n-gramas de caracteres y
palabras (`CharNgramHashEmbedder`, también de 384 dimensiones). Esto permite
ejecutar tests unitarios y pruebas de regresión en milisegundos en CI sin
descargar 450 MB de PyTorch/HuggingFace en cada push.
"""

import hashlib
import re
from abc import ABC, abstractmethod

import numpy as np


class BaseEmbedder(ABC):
    """Interfaz común para cualquier generador de embeddings de texto."""

    dimension: int = 384
    model_name: str = "base"

    @abstractmethod
    def embed(self, text: str) -> list[float]:
        """Genera un vector normalizado (norma L2 = 1) para un texto."""

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Genera embeddings para una lista de textos."""
        return [self.embed(t) for t in texts]


class SentenceTransformerEmbedder(BaseEmbedder):
    """Embedder local con `sentence-transformers` ejecutado íntegramente en CPU."""

    def __init__(self, model_name: str = "paraphrase-multilingual-MiniLM-L12-v2") -> None:
        self.model_name = model_name
        self.dimension = 384
        # Cargamos el modelo de forma perezosa la primera vez que se llama a `embed`
        # para no consumir memoria si solo se importan utilidades del paquete.
        self._model = None

    def _load_model(self):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise RuntimeError(
                    "El paquete 'sentence-transformers' no está instalado. "
                    "Instálalo con: pip install '.[ai]'"
                ) from exc
            self._model = SentenceTransformer(self.model_name, device="cpu")
        return self._model

    def embed(self, text: str) -> list[float]:
        model = self._load_model()
        vector = model.encode(
            text.strip().lower(),
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return [float(x) for x in vector]

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._load_model()
        cleaned = [t.strip().lower() for t in texts]
        vectors = model.encode(
            cleaned,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return [[float(x) for x in row] for row in vectors]


class CharNgramHashEmbedder(BaseEmbedder):
    """Embedder ligero y determinista de 384 dimensiones (n-gramas + palabras).

    Combina palabras completas (con mayor peso) y trigramas/cuatrigramas de
    caracteres proyectados sobre un espacio de 384 dimensiones mediante
    hashing con signo (feature hashing) y normalización L2.

    Es especialmente útil para:
    - Pruebas unitarias y CI ultra rápidas sin dependencias pesadas.
    - Entornos con poca RAM donde solo se quiere probar la arquitectura.
    """

    def __init__(self, dimension: int = 384) -> None:
        self.dimension = dimension
        self.model_name = f"char-ngram-hash-{dimension}"

    def _add_feature(self, vector: np.ndarray, feature: str, weight: float) -> None:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "little") % self.dimension
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vector[bucket] += sign * weight

    def embed(self, text: str) -> list[float]:
        vec = np.zeros(self.dimension, dtype=np.float64)
        cleaned = re.sub(r"\s+", " ", text.strip().lower())
        if not cleaned:
            return [0.0] * self.dimension

        # 1. Palabras completas (peso alto para captar coincidencias léxicas)
        words = cleaned.split()
        for word in words:
            self._add_feature(vec, f"w:{word}", weight=2.5)
            # Prefijos y raíces de 4-6 letras ayudan a emparejar variantes
            if len(word) >= 5:
                self._add_feature(vec, f"p:{word[:5]}", weight=1.5)

        # 2. N-gramas de caracteres (capturan similitud morfológica y erratas)
        padded = f" {cleaned} "
        for n in (3, 4):
            for i in range(max(0, len(padded) - n + 1)):
                ngram = padded[i : i + n]
                self._add_feature(vec, f"c{n}:{ngram}", weight=1.0)

        norm = float(np.linalg.norm(vec))
        if norm > 0.0:
            vec /= norm
        return [float(x) for x in vec]


def format_pgvector(vector: list[float]) -> str:
    """Convierte un vector Python en el literal que espera pgvector: `[0.12,-0.04,...]`."""
    return "[" + ",".join(f"{v:.6f}" for v in vector) + "]"


def build_embedder(
    backend: str = "auto",
    model_name: str = "paraphrase-multilingual-MiniLM-L12-v2",
) -> BaseEmbedder:
    """Construye el embedder adecuado según el modo solicitado.

    Args:
        backend: `"sentence-transformers"`, `"char-hash"` o `"auto"`.
            En modo `"auto"` intenta usar `sentence-transformers` y, si no está
            instalado en el entorno actual, recurre limpiamente a `char-hash`.
    """
    choice = backend.strip().lower()
    if choice == "char-hash":
        return CharNgramHashEmbedder()
    if choice == "sentence-transformers":
        return SentenceTransformerEmbedder(model_name=model_name)
    if choice == "auto":
        try:
            import sentence_transformers  # noqa: F401

            return SentenceTransformerEmbedder(model_name=model_name)
        except ImportError:
            return CharNgramHashEmbedder()

    raise ValueError(
        f"Backend de embeddings desconocido: '{backend}'. "
        "Opciones válidas: auto, sentence-transformers, char-hash."
    )
