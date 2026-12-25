"""
tools/semantic_scholar.py - Thin wrapper around the Semantic Scholar API.

All public functions return lists of paper dicts with keys:
  paperId, title, abstract, year, citationCount

Rate-limit strategy (no API key = 1 req/s public limit):
  - Hard concurrency cap: 1 concurrent request (semaphore)
  - 1.2 s inter-request gap (rate-limit lock)
  - On 429: single short wait (5 s) then give up — never loop forever
  - On network error: 1 retry only
"""

from __future__ import annotations
import threading
import time
import hashlib
import json
from collections import OrderedDict
from typing import Any, Dict, List, Optional

import os
import requests

from tools import circuit_breaker as _cb


_BASE = "https://api.semanticscholar.org/graph/v1"
_FIELDS = "paperId,title,abstract,year,citationCount"
# (connect, read): fail fast when the host is unreachable.
_CONNECT_TIMEOUT = float(os.getenv("S2_CONNECT_TIMEOUT", "5"))
_READ_TIMEOUT = float(os.getenv("S2_HTTP_TIMEOUT", "15"))
_TIMEOUT = (_CONNECT_TIMEOUT, _READ_TIMEOUT)

# Why the calling thread's last request returned nothing (thread-local so
# concurrent prior-art threads never read each other's reason).
_LAST_ERROR_TLS = threading.local()
_BREAKER = _cb.get("semantic_scholar", label="Semantic Scholar")


def last_error() -> Optional[Dict[str, Any]]:
    """{kind, status_code, message} for the calling thread's most recent
    failed request, or None. kind: rate_limited | network | timeout |
    http | parse | circuit_open."""
    le = getattr(_LAST_ERROR_TLS, "value", None)
    return dict(le) if le else None


def _set_last_error(kind: str, status_code: Optional[int], message: str) -> None:
    _LAST_ERROR_TLS.value = {"kind": kind, "status_code": status_code, "message": message}


def _clear_last_error() -> None:
    _LAST_ERROR_TLS.value = None

# Persistent HTTP session — reuses TCP connections (keep-alive) and
# pools connections to semanticscholar.org, avoiding per-request DNS
# lookups and TLS handshakes.  Previously each call went through
# requests.get() which creates a throwaway session.
_SESSION = requests.Session()

# Concurrency limit: 1 without API key (public ~1 req/s), 3 with key.
# Initialised properly at module load; no runtime _value mutation.
_HAS_API_KEY = bool(os.getenv("SEMANTIC_SCHOLAR_API_KEY", ""))
_API_SEMAPHORE = threading.Semaphore(3 if _HAS_API_KEY else 1)
# Enforces minimum gap between requests to avoid 429
_RATE_LOCK = threading.Lock()
_LAST_REQUEST_TIME: float = 0.0
_MIN_GAP = 0.5 if _HAS_API_KEY else 1.2  # seconds between requests

# After a 429 that survived its retry, every call answers "rate-limited" at
# once for this long instead of queueing behind the semaphore and sleeping
# again. Without it one swarm run, with dozens of searches, spent minutes
# here: each search waited 5-7 s for an answer that was always a 429.
_RL_COOLDOWN_S = float(os.getenv("SEMANTIC_SCHOLAR_RL_COOLDOWN_S", "60") or 60)
_RL_UNTIL: float = 0.0


def _rate_limited_now() -> bool:
    return time.time() < _RL_UNTIL

# ── Response cache (true LRU via OrderedDict) ────────────────────────────────
# Previously a plain dict — evicted FIFO (insertion order) instead of LRU,
# so frequently-accessed entries got evicted just like stale ones. Now uses
# OrderedDict.move_to_end() on cache hits and popitem(last=False) on eviction.
_CACHE: OrderedDict[str, Any] = OrderedDict()
_CACHE_MAX = 512
_CACHE_LOCK = threading.RLock()


def _cache_key(url: str, params: Dict[str, Any]) -> str:
    raw = url + "\x00" + json.dumps(params, sort_keys=True)
    return hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()


def clear_cache() -> None:
    """Clear the Semantic Scholar response cache (and the rate-limit pause)
    between pipeline runs."""
    global _RL_UNTIL
    with _CACHE_LOCK:
        _CACHE.clear()
    _RL_UNTIL = 0.0


def _get(url: str, params: Dict[str, Any], api_key: str) -> Optional[Dict]:
    """
    GET helper with cache + rate-limit throttle + circuit breaker.
    - Returns cached result instantly (no network).
    - Enforces 1.2 s between requests to stay under public rate limit.
    - On 429: waits 5 s and retries ONCE, then gives up.
    - On network error: retries ONCE after 3 s (skipped when the previous
      call already failed — the source is probably down).
    - While the breaker is open, returns None immediately.
    Every None return records why via `last_error()` (same thread).
    """
    global _LAST_REQUEST_TIME, _RL_UNTIL
    _clear_last_error()

    ck = _cache_key(url, params)
    with _CACHE_LOCK:
        if ck in _CACHE:
            _CACHE.move_to_end(ck)  # mark as recently used (LRU)
            return _CACHE[ck]

    def _rate_limited() -> None:
        _set_last_error("rate_limited", 429,
                        "Semantic Scholar rate-limit hit. Set "
                        "SEMANTIC_SCHOLAR_API_KEY in .env or wait a minute.")

    if _rate_limited_now():
        _rate_limited()
        return None

    if not _BREAKER.allow():
        _set_last_error("circuit_open", None, _BREAKER.skip_message())
        return None

    headers = {}
    if api_key:
        headers["x-api-key"] = api_key

    attempts = 1 if _BREAKER.has_recent_failure() else 2
    with _API_SEMAPHORE:
        if _rate_limited_now():      # set while this call waited its turn
            _rate_limited()
            return None
        # Enforce minimum inter-request gap
        with _RATE_LOCK:
            now = time.time()
            gap = _MIN_GAP - (now - _LAST_REQUEST_TIME)
            if gap > 0:
                time.sleep(gap)
            _LAST_REQUEST_TIME = time.time()

        for attempt in range(attempts):
            last = attempt == attempts - 1
            try:
                resp = _SESSION.get(url, params=params, headers=headers, timeout=_TIMEOUT)
            except requests.Timeout:
                if not last:
                    time.sleep(3)
                    continue
                _set_last_error("timeout", None,
                                f"Semantic Scholar took longer than {_READ_TIMEOUT:g}s to respond.")
                _BREAKER.record_failure("timeout")
                return None
            except requests.RequestException as e:
                if not last:
                    time.sleep(3)
                    continue
                _set_last_error("network", None,
                                f"network error: {type(e).__name__}: {str(e)[:200]}")
                _BREAKER.record_failure(f"network error: {type(e).__name__}")
                return None
            status = resp.status_code
            if status >= 500:
                _BREAKER.record_failure(f"HTTP {status}")
            else:
                _BREAKER.record_success()  # host reachable
            if status == 200:
                try:
                    data = resp.json()
                except Exception as e:
                    _set_last_error("parse", 200,
                                    f"Semantic Scholar returned non-JSON: {type(e).__name__}")
                    return None
                with _CACHE_LOCK:
                    if len(_CACHE) >= _CACHE_MAX:
                        _CACHE.popitem(last=False)  # evict LRU (oldest access)
                    _CACHE[ck] = data
                return data
            if status == 429:
                if not last:
                    time.sleep(5)  # wait 5 s then try once more
                    continue
                _RL_UNTIL = time.time() + _RL_COOLDOWN_S
                _rate_limited()
                return None
            _set_last_error("http", status, f"Semantic Scholar returned HTTP {status}")
            return None

    _set_last_error("network", None, "Semantic Scholar unreachable")
    return None


def _normalise(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Ensure all expected keys exist with safe default values."""
    return {
        "paperId": raw.get("paperId") or "",
        "title": raw.get("title") or "",
        "abstract": raw.get("abstract") or "",
        "year": raw.get("year") or 0,
        "citationCount": raw.get("citationCount") or 0,
    }


def search_papers(query: str, limit: int = 20, api_key: str = "") -> List[Dict[str, Any]]:
    """
    Full-text search for papers matching *query*.
    Returns up to *limit* normalised paper dicts.
    """
    url = f"{_BASE}/paper/search"
    params = {"query": query, "limit": min(limit, 100), "fields": _FIELDS}
    data = _get(url, params, api_key)
    if not data:
        return []
    papers = []
    for item in data.get("data", []):
        p = _normalise(item)
        if p["paperId"]:
            papers.append(p)
    return papers


def get_citations(paper_id: str, limit: int = 10, api_key: str = "") -> List[Dict[str, Any]]:
    """
    Papers that *cite* the given paper (forward references).
    Returns up to *limit* normalised paper dicts.
    """
    url = f"{_BASE}/paper/{paper_id}/citations"
    params = {"limit": min(limit, 100), "fields": _FIELDS}
    data = _get(url, params, api_key)
    if not data:
        return []
    papers = []
    for item in data.get("data", []):
        citing = item.get("citingPaper") or {}
        p = _normalise(citing)
        if p["paperId"] and p["paperId"] != paper_id:
            papers.append(p)
    return papers


def get_references(paper_id: str, limit: int = 10, api_key: str = "") -> List[Dict[str, Any]]:
    """
    Papers *referenced by* the given paper (backward references).
    Returns up to *limit* normalised paper dicts.
    """
    url = f"{_BASE}/paper/{paper_id}/references"
    params = {"limit": min(limit, 100), "fields": _FIELDS}
    data = _get(url, params, api_key)
    if not data:
        return []
    papers = []
    for item in data.get("data", []):
        ref = item.get("citedPaper") or {}
        p = _normalise(ref)
        if p["paperId"] and p["paperId"] != paper_id:
            papers.append(p)
    return papers


# ── Rich search (prior-art report) ───────────────────────────────────────────
# The default `search_papers` keeps its narrow field list because the
# Bayesian-Surprise and corpus-novelty callers only need title/abstract
# counts. The prior-art report needs clickable links, authors and venue,
# so it asks for a wider field set via this separate entry point.

_RICH_FIELDS = (
    "paperId,title,abstract,year,citationCount,authors,venue,"
    "externalIds,url,openAccessPdf"
)


def _normalise_rich(raw: Dict[str, Any]) -> Dict[str, Any]:
    base = _normalise(raw)
    ext = raw.get("externalIds") or {}
    doi = str(ext.get("DOI") or "")
    arxiv_id = str(ext.get("ArXiv") or "")
    url = str(raw.get("url") or "")
    if doi:
        url = f"https://doi.org/{doi}"
    elif arxiv_id:
        url = f"https://arxiv.org/abs/{arxiv_id}"
    elif not url and base["paperId"]:
        url = f"https://www.semanticscholar.org/paper/{base['paperId']}"
    base.update({
        "authors": [
            str(a.get("name")) for a in (raw.get("authors") or [])[:9]     # one more than is kept: shows a cut list
            if isinstance(a, dict) and a.get("name")
        ],
        "venue": str(raw.get("venue") or ""),
        "doi": doi,
        "arxiv_id": arxiv_id,
        "url": url,
    })
    return base


def search_papers_rich(
    query: str, limit: int = 20, api_key: str = "",
) -> List[Dict[str, Any]]:
    """Like `search_papers` but with authors, venue, DOI / arXiv ids and a
    resolvable `url` on each hit. Used by the prior-art report."""
    url = f"{_BASE}/paper/search"
    params = {"query": query, "limit": min(limit, 100), "fields": _RICH_FIELDS}
    data = _get(url, params, api_key)
    if not data:
        return []
    papers = []
    for item in data.get("data", []):
        p = _normalise_rich(item)
        if p["paperId"]:
            papers.append(p)
    return papers
