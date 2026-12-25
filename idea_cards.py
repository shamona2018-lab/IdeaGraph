"""
idea_cards.py — what a first-time user needs on every idea card.

Phase 1 of the idea-engine plan (docs/idea-engine/plan.md). The baseline
(benchmarks/results/phase0_baseline_2026-10-18.md) found that no shown idea
carried a checked novelty label, "why this is new" was a 100-word paragraph,
and no idea said how to actually do it. This module adds three things, each
usable on its own and each safe without a model:

  novelty label   Known / Adjacent / New / Unchecked, decided from the papers
                  a live literature search returned for the idea
                  (literature.LiteratureTool). A cheap model call can refine
                  the label for the top ideas, but it may only cite the papers
                  it was shown, so a reference is never invented. When no
                  paper source answered the label is Unchecked, never New.
  why new         one plain sentence (<= 30 words) for the card; the long
                  provenance paragraph stays under "Details".
  method routes   3 ways to carry the idea out, each with its trade-off, the
                  data it needs, the main risk and a first experiment, plus a
                  two-sentence plain-language summary of the idea.

Public API
  LABELS, LABEL_STYLE, label_key(value)
  lexical_label(papers, status)             -> label dict (no model)
  check_novelty(idea, papers, status, client, topic="") -> label dict
  idea_queries(idea, n) / search_idea(tool, idea, n)  -> several searches per idea
  design_routes(idea, topic, client)        -> {"routes": [...], "plain_summary": str} | None
  one_line_why(cand_dict)                   -> str
  first_sentence(text, max_words)           -> str
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

LABELS = ("known", "adjacent", "new", "unchecked")

# Text and colour for each label. Plain words first; the note says what it
# means for the user's next step.
LABEL_STYLE: Dict[str, Dict[str, str]] = {
    "known":     {"text": "Known", "icon": "🔴", "color": "#dc2626",
                  "note": "A paper already does this. Read it before going further."},
    "adjacent":  {"text": "Adjacent", "icon": "🟡", "color": "#d97706",
                  "note": "Close work exists; the idea needs a clear difference."},
    "new":       {"text": "New", "icon": "🟢", "color": "#059669",
                  "note": "No close paper found in the sources searched today."},
    "unchecked": {"text": "Unchecked", "icon": "⚪", "color": "#64748b",
                  "note": "No paper source answered, so novelty is unknown."},
}

def label_key(value: Any) -> str:
    """'known' / 'adjacent' / 'new' / 'unchecked' from a label dict, a display
    string ("New", as novelty_agents stamps it) or a key; '' when unknown."""
    if isinstance(value, dict):
        value = value.get("label")
    v = str(value or "").strip().lower()
    return v if v in LABELS else ""


# Lexical cut-offs on literature._similarity (TF cosine between the idea's
# search query and a paper's title + abstract). Only used when no model is
# available or the model's answer is unusable; deliberately cautious, so a
# borderline idea reads Adjacent rather than New.
KNOWN_AT = 0.50
ADJACENT_AT = 0.25
CHECKED_VIA = ("live", "cache", "web_search")
WHY_MAX_WORDS = 30
N_ROUTES = 3


# ── helpers ──────────────────────────────────────────────────────────────────

def _parse_json(raw: str) -> Optional[Dict[str, Any]]:
    raw = (raw or "").strip()
    if not raw:
        return None
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def first_sentence(text: Any, max_words: int = WHY_MAX_WORDS) -> str:
    """First sentence of `text`, cut on a word boundary to max_words."""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t:
        return ""
    t = re.split(r"(?<=[.!?])\s+", t, maxsplit=1)[0]
    words = t.split()
    if len(words) > max_words:
        t = " ".join(words[:max_words]).rstrip(",;:") + "…"
    return t


def _cite(p: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: p.get(k) for k in ("title", "authors", "authors_cut", "year", "venue", "url", "doi", "source", "via")
           if p.get(k) not in (None, "", [])}
    if isinstance(p.get("similarity"), (int, float)):
        out["similarity"] = round(float(p["similarity"]), 3)
    return out


def is_checked(papers: List[Dict[str, Any]], status: Optional[Dict[str, Any]]) -> bool:
    """A check counts when a paper source answered (even with no hits) or a
    returned paper came from a live, cached or web search."""
    st = status or {}
    if st.get("answered"):
        return True
    if st.get("via") in ("cache", "web_search"):
        return True
    return any(p.get("via") in CHECKED_VIA for p in papers or [])


# ── several searches per idea ────────────────────────────────────────────────

_QSTOP = {"the", "a", "an", "of", "and", "or", "to", "in", "on", "for", "by", "with", "from", "that",
          "this", "is", "are", "be", "it", "its", "as", "at", "into", "than", "then", "will", "can",
          "we", "our", "their", "they", "which", "when", "how", "use", "using", "uses", "used"}
# Research-method words describe how an idea is tested, not what it is about.
# They pull in unrelated methods papers and read as jargon in the search log.
_QMETHOD = {"provenance", "ablation", "ablations", "falsification", "falsify", "falsified", "baseline",
            "baselines", "hypothesis", "hypothesise", "hypothesize", "novel", "novelty", "mechanism",
            "mechanisms", "experiment", "experiments", "pilot", "study", "approach", "framework",
            "method", "methods", "results", "result", "significant", "significantly", "measure",
            "measured", "outcome", "outcomes", "propose", "proposed", "test", "tested", "testing"}


def _content_words(text: Any, n: int) -> str:
    words = re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", re.sub(r"\[[^\]]*\]", " ", str(text or "")))
    out: List[str] = []
    for w in words:
        if w.lower() in _QSTOP or w.lower() in _QMETHOD or w.lower() in (x.lower() for x in out):
            continue
        out.append(w)
        if len(out) >= n:
            break
    return " ".join(out)


def idea_queries(idea: Dict[str, Any], n: int = 3) -> List[str]:
    """Up to `n` different queries for one idea: its title query, then its
    mechanism, then its hypothesis. One title search misses papers that
    describe the same mechanism in other words, which is how an idea gets
    wrongly called New."""
    try:
        import literature
        qs = [literature.idea_query(idea)]
    except Exception:  # noqa: BLE001
        qs = [_content_words(idea.get("title"), 14)]
    for k in ("mechanism", "hypothesis", "method"):
        qs.append(_content_words(idea.get(k), 12))
    out: List[str] = []
    for q in qs:
        q = q.strip()
        if len(q.split()) >= 3 and q.lower() not in (x.lower() for x in out):
            out.append(q)
        if len(out) >= max(1, n):
            break
    return out


def search_idea(tool: Any, idea: Dict[str, Any], n: int = 3, limit: int = 5,
                agent: str = "") -> "tuple[List[Dict[str, Any]], Dict[str, Any]]":
    """Run idea_queries(idea, n) through a LiteratureTool and merge the hits.
    A paper found by several queries keeps its highest similarity; the
    sources that answered any query count as answered."""
    if tool is None:
        return [], {}
    merged: Dict[str, Dict[str, Any]] = {}
    answered: List[str] = []
    vias: List[str] = []
    queries = idea_queries(idea, n)

    def _one(q: str):
        try:
            return tool.search_with_status(q, limit=limit, agent=agent, purpose="novelty label")
        except Exception:  # noqa: BLE001
            return None
    # The queries run side by side: each waits up to the literature deadline,
    # so three in a row would triple the wait (round ten, measured on a PC).
    if len(queries) > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=len(queries)) as ex:
            answers = list(ex.map(_one, queries))
    else:
        answers = [_one(q) for q in queries]
    for res in answers:
        if not res:
            continue
        papers, st = res
        vias.append(str(st.get("via") or "none"))
        for s in st.get("answered") or []:
            if s not in answered:
                answered.append(s)
        for p in papers:
            key = (str(p.get("doi") or "").lower() or re.sub(r"\W+", " ", str(p.get("title") or "").lower()).strip())
            if not key:
                continue
            old = merged.get(key)
            if old is None or float(p.get("similarity") or 0) > float(old.get("similarity") or 0):
                merged[key] = dict(p)
    papers = sorted(merged.values(), key=lambda p: float(p.get("similarity") or 0), reverse=True)[:limit]
    via = next((v for v in ("live", "web_search", "cache", "offline_index") if v in vias), "none")
    status: Dict[str, Any] = {"via": via, "queries": queries, "n": len(papers)}
    if answered:
        status["answered"] = answered
    return papers, status


# ── novelty label ────────────────────────────────────────────────────────────

def lexical_label(papers: List[Dict[str, Any]], status: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    real = [p for p in papers or [] if p.get("via") in CHECKED_VIA or (status or {}).get("answered")]
    real = [p for p in real if p.get("via") != "offline_index"]
    if not is_checked(papers, status):
        return {"label": "unchecked", "why": "", "closest": [], "method": "none",
                "sources": list((status or {}).get("answered") or [])}
    real.sort(key=lambda p: float(p.get("similarity") or 0.0), reverse=True)
    top = real[0] if real else None
    s = float(top.get("similarity") or 0.0) if top else 0.0
    label = "known" if s >= KNOWN_AT else "adjacent" if s >= ADJACENT_AT else "new"
    if label == "new":
        why = "No close paper found" + (f"; the nearest is “{top['title']}”." if top else " in the sources searched.")
    else:
        why = f"Closest paper: “{top['title']}”" + (f" ({top['year']})" if top.get("year") else "") + "."
    return {"label": label, "why": first_sentence(why), "closest": [_cite(p) for p in real[:3]],
            "method": "lexical", "max_similarity": round(s, 3),
            "sources": list((status or {}).get("answered") or []) or sorted({p.get("source", "") for p in real} - {""})}


_NOVELTY_SYSTEM = (
    "You are a careful novelty checker. You compare one idea with a few papers a search returned "
    "and decide whether the idea is already known. You only use the papers given; you never cite "
    "anything else. Reply with JSON only."
)


def _novelty_prompt(idea: Dict[str, Any], papers: List[Dict[str, Any]], topic: str) -> str:
    plist = "\n".join(
        f"[P{i}] {p.get('title', '')}" + (f" ({p['year']})" if p.get("year") else "")
        + (f"\n     {str(p.get('abstract') or '')[:400]}" if p.get("abstract") else "")
        for i, p in enumerate(papers, 1))
    return (
        f"Topic: {topic}\n\n"
        f"Idea\nTitle: {idea.get('title', '')}\n"
        f"Hypothesis: {str(idea.get('hypothesis') or '')[:500]}\n"
        f"Method: {str(idea.get('method') or '')[:700]}\n\n"
        f"Papers a literature search returned for this idea:\n{plist}\n\n"
        "Decide:\n"
        "- known: one paper already does essentially this (same mechanism on the same problem)\n"
        "- adjacent: papers share the mechanism or the problem but not both, or the idea is a plain "
        "combination of two of them\n"
        "- new: none of the papers is close\n"
        "Then write one plain sentence (at most 25 words, no jargon) a student would understand, "
        "saying why it is new or what already exists. Name the closest paper by its [P#] only.\n\n"
        'Return JSON: {"label": "<one of: adjacent, known, new>", "closest": "<P1, P2 ... or none>", '
        '"why_new": "<one plain sentence, at most 25 words>"}'
    )


def check_novelty(idea: Dict[str, Any], papers: List[Dict[str, Any]], status: Optional[Dict[str, Any]],
                  client: Any = None, topic: str = "", model_override: Optional[str] = None) -> Dict[str, Any]:
    """Label one idea. Lexical first; a model refines it when the idea was
    checked against at least one real paper and a client is ready."""
    base = lexical_label(papers, status)
    shown = [p for p in papers or [] if p.get("via") != "offline_index"][:4]
    if base["label"] == "unchecked" or not shown or client is None:
        return base
    if not getattr(client, "is_configured", True):
        return base
    try:
        kw: Dict[str, Any] = dict(max_tokens=300, temperature=0.1, json_mode=True)
        if model_override:
            kw["model_override"] = model_override
        resp = client.call(system=_NOVELTY_SYSTEM, user=_novelty_prompt(idea, shown, topic), **kw)
    except Exception:  # noqa: BLE001
        return base
    obj = _parse_json(getattr(resp, "text", "") or "") if getattr(resp, "success", False) else None
    if not obj:
        return base
    label = str(obj.get("label") or "").strip().lower()
    if label not in ("known", "adjacent", "new"):
        return base
    closest: List[Dict[str, Any]] = []
    m = re.search(r"P(\d+)", str(obj.get("closest") or ""))
    if m and 1 <= int(m.group(1)) <= len(shown):
        closest = [_cite(shown[int(m.group(1)) - 1])]
    if label in ("known", "adjacent") and not closest:
        closest = base["closest"][:1]          # a "known" claim must point at a real paper
        if not closest:
            return base
    # The sentence may only mention papers by [P#]; turn those into titles and
    # drop any other bracketed reference the model invented.
    why = str(obj.get("why_new") or "")

    def _sub(mm: re.Match) -> str:
        k = int(mm.group(1))
        return f"“{shown[k - 1]['title']}”" if 1 <= k <= len(shown) else ""
    why = re.sub(r"\[?P(\d+)\]?", _sub, why)
    why = first_sentence(why) or base["why"]
    out = dict(base)
    out.update(label=label, why=why, method="model",
               closest=closest + [c for c in base["closest"] if c.get("title") not in {x.get("title") for x in closest}][:2])
    return out


# ── method routes ────────────────────────────────────────────────────────────

_ROUTES_SYSTEM = (
    "You are a method designer. For one idea you lay out genuinely different ways to carry it out, "
    "so the reader can choose by budget, data and risk. Plain language; specific, not generic. "
    "Reply with JSON only."
)


def _routes_prompt(idea: Dict[str, Any], topic: str) -> str:
    return (
        f"Topic: {topic}\n\n"
        f"Idea\nTitle: {idea.get('title', '')}\n"
        f"Hypothesis: {str(idea.get('hypothesis') or '')[:500]}\n"
        f"Method: {str(idea.get('method') or '')[:800]}\n\n"
        f"Give {N_ROUTES} different routes to carry out this idea (for example: a cheap pilot with "
        "existing data, a full study that collects new data, a simulation or theory route). Routes must "
        "differ in approach, not just in size. For each: what you do, the trade-off, the data needed, "
        "the main risk, and the first experiment someone could run in a week or two.\n"
        "Also write a two-sentence plain-language summary of the idea for a non-expert.\n\n"
        'Return JSON: {"plain_summary": "<two plain sentences>", "routes": [{"name": "<short name>", '
        '"approach": "<what you do, one or two sentences>", "trade_off": "<what you gain and give up>", '
        '"data_needed": "<data or resources>", "main_risk": "<what could go wrong>", '
        '"first_experiment": "<a concrete first step>", "effort": "<one of: low, medium, high>"}]}'
    )


# Same keys as novelty_agents (PR #23) so both engines' routes render the same way.
ROUTE_FIELDS = ("name", "approach", "trade_off", "data_needed", "main_risk", "first_experiment", "effort")


def _clean_route(r: Any) -> Optional[Dict[str, str]]:
    if not isinstance(r, dict):
        return None
    r = dict(r)
    if not r.get("trade_off") and r.get("tradeoff"):
        r["trade_off"] = r["tradeoff"]
    out = {k: re.sub(r"\s+", " ", str(r.get(k) or "")).strip()[:400] for k in ROUTE_FIELDS}
    if not out["name"] or not out["approach"]:
        return None
    if out["effort"].lower() not in ("low", "medium", "high"):
        out["effort"] = ""
    else:
        out["effort"] = out["effort"].lower()
    return out


def design_routes(idea: Dict[str, Any], topic: str, client: Any,
                  model_override: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Up to N_ROUTES method routes plus a plain summary; None when no model
    answered usefully (the card then simply has no routes, never fake ones)."""
    if client is None or not getattr(client, "is_configured", True):
        return None
    try:
        kw: Dict[str, Any] = dict(max_tokens=1500, temperature=0.5, json_mode=True)
        if model_override:
            kw["model_override"] = model_override
        resp = client.call(system=_ROUTES_SYSTEM, user=_routes_prompt(idea, topic), **kw)
    except Exception:  # noqa: BLE001
        return None
    obj = _parse_json(getattr(resp, "text", "") or "") if getattr(resp, "success", False) else None
    if not obj:
        return None
    routes = [r for r in (_clean_route(x) for x in (obj.get("routes") or [])) if r][:N_ROUTES]
    if not routes:
        return None
    return {"routes": routes, "plain_summary": re.sub(r"\s+", " ", str(obj.get("plain_summary") or "")).strip()[:500]}


# ── one-line why ─────────────────────────────────────────────────────────────

def one_line_why(cand: Dict[str, Any]) -> str:
    """The card's single line: the checked novelty sentence when there is
    one, else the operator's move applied to this idea's angle."""
    nov = cand.get("novelty") or {}
    if nov.get("why") and nov.get("label") != "unchecked":
        return first_sentence(nov["why"])
    angle = str(cand.get("angle") or "").strip()
    if angle:
        return first_sentence(f"It {angle[0].lower()}{angle[1:]}") if len(angle) > 1 else ""
    why = str(cand.get("why_novel") or "")
    # "Produced by the X agent, which <move>." → "<Move>."
    m = re.match(r"Produced by the .+? agent, which (.+?)\.", why)
    if m:
        move = m.group(1)
        return first_sentence(f"It {move}.")
    return first_sentence(why)


# ── sharpen past the closest paper (round ten) ───────────────────────────────
# Round five's live check found 14 of the top 16 ideas Known or Adjacent: the
# agents write good ideas that sit next to a paper they never saw. The label
# check already knows that paper. Sharpening shows it to one rewrite call and
# asks for the smallest change that makes the idea clearly different from it,
# then searches the rewrite again (three ways) and labels it again. The rewrite
# is only kept when the fresh check says it moved away from the literature
# (see sharpen_gain); the caller also re-judges it, so a vaguer idea that
# escapes the search by saying less does not replace a sharper one.

SHARPEN_FIELDS = ("title", "hypothesis", "mechanism", "method", "falsification_criterion")
SHARPEN_MIN_DROP = 0.05      # same label: the nearest paper must get at least this much further away
_LABEL_RANK = {"known": 0, "adjacent": 1, "new": 2}

_SHARPEN_SYSTEM = (
    "You improve research ideas that turned out to be close to published work. You see the idea and "
    "the papers a search found next to it. You keep the idea's goal and its topic, and you make the "
    "smallest change that makes it clearly different from the closest paper: a different mechanism, "
    "a different problem or population, a different kind of data, or a test the paper never ran. "
    "The result must stay concrete and testable; never make it vaguer to avoid the papers. "
    "Plain language. Reply with JSON only."
)


def _sharpen_prompt(idea: Dict[str, Any], papers: List[Dict[str, Any]], label: str, topic: str) -> str:
    plist = "\n".join(
        f"[P{i}] {p.get('title', '')}" + (f" ({p['year']})" if p.get("year") else "")
        + (f"\n     {str(p.get('abstract') or '')[:500]}" if p.get("abstract") else "")
        for i, p in enumerate(papers, 1))
    fields = "\n".join(f"{k.replace('_', ' ').capitalize()}: {str(idea.get(k) or '')[:700]}"
                       for k in SHARPEN_FIELDS if idea.get(k))
    return (
        f"Topic: {topic}\n\n"
        f"Idea (a novelty check labelled it {label.upper()}):\n{fields}\n\n"
        f"Papers a literature search returned next to this idea, closest first:\n{plist}\n\n"
        "Rewrite the idea so it is clearly different from the closest paper while still answering the "
        "same goal on the same topic. Change what is needed (mechanism, problem, data or test) and keep "
        "the rest. Every field must stay specific: name the variable, the data and the expected result. "
        "Then write one plain sentence (at most 25 words) saying what is now different from the "
        "closest paper, naming it by [P#] only.\n\n"
        'Return JSON: {"title": "<new title>", "hypothesis": "<testable hypothesis>", '
        '"mechanism": "<why it should work>", "method": "<what you would do>", '
        '"falsification_criterion": "<the result that would prove it wrong>", '
        '"closest": "<P1, P2 ... the paper you moved away from>", '
        '"difference": "<one plain sentence, at most 25 words>"}'
    )


def sharpen_idea(idea: Dict[str, Any], novelty: Dict[str, Any], papers: List[Dict[str, Any]],
                 topic: str, client: Any, model_override: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """A rewrite of a Known or Adjacent idea that moves away from its closest
    paper, or None (no model, nothing to move away from, unusable answer).

    The returned idea is a copy of `idea` with the rewritten fields and
    idea["sharpened"] = {"from_label", "from_title", "away_from", "difference"}.
    It has not been checked yet: run search_idea + check_novelty on it and keep
    it only when sharpen_gain(old_label, new_label) is true."""
    label = label_key(novelty)
    shown = [p for p in papers or [] if p.get("via") != "offline_index"][:3]
    if label not in ("known", "adjacent") or not shown or client is None:
        return None
    if not getattr(client, "is_configured", True):
        return None
    try:
        kw: Dict[str, Any] = dict(max_tokens=900, temperature=0.6, json_mode=True)
        if model_override:
            kw["model_override"] = model_override
        resp = client.call(system=_SHARPEN_SYSTEM, user=_sharpen_prompt(idea, shown, label, topic), **kw)
    except Exception:  # noqa: BLE001
        return None
    obj = _parse_json(getattr(resp, "text", "") or "") if getattr(resp, "success", False) else None
    if not obj:
        return None
    new = dict(idea)
    changed = 0
    for k in SHARPEN_FIELDS:
        v = re.sub(r"\s+", " ", str(obj.get(k) or "")).strip()
        if k in ("title", "hypothesis", "method") and len(v.split()) < 3:
            return None                     # a rewrite that drops a core field is not an idea
        if v:
            new[k] = v[:1200]
            changed += int(v != str(idea.get(k) or "").strip())
    if not changed:
        return None
    away = shown[0]
    m = re.search(r"P(\d+)", str(obj.get("closest") or ""))
    if m and 1 <= int(m.group(1)) <= len(shown):
        away = shown[int(m.group(1)) - 1]

    def _sub(mm: re.Match) -> str:
        k = int(mm.group(1))
        return f"“{shown[k - 1]['title']}”" if 1 <= k <= len(shown) else ""
    diff = first_sentence(re.sub(r"\[?P(\d+)\]?", _sub, str(obj.get("difference") or "")))
    new["sharpened"] = {"from_label": label, "from_title": str(idea.get("title") or ""),
                        "away_from": _cite(away), "difference": diff}
    return new


def sharpen_gain(old: Dict[str, Any], new: Dict[str, Any]) -> bool:
    """True when a fresh check of the rewrite is further from the literature:
    a better label (Known → Adjacent → New), or the same label with the
    nearest paper at least SHARPEN_MIN_DROP less similar. An Unchecked
    re-check never counts: a dead search is not evidence of novelty."""
    a, b = label_key(old), label_key(new)
    if a not in _LABEL_RANK or b not in _LABEL_RANK:
        return False
    if _LABEL_RANK[b] != _LABEL_RANK[a]:
        return _LABEL_RANK[b] > _LABEL_RANK[a]
    sa, sb = old.get("max_similarity"), new.get("max_similarity")
    if isinstance(sa, (int, float)) and isinstance(sb, (int, float)):
        return float(sb) <= float(sa) - SHARPEN_MIN_DROP
    return False


def sharpen_line(sharpened: Optional[Dict[str, Any]], lang: str = "en") -> str:
    """One plain line for a card whose idea was sharpened."""
    if not isinstance(sharpened, dict) or not sharpened:
        return ""
    title = str((sharpened.get("away_from") or {}).get("title") or "").strip()
    diff = str(sharpened.get("difference") or "").strip()
    try:
        from i18n import t
        head = t("sharpened_from", lang, paper=title) if title else t("sharpened", lang)
    except Exception:  # noqa: BLE001
        head = f"Sharpened: moved away from “{title}”." if title else "Sharpened."
    return f"{head} {diff}".strip()
