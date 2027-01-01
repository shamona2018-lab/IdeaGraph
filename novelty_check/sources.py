"""The four lookups the novelty check needs, with every answer saved on disk.

  OpenAlex: paper search, papers that cite a paper, a paper's reference list.
  Crossref: a second, separate database (search only), used once at the end.

Rules (from the brief):
  - every API answer is saved on disk and the saved copy is used again;
  - after a refusal (429, 5xx, network error) wait and try again, at most 3
    times; then the lookup is "failed", never "empty";
  - every lookup can be limited to papers published before a date (Part D).

Each public function returns a Lookup: {"status": "ok" | "failed",
"works": [...], "count": int | None, "error": str}. A work is a dict with
id, doi, title, abstract, year, date, cited_by_count, referenced_works, source.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import requests

OPENALEX = "https://api.openalex.org/works"
CROSSREF = "https://api.crossref.org/works"
RETRIES = 3
MAX_CITING = 1000          # brief: skip a paper that has more than 1,000 citing papers
_PAGE = 200                # OpenAlex per-page maximum
_GAP = {"openalex": 0.15, "crossref": 1.0}
_LAST: Dict[str, float] = {}
_LOCK = threading.Lock()
_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "IdeaGraph-novelty-check/1.0"})

_SELECT = ",".join(["id", "doi", "title", "publication_year", "publication_date", "type",
                    "cited_by_count", "abstract_inverted_index", "referenced_works", "language"])

# Tests replace this to run with no network.
HttpGet = Callable[[str, Dict[str, Any]], "tuple[int, Any, float]"]


def cache_dir() -> Path:
    d = Path(os.getenv("IDEAGRAPH_NC_CACHE") or Path(__file__).resolve().parent.parent / "data" / "cache" / "novelty_check")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _default_get(url: str, params: Dict[str, Any]) -> "tuple[int, Any, float]":
    """(status, parsed JSON or None, retry-after seconds). status 0 = network error."""
    try:
        r = _SESSION.get(url, params=params, timeout=(6, 40))
    except Exception:  # noqa: BLE001
        return 0, None, 0.0
    try:
        ra = float(r.headers.get("Retry-After") or 0)
    except (TypeError, ValueError):
        ra = 0.0
    if r.status_code != 200:
        return r.status_code, None, ra
    try:
        return 200, r.json(), 0.0
    except ValueError:
        return -1, None, 0.0


_http_get: HttpGet = _default_get
_sleep = time.sleep


def set_http(fn: Optional[HttpGet], sleep: Optional[Callable[[float], None]] = None) -> None:
    """Swap the HTTP function (tests). None restores the real one."""
    global _http_get, _sleep
    _http_get = fn or _default_get
    _sleep = sleep or time.sleep


def _key(url: str, params: Dict[str, Any]) -> str:
    raw = url + "?" + json.dumps({k: v for k, v in params.items() if k != "mailto"}, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def _pace(source: str) -> None:
    with _LOCK:
        wait = _GAP[source] - (time.time() - _LAST.get(source, 0.0))
        if wait > 0:
            _sleep(wait)
        _LAST[source] = time.time()


def fetch(source: str, url: str, params: Dict[str, Any]) -> "tuple[Optional[Any], str]":
    """(JSON, "") from disk or network, or (None, reason) after RETRIES refusals."""
    path = cache_dir() / source / (_key(url, params) + ".json")
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8")), ""
        except ValueError:
            pass
    p = dict(params)
    mail = (os.getenv("OPENALEX_MAILTO") if source == "openalex" else os.getenv("CROSSREF_MAILTO")) or ""
    if mail.strip():
        p["mailto"] = mail.strip()
    reason = ""
    for attempt in range(RETRIES + 1):
        _pace(source)
        status, data, ra = _http_get(url, p)
        if status == 200 and data is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            tmp.replace(path)
            return data, ""
        reason = {0: "network error", -1: "answer was not JSON"}.get(status, f"HTTP {status}")
        if status in (400, 404):
            break                         # asking again will not help
        if attempt < RETRIES:
            _sleep(min(60.0, max(ra, 5.0 * (2 ** attempt))))
    return None, reason


def _ok(works: List[Dict[str, Any]], count: Optional[int] = None) -> Dict[str, Any]:
    return {"status": "ok", "works": works, "count": len(works) if count is None else count, "error": ""}


def _failed(reason: str) -> Dict[str, Any]:
    return {"status": "failed", "works": [], "count": None, "error": reason or "failed"}


# ── OpenAlex ─────────────────────────────────────────────────────────────────

def work_id(x: Any) -> str:
    m = re.search(r"(W\d{1,14})\s*$", str(x or ""))
    return m.group(1) if m else ""


def abstract(inv: Optional[Dict[str, List[int]]]) -> str:
    if not inv:
        return ""
    pos = [(i, w) for w, idx in inv.items() for i in idx]
    return " ".join(w for _, w in sorted(pos))


def norm_openalex(raw: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": work_id(raw.get("id")),
        "doi": str(raw.get("doi") or "").lower().split("doi.org/")[-1],
        "title": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", str(raw.get("title") or ""))).strip(),
        "abstract": abstract(raw.get("abstract_inverted_index")),
        "year": raw.get("publication_year"),
        "date": str(raw.get("publication_date") or ""),
        "type": str(raw.get("type") or ""),
        "language": str(raw.get("language") or ""),
        "cited_by_count": int(raw.get("cited_by_count") or 0),
        "referenced_works": [work_id(r) for r in raw.get("referenced_works") or [] if work_id(r)],
        "source": "openalex",
    }


def _filters(before: Optional[str], extra: Optional[List[str]] = None) -> str:
    f = list(extra or [])
    if before:
        f.append(f"to_publication_date:{before}")
    return ",".join(f)


def search(query: str, limit: int = 10, before: Optional[str] = None,
           extra_filters: Optional[List[str]] = None) -> Dict[str, Any]:
    """Top `limit` OpenAlex works for `query` (relevance order).
    before = "YYYY-MM-DD": only papers published on or before that day."""
    q = re.sub(r"[,|:]", " ", str(query or "")).strip()
    if not q:
        return _failed("empty query")
    params: Dict[str, Any] = {"search": q, "per-page": max(1, min(_PAGE, int(limit))), "select": _SELECT}
    flt = _filters(before, extra_filters)
    if flt:
        params["filter"] = flt
    data, why = fetch("openalex", OPENALEX, params)
    if data is None:
        return _failed(why)
    works = [norm_openalex(r) for r in data.get("results") or []]
    return _ok([w for w in works if w["title"]][:limit], (data.get("meta") or {}).get("count"))


def title_word(word: str, limit: int = 50, before: Optional[str] = None) -> Dict[str, Any]:
    """Papers with `word` in the title (route 1b). Runs even for a word the
    index does not know; an answer with no papers is "ok" with 0 works."""
    w = re.sub(r"[,|:\"]", " ", str(word or "")).strip()
    if not w:
        return _failed("empty word")
    params: Dict[str, Any] = {"filter": _filters(before, ["title.search:" + w]),
                              "per-page": max(1, min(_PAGE, int(limit))), "select": _SELECT}
    data, why = fetch("openalex", OPENALEX, params)
    if data is None:
        return _failed(why)
    found = [norm_openalex(r) for r in data.get("results") or []]
    return _ok([x for x in found if x["title"]][:limit], (data.get("meta") or {}).get("count"))


def works(ids: List[str]) -> Dict[str, Any]:
    """Works by OpenAlex id, 50 per request, input order kept."""
    clean = []
    for i in ids or []:
        w = work_id(i)
        if w and w not in clean:
            clean.append(w)
    got: Dict[str, Dict[str, Any]] = {}
    for k in range(0, len(clean), 50):
        chunk = clean[k:k + 50]
        data, why = fetch("openalex", OPENALEX, {"filter": "openalex_id:" + "|".join(chunk),
                                                 "per-page": 50, "select": _SELECT})
        if data is None:
            return _failed(why)
        for r in data.get("results") or []:
            w = norm_openalex(r)
            got[w["id"]] = w
    return _ok([got[i] for i in clean if i in got])


def work(oa_id: str) -> Dict[str, Any]:
    """One work, with its reference list (referenced_works)."""
    res = works([oa_id])
    if res["status"] != "ok":
        return res
    return res if res["works"] else _failed("not found")


def references(oa_id: str) -> Dict[str, Any]:
    """The reference list of a paper, as works (title, year, cited_by_count ...)."""
    w = work(oa_id)
    if w["status"] != "ok":
        return w
    return works(w["works"][0]["referenced_works"])


def by_doi(doi: str) -> Dict[str, Any]:
    d = str(doi or "").lower().split("doi.org/")[-1].strip()
    if not d.startswith("10.") or re.search(r"[|,\s]", d):
        return _failed("bad DOI")
    data, why = fetch("openalex", OPENALEX, {"filter": "doi:" + d, "per-page": 1, "select": _SELECT})
    if data is None:
        return _failed(why)
    res = [norm_openalex(r) for r in data.get("results") or []]
    return _ok(res) if res else _failed("not found")


def citing(oa_id: str, before: Optional[str] = None, max_citing: int = MAX_CITING) -> Dict[str, Any]:
    """All papers that cite `oa_id` (paged). If more than `max_citing` cite it,
    status "skipped" with the count and no works (brief: skip such papers)."""
    wid = work_id(oa_id)
    if not wid:
        return _failed("no id")
    out: List[Dict[str, Any]] = []
    cursor = "*"
    total: Optional[int] = None
    while cursor:
        params = {"filter": _filters(before, ["cites:" + wid]), "per-page": _PAGE,
                  "select": _SELECT, "cursor": cursor}
        data, why = fetch("openalex", OPENALEX, params)
        if data is None:
            return _failed(why)
        meta = data.get("meta") or {}
        if total is None:
            total = int(meta.get("count") or 0)
            if total > max_citing:
                return {"status": "skipped", "works": [], "count": total,
                        "error": f"more than {max_citing} citing papers"}
        page = [norm_openalex(r) for r in data.get("results") or []]
        out.extend(w for w in page if w["title"])
        cursor = meta.get("next_cursor") if page else None
        if len(out) >= (total or 0):
            break
    return _ok(out, total)


# ── Crossref (second database) ───────────────────────────────────────────────

def norm_crossref(item: Dict[str, Any]) -> Dict[str, Any]:
    def first(v: Any) -> str:
        return str(v[0]) if isinstance(v, list) and v else str(v or "")
    parts = ((item.get("issued") or {}).get("date-parts") or [[None]])[0]
    year = parts[0] if parts else None
    date = "-".join(f"{int(x):02d}" for x in parts if x) if parts and parts[0] else ""
    return {
        "id": "", "doi": str(item.get("DOI") or "").lower(),
        "title": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", first(item.get("title")))).strip(),
        "abstract": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(item.get("abstract") or ""))).strip(),
        "year": year, "date": date, "type": str(item.get("type") or ""), "language": str(item.get("language") or ""),
        "cited_by_count": int(item.get("is-referenced-by-count") or 0), "referenced_works": [],
        "source": "crossref",
    }


def crossref_search(query: str, limit: int = 10, before: Optional[str] = None) -> Dict[str, Any]:
    q = str(query or "").strip()
    if not q:
        return _failed("empty query")
    params: Dict[str, Any] = {"query.bibliographic": q, "rows": max(1, min(100, int(limit))),
                              "select": "DOI,title,abstract,issued,type,is-referenced-by-count"}
    if before:
        params["filter"] = f"until-pub-date:{before}"
    data, why = fetch("crossref", CROSSREF, params)
    if data is None:
        return _failed(why)
    items = ((data.get("message") or {}).get("items")) or []
    return _ok([w for w in (norm_crossref(i) for i in items) if w["title"]][:limit])
