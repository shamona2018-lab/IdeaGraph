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
import re
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, List, Optional

import requests

from tools import circuit_breaker as _cb


_BASE = "https://api.openalex.org/works"
# Short connect timeout so an unreachable host fails fast; read timeout
# overridable via env.
_CONNECT_TIMEOUT = float(os.getenv("OPENALEX_CONNECT_TIMEOUT", "5"))
_READ_TIMEOUT = float(os.getenv("OPENALEX_HTTP_TIMEOUT", "20"))
_TIMEOUT = (_CONNECT_TIMEOUT, _READ_TIMEOUT)
_USER_AGENT = "IdeaGraph/1.0 (research-ideation pipeline)"

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": _USER_AGENT})

# Up to 3 requests at once (their limit is 10 a second; starts stay 0.2 s
# apart). With 1, five citing-paper lookups ran back to back for 2.1 s and
# an abandoned search held up the next user's (Round 5 speed audit).
try:
    _CONCURRENCY = max(1, min(6, int(os.getenv("OPENALEX_CONCURRENCY", "3"))))
except ValueError:
    _CONCURRENCY = 3
_API_SEMAPHORE = threading.BoundedSemaphore(_CONCURRENCY)
_RATE_LOCK = threading.Lock()
_LAST_REQUEST_TIME: float = 0.0
_MIN_GAP = 0.2

_CACHE: "OrderedDict[str, Any]" = OrderedDict()
_CACHE_MAX = 512
_CACHE_LOCK = threading.RLock()

# Thread-local: each thread reads the failure reason of its own request.
_LAST_ERROR_TLS = threading.local()

_BREAKER = _cb.get("openalex", label="OpenAlex")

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
    """Why the calling thread's most recent search returned nothing, or
    None. Thread-local, so concurrent searches never see each other's
    errors. kind: rate_limited | network | timeout | http | parse |
    circuit_open."""
    le = getattr(_LAST_ERROR_TLS, "value", None)
    return dict(le) if le else None


def _set_last_error(kind: str, status_code: Optional[int], message: str) -> None:
    _LAST_ERROR_TLS.value = {"kind": kind, "status_code": status_code, "message": message}


def _clear_last_error() -> None:
    _LAST_ERROR_TLS.value = None


def _record_http_outcome(status: int) -> None:
    """5xx counts toward the breaker; any other HTTP answer proves the host
    is reachable and closes it."""
    if status >= 500:
        _BREAKER.record_failure(f"HTTP {status}")
    else:
        _BREAKER.record_success()


def _retry_after(r: Any) -> float:
    try:
        return float((getattr(r, "headers", None) or {}).get("Retry-After") or 0)
    except (TypeError, ValueError):
        return 0.0


def _wait_for_slot() -> None:
    global _LAST_REQUEST_TIME
    with _RATE_LOCK:
        elapsed = time.time() - _LAST_REQUEST_TIME
        if elapsed < _MIN_GAP:
            time.sleep(_MIN_GAP - elapsed)
        _LAST_REQUEST_TIME = time.time()


def _http_get(params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """GET /works with the rate gate. Returns parsed JSON or None, recording
    the failure reason via `_set_last_error`. Never raises. Skips the
    network entirely while the circuit breaker is open, and skips the
    in-call retry once the source has just failed."""
    if not _BREAKER.allow():
        _set_last_error("circuit_open", None, _BREAKER.skip_message())
        return None
    attempts = 1 if _BREAKER.has_recent_failure() else 2
    with _API_SEMAPHORE:
        _wait_for_slot()
        for attempt in range(attempts):
            last = attempt == attempts - 1
            try:
                r = _SESSION.get(_BASE, params=params, timeout=_TIMEOUT)
            except requests.Timeout:
                if not last:
                    time.sleep(2)
                    continue
                _set_last_error("timeout", None,
                                f"OpenAlex took longer than {_READ_TIMEOUT:g}s to respond.")
                _BREAKER.record_failure("timeout")
                return None
            except Exception as e:
                if not last:
                    time.sleep(2)
                    continue
                _set_last_error("network", None,
                                f"network error: {type(e).__name__}: {str(e)[:200]}")
                _BREAKER.record_failure(f"network error: {type(e).__name__}")
                return None
            if r.status_code == 200:
                _BREAKER.record_success()
                try:
                    data = r.json()
                except Exception as e:
                    _set_last_error("parse", 200, f"OpenAlex returned non-JSON: {e}")
                    return None
                _clear_last_error()
                return data
            if r.status_code in (429, 503):
                # It often asks for 30 s: a second try after 5 s is refused
                # too, and holds one of the few slots meanwhile.
                if not last and _retry_after(r) <= 5:
                    time.sleep(5)
                    continue
                _set_last_error("rate_limited", r.status_code,
                                "OpenAlex rate-limit hit. Set OPENALEX_MAILTO in .env "
                                "to join the polite pool, or wait a minute.")
                _record_http_outcome(r.status_code)
                return None
            _set_last_error("http", r.status_code,
                            f"OpenAlex returned HTTP {r.status_code}")
            _record_http_outcome(r.status_code)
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
    for a in (raw.get("authorships") or [])[:9]:     # one more than is kept: shows a cut list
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
        "pmcid": _pmcid(raw),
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
    _clear_last_error()
    if not query or not query.strip():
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


# ── citing papers (Round 4) ──────────────────────────────────────────────────

def _work_id(oa_id: str) -> str:
    m = re.search(r"(?:^|/)(W[0-9]{1,14})\s*$", str(oa_id or "").strip(), re.ASCII)
    return m.group(1) if m else ""


def _pmcid(raw: Dict[str, Any]) -> str:
    """PubMed Central id digits from a work's `ids`, or ""."""
    m = re.search(r"(\d{1,9})/?\s*$", str(((raw or {}).get("ids") or {}).get("pmcid") or ""), re.ASCII)
    return m.group(1) if m else ""


# Phrases authors use in the body of a paper when they say what is missing.
FULLTEXT_PHRASES = ("future research", "further research", "future work", "future studies", "remains unclear")


def fulltext_works(topic: str, limit: int = 10, since_year: Optional[int] = None) -> List[Dict[str, Any]]:
    """Open-access papers on `topic` (its words in title or abstract) that
    PubMed Central holds and whose FULL TEXT contains a future-research
    phrase. OpenAlex finds the paper, not the sentence: the caller fetches
    the text from PubMed Central. [] on failure. One request."""
    words = re.sub(r"[^\w\s-]", " ", str(topic or ""), flags=re.UNICODE)
    words = re.sub(r"\s+", " ", words).strip()[:200]
    if not words:
        return []
    flt = ["fulltext.search:" + "|".join('"' + ph + '"' for ph in FULLTEXT_PHRASES),
           "title_and_abstract.search:" + words, "has_pmcid:true", "open_access.is_oa:true"]
    if since_year:
        flt.append(f"from_publication_date:{int(since_year)}-01-01")
    limit = max(1, min(25, int(limit)))
    key = _cache_key("fulltext:" + words.lower(), limit=limit, since_year=since_year or 0)
    with _CACHE_LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return [dict(p) for p in _CACHE[key]]
    params: Dict[str, Any] = {"filter": ",".join(flt), "per-page": limit, "select": _SELECT}
    if _mailto():
        params["mailto"] = _mailto()
    data = _http_get(params)
    if not data:
        return []
    out: List[Dict[str, Any]] = []
    for item in data.get("results", []) or []:
        try:
            w = _normalise(item)
        except Exception:
            continue
        if w["title"] and w.get("pmcid"):
            out.append(w)
    with _CACHE_LOCK:
        _CACHE[key] = out
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
    return [dict(p) for p in out]


# What authors write when they name a gap in an abstract.
GAP_PHRASES = ("remains unclear", "remain unclear", "remains unknown", "little is known", "poorly understood",
               "future research", "future studies", "further research", "further studies", "research gaps",
               "underexplored", "understudied", "limited evidence", "yet to be")


def gap_works(topic: str, limit: int = 50, since_year: Optional[int] = None) -> List[Dict[str, Any]]:
    """Papers on `topic` whose ABSTRACT uses a phrase authors use to name a
    gap, best match first. An ordinary search returns the topic's best known
    papers and most of their abstracts name no gap; this one asks for the
    abstracts that do. [] on failure. One request."""
    words = re.sub(r"[^\w\s-]", " ", str(topic or ""), flags=re.UNICODE)
    words = re.sub(r"\s+", " ", words).strip()[:200]
    if not words:
        return []
    flt = ["title_and_abstract.search:" + words,
           "title_and_abstract.search:" + "|".join('"' + ph + '"' for ph in GAP_PHRASES)]
    if since_year:
        flt.append(f"from_publication_date:{int(since_year)}-01-01")
    limit = max(1, min(100, int(limit)))
    key = _cache_key("gaps:" + words.lower(), limit=limit, since_year=since_year or 0)
    with _CACHE_LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return [dict(p) for p in _CACHE[key]]
    params: Dict[str, Any] = {"filter": ",".join(flt), "per-page": limit, "select": _SELECT}
    if _mailto():
        params["mailto"] = _mailto()
    data = _http_get(params)
    if not data:
        return []
    out: List[Dict[str, Any]] = []
    for item in data.get("results", []) or []:
        try:
            w = _normalise(item)
        except Exception:
            continue
        if w["title"] and w.get("abstract"):
            out.append(w)
    with _CACHE_LOCK:
        _CACHE[key] = out
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
    return [dict(p) for p in out]


def works_by_doi(dois: List[str]) -> Dict[str, Dict[str, Any]]:
    """{doi (lower case, no prefix): {"id", "type", "year", "cited_by_count"}} for up to 50
    DOIs in one request. {} on any failure."""
    clean = []
    for d in dois or []:
        d = str(d or "").lower().split("doi.org/")[-1].strip()
        if d.startswith("10.") and len(d) <= 200 and not re.search(r"[|,\s]", d) and d not in clean:
            clean.append(d)
    if not clean:
        return {}
    params: Dict[str, Any] = {"filter": "doi:" + "|".join(clean[:50]), "per-page": 50,
                              "select": "id,doi,type,publication_year,cited_by_count,ids"}
    if _mailto():
        params["mailto"] = _mailto()
    data = _http_get(params)
    out: Dict[str, Dict[str, Any]] = {}
    for item in (data or {}).get("results", []) or []:
        doi = str(item.get("doi") or "").lower().split("doi.org/")[-1]
        if doi:
            out[doi] = {"id": str(item.get("id") or ""), "type": str(item.get("type") or ""),
                        "year": item.get("publication_year"), "cited_by_count": item.get("cited_by_count"),
                        "pmcid": _pmcid(item)}
    return out


def citing_works(oa_id: str, limit: int = 50) -> Dict[str, Any]:
    """Papers that cite the work `oa_id`: {"count": total citing works,
    "works": up to `limit` of them, normalised like search_works}. OpenAlex
    orders them most-cited first. {"count": None, "works": []} on failure."""
    wid = _work_id(oa_id)
    if not wid:
        return {"count": None, "works": []}
    key = _cache_key("cites:" + wid, limit=limit)
    with _CACHE_LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return dict(_CACHE[key])
    params: Dict[str, Any] = {"filter": "cites:" + wid, "per-page": max(1, min(50, int(limit))),
                              "select": _SELECT}
    if _mailto():
        params["mailto"] = _mailto()
    data = _http_get(params)
    if not data:
        return {"count": None, "works": []}
    works = []
    for item in data.get("results", []) or []:
        try:
            w = _normalise(item)
        except Exception:
            continue
        if w["title"]:
            works.append(w)
    out = {"count": (data.get("meta") or {}).get("count"), "works": works}
    with _CACHE_LOCK:
        _CACHE[key] = out
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
    return dict(out)
