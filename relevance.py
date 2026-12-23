"""Relevance by meaning: how close a text is to a topic, from a small local
sentence-embedding model. No text leaves the machine.

The gap flow asks `similarities(topic, texts)`. It answers with one cosine
per text, or None when no model is ready, and the caller then keeps its
word-counting rules. A request never loads a model: `warm()` does that once,
on a background thread, and until it has finished every call answers None.

Two backends, tried in this order:
  1. ONNX (`onnxruntime` + `tokenizers`) from the folder named by
     IDEAGRAPH_EMBED_ONNX_DIR (it must hold model.onnx and tokenizer.json).
     Light: about 0.2 s to load and 160 MB.
  2. The app's own sentence-transformers model (semantic_novelty.get_embedder).

IDEAGRAPH_RELEVANCE=off turns the whole thing off.
"""
from __future__ import annotations

import hashlib
import os
import threading
import time
from collections import OrderedDict
from typing import Any, Callable, List, Optional, Sequence

MAX_WORDS = 110               # a text is cut to this many words before it is embedded
MAX_TEXTS = 96                # per call; more than this and the caller keeps its word rules
LOCK_WAIT_S = 0.6             # a call that cannot get the model in this time answers None
RETRY_S = 600.0               # a failed load is tried again after this long
_CACHE_MAX = 6000

_backend: Optional[Callable[[List[str]], Any]] = None
_backend_name = ""
_state_lock = threading.Lock()
_encode_lock = threading.Lock()
_warming = False
_failed_at = 0.0
_cache: "OrderedDict[str, Any]" = OrderedDict()
_cache_lock = threading.Lock()


def enabled() -> bool:
    return str(os.getenv("IDEAGRAPH_RELEVANCE", "on")).strip().lower() not in ("off", "0", "false", "no")


def ready() -> bool:
    return _backend is not None and enabled()


def mode() -> str:
    """"meaning" when a model is ready, else "words"."""
    return "meaning" if ready() else "words"


def backend_name() -> str:
    return _backend_name if ready() else ""


def _set_backend(fn: Optional[Callable[[List[str]], Any]], name: str = "test") -> None:
    """Install (or with None, remove) an embedder: `fn(texts)` returns one
    unit-length vector per text. For tests and for callers with their own model."""
    global _backend, _backend_name
    with _state_lock:
        _backend, _backend_name = fn, (name if fn else "")
    with _cache_lock:
        _cache.clear()


def _load_onnx() -> Optional[Callable[[List[str]], Any]]:
    folder = str(os.getenv("IDEAGRAPH_EMBED_ONNX_DIR", "")).strip()
    if not folder or not os.path.isfile(os.path.join(folder, "model.onnx")) \
            or not os.path.isfile(os.path.join(folder, "tokenizer.json")):
        return None
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(os.path.join(folder, "tokenizer.json"))
    tok.enable_truncation(192)
    tok.enable_padding()
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = max(1, min(4, int(os.getenv("IDEAGRAPH_EMBED_THREADS", "2") or 2)))
    opts.inter_op_num_threads = 1
    sess = ort.InferenceSession(os.path.join(folder, "model.onnx"), sess_options=opts,
                                providers=["CPUExecutionProvider"])
    names = {i.name for i in sess.get_inputs()}

    def encode(texts: List[str]) -> Any:
        out = []
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))      # like lengths together: less padding
        for at in range(0, len(order), 16):
            idx = order[at:at + 16]
            enc = tok.encode_batch([texts[i] for i in idx])
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in names:
                feed["token_type_ids"] = np.zeros_like(ids)
            hidden = sess.run(None, feed)[0]
            vec = (hidden * mask[..., None]).sum(1) / np.maximum(mask.sum(1, keepdims=True), 1)
            vec = vec / np.maximum(np.linalg.norm(vec, axis=1, keepdims=True), 1e-9)
            out.extend(zip(idx, vec))
        out.sort(key=lambda x: x[0])
        return [v for _, v in out]

    encode(["warm up"])
    return encode


def _load_st() -> Optional[Callable[[List[str]], Any]]:
    import semantic_novelty
    model = semantic_novelty.get_embedder()
    if model is None:
        return None

    def encode(texts: List[str]) -> Any:
        return list(model.encode(list(texts), normalize_embeddings=True, show_progress_bar=False))

    encode(["warm up"])
    return encode


def _warm_now() -> bool:
    global _backend, _backend_name, _warming, _failed_at
    try:
        for name, loader in (("onnx", _load_onnx), ("sentence-transformers", _load_st)):
            try:
                fn = loader()
            except Exception:  # noqa: BLE001 - a missing library or model: try the next one
                fn = None
            if fn is not None:
                with _state_lock:
                    _backend, _backend_name = fn, name
                return True
        _failed_at = time.monotonic()
        return False
    finally:
        _warming = False


def warm(wait_s: float = 0.0) -> bool:
    """Load the model once, on a background thread; safe to call on every
    page view. With `wait_s`, wait up to that long for it. True when ready."""
    global _warming
    if not enabled():
        return False
    if _backend is not None:
        return True
    if str(os.getenv("IDEAGRAPH_RELEVANCE_WARM", "1")).strip().lower() in ("0", "off", "false", "no"):
        return False                      # tests: never load a model by itself
    with _state_lock:
        start = not _warming and (not _failed_at or time.monotonic() - _failed_at > RETRY_S)
        if start:
            _warming = True
    if start:
        threading.Thread(target=_warm_now, name="relevance-warm", daemon=True).start()
    end = time.monotonic() + max(0.0, wait_s)
    while wait_s and _backend is None and _warming and time.monotonic() < end:
        time.sleep(0.05)
    return _backend is not None


def _clip(text: str) -> str:
    return " ".join(str(text or "").split()[:MAX_WORDS])


def vectors(texts: Sequence[str]) -> Optional[List[Any]]:
    """One unit vector per text, or None when no model is ready, the batch
    is too large, or the model is busy for longer than LOCK_WAIT_S."""
    fn = _backend
    if fn is None or not enabled() or len(texts) > MAX_TEXTS:
        return None
    clipped = [_clip(t) for t in texts]
    keys = [hashlib.sha1(t.encode("utf-8", "ignore")).hexdigest() for t in clipped]
    with _cache_lock:
        have = {k: _cache[k] for k in keys if k in _cache}
    todo = [(k, t) for k, t in dict(zip(keys, clipped)).items() if k not in have]
    if todo:
        if not _encode_lock.acquire(timeout=LOCK_WAIT_S):
            return None
        try:
            made = fn([t for _, t in todo])
        except Exception:  # noqa: BLE001 - the model failed: the caller keeps its word rules
            return None
        finally:
            _encode_lock.release()
        with _cache_lock:
            for (k, _), v in zip(todo, made):
                _cache[k] = have[k] = v
            while len(_cache) > _CACHE_MAX:
                _cache.popitem(last=False)
    return [have[k] for k in keys]


def similarities(topic: str, texts: Sequence[str]) -> Optional[List[float]]:
    """Cosine of each text with the topic (about 0..1), or None (see vectors)."""
    if not texts:
        return [] if ready() else None
    vs = vectors([topic] + list(texts))
    if vs is None:
        return None
    t = vs[0]
    return [float(sum(a * b for a, b in zip(t, v))) if not hasattr(v, "dot") else float(v.dot(t)) for v in vs[1:]]
