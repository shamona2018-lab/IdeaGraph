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
    """Plain titles from the gap's own words, for when no model is connected."""
    phrase = re.sub(r"\s+", " ", str(gap.get("outcome") or gap.get("method") or "")).strip(" .,;:")
    if gap.get("kind") == "contradiction":
        phrase = f"when {gap.get('method')} changes {gap.get('outcome')}"
    elif gap.get("kind") == "empty_cell":
        phrase = f"{gap.get('method')} for {gap.get('domain')}"
    design = _design_for(f"{topic} {phrase}")
    usable = 2 <= len(phrase.split()) <= 10 and not _FINITE.search(phrase)
    if not usable:
        out = [f"{_cap(topic)}: what remains unexplained? A {design}",
               f"Open questions in {topic}: a {design}"]
    else:
        out = [f"{_cap(phrase)}: a {design} on {topic}",
               f"Explaining {phrase}: evidence from a {design}",
               f"{_cap(topic)}: closing the gap on {phrase}"]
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


def _parse_titles(raw: str) -> List[str]:
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        return []
    try:
        obj = json.loads(m.group(0))
    except ValueError:
        return []
    items = obj.get("titles") if isinstance(obj, dict) else None
    return [re.sub(r"\s+", " ", str(t)).strip() for t in items or [] if str(t).strip()][:5]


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
    q = literature.idea_query(idea) if hasattr(literature, "idea_query") else title
    real_pool = [dict(p) for p in pool or [] if p.get("via") in idea_cards.CHECKED_VIA]
    if real_pool:
        for p, sim in zip(real_pool, literature._similarity(q, real_pool)):
            p["similarity"] = sim
        seen = {str(p.get("title") or "").lower() for p in papers}
        papers = sorted(papers + [p for p in real_pool if str(p.get("title") or "").lower() not in seen],
                        key=lambda p: float(p.get("similarity") or 0), reverse=True)[:5]
        status = dict(status or {})
        status.setdefault("answered", ["papers read for this topic"])
    checked = idea_cards.is_checked(papers, status)
    lab = idea_cards.lexical_label(papers, status)
    top = papers[0] if papers else {}
    return {
        "title": title,
        "checked": checked,
        "label": lab.get("label", "unchecked"),
        "why": lab.get("why", ""),
        "closest_similarity": round(float(top.get("similarity") or 0.0), 3) if top else 0.0,
        "closest": _cite(top) if top else {},
        "queries": (status or {}).get("queries") or [],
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


# ── the flow ─────────────────────────────────────────────────────────────────

def find_gaps_and_titles(topic: str, *, tool: Any, client: Any = None, on_event: Optional[EventFn] = None,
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

    rep = gap_mining.mine_gaps(topic, papers=papers, client=client, max_gaps=max_gaps)
    notes.extend(rep.notes)
    gaps = [g.to_dict() for g in rep.gaps]
    timings["gaps"] = round(time.time() - t0, 2)
    _emit(on_event, "gaps", gaps)

    source = "model" if client is not None and getattr(client, "is_configured", True) else "template"
    titles: List[Dict[str, Any]] = []
    for gi, g in enumerate(gaps):
        ts = model_titles(g, topic, client, titles_per_gap) if source == "model" else []
        if not ts:
            ts = template_titles(g, topic, titles_per_gap)
            if source == "model":
                notes.append("model gave no titles for a gap; template used")
        for t in ts:
            titles.append({"title": t, "gap_index": gi, "gap": g.get("statement"), "label": "checking"})
    timings["titles"] = round(time.time() - t0, 2)
    _emit(on_event, "titles", titles)

    # Title checks and later-work checks run side by side.
    def _check(i: int) -> None:
        res = check_title(tool, titles[i]["title"], topic, pool=papers)
        titles[i].update(res)
        _emit(on_event, "title_checked", titles[i])

    def _later(i: int) -> None:
        lw = later_work(tool, gaps[i], topic)
        if lw:
            gaps[i]["later_work"] = lw
            _emit(on_event, "gap_updated", gaps[i])

    if tool is not None and (titles or gaps):
        with ThreadPoolExecutor(max_workers=max(1, min(8, len(titles) + len(gaps)))) as ex:
            jobs = [ex.submit(_check, i) for i in range(len(titles))]
            stated = [i for i, g in enumerate(gaps) if g.get("kind") == "stated"][:MAX_LATER_CHECKS]
            jobs += [ex.submit(_later, i) for i in stated]
            for j in jobs:
                try:
                    j.result()
                except Exception:  # noqa: BLE001
                    pass
    timings["full"] = round(time.time() - t0, 2)
    result = {"topic": topic, "papers": papers, "gaps": gaps, "titles": titles,
              "title_source": source, "extractor": rep.extractor, "notes": notes, "timings": timings}
    _emit(on_event, "done", result)
    return result
