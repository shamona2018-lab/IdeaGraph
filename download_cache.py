"""Keep download-button payloads identical across Streamlit reruns.

Several exports (HTML, Markdown, ZIP, Word, PDF) stamp the current time into
the file. Rebuilding them on every rerun gives new bytes, so Streamlit stores a
new media file and drops the old one while the browser may still point at it.
The browser then shows "Download Button source error - 404".

Building each export once per result and reusing the bytes keeps the media
file the same, so the link the browser holds stays valid.
"""
from __future__ import annotations

import hashlib
from typing import Any, Callable, MutableMapping

_STORE_KEY = "_download_cache"


def fingerprint(*parts: Any) -> str:
    """Short stable id for a result (pass the result JSON plus any options)."""
    h = hashlib.sha1()
    for p in parts:
        h.update(str(p).encode("utf-8", "replace"))
        h.update(b"\x00")
    return h.hexdigest()[:16]


def cached(state: MutableMapping, fp: str, kind: str, build: Callable[[], Any]) -> Any:
    """Return the export ``kind`` for result ``fp``, building it only once.

    Only the current result's exports are kept, so memory stays small. A
    builder that raises is not cached, so it is retried on the next rerun.
    """
    store = state.get(_STORE_KEY)
    if not isinstance(store, dict) or store.get("fp") != fp:
        store = {"fp": fp, "items": {}}
        state[_STORE_KEY] = store
    items = store["items"]
    if kind not in items:
        items[kind] = build()
    return items[kind]
