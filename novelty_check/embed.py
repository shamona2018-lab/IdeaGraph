"""Sentence model for ranking titles (BAAI/bge-small-en-v1.5 by default).

IDEAGRAPH_NC_EMBED picks another model (e.g. a multilingual one). Tests call
set_embedder() with a stand-in. Vectors are normalised, so cosine = dot.
"""
from __future__ import annotations

import os
import threading
from typing import Callable, Dict, List, Optional, Sequence

DEFAULT = "BAAI/bge-small-en-v1.5"
_MODEL = None
_LOCK = threading.Lock()
_CACHE: Dict[str, List[float]] = {}
Embedder = Callable[[Sequence[str]], List[List[float]]]
_custom: Optional[Embedder] = None


def name() -> str:
    return (os.getenv("IDEAGRAPH_NC_EMBED") or DEFAULT).strip()


def set_embedder(fn: Optional[Embedder]) -> None:
    global _custom
    _custom = fn
    _CACHE.clear()


def _encode(texts: Sequence[str]) -> List[List[float]]:
    global _MODEL
    if _custom is not None:
        return [list(map(float, v)) for v in _custom(texts)]
    with _LOCK:
        if _MODEL is None:
            os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
            from sentence_transformers import SentenceTransformer
            _MODEL = SentenceTransformer(name())
    return [list(map(float, v)) for v in _MODEL.encode(list(texts), normalize_embeddings=True, batch_size=64)]


def vectors(texts: Sequence[str]) -> List[List[float]]:
    todo = [t for t in dict.fromkeys(texts) if t not in _CACHE]
    if todo:
        for t, v in zip(todo, _encode(todo)):
            _CACHE[t] = v
    return [_CACHE[t] for t in texts]


def cos(a: Sequence[float], b: Sequence[float]) -> float:
    return float(sum(x * y for x, y in zip(a, b)))


def scores(query: str, titles: Sequence[str]) -> List[float]:
    if not titles:
        return []
    q, *rest = vectors([query] + list(titles))
    return [cos(q, v) for v in rest]
