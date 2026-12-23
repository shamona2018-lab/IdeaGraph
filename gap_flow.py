"""
gap_flow.py — the app's core job in one path:

    topic → real papers → gaps backed by those papers → titles that fill
    each gap → every title searched three ways and labelled.

Every step reports through `on_event(kind, payload)` so a screen can show
papers first (~2-3 s), then gaps, then titles, then each title's check as it
lands. Nothing here invents a paper: every source and every "closest paper"
is a record a literature search returned in this request.

Titles come from the configured model when one is given; without one a
plain template writes them from the gap's own words and says so
(title_source = "template"), so the flow still works in demo mode.

Public API:
    find_gaps_and_titles(topic, *, tool, client=None, on_event=None,
                         max_gaps=5, titles_per_gap=2) -> dict
    check_title(tool, title, topic="") -> dict
    template_titles(gap, topic, n=2) -> [str]
"""
from __future__ import annotations

import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

EventFn = Callable[[str, Any], None]

# Gaps whose later-work search finds a newer paper at least this similar get
# a "may already be addressed" note naming that paper.
LATER_WORK_AT = 0.45
PAPERS_PER_QUERY = 16
MAX_PAPERS = 24
MAX_LATER_CHECKS = 3


def template_drafts() -> bool:
    import os
    return os.environ.get("IDEAGRAPH_GAP_TEMPLATE_TITLES", "0") in ("1", "true", "True")


def title_overlap(a: str, b: str) -> float:
    """Cosine of two titles' stemmed content words. Catches a title that
    restates a paper's title in other word order or with small changes,
    which the query-vs-abstract similarity scored only 0.38-0.47 (Round 1
    audit: paraphrases 0.67-0.73 here, related-but-different 0.23-0.42)."""
    import math
    import gap_mining

    def bag(t: str) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for w in gap_mining._tokens(t):
            if w in gap_mining._STOP or len(w) < 3:
                continue
            w = re.sub(r"(?:ing|ed|es|s)$", "", w) if len(w) > 5 else gap_mining._stem(w)
            out[w] = out.get(w, 0) + 1
        return out
    x, y = bag(a), bag(b)
    if not x or not y:
        return 0.0
    dot = sum(v * y.get(k, 0) for k, v in x.items())
    return dot / (math.sqrt(sum(v * v for v in x.values())) * math.sqrt(sum(v * v for v in y.values())))


PARAPHRASE_AT = 0.6
CLAIM_MATCH_AT = 0.3


def gap_queries(topic: str) -> List[str]:
    topic = re.sub(r"\s+", " ", str(topic or "")).strip()
    return [topic, f"{topic} research gaps"] if topic else []


def _emit(fn: Optional[EventFn], kind: str, payload: Any) -> None:
    if fn is None:
        return
    try:
        fn(kind, payload)
    except Exception:  # noqa: BLE001 — a UI callback must never sink the run
        pass


def _cite(p: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: p.get(k) for k in ("title", "year", "venue", "url", "doi", "source", "citations")
           if p.get(k) not in (None, "")}
    if isinstance(p.get("similarity"), (int, float)):
        out["similarity"] = round(float(p["similarity"]), 3)
    return out


# ── titles ───────────────────────────────────────────────────────────────────

_DESIGNS = (
    (r"patient|clinic|hospital|diabet|cancer|health|disease|therap|nurs|medic", "prospective cohort study"),
    (r"student|teacher|school|educat|learn|classroom|universit", "mixed-methods study"),
    (r"employee|work|organi[sz]|manager|leader|firm|job", "longitudinal survey study"),
    (r"solar|perovskite|material|alloy|catal|battery|film|polymer", "controlled degradation study"),
    (r"aquifer|groundwater|river|soil|climate|water|coastal|fish|ocean|lake|plastic", "field and laboratory study"),
    (r"neural|learning|model|algorithm|network|forecast|language|retriev", "benchmark study"),
    (r"gene|crispr|protein|cell|genom|editing|enzyme", "genome-wide experimental study"),
    (r"housing|urban|city|reconstruct|war|conflict|refugee|planning", "comparative case study"),
)


def _design_for(text: str) -> str:
    low = text.lower()
    for pat, design in _DESIGNS:
        if re.search(pat, low):
            return design
    return "comparative study"


def _cap(s: str) -> str:
    s = s.strip()
    return s[:1].upper() + s[1:] if s else s


_FINITE = re.compile(r"(?i)\b(?:has|have|had|is|are|was|were|will|can|could|may|might|should|would|did|does)\b")


def template_titles(gap: Dict[str, Any], topic: str, n: int = 2) -> List[str]:
    """Draft titles from the gap's own words, for when no model is
    connected. Returns [] when the gap has no clean phrase: a title that
    only repeats the topic says nothing about the gap (Round 2 audit: 8
    titles, 2 distinct, all Known), so none is offered."""
    phrase = re.sub(r"\s+", " ", str(gap.get("outcome") or "")).strip(" .,;:")
    if gap.get("kind") == "contradiction":
        phrase = f"when {gap.get('method')} changes {gap.get('outcome')}"
    elif gap.get("kind") == "empty_cell":
        phrase = f"{gap.get('method')} for {gap.get('domain')}"
    if not (2 <= len(phrase.split()) <= 12):
        return []
    design = _design_for(f"{topic} {phrase}")
    out = [f"{_cap(phrase)}: a {design} on {topic}",
           f"Closing the evidence gap on {phrase}: a {design}",
           f"{_cap(topic)}: {phrase} revisited"]
    return out[:max(1, n)]


_TITLE_SYSTEM = (
    "You write research titles for a student. Each title must address the stated gap, must not "
    "restate the title of any paper listed, and must name a concrete population, setting, method or "
    "measure. Plain academic English, at most 20 words each. Reply with JSON only."
)


def _title_prompt(gap: Dict[str, Any], topic: str, n: int) -> str:
    src = "\n".join(f"- {s.get('title', '')}" + (f" ({s['year']})" if s.get("year") else "")
                    for s in gap.get("sources") or [])
    return (f"Field: {topic}\n\nGap (quoted from the papers below):\n{gap.get('statement', '')}\n\n"
            f"Papers that state this gap:\n{src}\n\n"
            f"Write {n} different research titles that would fill this gap.\n"
            'Return JSON: {"titles": ["...", "..."]}')


def usable_title(t: str) -> bool:
    """Rejects placeholders ("...", "<title>") and stubs under four words."""
    t = str(t or "").strip()
    return len(re.findall(r"[^\W\d_]{2,}", t)) >= 4 and not re.search(r"\.\.\.|<[^>]*>|^\W*$", t)


def _parse_titles(raw: str) -> List[str]:
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        return []
    try:
        obj = json.loads(m.group(0))
    except ValueError:
        return []
    items = obj.get("titles") if isinstance(obj, dict) else None
    out = [re.sub(r"\s+", " ", str(t)).strip()[:300] for t in items or []]
    return [t for t in out if usable_title(t)][:5]


def model_titles(gap: Dict[str, Any], topic: str, client: Any, n: int = 2) -> List[str]:
    if client is None or not getattr(client, "is_configured", True):
        return []
    try:
        resp = client.call(system=_TITLE_SYSTEM, user=_title_prompt(gap, topic, n),
                           max_tokens=400, temperature=0.7, json_mode=True)
    except Exception:  # noqa: BLE001
        return []
    if not getattr(resp, "success", False):
        return []
    return _parse_titles(getattr(resp, "text", "") or "")[:n]


# ── checks ───────────────────────────────────────────────────────────────────

def check_title(tool: Any, title: str, topic: str = "",
                pool: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Check one title: compare it with the papers already read for this
    topic (`pool`, free) and with one live search for the title itself.

    One search per title, not three: a request offers ~10 titles, and three
    searches each (five paper sites per search) was ~150 calls a request,
    which tripped the sites' rate limits and left most titles unchecked
    (measured 2026-12-23: 3 of 40 checked). The topic's own papers are the
    likeliest close matches, and they are already in hand."""
    import idea_cards
    import literature
    idea = {"title": title}
    papers, status = idea_cards.search_idea(tool, idea, n=1, limit=5) if tool is not None else ([], {})
    # Offline-index neighbours are not evidence (often unrelated): drop them.
    papers = [p for p in papers if p.get("via") in idea_cards.CHECKED_VIA]
    q = literature.idea_query(idea) if hasattr(literature, "idea_query") else title
    real_pool = [dict(p) for p in pool or [] if p.get("via") in idea_cards.CHECKED_VIA]
    if real_pool:
        for p, sim in zip(real_pool, literature._similarity(q, real_pool)):
            p["similarity"] = sim
        seen = {str(p.get("title") or "").lower() for p in papers}
        papers = sorted(papers + [p for p in real_pool if str(p.get("title") or "").lower() not in seen],
                        key=lambda p: float(p.get("similarity") or 0), reverse=True)[:5]
        live_ok = bool((status or {}).get("answered")) or (status or {}).get("via") in ("cache", "web_search")
        status = dict(status or {})
        status.setdefault("answered", ["papers read for this topic"])
    else:
        live_ok = True
    checked = idea_cards.is_checked(papers, status)
    lab = idea_cards.lexical_label(papers, status)
    top = papers[0] if papers else {}
    label = lab.get("label", "unchecked")
    why = lab.get("why", "")
    # A title that restates an existing paper's title is Known, whatever the
    # abstract-based similarity says.
    twin = max(papers, key=lambda p: title_overlap(title, str(p.get("title") or "")), default=None)
    if twin is not None and title_overlap(title, str(twin.get("title") or "")) >= PARAPHRASE_AT:
        label, top = "known", twin
        why = f"Almost the same title as “{twin.get('title')}”."
    if label == "new" and not live_ok:
        # "No close paper" needs a search for the title itself; the topic's
        # papers alone cannot show that.
        label, checked = "unchecked", False
    return {
        "title": title,
        "checked": checked,
        "label": label,
        "why": why,
        "closest_similarity": round(float(top.get("similarity") or 0.0), 3) if top else 0.0,
        "closest": _cite(top) if top else {},
        "queries": (status or {}).get("queries") or [],
        # False: the title's own search got no answer, so it was compared
        # only with the papers already read for the topic.
        "live_search": bool(live_ok),
    }


def later_work(tool: Any, gap: Dict[str, Any], topic: str) -> Optional[Dict[str, Any]]:
    """A newer paper that may already fill a stated gap, or None."""
    years = [s.get("year") for s in gap.get("sources") or [] if isinstance(s.get("year"), int)]
    if not years or tool is None:
        return None
    q = f"{gap.get('outcome') or ''} {topic}".strip()
    try:
        papers = tool.search(q, limit=6, agent="gap_flow", purpose="later work")
    except Exception:  # noqa: BLE001
        return None
    src_titles = {str(s.get("title") or "").lower() for s in gap.get("sources") or []}
    for p in papers:
        if (isinstance(p.get("year"), int) and p["year"] > max(years)
                and float(p.get("similarity") or 0) >= LATER_WORK_AT
                and str(p.get("title") or "").lower() not in src_titles):
            return _cite(p)
    return None


def check_gap(tool: Any, statement: str, field: str = "") -> Dict[str, Any]:
    """Check a gap someone claims (a supervisor pasting a student's
    sentence). Two searches: the claim itself, and the claim with "research
    gaps". Returns a verdict built only from the papers those searches
    returned:

      addressed      a paper is very close to the claim: someone seems to have done it
      still_stated   papers' own authors name this gap, and no very close paper was found
      no_close_work  nothing close and nobody names it: it may be open, or just unusual wording
      unchecked      no paper site answered
    """
    import gap_mining
    import idea_cards
    import literature
    statement = re.sub(r"\s+", " ", str(statement or "")).strip()[:600]
    field = re.sub(r"\s+", " ", str(field or "")).strip()[:200]
    out: Dict[str, Any] = {"statement": statement, "field": field, "verdict": "unchecked", "closest": [],
                           "stated_by": [], "papers": []}
    if not statement or tool is None:
        return out
    query = literature.idea_query({"title": f"{statement} {field}".strip()})
    queries = [query, f"{query} research gaps"]
    answered = False
    found: List[List[Dict[str, Any]]] = []

    def _s(q: str):
        try:
            return tool.search_with_status(q, limit=PAPERS_PER_QUERY, agent="gap_flow", purpose="gap check")
        except Exception:  # noqa: BLE001
            return [], {}
    with ThreadPoolExecutor(max_workers=2) as ex:
        for papers, st in ex.map(_s, queries):
            found.append(papers)
            answered = answered or idea_cards.is_checked(papers, st)
    papers = literature.merge(*found, cap=MAX_PAPERS)
    for p, sim in zip(papers, literature._similarity(query, papers)):
        p["similarity"] = sim
    papers.sort(key=lambda p: float(p.get("similarity") or 0), reverse=True)
    out["papers"] = [_cite(p) for p in papers]
    if not answered:
        return out
    out["closest"] = [_cite(p) for p in papers[:3]]
    topic = f"{statement} {field}".strip()
    # Only gap sentences that resemble the claim count as "authors name
    # this gap"; sharing the field's words is not enough.
    stated = [g for g in gap_mining.stated_gaps(papers, topic, max_gaps=8, min_topic=0.4)
              if title_overlap(statement, g.statement) >= CLAIM_MATCH_AT][:3]
    out["stated_by"] = [{"quote": g.statement, "status": g.status, "sources": g.sources,
                         "match": round(title_overlap(statement, g.statement), 2)} for g in stated]
    # A paper that itself names the gap is close to the claim by wording
    # alone; only other papers count as "someone did it".
    # …unless that paper names it only as its own starting point (it may be
    # the paper that fills it), which is reported as "close".
    naming = {str(x.get("title") or "").lower() for g in stated if g.status == "open" for x in g.sources}
    others = [p for p in papers if str(p.get("title") or "").lower() not in naming]
    top = float(others[0].get("similarity") or 0) if others else 0.0
    if top >= idea_cards.KNOWN_AT:
        out["verdict"] = "addressed"
    elif stated:
        out["verdict"] = "still_stated"
    else:
        out["verdict"] = "no_close_work"
    out["max_similarity"] = round(top, 3)
    return out


# ── the flow ─────────────────────────────────────────────────────────────────

_RESULTS: Dict[str, Any] = {}          # topic key → (saved_at, result)
_RESULTS_LOCK = threading.Lock()
_INFLIGHT: Dict[str, threading.Event] = {}
RESULT_TTL_S = 6 * 3600.0
RESULT_CACHE_MAX = 2000


def _result_key(topic: str, source: str, max_gaps: int, titles_per_gap: int) -> str:
    return f"{re.sub(r'[^a-z0-9]+', ' ', topic.lower()).strip()}|{source}|{max_gaps}|{titles_per_gap}"


def cached_result(key: str) -> Optional[Dict[str, Any]]:
    with _RESULTS_LOCK:
        hit = _RESULTS.get(key)
        if hit and time.time() - hit[0] < RESULT_TTL_S:
            return json.loads(hit[1])
    return None


def _store_result(key: str, res: Dict[str, Any]) -> None:
    # Only a full answer is worth sharing: a run where no paper site
    # answered, or a title was left unchecked, should be tried again.
    if not res.get("papers") or any(t.get("label") == "unchecked" for t in res.get("titles") or []):
        return
    with _RESULTS_LOCK:
        if len(_RESULTS) >= RESULT_CACHE_MAX:
            for k in sorted(_RESULTS, key=lambda k: _RESULTS[k][0])[: RESULT_CACHE_MAX // 10]:
                _RESULTS.pop(k, None)
        _RESULTS[key] = (time.time(), json.dumps(res, ensure_ascii=False))


def find_gaps_and_titles(topic: str, *, tool: Any, client: Any = None, on_event: Optional[EventFn] = None,
                         max_gaps: int = 5, titles_per_gap: int = 2, use_cache: bool = False) -> Dict[str, Any]:
    """With use_cache=True, the same topic asked again within RESULT_TTL_S
    (by any user of this process) is answered from memory, and users asking
    the same topic at the same moment wait for one run instead of starting
    their own (50 identical requests made 112 duplicate searches in the
    Round 2 load test)."""
    if not use_cache:
        return _find(topic, tool=tool, client=client, on_event=on_event, max_gaps=max_gaps,
                     titles_per_gap=titles_per_gap)
    src = "model" if client is not None and getattr(client, "is_configured", True) else "template"
    key = _result_key(re.sub(r"\s+", " ", str(topic or "")).strip(), src, max_gaps, titles_per_gap)
    for _ in range(2):
        hit = cached_result(key)
        if hit is not None:
            hit["from_cache"] = True
            for kind in ("papers", "gaps", "titles"):
                _emit(on_event, kind, hit.get(kind) or [])
            _emit(on_event, "done", hit)
            return hit
        with _RESULTS_LOCK:
            waiting = _INFLIGHT.get(key)
            if waiting is None:
                _INFLIGHT[key] = threading.Event()
        if waiting is None:
            break
        waiting.wait(60.0)          # someone else is running this topic
    try:
        res = _find(topic, tool=tool, client=client, on_event=on_event, max_gaps=max_gaps,
                    titles_per_gap=titles_per_gap)
        _store_result(key, res)
        return res
    finally:
        with _RESULTS_LOCK:
            ev = _INFLIGHT.pop(key, None)
        if ev is not None:
            ev.set()


def _find(topic: str, *, tool: Any, client: Any = None, on_event: Optional[EventFn] = None,
          max_gaps: int = 5, titles_per_gap: int = 2) -> Dict[str, Any]:
    import gap_mining

    t0 = time.time()
    timings: Dict[str, float] = {}
    notes: List[str] = []
    topic = re.sub(r"\s+", " ", str(topic or "")).strip()
    papers: List[Dict[str, Any]] = []
    if tool is not None and topic:
        # Two searches side by side: the topic itself, and the topic with
        # "research gaps", which surfaces the reviews and discussion
        # sections where authors name what is missing. Measured on 5 of the
        # fixed topics, the second query found gaps where the first found
        # none (groundwater 0 → 5, post-war housing 0 → 3).
        queries = gap_queries(topic)

        def _search(q: str) -> List[Dict[str, Any]]:
            try:
                return tool.search(q, limit=PAPERS_PER_QUERY, agent="gap_flow", purpose="gap mining")
            except Exception as e:  # noqa: BLE001
                notes.append(f"paper search failed: {type(e).__name__}")
                return []
        with ThreadPoolExecutor(max_workers=len(queries)) as ex:
            found = list(ex.map(_search, queries))
        try:
            import literature
            papers = literature.merge(*found, cap=MAX_PAPERS)
        except Exception:  # noqa: BLE001
            papers = [p for f in found for p in f][:MAX_PAPERS]
    timings["papers"] = round(time.time() - t0, 2)
    _emit(on_event, "papers", papers)

    # limit=len(papers): mine_gaps keeps 10 papers by default, which threw
    # away most of the second query's papers and left 4 of 10 test topics
    # with no gap (Round 2 audit).
    rep = gap_mining.mine_gaps(topic, papers=papers, client=client, max_gaps=max_gaps,
                               limit=max(10, len(papers)))
    notes.extend(rep.notes)
    # Without a model, the contradiction / empty-cell gaps come from a small
    # ML-only vocabulary and read as made-up ("X is reported for medicine but
    # not for scientific literature"): only author-stated gaps are shown.
    kept = [g for g in rep.gaps if g.kind == "stated" or rep.extractor != "heuristic"]
    gaps = [g.to_dict() for g in kept]
    timings["gaps"] = round(time.time() - t0, 2)
    _emit(on_event, "gaps", gaps)

    source = "model" if client is not None and getattr(client, "is_configured", True) else "template"

    def _titles_for(g: Dict[str, Any]) -> List[str]:
        if source == "model":
            return model_titles(g, topic, client, titles_per_gap)
        # No model: word-shuffled drafts were judged unusable as thesis
        # titles (0 of 12, Round 2 critic), so none is shown unless a
        # deployment turns drafts on.
        return template_titles(g, topic, titles_per_gap) if template_drafts() else []

    if gaps:
        with ThreadPoolExecutor(max_workers=min(5, len(gaps))) as ex:
            per_gap = list(ex.map(_titles_for, gaps))
    else:
        per_gap = []
    titles: List[Dict[str, Any]] = []
    seen_titles: set = set()
    for gi, (g, ts) in enumerate(zip(gaps, per_gap)):
        kept = 0
        for t in ts:
            key = re.sub(r"\W+", " ", t.lower()).strip()
            if key in seen_titles:
                continue
            seen_titles.add(key)
            kept += 1
            titles.append({"title": t, "gap_index": gi, "gap": g.get("statement"), "label": "checking"})
        if not kept:
            g["no_title_reason"] = "model" if source == "template" else "empty"
    timings["titles"] = round(time.time() - t0, 2)
    _emit(on_event, "titles", titles)

    # Title checks and later-work checks run side by side; their events are
    # sent from this (the caller's) thread so a screen can redraw on each.
    def _check(i: int) -> tuple:
        try:
            return ("title", i, check_title(tool, titles[i]["title"], topic, pool=papers))
        except Exception as e:  # noqa: BLE001
            return ("title", i, {"label": "unchecked", "checked": False, "why": f"check failed: {type(e).__name__}"})

    def _later(i: int) -> tuple:
        return ("gap", i, later_work(tool, gaps[i], topic))

    if titles or gaps:
        from concurrent.futures import as_completed
        with ThreadPoolExecutor(max_workers=max(1, min(8, len(titles) + len(gaps)))) as ex:
            jobs = [ex.submit(_check, i) for i in range(len(titles))]
            if tool is not None:
                stated = [i for i, g in enumerate(gaps) if g.get("kind") == "stated"][:MAX_LATER_CHECKS]
                jobs += [ex.submit(_later, i) for i in stated]
            for j in as_completed(jobs):
                try:
                    kind, i, res = j.result()
                except Exception:  # noqa: BLE001
                    continue
                if kind == "title":
                    titles[i].update(res)
                    _emit(on_event, "title_checked", titles[i])
                elif res:
                    gaps[i]["later_work"] = res
                    _emit(on_event, "gap_updated", gaps[i])
    for t in titles:
        if t.get("label") == "checking":
            t.update(label="unchecked", checked=False)
    timings["full"] = round(time.time() - t0, 2)
    result = {"topic": topic, "papers": papers, "gaps": gaps, "titles": titles,
              "title_source": source, "extractor": rep.extractor, "notes": notes, "timings": timings}
    _emit(on_event, "done", result)
    return result
