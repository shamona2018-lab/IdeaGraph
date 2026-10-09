"""
tools/openalex.py — Thin, polite wrapper around the OpenAlex works API.

OpenAlex (api.openalex.org) is free, needs no key, and indexes ~250M
scholarly works across every discipline — far broader than arXiv (CS /
physics preprints) or Semantic Scholar's keyword search. It is the
natural third source for a prior-art check: a biology or economics idea
that arXiv has never seen will usually have neighbours here.

Politeness:
  - OpenAlex asks for a `mailto` to join the "polite pool" (faster, more
    reliable). Set OPENALEX_MAILTO in .env; without it we still work but
    stay in the anonymous pool.
  - Hard concurrency cap: 1 in-flight request
  - 0.2 s inter-request gap (their published limit is 10 req/s)
  - On 429/503: single 5 s wait then give up — never loop forever
  - On network error: 1 retry only

Abstracts: OpenAlex returns abstracts as an *inverted index* (word →
positions) for licensing reasons. `reconstruct_abstract` turns that back
into prose so the embedder has real text to work with.

All public functions return lists of normalised dicts with keys:
  id, title, abstract, year, authors, venue, cited_by_count, doi, url, type

Public API:
    search_works(query, limit=20, since_year=None) → List[dict]
    reconstruct_abstract(inverted_index) → str
    clear_cache() → None
    last_error() → dict | None
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, List, Optional

import requests


_BASE = "https://api.openalex.org/works"
_TIMEOUT = int(os.getenv("OPENALEX_HTTP_TIMEOUT", "20"))
_USER_AGENT = "IdeaGraph/1.0 (research-ideation pipeline)"

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": _USER_AGENT})

_API_SEMAPHORE = threading.Semaphore(1)
_RATE_LOCK = threading.Lock()
_LAST_REQUEST_TIME: float = 0.0
_MIN_GAP = 0.2

_CACHE: "OrderedDict[str, Any]" = OrderedDict()
_CACHE_MAX = 512
_CACHE_LOCK = threading.RLock()

_LAST_ERROR_LOCK = threading.Lock()
_LAST_ERROR: Optional[Dict[str, Any]] = None

# Only pull the fields we use — keeps responses small and fast.
_SELECT = ",".join([
    "id", "doi", "title", "display_name", "publication_year", "type",
    "cited_by_count", "authorships", "primary_location",
    "abstract_inverted_index", "ids",
])


def _mailto() -> str:
    return (os.getenv("OPENALEX_MAILTO") or "").strip()


def _cache_key(query: str, **params: Any) -> str:
    raw = query + "\x00" + json.dumps(params, sort_keys=True)
    return hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def last_error() -> Optional[Dict[str, Any]]:
    with _LAST_ERROR_LOCK:
        return dict(_LAST_ERROR) if _LAST_ERROR else None


def _set_last_error(kind: str, status_code: Optional[int], message: str) -> None:
    global _LAST_ERROR
    with _LAST_ERROR_LOCK:
        _LAST_ERROR = {"kind": kind, "status_code": status_code, "message": message}


def _clear_last_error() -> None:
    global _LAST_ERROR
    with _LAST_ERROR_LOCK:
        _LAST_ERROR = None


def _wait_for_slot() -> None:
    global _LAST_REQUEST_TIME
    with _RATE_LOCK:
        elapsed = time.time() - _LAST_REQUEST_TIME
        if elapsed < _MIN_GAP:
            time.sleep(_MIN_GAP - elapsed)
        _LAST_REQUEST_TIME = time.time()


def _http_get(params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """GET /works with the rate gate. Returns parsed JSON or None, recording
    the failure reason via `_set_last_error`. Never raises."""
    with _API_SEMAPHORE:
        _wait_for_slot()
        for attempt in range(2):
            try:
                r = _SESSION.get(_BASE, params=params, timeout=_TIMEOUT)
            except requests.Timeout:
                if attempt == 0:
                    time.sleep(2)
                    continue
                _set_last_error("timeout", None,
                                f"OpenAlex took longer than {_TIMEOUT}s to respond.")
                return None
            except Exception as e:
                if attempt == 0:
                    time.sleep(2)
                    continue
                _set_last_error("network", None,
                                f"network error: {type(e).__name__}: {str(e)[:200]}")
                return None
            if r.status_code == 200:
                try:
                    data = r.json()
                except Exception as e:
                    _set_last_error("parse", 200, f"OpenAlex returned non-JSON: {e}")
                    return None
                _clear_last_error()
                return data
            if r.status_code in (429, 503):
                if attempt == 0:
                    time.sleep(5)
                    continue
                _set_last_error("rate_limited", r.status_code,
                                "OpenAlex rate-limit hit. Set OPENALEX_MAILTO in .env "
                                "to join the polite pool, or wait a minute.")
                return None
            _set_last_error("http", r.status_code,
                            f"OpenAlex returned HTTP {r.status_code}")
            return None
    return None


def reconstruct_abstract(inverted_index: Optional[Dict[str, List[int]]]) -> str:
    """Turn OpenAlex's {word: [positions]} abstract back into prose.
    Returns "" for None / empty / malformed input."""
    if not inverted_index or not isinstance(inverted_index, dict):
        return ""
    positions: List[tuple] = []
    for word, idxs in inverted_index.items():
        if not isinstance(idxs, (list, tuple)):
            continue
        for p in idxs:
            try:
                positions.append((int(p), str(word)))
            except (TypeError, ValueError):
                continue
    if not positions:
        return ""
    positions.sort(key=lambda t: t[0])
    return " ".join(w for _, w in positions).strip()


def _normalise(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Flatten one OpenAlex work into the keys the prior-art module uses."""
    authors: List[str] = []
    for a in (raw.get("authorships") or [])[:8]:
        name = ((a or {}).get("author") or {}).get("display_name")
        if name:
            authors.append(str(name))

    venue = ""
    loc = raw.get("primary_location") or {}
    src = loc.get("source") or {}
    if isinstance(src, dict):
        venue = str(src.get("display_name") or "")

    doi = str(raw.get("doi") or "")
    if doi.startswith("https://doi.org/"):
        doi = doi[len("https://doi.org/"):]

    oa_id = str(raw.get("id") or "")
    url = ""
    if doi:
        url = f"https://doi.org/{doi}"
    elif isinstance(loc.get("landing_page_url"), str) and loc.get("landing_page_url"):
        url = loc["landing_page_url"]
    elif oa_id:
        url = oa_id  # OpenAlex ids are themselves resolvable URLs

    return {
        "id": oa_id,
        "title": str(raw.get("display_name") or raw.get("title") or ""),
        "abstract": reconstruct_abstract(raw.get("abstract_inverted_index")),
        "year": raw.get("publication_year") or 0,
        "authors": authors,
        "venue": venue,
        "cited_by_count": int(raw.get("cited_by_count") or 0),
        "doi": doi,
        "url": url,
        "type": str(raw.get("type") or ""),
    }


def search_works(
    query: str,
    limit: int = 20,
    since_year: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Relevance-ranked full-text search over OpenAlex works.

    Returns up to `limit` normalised dicts; [] on any failure (see
    `last_error()` for why). Results are LRU-cached in memory.
    """
    if not query or not query.strip():
        _clear_last_error()
        return []
    limit = max(1, min(50, int(limit)))
    params: Dict[str, Any] = {
        "search": query.strip(),
        "per-page": limit,
        "select": _SELECT,
    }
    if since_year:
        params["filter"] = f"from_publication_date:{int(since_year)}-01-01"
    mailto = _mailto()
    if mailto:
        params["mailto"] = mailto

    key = _cache_key(query, limit=limit, since_year=since_year or 0)
    with _CACHE_LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            cached = [dict(p) for p in _CACHE[key]]
            hit = True
        else:
            hit = False
    if hit:
        # A served query must not inherit another query's failure.
        _clear_last_error()
        return cached

    data = _http_get(params)
    if not data:
        return []
    out: List[Dict[str, Any]] = []
    for item in data.get("results", []) or []:
        try:
            p = _normalise(item)
        except Exception:
            continue
        if p["title"]:
            out.append(p)

    with _CACHE_LOCK:
        _CACHE[key] = out
        _CACHE.move_to_end(key)
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
    return [dict(p) for p in out]
