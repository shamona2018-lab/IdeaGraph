"""
tools/crossref.py — thin, polite wrapper around the Crossref works API.

Crossref (api.crossref.org) is free, needs no key, and covers journal and
conference papers by DOI, including many that arXiv never sees (medicine,
social science, engineering). Clients that send a contact address in the
User-Agent or `mailto` join the "polite pool"; set CROSSREF_MAILTO (or
OPENALEX_MAILTO, which is reused) in .env to do that.

Same contract as tools/openalex.py: functions never raise, return [] on any
failure, record why in a thread-local `last_error()`, and skip the network
while the per-source circuit breaker is open.

Public API:
    search_works(query, limit=10, since_year=None) → List[dict]
        dict keys: id, doi, title, abstract, year, authors, venue,
                   cited_by_count, url, type
    clear_cache() → None
    last_error() → dict | None
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, List, Optional

import requests

from tools import circuit_breaker as _cb


_BASE = "https://api.crossref.org/works"
_CONNECT_TIMEOUT = float(os.getenv("CROSSREF_CONNECT_TIMEOUT", "5"))
_READ_TIMEOUT = float(os.getenv("CROSSREF_HTTP_TIMEOUT", "20"))
_TIMEOUT = (_CONNECT_TIMEOUT, _READ_TIMEOUT)

_SESSION = requests.Session()

_API_SEMAPHORE = threading.Semaphore(1)
_RATE_LOCK = threading.Lock()
_LAST_REQUEST_TIME: float = 0.0
_MIN_GAP = 0.2   # kept for callers that read it; pacing uses min_gap()


def min_gap() -> float:
    """Seconds between Crossref requests. Crossref's limits since July 2026:
    1 request/s on the public pool, 3/s with a contact address (polite
    pool). The old fixed 0.2 s (5/s) drew 429s under any real load."""
    return 0.34 if _mailto() else 1.0


_CACHE: "OrderedDict[str, Any]" = OrderedDict()
_CACHE_MAX = 512
_CACHE_LOCK = threading.RLock()

_LAST_ERROR_TLS = threading.local()
_BREAKER = _cb.get("crossref", label="Crossref")

# Only the fields we read. Crossref ignores unknown select fields with a 400,
# so keep this list to documented element names.
_SELECT = "DOI,title,author,issued,container-title,abstract,URL,is-referenced-by-count,type"


def _mailto() -> str:
    return (os.getenv("CROSSREF_MAILTO") or os.getenv("OPENALEX_MAILTO") or "").strip()


def _user_agent() -> str:
    m = _mailto()
    return "IdeaGraph/1.0 (research-ideation pipeline" + (f"; mailto:{m}" if m else "") + ")"


def _cache_key(query: str, **params: Any) -> str:
    raw = query + "\x00" + json.dumps(params, sort_keys=True)
    return hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def last_error() -> Optional[Dict[str, Any]]:
    le = getattr(_LAST_ERROR_TLS, "value", None)
    return dict(le) if le else None


def _set_last_error(kind: str, status_code: Optional[int], message: str) -> None:
    _LAST_ERROR_TLS.value = {"kind": kind, "status_code": status_code, "message": message}


def _clear_last_error() -> None:
    _LAST_ERROR_TLS.value = None


def _wait_for_slot() -> None:
    global _LAST_REQUEST_TIME
    with _RATE_LOCK:
        elapsed = time.time() - _LAST_REQUEST_TIME
        gap = min_gap()
        if elapsed < gap:
            time.sleep(gap - elapsed)
        _LAST_REQUEST_TIME = time.time()


def _http_get(params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """GET /works. Parsed JSON or None (reason in last_error). Never raises."""
    if not _BREAKER.allow():
        _set_last_error("circuit_open", None, _BREAKER.skip_message())
        return None
    attempts = 1 if _BREAKER.has_recent_failure() else 2
    with _API_SEMAPHORE:
        _wait_for_slot()
        for attempt in range(attempts):
            last = attempt == attempts - 1
            try:
                r = _SESSION.get(_BASE, params=params, timeout=_TIMEOUT,
                                 headers={"User-Agent": _user_agent()})
            except requests.Timeout:
                if not last:
                    time.sleep(2)
                    continue
                _set_last_error("timeout", None, f"Crossref took longer than {_READ_TIMEOUT:g}s to respond.")
                _BREAKER.record_failure("timeout")
                return None
            except Exception as e:  # noqa: BLE001
                if not last:
                    time.sleep(2)
                    continue
                _set_last_error("network", None, f"network error: {type(e).__name__}: {str(e)[:200]}")
                _BREAKER.record_failure(f"network error: {type(e).__name__}")
                return None
            if r.status_code == 200:
                _BREAKER.record_success()
                try:
                    data = r.json()
                except Exception as e:  # noqa: BLE001
                    _set_last_error("parse", 200, f"Crossref returned non-JSON: {e}")
                    return None
                _clear_last_error()
                return data
            if r.status_code in (429, 503):
                if not last:
                    time.sleep(5)
                    continue
                _set_last_error("rate_limited", r.status_code,
                                "Crossref rate limit hit. Set CROSSREF_MAILTO in .env to join the polite pool.")
                if r.status_code >= 500:
                    _BREAKER.record_failure(f"HTTP {r.status_code}")
                return None
            _set_last_error("http", r.status_code, f"Crossref returned HTTP {r.status_code}")
            if r.status_code >= 500:
                _BREAKER.record_failure(f"HTTP {r.status_code}")
            else:
                _BREAKER.record_success()
            return None
    return None


_TAG = re.compile(r"<[^>]+>")


def strip_jats(text: Any) -> str:
    """Crossref abstracts are JATS XML (<jats:p>…). Plain text out."""
    t = _TAG.sub(" ", str(text or ""))
    t = t.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    return re.sub(r"\s+", " ", t).strip()


def _first(v: Any) -> str:
    if isinstance(v, list):
        return str(v[0]) if v else ""
    return str(v or "")


def _year(item: Dict[str, Any]) -> int:
    for k in ("issued", "published", "published-print", "published-online", "posted", "created"):
        parts = ((item.get(k) or {}).get("date-parts") or [[None]])
        try:
            y = parts[0][0]
            if y:
                return int(y)
        except (IndexError, TypeError, ValueError):
            continue
    return 0


def _normalise(item: Dict[str, Any]) -> Dict[str, Any]:
    authors: List[str] = []
    for a in (item.get("author") or [])[:9]:     # one more than is kept: shows a cut list
        if not isinstance(a, dict):
            continue
        name = " ".join(x for x in (a.get("given"), a.get("family")) if x) or a.get("name") or ""
        if name:
            authors.append(str(name))
    doi = str(item.get("DOI") or "").strip()
    url = f"https://doi.org/{doi}" if doi else str(item.get("URL") or "")
    venue = _first(item.get("container-title")) or str(item.get("publisher") or "")
    return {
        "id": doi,
        "doi": doi,
        "title": re.sub(r"\s+", " ", _first(item.get("title"))).strip(),
        "abstract": strip_jats(item.get("abstract")),
        "year": _year(item),
        "authors": authors,
        "venue": venue,
        "cited_by_count": int(item.get("is-referenced-by-count") or 0),
        "url": url,
        "type": str(item.get("type") or ""),
    }


def parse_response(data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Normalised works from a /works response body (titled ones only)."""
    out: List[Dict[str, Any]] = []
    for item in ((data or {}).get("message") or {}).get("items") or []:
        try:
            p = _normalise(item)
        except Exception:  # noqa: BLE001
            continue
        if p["title"]:
            out.append(p)
    return out


def search_works(query: str, limit: int = 10, since_year: Optional[int] = None) -> List[Dict[str, Any]]:
    """Relevance-ranked bibliographic search. [] on any failure."""
    _clear_last_error()
    if not query or not query.strip():
        return []
    limit = max(1, min(50, int(limit)))
    params: Dict[str, Any] = {"query.bibliographic": query.strip(), "rows": limit, "select": _SELECT}
    if since_year:
        params["filter"] = f"from-pub-date:{int(since_year)}-01-01"
    mailto = _mailto()
    if mailto:
        params["mailto"] = mailto
    key = _cache_key(query, limit=limit, since_year=since_year or 0)
    with _CACHE_LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return [dict(p) for p in _CACHE[key]]
    data = _http_get(params)
    if not data:
        return []
    out = parse_response(data)
    with _CACHE_LOCK:
        _CACHE[key] = out
        _CACHE.move_to_end(key)
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
    return [dict(p) for p in out]
