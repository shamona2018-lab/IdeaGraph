"""B3 blank search: search the parent title without the words that left.

If the parent does not come back, the label is Cannot tell. If fewer than 4
content words remain, Cannot tell with "title too short for the blank search".
No words from the abstract are added.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from novelty_check import sources, text

MIN_WORDS = 4
TOP = 20


def blank_search(parent: Dict[str, Any], left: List[str], before: Optional[str] = None,
                 search: Callable[..., Dict[str, Any]] = sources.search) -> Dict[str, Any]:
    """{"passed": bool, "reason": str, "query": str}."""
    q = text.without(parent.get("title", ""), left)
    if text.n_content(q) < MIN_WORDS:
        return {"passed": False, "reason": "title too short for the blank search", "query": q}
    res = search(q, TOP, before=before)
    if res["status"] != "ok":
        return {"passed": False, "reason": "blank search failed", "query": q}
    if any(w["id"] == parent.get("id") for w in res["works"]):
        return {"passed": True, "reason": "", "query": q}
    return {"passed": False, "reason": "blank search did not bring back the parent", "query": q}
