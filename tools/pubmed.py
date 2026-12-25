"""
tools/pubmed.py — Thin, polite wrapper around NCBI's PubMed E-utilities.

PubMed indexes ~37M biomedical and life-science papers. arXiv, Semantic
Scholar, OpenAlex and Crossref cover medicine only partly, so a medical,
biology or drug idea could be labelled "New" when PubMed already holds the
paper. This adapter closes that gap. It is free and needs no key.

Two requests per search:
  esearch.fcgi  (JSON)  query → PMIDs, relevance order
  efetch.fcgi   (XML)   PMIDs → title, abstract, year, journal, authors, DOI

Politeness (NCBI's published rules):
  - 3 requests/s without a key, 10/s with NCBI_API_KEY in .env
  - tool= and email= identify the client (NCBI_EMAIL in .env, optional)
  - one in-flight request, single retry on network error, one 5 s wait on 429

Public API (same shape as tools/crossref.py):
    search_works(query, limit=10, since_year=None) → List[dict]
    parse_esearch(data) → List[str]
    parse_efetch(xml_text) → List[dict]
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
import xml.etree.ElementTree as ET
from collections import OrderedDict
from typing import Any, Dict, List, Optional

import requests

from tools import circuit_breaker as _cb


_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
_CONNECT_TIMEOUT = float(os.getenv("PUBMED_CONNECT_TIMEOUT", "5"))
_READ_TIMEOUT = float(os.getenv("PUBMED_HTTP_TIMEOUT", "20"))
_TIMEOUT = (_CONNECT_TIMEOUT, _READ_TIMEOUT)

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "IdeaGraph/1.0 (research-ideation pipeline)"})

_API_SEMAPHORE = threading.Semaphore(1)
_RATE_LOCK = threading.Lock()
_LAST_REQUEST_TIME: float = 0.0
_MIN_GAP = 0.34          # 3 req/s without a key; set lower automatically with a key

_CACHE: "OrderedDict[str, Any]" = OrderedDict()
_CACHE_MAX = 512
_CACHE_LOCK = threading.RLock()

_LAST_ERROR_TLS = threading.local()
_BREAKER = _cb.get("pubmed", label="PubMed")


def _api_key() -> str:
    return os.getenv("NCBI_API_KEY", "").strip()


def _ident() -> Dict[str, str]:
    p = {"tool": "ideagraph"}
    email = os.getenv("NCBI_EMAIL", "").strip()
    if email:
        p["email"] = email
    if _api_key():
        p["api_key"] = _api_key()
    return p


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
    gap = min(_MIN_GAP, 0.11) if _api_key() else _MIN_GAP
    with _RATE_LOCK:
        elapsed = time.time() - _LAST_REQUEST_TIME
        if elapsed < gap:
            time.sleep(gap - elapsed)
        _LAST_REQUEST_TIME = time.time()


def _http_get(endpoint: str, params: Dict[str, Any]) -> Optional[str]:
    """GET one E-utility. Body text or None (reason in last_error). Never raises."""
    if not _BREAKER.allow():
        _set_last_error("circuit_open", None, _BREAKER.skip_message())
        return None
    attempts = 1 if _BREAKER.has_recent_failure() else 2
    with _API_SEMAPHORE:
        for attempt in range(attempts):
            last = attempt == attempts - 1
            _wait_for_slot()
            try:
                r = _SESSION.get(_BASE + endpoint, params={**params, **_ident()}, timeout=_TIMEOUT)
            except requests.Timeout:
                if not last:
                    time.sleep(2)
                    continue
                _set_last_error("timeout", None, f"PubMed took longer than {_READ_TIMEOUT:g}s to respond.")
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
                _clear_last_error()
                return r.text
            if r.status_code in (429, 503):
                if not last:
                    time.sleep(5)
                    continue
                _set_last_error("rate_limited", r.status_code,
                                "PubMed rate limit hit. Set NCBI_API_KEY in .env for 10 requests a second.")
                if r.status_code >= 500:
                    _BREAKER.record_failure(f"HTTP {r.status_code}")
                return None
            _set_last_error("http", r.status_code, f"PubMed returned HTTP {r.status_code}")
            if r.status_code >= 500:
                _BREAKER.record_failure(f"HTTP {r.status_code}")
            else:
                _BREAKER.record_success()
            return None
    return None


def parse_esearch(data: Any) -> List[str]:
    """PMIDs from an esearch JSON body (str or dict), relevance order."""
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            return []
    ids = ((data or {}).get("esearchresult") or {}).get("idlist") or []
    return [str(i) for i in ids if str(i).isdigit()]


def _text(el: Optional[ET.Element]) -> str:
    if el is None:
        return ""
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip()


def _year(art: ET.Element) -> int:
    for path in (".//Article/Journal/JournalIssue/PubDate/Year",
                 ".//Article/ArticleDate/Year",
                 ".//Article/Journal/JournalIssue/PubDate/MedlineDate"):
        m = re.search(r"(19|20)\d\d", _text(art.find(path)))
        if m:
            return int(m.group(0))
    return 0


def parse_efetch(xml_text: str) -> List[Dict[str, Any]]:
    """Normalised papers from an efetch PubmedArticleSet (titled ones only)."""
    try:
        root = ET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
    except ET.ParseError:
        return []
    out: List[Dict[str, Any]] = []
    for art in root.iter("PubmedArticle"):
        pmid = _text(art.find(".//MedlineCitation/PMID"))
        title = _text(art.find(".//Article/ArticleTitle")).rstrip(".")
        if not title:
            continue
        parts = []
        for a in art.findall(".//Article/Abstract/AbstractText"):
            t = _text(a)
            if t:
                lab = a.get("Label")
                parts.append(f"{lab.title()}: {t}" if lab else t)
        doi = pmcid = ""
        for aid in art.findall(".//PubmedData/ArticleIdList/ArticleId"):
            if aid.get("IdType") == "doi":
                doi = _text(aid)
            elif aid.get("IdType") == "pmc":
                m = re.search(r"(\d{1,9})\s*$", _text(aid), re.ASCII)
                pmcid = m.group(1) if m else ""
        authors = []
        for au in art.findall(".//Article/AuthorList/Author")[:9]:     # one more than is kept: shows a cut list
            name = " ".join(x for x in (_text(au.find("ForeName")), _text(au.find("LastName"))) if x)
            name = name or _text(au.find("CollectiveName"))
            if name:
                authors.append(name)
        out.append({
            "id": pmid,
            "pmid": pmid,
            "doi": doi,
            "pmcid": pmcid,
            "title": title,
            "abstract": " ".join(parts),
            "year": _year(art),
            "authors": authors,
            "venue": _text(art.find(".//Article/Journal/Title")),
            "cited_by_count": 0,      # PubMed does not report citation counts
            "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else (f"https://doi.org/{doi}" if doi else ""),
            "type": "journal-article",
        })
    return out


def _cache_key(query: str, **params: Any) -> str:
    raw = json.dumps({"q": query.strip().lower(), **params}, sort_keys=True)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def search_works(query: str, limit: int = 10, since_year: Optional[int] = None) -> List[Dict[str, Any]]:
    """Relevance-ranked PubMed search. [] on any failure (reason in last_error)."""
    _clear_last_error()
    if not query or not query.strip():
        return []
    limit = max(1, min(50, int(limit)))
    key = _cache_key(query, limit=limit, since_year=since_year or 0)
    with _CACHE_LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return [dict(p) for p in _CACHE[key]]
    params: Dict[str, Any] = {"db": "pubmed", "term": query.strip(), "retmax": limit,
                              "retmode": "json", "sort": "relevance"}
    if since_year:
        params.update({"mindate": int(since_year), "maxdate": 3000, "datetype": "pdat"})
    body = _http_get("esearch.fcgi", params)
    if body is None:
        return []
    ids = parse_esearch(body)
    if not ids:
        return []           # PubMed answered: nothing matched
    xml_body = _http_get("efetch.fcgi", {"db": "pubmed", "id": ",".join(ids), "retmode": "xml"})
    if xml_body is None:
        return []
    by_id = {p["pmid"]: p for p in parse_efetch(xml_body)}
    out = [by_id[i] for i in ids if i in by_id]
    with _CACHE_LOCK:
        _CACHE[key] = out
        _CACHE.move_to_end(key)
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
    return [dict(p) for p in out]
