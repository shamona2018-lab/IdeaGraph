"""
literature.py — the literature tool the swarm's agents call.

Before this module the swarm's agents could only *remember* papers: the
reviewer named a "nearest competitor" from the model's memory, and the
"baseline to beat" was whatever the model thought of. Both could be wrong
or invented. This tool lets an agent look papers up while it works:

  search(query)   arXiv, Semantic Scholar, OpenAlex, Crossref and PubMed in parallel
                  (all free, no key), deduplicated and ranked by how close
                  each paper is to the query. Results are cached on disk, so
                  a repeated query costs nothing and survives restarts.
  fallbacks       when every paper API is unreachable (a firewalled host, a
                  sandbox) the tool can spend a small, capped number of
                  Anthropic web searches on the same query, and after that
                  answers from the offline paper index (paper_index.py). Each
                  paper says how it was found, so an offline answer never
                  passes for a live one.
  agent protocol  call_with_literature() hands an agent the papers found for
                  its seed queries as [P1], [P2] … and lets it ask for one
                  more search by replying {"search": "<query>"} before it
                  answers. It works with every provider (it is plain JSON,
                  not a provider-specific tool-use API) and costs no extra
                  call when the seeded papers are enough.
  citations       resolve_citation() turns "[P2]" or a quoted title in an
                  agent's answer into the real paper (title, year, link).

One LiteratureTool lives for one swarm run; its `log` records every search
an agent made (who, why, the query, how it was answered), which the UI
shows as "Searches the agents ran".

Environment:
  IDEAGRAPH_LIT_LIVE=0        never call the paper APIs (tests, air-gapped)
  IDEAGRAPH_LIT_CACHE_DIR     disk cache folder (default data/cache/literature)
  IDEAGRAPH_LIT_CACHE_TTL_H   cache lifetime in hours (default 168 = 7 days)
  IDEAGRAPH_LIT_DEADLINE_S    longest one search waits for its slowest source
                              (default 8; 0 = wait for all). Sources that answered
                              in time are used; a late one is logged as failed.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import threading
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

_HERE = os.path.dirname(os.path.abspath(__file__))

DEFAULT_SOURCES: Tuple[str, ...] = ("arxiv", "semantic_scholar", "openalex", "crossref", "pubmed")
DEFAULT_WEB_BUDGET = 3          # Anthropic web searches one run may spend when the APIs are down
WEB_MODEL = "claude-haiku-4-5"  # cheap model reads the web results
MAX_ABSTRACT = 400
# Kept for gap mining only. Was 2000: 27 of 134 abstracts on 8 unseen topics
# were longer, and the cut removed their closing "future research" sentences
# (Round 5 critic: the best gap of 2 topics sat past the cut).
MAX_ABSTRACT_LONG = 6000
MAX_AUTHORS = 8                 # names kept; the search tools send one more when there are more
OFFLINE_MIN_SIMILARITY = 0.10   # an offline "neighbour" below this shares only a word or two
CITE_MIN_TITLE_SIM = 0.7        # share of a title's words a free-text mention must contain


def live_enabled() -> bool:
    return (os.getenv("IDEAGRAPH_LIT_LIVE", "1").strip().lower() not in ("0", "false", "no", "off"))


DEFAULT_DEADLINE_S = 8.0         # one search waits at most this long for the slowest source


def deadline_s() -> float:
    """Seconds one search waits for its sources (IDEAGRAPH_LIT_DEADLINE_S;
    0 = wait for every source, the behaviour before round nine)."""
    try:
        return max(0.0, float(os.getenv("IDEAGRAPH_LIT_DEADLINE_S", str(DEFAULT_DEADLINE_S))))
    except ValueError:
        return DEFAULT_DEADLINE_S


def cache_dir() -> str:
    return os.getenv("IDEAGRAPH_LIT_CACHE_DIR") or os.path.join(_HERE, "data", "cache", "literature")


def cache_ttl_s() -> float:
    try:
        return max(0.0, float(os.getenv("IDEAGRAPH_LIT_CACHE_TTL_H", "168"))) * 3600.0
    except ValueError:
        return 168 * 3600.0


SWEEP_EVERY_S = 6 * 3600.0       # look for expired cache files at most this often
SWEEP_MAX_FILES = 2000           # files looked at in one go
_CACHE_FILE = re.compile(r"[0-9a-f]{40}\.json(\.\d+\.tmp)?")   # the only names this cache writes
_last_sweep: Dict[str, float] = {}
_sweep_lock = threading.Lock()


def sweep_cache(now: Optional[float] = None) -> int:
    """Delete this cache's own files that are past their lifetime; returns
    how many. Looks at a random part of a very large folder, so one call
    never takes long and repeated calls reach every file. Never raises."""
    now, ttl, gone = time.time() if now is None else now, cache_ttl_s(), 0
    try:
        with os.scandir(cache_dir()) as it:
            names = [e.name for e in it if _CACHE_FILE.fullmatch(e.name)]
        if len(names) > SWEEP_MAX_FILES:
            names = random.sample(names, SWEEP_MAX_FILES)
        for n in names:
            p = os.path.join(cache_dir(), n)
            try:
                # At least an hour old, so a file being written is never touched.
                if now - os.lstat(p).st_mtime > max(ttl, 3600.0):
                    os.unlink(p)
                    gone += 1
            except OSError:
                continue
    except OSError:
        pass
    return gone


def _sweep_if_due() -> None:
    d, now = cache_dir(), time.monotonic()
    with _sweep_lock:
        if d in _last_sweep and now - _last_sweep[d] < SWEEP_EVERY_S:
            return
        _last_sweep[d] = now
    sweep_cache()


def _norm_query(q: str) -> str:
    return re.sub(r"\s+", " ", str(q or "")).strip()[:300]


_CACHE_VERSION = "5"   # 5: up to eight authors and authors_cut; 4: full abstracts for mining, pmcid; 3: papers carry type and openalex_id (2: abstract_long, citations)


def _key(query: str, sources: Sequence[str]) -> str:
    raw = query.lower() + "\x00" + ",".join(sorted(sources)) + "\x00v" + _CACHE_VERSION
    return hashlib.sha1(raw.encode("utf-8"), usedforsecurity=False).hexdigest()


def _clean(t: Any, n: int) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()[:n]


def _paper(h: Any, via: str) -> Dict[str, Any]:
    d = h.to_dict() if hasattr(h, "to_dict") else dict(h or {})
    year = d.get("year")
    try:
        year = int(year) if year else None
    except (TypeError, ValueError):
        year = None
    authors = [str(a) for a in (d.get("authors") or [])]
    return {
        "title": _clean(d.get("title"), 300),
        "year": year,
        "venue": _clean(d.get("venue"), 120),
        "authors": authors[:MAX_AUTHORS],
        "authors_cut": len(authors) > MAX_AUTHORS,
        "url": str(d.get("url") or ""),
        "doi": str(d.get("doi") or ""),
        "abstract": _clean(d.get("abstract") or d.get("finding"), MAX_ABSTRACT),
        "abstract_long": _clean(d.get("abstract") or d.get("finding"), MAX_ABSTRACT_LONG),
        "citations": d.get("citation_count") if isinstance(d.get("citation_count"), int) else None,
        "source": str(d.get("source") or via),
        "via": via,       # live | cache | web_search | offline_index
        "type": str(d.get("work_type") or ""),
        "openalex_id": str(d.get("id") or "") if str(d.get("source") or "") == "openalex" else "",
        "pmcid": str(d.get("pmcid") or ""),
    }


def _similarity(query: str, papers: List[Dict[str, Any]]) -> List[float]:
    from prior_art import _tf_vector, cosine
    qv = _tf_vector(query)
    return [round(cosine(qv, _tf_vector(f"{p['title']} {p['title']} {p.get('abstract', '')}")), 4)
            for p in papers]


_PAPERISH = re.compile(r"(?i)arxiv\.org|doi\.org|semanticscholar|aclanthology|openreview|pubmed|ncbi\.nlm|"
                       r"nature\.com|sciencedirect|springer|ieee|acm\.org|mdpi|medrxiv|biorxiv|\.pdf\b")


def _url_key(url: Any) -> str:
    """Compare links loosely: scheme, www., trailing slash and #fragment ignored."""
    u = str(url or "").strip().lower()
    u = re.sub(r"^https?://", "", u)
    u = re.sub(r"^www\.", "", u)
    return u.split("#", 1)[0].rstrip("/")


def _parse_json(raw: str) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    m = re.search(r"\{.*\}", raw.strip(), flags=re.S)
    try:
        obj = json.loads(m.group(0) if m else raw)
        return obj if isinstance(obj, dict) else None
    except Exception:  # noqa: BLE001
        return None


_WEB_PROMPT = (
    "Search the web for research papers matching this query: {query}\n\n"
    "Return ONLY a JSON object, no prose: "
    '{{"papers": [{{"title": "<exact paper title>", "year": <year or null>, '
    '"venue": "<venue or arXiv>", "url": "<link>", "finding": "<one sentence: what it did>"}}, ...]}} '
    "with up to {n} papers, closest first. Only list papers you saw in the search results."
)


class LiteratureTool:
    """Paper search for one swarm run. Thread-safe; never raises."""

    def __init__(self, client: Any = None, *, sources: Sequence[str] = DEFAULT_SOURCES,
                 per_source: int = 5, web_budget: int = DEFAULT_WEB_BUDGET,
                 use_disk_cache: bool = True, live: Optional[bool] = None,
                 deadline: Optional[float] = None) -> None:
        self.client = client
        self.deadline_s = deadline_s() if deadline is None else max(0.0, float(deadline))
        self.sources = tuple(sources)
        self.per_source = max(1, int(per_source))
        self.web_left = max(0, int(web_budget))
        self.use_disk_cache = use_disk_cache
        self.live = live_enabled() if live is None else bool(live)
        self.log: List[Dict[str, Any]] = []
        self.web_cost_usd = 0.0
        self._mem: Dict[str, List[Dict[str, Any]]] = {}
        self._lock = threading.Lock()
        self._index: Optional[List[Dict[str, Any]]] = None

    # ── caching ──────────────────────────────────────────────────────────
    def _disk_get(self, key: str) -> Optional[List[Dict[str, Any]]]:
        if not self.use_disk_cache:
            return None
        p = os.path.join(cache_dir(), key + ".json")
        try:
            if time.time() - os.path.getmtime(p) > cache_ttl_s():
                return None
            with open(p, "r", encoding="utf-8") as fh:
                d = json.load(fh)
            papers = d.get("papers") if isinstance(d, dict) else None
            return papers if isinstance(papers, list) else None
        except (OSError, ValueError):
            return None

    def _disk_put(self, key: str, query: str, papers: List[Dict[str, Any]]) -> None:
        if not self.use_disk_cache or not papers:
            return
        try:
            os.makedirs(cache_dir(), exist_ok=True)
            p = os.path.join(cache_dir(), key + ".json")
            tmp = p + f".{threading.get_ident()}.tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"query": query, "saved_at": time.time(), "papers": papers}, fh, ensure_ascii=False)
            os.replace(tmp, p)
            _sweep_if_due()
        except OSError:
            pass

    # ── backends ─────────────────────────────────────────────────────────
    def _live(self, query: str) -> Tuple[List[Dict[str, Any]], List[str], Dict[str, str]]:
        """(papers, sources that answered, sources that failed → why)."""
        import prior_art
        runnable = [(s, prior_art._ADAPTERS[s]) for s in self.sources if s in prior_art._ADAPTERS]
        hits: List[Any] = []
        answered: List[str] = []
        failed: Dict[str, str] = {}
        for src, outcome in prior_art._run_sources(runnable, query, self.per_source,
                                                   deadline_s=self.deadline_s or None):
            if isinstance(outcome, Exception):
                failed[src] = f"{type(outcome).__name__}: {str(outcome)[:120]}"
            else:
                answered.append(src)
                hits.extend(outcome or [])
        hits = prior_art.dedupe_hits(hits)
        return [_paper(h, "live") for h in hits if getattr(h, "title", "")], answered, failed

    def _web(self, query: str, n: int) -> List[Dict[str, Any]]:
        fn = getattr(self.client, "web_search", None)
        if not callable(fn):
            return []
        with self._lock:
            if self.web_left <= 0:
                return []
            self.web_left -= 1
        kw: Dict[str, Any] = {"max_uses": 1, "max_tokens": 1500}
        try:
            from claude_provider import AVAILABLE_MODELS
            if WEB_MODEL in AVAILABLE_MODELS and getattr(self.client, "model", "") != WEB_MODEL:
                kw["model_override"] = WEB_MODEL
        except Exception:  # noqa: BLE001
            pass
        try:
            res = fn(_WEB_PROMPT.format(query=query, n=n), **kw)
        except Exception:  # noqa: BLE001
            return []
        if not isinstance(res, dict) or not res.get("success"):
            return []
        with self._lock:
            self.web_cost_usd += float(res.get("cost_usd") or 0.0)
        seen_urls = {_url_key(x.get("url")) for x in res.get("sources") or []}
        obj = _parse_json(res.get("text") or "") or {}
        out: List[Dict[str, Any]] = []
        for p in obj.get("papers") or []:
            if not isinstance(p, dict) or not str(p.get("title") or "").strip():
                continue
            url = str(p.get("url") or "").strip()
            if not re.match(r"(?i)^https?://", url):
                url = ""
            # Only keep a paper the search actually surfaced: its link must be
            # one of the result URLs, so a model can't slip in a made-up paper.
            if not url or _url_key(url) not in seen_urls:
                continue
            d = _paper({**p, "abstract": p.get("finding"), "source": "web_search"}, "web_search")
            out.append(d)
        if not out:
            # The model answered in prose or cited nothing it saw: keep the raw
            # search results that look like papers instead.
            for x in res.get("sources") or []:
                t, u = str(x.get("title") or ""), str(x.get("url") or "")
                if t and u and _PAPERISH.search(u + " " + t):
                    out.append(_paper({"title": t, "url": u, "source": "web_search"}, "web_search"))
        return out[:n]

    def _offline(self, query: str, k: int) -> List[Dict[str, Any]]:
        try:
            import paper_index
            if self._index is None:
                self._index = paper_index.load()
            near = paper_index.nearest(query, k=k, papers=self._index)
        except Exception:  # noqa: BLE001
            return []
        from prior_art import _tf_vector
        qw = set(_tf_vector(query))
        by_title = {str(d.get("title") or ""): d for d in self._index or []}
        out = []
        for p in near:
            full = by_title.get(p.get("title", ""), {})
            words = set(_tf_vector(f"{p.get('title', '')} {full.get('abstract', '')}"))
            # Two shared content words at least: one shared word ("generation",
            # "graph") is how unrelated papers sneak in.
            if float(p.get("similarity") or 0.0) >= OFFLINE_MIN_SIMILARITY and len(qw & words) >= 2:
                out.append(_paper({**p, "abstract": ""}, "offline_index"))
        return out

    # ── public ───────────────────────────────────────────────────────────
    def search(self, query: str, limit: int = 6, *, agent: str = "", purpose: str = "") -> List[Dict[str, Any]]:
        """Up to `limit` papers for `query`, closest first, each with a
        "similarity" to the query and "via" saying how it was found."""
        return self.search_with_status(query, limit, agent=agent, purpose=purpose)[0]

    # ── citing papers (OpenAlex) ─────────────────────────────────────────────
    def resolve_openalex(self, dois: Sequence[str]) -> Dict[str, Dict[str, Any]]:
        """{doi: {"id", "type", …}} for the DOIs OpenAlex knows. {} when
        live search is off or OpenAlex does not answer."""
        if not self.live or "openalex" not in self.sources:
            return {}
        try:
            from tools import openalex
            return openalex.works_by_doi(list(dois))
        except Exception:  # noqa: BLE001
            return {}

    def fulltext_candidates(self, topic: str, limit: int = 10, since_year: Optional[int] = None) -> List[Dict[str, Any]]:
        """Open-access papers on the topic whose full text (held by PubMed
        Central) talks about future research; each carries "pmcid". [] when
        live search is off."""
        if not self.live or "openalex" not in self.sources:
            return []
        try:
            from tools import openalex
            works = openalex.fulltext_works(topic, limit=limit, since_year=since_year)
        except Exception:  # noqa: BLE001
            return []
        return [_paper({"title": w.get("title"), "year": w.get("year"), "venue": w.get("venue"),
                        "authors": w.get("authors"), "url": w.get("url"), "doi": w.get("doi"),
                        "abstract": w.get("abstract"), "citation_count": w.get("cited_by_count"),
                        "source": "openalex", "id": w.get("id"), "work_type": w.get("type"),
                        "pmcid": w.get("pmcid")}, "live") for w in works]

    def gap_abstracts(self, topic: str, limit: int = 50, since_year: Optional[int] = None) -> List[Dict[str, Any]]:
        """Papers on the topic whose abstract uses a phrase authors use to
        name a gap (one OpenAlex request). [] when live search is off."""
        if not self.live or "openalex" not in self.sources:
            return []
        try:
            from tools import openalex
            works = openalex.gap_works(topic, limit=limit, since_year=since_year)
        except Exception:  # noqa: BLE001
            return []
        return [_paper({**w, "citation_count": w.get("cited_by_count"), "source": "openalex",
                        "work_type": w.get("type")}, "live") for w in works]

    def subject_papers(self, query: str, limit: int = 40) -> List[Dict[str, Any]]:
        """Papers for a short subject query (one OpenAlex request). [] when
        live search is off or it does not answer."""
        if not self.live or "openalex" not in self.sources:
            return []
        try:
            from tools import openalex
            works = openalex.search_works(query, limit=limit)
        except Exception:  # noqa: BLE001
            return []
        return [_paper({**w, "citation_count": w.get("cited_by_count"), "source": "openalex",
                        "work_type": w.get("type")}, "live") for w in works]

    def fulltext_sections(self, pmcids: Sequence[str]) -> Dict[str, Dict[str, Any]]:
        """{pmcid: {"sections": [...], "licence", …}}: the closing sections
        of open-access full texts from PubMed Central (tools/pmc.py)."""
        if not self.live:
            return {}
        try:
            from tools import pmc
            return pmc.fetch_sections(list(pmcids))
        except Exception:  # noqa: BLE001
            return {}

    def citing_works(self, openalex_id: str, limit: int = 50) -> Dict[str, Any]:
        """{"count": N or None, "papers": [...]}: papers that cite the work,
        most cited first, as the dicts `search` returns."""
        if not self.live or "openalex" not in self.sources or not openalex_id:
            return {"count": None, "papers": []}
        try:
            from tools import openalex
            got = openalex.citing_works(openalex_id, limit=limit)
        except Exception:  # noqa: BLE001
            return {"count": None, "papers": []}
        papers = []
        for w in got.get("works") or []:
            papers.append(_paper({"title": w.get("title"), "year": w.get("year"), "venue": w.get("venue"),
                                  "authors": w.get("authors"), "url": w.get("url"), "doi": w.get("doi"),
                                  "abstract": w.get("abstract"), "citation_count": w.get("cited_by_count"),
                                  "source": "openalex", "id": w.get("id"), "work_type": w.get("type")}, "live"))
        return {"count": got.get("count"), "papers": papers}

    def search_with_status(self, query: str, limit: int = 6, *, agent: str = "",
                           purpose: str = "") -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """search() plus its log entry: "via" (live | cache | web_search |
        offline_index | none) and, for a live search, the sources that
        "answered". The novelty label needs to know whether any source
        answered, since an empty answer from a live source means "nothing
        close" while an empty answer from a dead network means "unknown"."""
        q = _norm_query(query)
        if not q:
            return [], {"via": "none", "query": ""}
        key = _key(q, self.sources)
        entry: Dict[str, Any] = {"agent": agent, "purpose": purpose, "query": q, "t": round(time.time(), 2)}
        papers: Optional[List[Dict[str, Any]]] = None
        with self._lock:
            if key in self._mem:
                papers = [dict(p) for p in self._mem[key]]
                entry["via"] = "cache"
        if papers is None:
            cached = self._disk_get(key)
            if cached is not None:
                papers = [{**p, "via": "cache"} for p in cached]
                entry["via"] = "cache"
        if papers is None:
            papers = []
            answered: List[str] = []
            if self.live:
                papers, answered, failed = self._live(q)
                entry["answered"] = answered
                if failed:
                    entry["failed"] = failed
                entry["via"] = "live"
            if not answered:
                web = self._web(q, limit)
                if web:
                    papers, entry["via"] = web, "web_search"
            if papers:
                self._disk_put(key, q, papers)
                try:
                    import paper_index
                    paper_index.remember(papers)
                except Exception:  # noqa: BLE001
                    pass
            elif not answered:
                papers = self._offline(q, limit)
                entry["via"] = "offline_index" if papers else "none"
            with self._lock:
                if papers and entry.get("via") != "offline_index":
                    self._mem[key] = [dict(p) for p in papers]
        sims = _similarity(q, papers)
        for p, s in zip(papers, sims):
            p["similarity"] = s
        papers.sort(key=lambda p: p["similarity"], reverse=True)
        papers = papers[:max(1, int(limit))]
        entry["n"] = len(papers)
        entry["top"] = papers[0]["title"][:120] if papers else ""
        with self._lock:
            self.log.append(entry)
        return papers, dict(entry)

    def summary(self) -> Dict[str, Any]:
        with self._lock:
            log = list(self.log)
        by: Dict[str, int] = {}
        for e in log:
            by[e.get("via", "none")] = by.get(e.get("via", "none"), 0) + 1
        return {"searches": len(log), "by_via": by, "web_cost_usd": round(self.web_cost_usd, 4)}


# ── Formatting and citations ────────────────────────────────────────────────

def merge(*lists: Iterable[Dict[str, Any]], cap: int = 8) -> List[Dict[str, Any]]:
    """Concatenate paper lists, first occurrence of a title wins."""
    seen, out = set(), []
    for lst in lists:
        for p in lst or []:
            k = re.sub(r"[^a-z0-9]+", " ", str(p.get("title") or "").lower()).strip()
            if k and k not in seen:
                seen.add(k)
                out.append(p)
                if len(out) >= cap:
                    return out
    return out


def format_papers(papers: List[Dict[str, Any]], abstract_chars: int = 220) -> str:
    """[P1] Title (2024, Venue) — link\n     what it did …"""
    lines = []
    for i, p in enumerate(papers, 1):
        meta = ", ".join(str(x) for x in (p.get("year"), p.get("venue")) if x)
        line = f"[P{i}] {p.get('title', '')}" + (f" ({meta})" if meta else "")
        if p.get("via") == "offline_index":
            line += " [offline index]"
        lines.append(line)
        ab = str(p.get("abstract") or "")[:abstract_chars]
        if ab:
            lines.append(f"     {ab}")
    return "\n".join(lines)


def resolve_citation(text: Any, papers: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The paper an agent's answer points at: an explicit [P#] first, else
    the paper whose title the text quotes closely enough. None otherwise."""
    t = str(text or "")
    if not t or not papers:
        return None
    m = re.search(r"\[\s*P\s*(\d{1,2})\s*\]", t, flags=re.I)
    if m:
        i = int(m.group(1)) - 1
        if 0 <= i < len(papers):
            return papers[i]
    from prior_art import _tf_vector
    words = set(_tf_vector(t))
    best, best_s = None, 0.0
    for p in papers:
        tw = set(_tf_vector(p.get("title") or ""))
        if len(tw) < 2:
            continue
        s = len(tw & words) / len(tw)       # share of the title's words the text mentions
        if s > best_s:
            best, best_s = p, s
    return best if best_s >= CITE_MIN_TITLE_SIM else None


def citation(p: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The compact form stored on an idea."""
    if not p:
        return None
    return {k: p.get(k) for k in ("title", "authors", "authors_cut", "year", "venue", "url", "doi", "source", "via")
            if p.get(k) not in (None, "", [])}


def strip_refs(text: Any) -> str:
    """Drop [P#] markers from text shown to people (the link is shown instead)."""
    return re.sub(r"\s*\[\s*P\s*\d{1,2}\s*\]", "", str(text or "")).strip()


# ── Agent protocol ──────────────────────────────────────────────────────────

SEARCH_INSTRUCTIONS = (
    "\n\nPapers a literature search found for this idea (real, with links; cite them as [P1], [P2] …):\n"
    "{papers}\n\n"
    "Use these when you name existing work: cite the closest one as [P#] instead of naming a paper "
    "from memory. {more}"
)
_MORE = ("If none of them is close enough and you need another search first, reply with ONLY "
         '{{"search": "<a precise keyword query, 4-10 words>"}} and nothing else '
         "(you may do this once); otherwise answer now.")
_NO_PAPERS = ("\n\nA literature search for this idea returned no papers. Do not invent citations; "
              "say \"no close paper found\" where you would name one. {more}")


def literature_block(papers: List[Dict[str, Any]], allow_search: bool) -> str:
    more = _MORE.format() if allow_search else "Answer now."
    if not papers:
        return _NO_PAPERS.format(more=more)
    return SEARCH_INSTRUCTIONS.format(papers=format_papers(papers), more=more)


def call_with_literature(client: Any, tool: Optional[LiteratureTool], *, system: str, user: str,
                         seed_queries: Sequence[str], agent: str = "", max_searches: int = 1,
                         cap: int = 6, **call_kw: Any) -> Tuple[Any, Optional[Dict[str, Any]],
                                                                List[Dict[str, Any]], int]:
    """Run one agent call with literature attached.

    Returns (last response, parsed JSON or None, the papers the agent saw
    in [P#] order, number of LLM calls made). When `tool` is None this is
    a plain call."""
    if tool is None:
        resp = client.call(system=system, user=user, **call_kw)
        return resp, _parse_json(getattr(resp, "text", "") or ""), [], 1
    papers: List[Dict[str, Any]] = []
    for q in seed_queries:
        if q:
            papers = merge(papers, tool.search(q, limit=cap, agent=agent, purpose="seed"), cap=cap)
    calls, left = 0, max(0, int(max_searches))
    while True:
        resp = client.call(system=system, user=user + literature_block(papers, left > 0), **call_kw)
        calls += 1
        obj = _parse_json(getattr(resp, "text", "") or "") if getattr(resp, "success", False) else None
        q = obj.get("search") if isinstance(obj, dict) else None
        if left > 0 and isinstance(q, str) and q.strip() and len(obj) <= 2:
            left -= 1
            found = tool.search(q, limit=cap, agent=agent, purpose="follow-up")
            # New papers go first so the agent sees what it asked for.
            papers = merge(found, papers, cap=cap + 2)
            continue
        if isinstance(obj, dict) and "search" in obj and len(obj) <= 2:
            obj = None      # asked to search again with no searches left: no answer
        return resp, obj, papers, calls


def expand_refs(text: Any, papers: List[Dict[str, Any]]) -> str:
    """Replace each [P#] marker with the paper's title (and year), so text
    shown to people names the paper instead of an internal number."""
    def _sub(m: "re.Match[str]") -> str:
        i = int(m.group(1)) - 1
        if 0 <= i < len(papers):
            p = papers[i]
            return f"“{p.get('title', '')}”" + (f" ({p['year']})" if p.get("year") else "")
        return ""
    return re.sub(r"\s*\[\s*P\s*(\d{1,2})\s*\]", lambda m: " " + _sub(m) if _sub(m) else "",
                  str(text or "")).strip()


def idea_query(idea: Dict[str, Any]) -> str:
    """The keyword query for one idea (the same one the prior-art check uses)."""
    try:
        from prior_art import build_query
        return build_query(idea)
    except Exception:  # noqa: BLE001
        return _norm_query(idea.get("title") or "")
