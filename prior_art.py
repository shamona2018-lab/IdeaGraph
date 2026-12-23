"""
prior_art.py — live prior-art report: the nearest EXISTING works to an idea,
with links, so a novelty claim is something the user can click through.

Why this exists
---------------
corpus_novelty scores against a seed list or the user's own archive, and
semantic_novelty scores against one arXiv keyword query. Both return a
number. Neither tells the user *which* published paper is closest, where
to read it, or whether the idea is simply already out there. For a PhD
student, a reviewer or a patent attorney that list is the product.

What it does
------------
  1. Build a search query from the idea (title first; falls back to the
     hypothesis / method when the title is too short).
  2. Query up to three sources in parallel-safe sequence:
        arXiv            (tools/arxiv.py, no key)
        Semantic Scholar (tools/semantic_scholar.py, optional key)
        OpenAlex         (tools/openalex.py, no key, 250M works)
     Each source is best-effort: a failure is recorded on the report, it
     never raises, and the other sources still contribute.
  3. De-duplicate by DOI / arXiv id / normalised title.
  4. Score similarity between the idea text and every candidate:
        dense   — sentence-transformers via semantic_novelty.get_embedder()
        lexical — TF cosine from corpus_novelty, when the model is missing
     The report says which mode was used; dense is more trustworthy.
  5. Rank by similarity, keep top-K, derive a verdict band and
     novelty = 1 − max similarity (same convention as semantic_novelty).
  6. Stamp idea["execution_meta"]["prior_art"] so sort modes, exports and
     later features (certificate, scoop risk) can read it.

Honesty disclaimer (shipped on every report): three keyword searches are
not an exhaustive literature search. "No close prior art found" means
"none in the top results of these three sources", nothing stronger.

Public API:
    PriorArtHit, PriorArtReport                      → dataclasses
    build_query(idea)                                → str
    generate_prior_art_report(idea, topic="", ...)   → PriorArtReport
    render_prior_art_html(report)                    → HTML fragment
    report_to_markdown(report)                       → str
    prior_art_key(idea)                              → float (sort reader)
    report_from_dict(d)                              → PriorArtReport | None
    VERDICT_BANDS, DISCLAIMER
"""
from __future__ import annotations

import html
import os
import re
import time
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, Iterable, List, Optional, Tuple


DISCLAIMER = (
    "Scope: top keyword-search results from arXiv, Semantic Scholar, "
    "OpenAlex, Crossref and PubMed, ranked by text similarity. This is not an exhaustive "
    "literature or patent search. 'No close prior art found' means none "
    "surfaced in these sources, not that none exists."
)

ALL_SOURCES: Tuple[str, ...] = ("arxiv", "semantic_scholar", "openalex", "crossref", "pubmed")

# (lower-bound similarity, verdict id, label, colour, one-line meaning)
VERDICT_BANDS: List[Tuple[float, str, str, str, str]] = [
    (0.85, "published",  "Likely already published", "#dc2626",
     "A near-identical work exists. Read it before investing further."),
    (0.70, "close",      "Closely related work exists", "#f59e0b",
     "Strong overlap. The idea needs a sharper differentiator."),
    (0.50, "related",    "Related but distinct", "#0ea5e9",
     "Neighbours exist; the framing or method appears to differ."),
    (0.00, "open",       "No close prior art found", "#10b981",
     "Nothing close surfaced in the queried sources."),
]


# ── Data model ───────────────────────────────────────────────────────────────

@dataclass
class PriorArtHit:
    source: str                     # "arxiv" | "semantic_scholar" | "openalex"
    id: str
    title: str
    abstract: str = ""
    year: Optional[int] = None
    authors: List[str] = field(default_factory=list)
    venue: str = ""
    citation_count: int = 0
    doi: str = ""
    url: str = ""
    similarity: float = 0.0
    work_type: str = ""             # "article" | "review" | … where the source says
    pmcid: str = ""                 # PubMed Central id (digits) when the source gives one

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PriorArtReport:
    idea_title: str
    query: str
    hits: List[PriorArtHit] = field(default_factory=list)
    novelty_score: float = 0.0          # 1 − max similarity once scored
    max_similarity: float = 0.0
    verdict: str = "unchecked"
    verdict_label: str = "Prior art not checked"
    verdict_color: str = "#64748b"
    verdict_note: str = ""
    sources_queried: List[str] = field(default_factory=list)
    sources_failed: Dict[str, str] = field(default_factory=dict)
    # Sources that answered (possibly with zero results) vs. ones that were
    # unreachable: skipped by the circuit breaker, network error, timeout
    # or 5xx. `offline` is True when no queried source answered because
    # they were all down, so the UI can say "paper search is offline"
    # instead of "no prior art found".
    sources_answered: List[str] = field(default_factory=list)
    sources_down: Dict[str, str] = field(default_factory=dict)
    offline: bool = False
    # Every identifying key (doi:/source:id/arxiv:/title:) of every
    # candidate seen, mapped to the sources that returned it. Used by
    # scoop_watch for its baseline; not stamped onto the idea.
    candidate_index: Dict[str, List[str]] = field(default_factory=dict)
    candidates_seen: int = 0
    embedding_mode: str = "lexical"     # "dense" | "lexical"
    model: str = ""
    generated_at: float = 0.0
    disclaimer: str = DISCLAIMER
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["hits"] = [h.to_dict() for h in self.hits]
        return d


# ── Query construction ───────────────────────────────────────────────────────

_STOP = {
    "a", "an", "the", "of", "for", "and", "or", "in", "on", "to", "with",
    "via", "using", "towards", "toward", "from", "by", "at", "into", "as",
    "is", "are", "be", "that", "this", "we", "our", "its", "their",
}


def _clean(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def build_query(idea: Dict[str, Any], max_words: int = 14) -> str:
    """Search query for the idea. Titles are the best keyword query the
    APIs accept; when a title is missing or very short, borrow content
    words from the hypothesis / method so the query is still specific."""
    title = _clean(idea.get("title"))
    words = [w for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]+", title)]
    content = [w for w in words if w.lower() not in _STOP]
    if len(content) >= 4:
        return " ".join(words[:max_words])

    extra_src = " ".join(
        _clean(idea.get(k)) for k in ("hypothesis", "method", "description")
    )
    extra = [
        w for w in re.findall(r"[A-Za-z][A-Za-z\-]{3,}", extra_src)
        if w.lower() not in _STOP
    ]
    seen: set = set()
    merged: List[str] = []
    for w in words + extra:
        lw = w.lower()
        if lw in seen:
            continue
        seen.add(lw)
        merged.append(w)
        if len(merged) >= max_words:
            break
    return " ".join(merged)


def _idea_text(idea: Dict[str, Any]) -> str:
    try:
        from embedding_context import idea_text
        t = idea_text(idea)
        if t:
            return t
    except Exception:
        pass
    parts = [idea.get("title"), idea.get("motivation"), idea.get("hypothesis"),
             idea.get("method"), idea.get("description")]
    return ". ".join(_clean(p) for p in parts if _clean(p))


# ── Source adapters ──────────────────────────────────────────────────────────

class SourceDown(RuntimeError):
    """The source could not be reached (breaker open, network error,
    timeout, 5xx) — as opposed to answering with no results."""


_DOWN_KINDS = {"circuit_open", "network", "timeout"}


def _raise_for(le: Optional[Dict[str, Any]]) -> None:
    """Turn a wrapper's last_error() into an exception, or do nothing."""
    if not le or not le.get("message"):
        return
    status = le.get("status_code") or 0
    if le.get("kind") in _DOWN_KINDS or (isinstance(status, int) and status >= 500):
        raise SourceDown(le["message"])
    raise RuntimeError(le["message"])


def _from_arxiv(query: str, limit: int) -> List[PriorArtHit]:
    from tools import arxiv as _arxiv
    papers = _arxiv.search(query, max_results=limit)
    if not papers:
        _raise_for(_arxiv.last_error())
    out: List[PriorArtHit] = []
    for p in papers:
        aid = getattr(p, "arxiv_id", "") or ""
        out.append(PriorArtHit(
            source="arxiv", id=aid,
            title=_clean(getattr(p, "title", "")),
            abstract=_clean(getattr(p, "abstract", "")),
            year=getattr(p, "year", None),
            authors=list(getattr(p, "authors", []) or [])[:8],
            venue="arXiv " + (getattr(p, "primary_category", "") or ""),
            url=f"https://arxiv.org/abs/{aid}" if aid else "",
        ))
    return out


def _from_semantic_scholar(query: str, limit: int) -> List[PriorArtHit]:
    import os
    from tools import semantic_scholar as _s2
    key = os.getenv("SEMANTIC_SCHOLAR_API_KEY", "")
    papers = _s2.search_papers_rich(query, limit=limit, api_key=key)
    if not papers:
        _raise_for(_s2.last_error())
    out: List[PriorArtHit] = []
    for p in papers:
        out.append(PriorArtHit(
            source="semantic_scholar", id=p.get("paperId", ""),
            title=_clean(p.get("title")), abstract=_clean(p.get("abstract")),
            year=p.get("year") or None,
            authors=list(p.get("authors") or [])[:8],
            venue=p.get("venue") or "",
            citation_count=int(p.get("citationCount") or 0),
            doi=p.get("doi") or "", url=p.get("url") or "",
        ))
    return out


def _from_openalex(query: str, limit: int) -> List[PriorArtHit]:
    from tools import openalex as _oa
    works = _oa.search_works(query, limit=limit)
    if not works:
        _raise_for(_oa.last_error())
    out: List[PriorArtHit] = []
    for w in works:
        out.append(PriorArtHit(
            source="openalex", id=w.get("id", ""),
            title=_clean(w.get("title")), abstract=_clean(w.get("abstract")),
            year=w.get("year") or None,
            authors=list(w.get("authors") or [])[:8],
            venue=w.get("venue") or "",
            citation_count=int(w.get("cited_by_count") or 0),
            doi=w.get("doi") or "", url=w.get("url") or "",
            work_type=str(w.get("type") or ""), pmcid=str(w.get("pmcid") or ""),
        ))
    return out


def _from_crossref(query: str, limit: int) -> List[PriorArtHit]:
    from tools import crossref as _cr
    works = _cr.search_works(query, limit=limit)
    if not works:
        _raise_for(_cr.last_error())
    out: List[PriorArtHit] = []
    for w in works:
        out.append(PriorArtHit(
            source="crossref", id=w.get("id", ""),
            title=_clean(w.get("title")), abstract=_clean(w.get("abstract")),
            year=w.get("year") or None,
            authors=list(w.get("authors") or [])[:8],
            venue=w.get("venue") or "",
            citation_count=int(w.get("cited_by_count") or 0),
            doi=w.get("doi") or "", url=w.get("url") or "",
            work_type=str(w.get("type") or ""),
        ))
    return out


def _from_pubmed(query: str, limit: int) -> List[PriorArtHit]:
    from tools import pubmed as _pm
    works = _pm.search_works(query, limit=limit)
    if not works:
        _raise_for(_pm.last_error())
    out: List[PriorArtHit] = []
    for w in works:
        out.append(PriorArtHit(
            source="pubmed", id=w.get("id", ""),
            title=_clean(w.get("title")), abstract=_clean(w.get("abstract")),
            year=w.get("year") or None,
            authors=list(w.get("authors") or [])[:8],
            venue=w.get("venue") or "",
            citation_count=0,
            doi=w.get("doi") or "", url=w.get("url") or "",
            work_type=str(w.get("type") or ""), pmcid=str(w.get("pmcid") or ""),
        ))
    return out


_ADAPTERS = {
    "arxiv": _from_arxiv,
    "semantic_scholar": _from_semantic_scholar,
    "openalex": _from_openalex,
    "crossref": _from_crossref,
    "pubmed": _from_pubmed,
}


# ── De-duplication ───────────────────────────────────────────────────────────

def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def hit_keys(h: Any) -> List[str]:
    """Every identifier one paper can be recognised by across searches and
    sources: DOI, source:id, arXiv id (from the id or an arxiv.org link)
    and normalised title. Two hits sharing any key are the same paper."""
    keys: List[str] = []
    doi = str(getattr(h, "doi", "") or "").lower().strip()
    if doi:
        keys.append("doi:" + doi)
    src = str(getattr(h, "source", "") or "")
    hid = str(getattr(h, "id", "") or "").strip()
    if hid:
        keys.append(f"{src}:{hid}")
        if src == "arxiv":
            keys.append("arxiv:" + hid.lower())
    url = str(getattr(h, "url", "") or "")
    if "arxiv.org/abs/" in url:
        aid = re.sub(r"v\d+$", "", url.split("/abs/")[-1].strip().lower())
        if aid:
            keys.append("arxiv:" + aid)
    nt = _norm_title(str(getattr(h, "title", "") or ""))
    if nt:
        keys.append("title:" + nt)
    return list(dict.fromkeys(keys))


def dedupe_hits(hits: Iterable[PriorArtHit]) -> List[PriorArtHit]:
    """Collapse the same paper seen from several sources. Keeps the first
    occurrence but merges in missing url / doi / citation data from later
    duplicates so the surviving record is the richest one."""
    by_key: Dict[str, PriorArtHit] = {}
    order: List[str] = []
    for h in hits:
        if not h.title:
            continue
        keys = []
        if h.doi:
            keys.append("doi:" + h.doi.lower())
        if h.source == "arxiv" and h.id:
            keys.append("arxiv:" + h.id.lower())
        if h.url and "arxiv.org/abs/" in h.url:
            keys.append("arxiv:" + h.url.split("/abs/")[-1].lower())
        keys.append("title:" + _norm_title(h.title))

        existing = None
        for k in keys:
            if k in by_key:
                existing = by_key[k]
                break
        if existing is None:
            for k in keys:
                by_key[k] = h
            order.append(keys[-1])
            continue
        # Merge richer metadata into the kept record.
        if not existing.url and h.url:
            existing.url = h.url
        if not existing.doi and h.doi:
            existing.doi = h.doi
        if (not existing.abstract and h.abstract) or len(h.abstract or "") > 1.5 * len(existing.abstract or "") + 200:
            existing.abstract = h.abstract      # a second source with the whole abstract beats a cut one
        if not existing.pmcid and h.pmcid:
            existing.pmcid = h.pmcid
        if not existing.venue and h.venue:
            existing.venue = h.venue
        if h.citation_count > existing.citation_count:
            existing.citation_count = h.citation_count
        if existing.year is None and h.year:
            existing.year = h.year
        for k in keys:
            by_key.setdefault(k, existing)

    seen_ids: set = set()
    out: List[PriorArtHit] = []
    for k in order:
        h = by_key[k]
        if id(h) in seen_ids:
            continue
        seen_ids.add(id(h))
        out.append(h)
    return out


# ── Similarity ───────────────────────────────────────────────────────────────

def _dense_similarities(idea_text: str, texts: List[str]) -> Optional[List[float]]:
    """Cosine similarity via the shared sentence-transformer. None when the
    model is unavailable so the caller can fall back to lexical."""
    try:
        from semantic_novelty import get_embedder
        embedder = get_embedder()
    except Exception:
        return None
    if embedder is None:
        return None
    try:
        import numpy as np
        mat = embedder.encode(
            [idea_text] + texts, normalize_embeddings=True,
            convert_to_numpy=True, show_progress_bar=False,
        )
        sims = mat[1:] @ mat[0]
        return [float(max(0.0, min(1.0, s))) for s in sims]
    except Exception:
        return None


_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z\-]{2,}")


def _tf_vector(text: str) -> Dict[str, float]:
    """Sparse unit-length TF vector. Self-contained so the lexical fallback
    never drags in the corpus_novelty → models → networkx import chain."""
    counts: Dict[str, float] = {}
    for tok in _TOKEN_RE.findall(text or ""):
        t = tok.lower()
        if t in _STOP:
            continue
        counts[t] = counts.get(t, 0.0) + 1.0
    norm = sum(v * v for v in counts.values()) ** 0.5
    if norm <= 0.0:
        return {}
    return {k: v / norm for k, v in counts.items()}


def cosine(v: Dict[str, float], w: Dict[str, float]) -> float:
    """Dot product of two unit TF vectors (0.0 when either is empty).
    Shared with novelty_swarm so both use one tokenisation + stop list."""
    if not v or not w:
        return 0.0
    small, large = (v, w) if len(v) <= len(w) else (w, v)
    return float(sum(val * large.get(k, 0.0) for k, val in small.items()))


def _lexical_similarities(idea_text: str, texts: List[str]) -> List[float]:
    v = _tf_vector(idea_text)
    return [cosine(v, _tf_vector(t)) for t in texts]


def score_hits(
    idea: Dict[str, Any], hits: List[PriorArtHit], prefer_dense: bool = True,
) -> Tuple[List[PriorArtHit], str, str]:
    """Attach `similarity` to every hit. Returns (hits, mode, model)."""
    if not hits:
        return hits, "lexical", ""
    text = _idea_text(idea) or _clean(idea.get("title"))
    cand = [f"{h.title}. {h.abstract}".strip() for h in hits]
    sims: Optional[List[float]] = None
    mode, model = "lexical", ""
    if prefer_dense:
        sims = _dense_similarities(text, cand)
        if sims is not None:
            mode = "dense"
            try:
                from semantic_novelty import _model_name
                model = _model_name()
            except Exception:
                model = "sentence-transformers"
    if sims is None:
        sims = _lexical_similarities(text, cand)
    for h, s in zip(hits, sims):
        h.similarity = round(float(s), 4)
    return hits, mode, model


def verdict_for(max_similarity: float) -> Tuple[str, str, str, str]:
    for lo, vid, label, color, note in VERDICT_BANDS:
        if max_similarity >= lo:
            return vid, label, color, note
    lo, vid, label, color, note = VERDICT_BANDS[-1]
    return vid, label, color, note


# ── Public entry point ───────────────────────────────────────────────────────

def generate_prior_art_report(
    idea: Dict[str, Any],
    topic: str = "",
    sources: Iterable[str] = ALL_SOURCES,
    top_k: int = 5,
    max_per_source: int = 15,
    prefer_dense: bool = True,
    stamp: bool = True,
) -> PriorArtReport:
    """Build the prior-art report for one idea. Never raises: any source or
    scoring failure is recorded on the report and the rest still runs."""
    title = _clean(idea.get("title")) if isinstance(idea, dict) else ""
    query = build_query(idea) if isinstance(idea, dict) else ""
    if not query and topic:
        query = _clean(topic)
    report = PriorArtReport(
        idea_title=title or "Untitled", query=query, generated_at=time.time(),
    )
    if not query:
        report.error = "idea has no title or text to search for"
        return report

    raw: List[PriorArtHit] = []
    runnable: List[Tuple[str, Any]] = []
    for src in sources:
        fn = _ADAPTERS.get(src)
        if fn is None:
            report.sources_failed[src] = "unknown source"
            continue
        report.sources_queried.append(src)
        runnable.append((src, fn))

    # Sources run concurrently (each wrapper has its own rate gate), so a
    # slow or dead source costs max(source) instead of sum(sources).
    # Results are merged in source order, so dedupe stays deterministic.
    for src, outcome in _run_sources(runnable, query, max_per_source):
        if isinstance(outcome, SourceDown):
            report.sources_down[src] = str(outcome)[:200]
            report.sources_failed[src] = f"offline: {str(outcome)[:160]}"
        elif isinstance(outcome, BaseException):
            report.sources_failed[src] = f"{type(outcome).__name__}: {str(outcome)[:160]}"
        else:
            got = list(outcome or [])
            report.sources_answered.append(src)
            raw.extend(got)
            if not got:
                report.sources_failed.setdefault(src, "no results")
    report.offline = bool(report.sources_queried) and not report.sources_answered \
        and len(report.sources_down) == len(report.sources_queried)

    for h in raw:
        if not h.title:
            continue
        for k in hit_keys(h):
            srcs = report.candidate_index.setdefault(k, [])
            if h.source not in srcs:
                srcs.append(h.source)

    # Drop the idea's own prior exports if the user already published it.
    hits = dedupe_hits(raw)
    if hits:
        try:   # grow the offline index the swarm cites when no source is reachable
            import paper_index
            paper_index.remember(hits)
        except Exception:
            pass
    report.candidates_seen = len(hits)
    if not hits:
        if report.offline:
            names = ", ".join(_SOURCE_LABEL.get(s, s) for s in report.sources_down)
            report.error = (f"paper search is offline ({names} unreachable); "
                            "try again in a few minutes")
        elif report.sources_down:
            names = ", ".join(_SOURCE_LABEL.get(s, s) for s in report.sources_down)
            report.error = f"no candidates returned ({names} offline)"
        else:
            report.error = "no candidates returned by any source"
        _mark_unchecked(report)
        if stamp and isinstance(idea, dict):
            _stamp(idea, report)
        return report

    try:
        hits, mode, model = score_hits(idea, hits, prefer_dense=prefer_dense)
    except Exception as e:
        report.error = f"scoring failed: {type(e).__name__}: {str(e)[:160]}"
        _mark_unchecked(report)
        if stamp and isinstance(idea, dict):
            _stamp(idea, report)
        return report
    report.embedding_mode, report.model = mode, model

    hits.sort(key=lambda h: (-h.similarity, -(h.citation_count or 0)))
    report.hits = hits[: max(1, int(top_k))]
    report.max_similarity = round(report.hits[0].similarity, 4)
    report.novelty_score = round(max(0.0, 1.0 - report.max_similarity), 4)
    vid, label, color, note = verdict_for(report.max_similarity)
    report.verdict, report.verdict_label = vid, label
    report.verdict_color, report.verdict_note = color, note

    if stamp and isinstance(idea, dict):
        _stamp(idea, report)
    return report


class SourceTooSlow(TimeoutError):
    """A paper source gave no answer within the search's deadline."""


class SourceBusy(SourceTooSlow):
    """Refused at once: so many calls already wait for this source that
    this one could not answer within the deadline (tools/lanes.py)."""


_SHARED_POOL = None
_SHARED_POOL_LOCK = __import__("threading").Lock()


def _search_pool():
    """One bounded pool for every paper search in the process. A new pool
    per search left a thread behind for each source that ran past the
    deadline (600 orphan threads after 200 slow searches, measured
    2026-12-23); a shared pool caps them and lets queued calls be cancelled."""
    global _SHARED_POOL
    if _SHARED_POOL is None:
        with _SHARED_POOL_LOCK:
            if _SHARED_POOL is None:
                from concurrent.futures import ThreadPoolExecutor
                n = max(4, int(os.environ.get("IDEAGRAPH_SEARCH_THREADS", "32") or 32))
                _SHARED_POOL = ThreadPoolExecutor(max_workers=n, thread_name_prefix="prior-art")
    return _SHARED_POOL


def soft_deadline_s() -> float:
    """Seconds after which a search returns as soon as `enough_sources()`
    sources have answered with papers (IDEAGRAPH_SEARCH_SOFT_S, default 2.5;
    0 turns early return off)."""
    try:
        return max(0.0, float(os.environ.get("IDEAGRAPH_SEARCH_SOFT_S", "2.5")))
    except ValueError:
        return 2.5


def early_grace_s() -> float:
    """Seconds to wait for one more source once enough have papers
    (IDEAGRAPH_SEARCH_GRACE_S, default 0.3)."""
    try:
        return max(0.0, float(os.environ.get("IDEAGRAPH_SEARCH_GRACE_S", "0.3")))
    except ValueError:
        return 0.3


def enough_sources() -> int:
    try:
        return max(1, int(os.environ.get("IDEAGRAPH_SEARCH_ENOUGH", "2")))
    except ValueError:
        return 2


def _run_sources(runnable, query: str, limit: int, deadline_s: Optional[float] = None,
                 soft_s: Optional[float] = None):
    """[(src, hits | exception)] in input order. Never raises.

    With `deadline_s`, the search waits at most that long in total: a
    source still working then is reported as SourceTooSlow and left to
    finish in the background, so one slow or rate-limited source can't hold
    up every other answer. It also returns early: once `soft_s` seconds
    (default soft_deadline_s()) have passed and at least enough_sources()
    sources answered (one or more with papers), the rest count as too slow. Fast sources
    (PubMed, OpenAlex) answer in ~1 s while Crossref and a throttled arXiv
    took 5-12 s, so this cut the typical search from 8.0 s to ~2.5 s.
    "Answered" includes an empty answer; at least one must carry papers."""
    if not runnable:
        return []
    if len(runnable) == 1 and not deadline_s:
        src, fn = runnable[0]
        try:
            return [(src, fn(query, limit))]
        except Exception as e:
            return [(src, e)]
    import time as _time
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
    shared = bool(deadline_s)
    pool = None if shared else ThreadPoolExecutor(max_workers=len(runnable), thread_name_prefix="prior-art")
    try:
        if shared:
            # Each source has its own lane (tools/lanes.py): a slow source
            # fills only its own queue, and a call that could not answer
            # within the deadline is refused at once.
            from tools import lanes as _lanes
            futs = [(src, _lanes.lane(src).submit(fn, query, limit, budget_s=max(0.1, float(deadline_s))))
                    for src, fn in runnable]
        else:
            futs = [(src, pool.submit(fn, query, limit)) for src, fn in runnable]
        if deadline_s:
            soft = soft_deadline_s() if soft_s is None else max(0.0, float(soft_s))
            live = [f for _, f in futs if f is not None]
            need = min(enough_sources(), max(1, len(live)))
            t0 = _time.monotonic()
            hard = max(0.1, float(deadline_s))
            pending = set(live)
            while pending:
                left = hard - (_time.monotonic() - t0)
                if left <= 0:
                    break
                if soft and soft < hard:
                    elapsed = _time.monotonic() - t0
                    step = min(left, max(0.05, soft - elapsed)) if elapsed < soft else left
                else:
                    step = left
                _, pending = wait(pending, timeout=step, return_when=FIRST_COMPLETED)
                if soft and pending and (_time.monotonic() - t0) < soft:
                    # Before the soft deadline: return as soon as `need`
                    # sources have PAPERS, after a short grace for one more.
                    # Round 4: every search took the full 2.5 s although two
                    # sources with papers had answered by 0.7-1.7 s.
                    got = sum(1 for f in live if f.done() and not f.cancelled()
                              and f.exception() is None and f.result())
                    if got >= need:
                        grace = min(early_grace_s(), max(0.0, hard - (_time.monotonic() - t0)))
                        if grace > 0:
                            wait(pending, timeout=grace)      # every source that answers within the grace counts
                        break
                if soft and (_time.monotonic() - t0) >= soft:
                    answered = with_papers = 0
                    for f in live:
                        if f.done() and not f.cancelled() and f.exception() is None:
                            answered += 1
                            with_papers += 1 if f.result() else 0
                    # enough sources answered (an empty answer counts: it
                    # means "nothing close there") and at least one has papers
                    if answered >= need and with_papers >= 1:
                        break
        out = []
        waited = (_time.monotonic() - t0) if deadline_s else 0.0
        for src, fut in futs:
            if fut is None:
                out.append((src, SourceBusy(f"{src} is busy: its queue is longer than {float(deadline_s):g}s")))
                continue
            if deadline_s and not fut.done():
                fut.cancel()   # drops it if it never started, and frees its place in the lane
                out.append((src, SourceTooSlow(
                    f"no answer within {float(deadline_s):g}s" if waited >= float(deadline_s) - 0.05
                    else f"not waited for: enough sources had answered after {waited:.1f}s")))
                continue
            try:
                out.append((src, fut.result()))
            except Exception as e:  # adapters already swallow most errors
                out.append((src, e))
        return out
    finally:
        if pool is not None:
            pool.shutdown(wait=True)


def source_status() -> Dict[str, Dict[str, Any]]:
    """Circuit-breaker state per paper-search source, for a status badge."""
    try:
        from tools import circuit_breaker
        st = circuit_breaker.status_all()
    except Exception:
        st = {}
    return {s: st.get(s, {"name": s, "state": "closed"}) for s in ALL_SOURCES}


UNCHECKED_VERDICT = ("unchecked", "Prior art not checked", "#64748b",
                     "No sources answered, so nothing can be said about novelty yet.")


def _mark_unchecked(report: PriorArtReport) -> None:
    """A report with no candidates must not read as 'no prior art found':
    absence of evidence from a failed search is not evidence of novelty."""
    report.verdict, report.verdict_label, report.verdict_color, report.verdict_note = UNCHECKED_VERDICT
    report.novelty_score = 0.0
    report.max_similarity = 0.0


def _stamp(idea: Dict[str, Any], report: PriorArtReport) -> None:
    meta = idea.get("execution_meta")
    if not isinstance(meta, dict):
        meta = {}
    d = report.to_dict()
    d.pop("candidate_index", None)   # scoop-watch bookkeeping, not display data
    meta["prior_art"] = d
    idea["execution_meta"] = meta


def report_from_dict(d: Optional[Dict[str, Any]]) -> Optional[PriorArtReport]:
    """Rebuild a PriorArtReport from the dict stamped on an idea (or saved
    to the DB), so a reloaded result page shows the report without
    re-querying. Returns None on anything unusable."""
    if not isinstance(d, dict) or not d.get("idea_title"):
        return None
    try:
        hits = [PriorArtHit(**{k: v for k, v in h.items() if k in PriorArtHit.__dataclass_fields__})
                for h in (d.get("hits") or []) if isinstance(h, dict)]
        fields = {k: v for k, v in d.items()
                  if k in PriorArtReport.__dataclass_fields__ and k != "hits"}
        return PriorArtReport(hits=hits, **fields)
    except Exception:
        return None


def prior_art_key(idea: Dict[str, Any]) -> float:
    """Sort-mode reader: cached prior-art novelty for an idea, 0.0 if none."""
    if not isinstance(idea, dict):
        return 0.0
    pa = (idea.get("execution_meta") or {}).get("prior_art") or {}
    try:
        return float(pa.get("novelty_score") or 0.0)
    except (TypeError, ValueError):
        return 0.0


# ── Rendering ────────────────────────────────────────────────────────────────

_SOURCE_LABEL = {
    "arxiv": "arXiv", "semantic_scholar": "Semantic Scholar", "openalex": "OpenAlex",
    "crossref": "Crossref", "pubmed": "PubMed",
}


def _sim_color(s: float) -> str:
    return verdict_for(s)[2]


def safe_url(url: Any) -> str:
    """Only http(s) links reach an href; paper URLs are third-party data
    and the report is shown on public share pages."""
    u = str(url or "").strip()
    return u if re.match(r"(?i)^https?://", u) else ""


def render_prior_art_html(report: PriorArtReport) -> str:
    """Self-contained HTML fragment for st.markdown(unsafe_allow_html=True)."""
    e = html.escape
    parts: List[str] = []
    parts.append(
        f'<div style="border:1px solid {report.verdict_color}55;border-left:5px solid '
        f'{report.verdict_color};border-radius:10px;padding:12px 14px;margin:6px 0 10px 0;'
        f'background:linear-gradient(135deg,#ffffff,{report.verdict_color}0d)">'
        f'<div style="font-size:11px;letter-spacing:.06em;text-transform:uppercase;'
        f'color:#64748b;font-weight:700">Prior-art verdict</div>'
        f'<div style="font-size:18px;font-weight:800;color:{report.verdict_color}">'
        f'{e(report.verdict_label)}</div>'
        f'<div style="font-size:12px;color:#334155;margin-top:2px">{e(report.verdict_note)}</div>'
        f'<div style="font-size:12px;color:#64748b;margin-top:6px">'
        f'Nearest-work similarity <b>{report.max_similarity:.0%}</b> · '
        f'prior-art novelty <b>{report.novelty_score:.2f}</b> · '
        f'{report.candidates_seen} candidates from '
        f'{", ".join(_SOURCE_LABEL.get(s, s) for s in report.sources_queried) or "no sources"} · '
        f'{"dense embeddings" if report.embedding_mode == "dense" else "lexical overlap (embedding model unavailable)"}'
        f'</div></div>'
    )
    if report.offline and not report.error:
        parts.append(
            '<div style="color:#991b1b;font-size:12px;margin-bottom:6px">'
            '⚠️ Paper search is offline right now; try again in a few minutes.</div>'
        )
    if report.error:
        parts.append(
            f'<div style="color:#991b1b;font-size:12px;margin-bottom:6px">'
            f'⚠️ {e(report.error)}</div>'
        )
    for idx, h in enumerate(report.hits, 1):
        c = _sim_color(h.similarity)
        meta_bits = []
        if h.authors:
            a = ", ".join(h.authors[:3]) + (" et al." if len(h.authors) > 3 else "")
            meta_bits.append(e(a))
        if h.year:
            meta_bits.append(str(h.year))
        if h.venue:
            meta_bits.append(e(h.venue))
        if h.citation_count:
            meta_bits.append(f"{h.citation_count} citations")
        meta_bits.append(e(_SOURCE_LABEL.get(h.source, h.source)))
        link_open = f'<a href="{e(safe_url(h.url))}" target="_blank" rel="noopener" style="color:#0c4a6e;text-decoration:none">' if safe_url(h.url) else "<span>"
        link_close = "</a>" if safe_url(h.url) else "</span>"
        snippet = e(h.abstract[:260] + ("…" if len(h.abstract) > 260 else "")) if h.abstract else ""
        parts.append(
            f'<div style="display:flex;gap:10px;padding:8px 10px;margin:4px 0;'
            f'border:1px solid #e2e8f0;border-radius:8px;background:#fff">'
            f'<div style="min-width:52px;text-align:center">'
            f'<div style="font-size:16px;font-weight:800;color:{c}">{h.similarity:.0%}</div>'
            f'<div style="font-size:9px;color:#94a3b8">match</div></div>'
            f'<div style="flex:1;min-width:0">'
            f'<div style="font-size:13px;font-weight:700;line-height:1.3">'
            f'{idx}. {link_open}{e(h.title)}{link_close}</div>'
            f'<div style="font-size:11px;color:#64748b;margin-top:2px">{" · ".join(meta_bits)}</div>'
            + (f'<div style="font-size:11.5px;color:#475569;margin-top:4px">{snippet}</div>' if snippet else "")
            + f'</div></div>'
        )
    if report.sources_failed:
        failed = "; ".join(
            f"{_SOURCE_LABEL.get(k, k)}: {e(v)}" for k, v in report.sources_failed.items()
        )
        parts.append(
            f'<div style="font-size:11px;color:#b45309;margin-top:6px">Source notes — {failed}</div>'
        )
    parts.append(
        f'<div style="font-size:10.5px;color:#94a3b8;margin-top:8px;font-style:italic">'
        f'{e(report.disclaimer)}</div>'
    )
    return "".join(parts)


def report_to_markdown(report: PriorArtReport) -> str:
    """Portable Markdown version for download / paste into a thesis log."""
    lines = [
        f"# Prior-art report: {report.idea_title}",
        "",
        f"**Verdict:** {report.verdict_label} — {report.verdict_note}",
        f"**Nearest-work similarity:** {report.max_similarity:.0%}  ",
        f"**Prior-art novelty:** {report.novelty_score:.2f}  ",
        f"**Query:** `{report.query}`  ",
        f"**Sources:** {', '.join(_SOURCE_LABEL.get(s, s) for s in report.sources_queried) or 'none'}  ",
        f"**Scoring:** {report.embedding_mode}" + (f" ({report.model})" if report.model else ""),
        f"**Generated:** {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(report.generated_at or time.time()))}",
        "",
        "## Nearest existing works",
        "",
    ]
    if not report.hits:
        lines.append("_No candidates returned._")
    for idx, h in enumerate(report.hits, 1):
        who = ", ".join(h.authors[:3]) + (" et al." if len(h.authors) > 3 else "")
        meta = " · ".join(x for x in [who, str(h.year or ""), h.venue,
                                      f"{h.citation_count} citations" if h.citation_count else "",
                                      _SOURCE_LABEL.get(h.source, h.source)] if x)
        title = f"[{h.title}]({h.url})" if h.url else h.title
        lines.append(f"{idx}. **{h.similarity:.0%}** — {title}  ")
        lines.append(f"   {meta}")
        if h.abstract:
            lines.append(f"   > {h.abstract[:400]}{'…' if len(h.abstract) > 400 else ''}")
        lines.append("")
    if report.sources_failed:
        lines.append("## Source notes")
        for k, v in report.sources_failed.items():
            lines.append(f"- {_SOURCE_LABEL.get(k, k)}: {v}")
        lines.append("")
    if report.error:
        lines.append(f"**Error:** {report.error}")
        lines.append("")
    lines.append(f"_{report.disclaimer}_")
    return "\n".join(lines)
