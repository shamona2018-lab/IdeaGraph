"""
novelty_swarm_ui.py — Streamlit panel for the Novelty Swarm.

Kept out of app.py so the panel is small enough to read, and so the
pure helpers (presets, call estimate, result summary) are unit-testable
without Streamlit.

Public API:
    PRESETS                                → Dict[id, preset]
    config_for(preset_id, overrides=None)  → SwarmConfig
    estimate_calls(config)                 → int
    summarize(result_dict)                 → dict for the metrics row
    render_swarm_mode(st, results, ideas)  → None   (the panel)

First-run helpers (used by app.py's home screen):
    EXAMPLE_TOPICS                         → clickable starter topics
    onboarding_flags(...)                  → which first-run UI to show
    friendly_error(raw)                    → one plain sentence + next step
    render_provider_banner(st, ...)        → "no AI provider" banner
    render_start_here(st, ...)             → the "Start here" card
"""
from __future__ import annotations

import html
import json
import os
import re
import socket
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from novelty_swarm import (
    SKILLS, DEFAULT_SKILLS, JUDGE_AXES, CROSSOVER_SKILL_ID,
    SwarmConfig, SwarmError, run_swarm, result_to_markdown, _AUTOLOAD,
)
import novelty_swarm as _ns

# ── Demo mode (no API key) ───────────────────────────────────────────────────
# A first-time visitor should be able to press the button and see the swarm
# work before they paste a key. Demo mode starts the repo's stand-in LLM
# (tools/stub_llm.py) inside this process once and points an ordinary
# OpenAICompatClient at it, so every real code path runs; only the prose is
# placeholder, and the UI says so loudly.

DEMO_MODEL = "stub-1"
_demo_lock = threading.Lock()
_demo_state: Dict[str, Any] = {"server": None, "port": None, "client": None}


def provider_ready() -> bool:
    """True when the app has a usable LLM provider configured."""
    try:
        return _ns._client_ready(_ns._resolve_client(_AUTOLOAD))
    except Exception:
        return False


def demo_client() -> Any:
    """Return a client wired to an in-process stand-in LLM (started once)."""
    with _demo_lock:
        if _demo_state["client"] is not None:
            return _demo_state["client"]
        from tools import stub_llm
        from claude_provider import OpenAICompatClient
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = stub_llm.serve(port)
        client = OpenAICompatClient(
            api_key="sk-local-stub", model=DEMO_MODEL,
            base_url=f"http://127.0.0.1:{port}/v1", provider_name="kimi",
            timeout_s=30.0, call_budget=100_000,
        )
        sess = getattr(client, "_session", None)
        if sess is not None:
            sess.trust_env = False          # never route loopback through a corporate proxy
        _demo_state.update(server=server, port=port, client=client)
        return client


def demo_port() -> Optional[int]:
    return _demo_state["port"]


def is_demo_result(d: Dict[str, Any]) -> bool:
    return bool((d or {}).get("demo"))

PRESETS: Dict[str, Dict[str, Any]] = {
    "quick": {
        "label": "⚡ Quick",
        "blurb": "6 agents, 1 idea each. Each idea is checked against real papers and gets "
                 "ways to carry it out. About a minute.",
        "skills": ("analogy", "heretic", "contradiction", "extremum", "future_back", "failure_mode"),
        "n_per_skill": 1, "rounds": 1, "judge": True, "critic": False,
        "prior_art": False, "crossover_pairs": 1, "evidence": True,
        "lit_tool": True, "lit_scouts": False, "lit_prior_work_k": 6,
        "novelty_label_k": 6, "routes_top_k": 3,
        "novelty_queries": 3, "sharpen_top_k": 0,   # Quick promises ideas in about a minute
    },
    "balanced": {
        "label": "⚖️ Balanced",
        "blurb": "A strategist spreads all 12 agents across distinct angles, the top 3 get a "
                 "novelty review and a revision, and the list is ordered for variety. Each idea "
                 "is checked against real papers the agents look up on arXiv, Semantic Scholar, "
                 "OpenAlex, Crossref and PubMed. The default: in a 7-topic test with a blind "
                 "judge it matched the heavier settings at lower cost.",
        "skills": DEFAULT_SKILLS,
        "n_per_skill": 2, "rounds": 1, "judge": True, "critic": False,
        "prior_art": False, "crossover_pairs": 2,
        "plan": True, "review_top_k": 3, "revise": True, "diversity_lambda": 0.75,
        "evidence": True, "lit_tool": True,
        "novelty_label_k": 12, "routes_top_k": 5,
        "novelty_queries": 3, "sharpen_top_k": 3,
    },
    "deep": {
        "label": "🔬 Deep",
        "blurb": "Strategist and obvious-idea fence, two rounds with adaptive re-allocation, "
                 "adversarial critic, prior-art check, 3 combined ideas, review plus revision of the "
                 "top 6, a 6-idea tournament and 3 generations of evolution for the winner. "
                 "Slow and thorough.",
        "skills": DEFAULT_SKILLS,
        "n_per_skill": 2, "rounds": 2, "judge": True, "critic": True,
        "prior_art": True, "crossover_pairs": 3,
        "plan": True, "review_top_k": 6, "revise": True, "diversity_lambda": 0.7,
        "fence": True, "tournament_top_k": 6, "evolve_generations": 3, "evidence": True,
        "lit_tool": True, "lit_prior_work_k": 30,
        "novelty_label_k": 30, "routes_top_k": 10,
        "novelty_queries": 3, "sharpen_top_k": 6,
    },
}
PRESET_LINE_AR: Dict[str, str] = {
    "quick": "⚡ سريع: 6 وكلاء، فكرة من كل وكيل، تُفحص أمام أبحاث حقيقية. نحو دقيقة.",
    "balanced": "⚖️ متوازن: 12 وكيلًا بزوايا مختلفة، ومراجعة لأفضل ثلاث أفكار وتنقيحها.",
    "deep": "🔬 عميق: جولتان، وناقد، ومنافسة بين أفضل الأفكار. بطيء وشامل.",
}
DEFAULT_PRESET = "balanced"


def config_for(preset_id: str, overrides: Optional[Dict[str, Any]] = None) -> SwarmConfig:
    p = PRESETS.get(preset_id) or PRESETS[DEFAULT_PRESET]
    kw: Dict[str, Any] = {k: v for k, v in p.items() if k not in ("label", "blurb")}
    if overrides:
        kw.update({k: v for k, v in overrides.items() if v is not None})
    kw["skills"] = tuple(s for s in kw.get("skills", DEFAULT_SKILLS) if s in SKILLS)
    return SwarmConfig(**kw)


def estimate_calls(cfg: SwarmConfig) -> int:
    """Rough LLM-call count so the user knows the cost before clicking.
    Skills average ~2 calls per idea (extract + generate); judge is one per
    candidate, critic one per candidate, crossover one per pair."""
    n_ideas = len(cfg.skills) * cfg.n_per_skill * max(1, cfg.rounds)
    calls = n_ideas * 2
    if cfg.judge:
        calls += n_ideas + cfg.crossover_pairs
    if cfg.critic:
        calls += n_ideas
    calls += cfg.crossover_pairs
    if cfg.plan:
        calls += 1
    if cfg.review_top_k > 0:
        k = int(cfg.review_top_k)
        calls += k                              # review
        if cfg.revise:
            calls += k * (2 if cfg.judge else 1)  # rewrite + re-judge
    if cfg.fence:
        calls += 1
    t = min(int(cfg.tournament_top_k or 0), _ns.MAX_TOURNAMENT)
    if t >= 2:
        calls += t * (t - 1)                    # every pair, played twice
    g = int(cfg.evolve_generations or 0)
    if g > 0:
        calls += g * (2 + (2 if cfg.judge else 0) + 2)   # 2 mutations, judge them, duel twice
    if getattr(cfg, "literature", False):
        calls += 1                              # one web search request
    calls += int(getattr(cfg, "ground_top_k", 0) or 0)   # at most one grounding call each
    calls += int(getattr(cfg, "novelty_label_k", 0) or 0)  # one short label call each (cheap model)
    calls += int(getattr(cfg, "routes_top_k", 0) or 0)     # one method-routes call each
    # Sharpening: at most one rewrite, one label and one judge call for each
    # of the top k that came back Known or Adjacent.
    calls += 3 * min(int(getattr(cfg, "sharpen_top_k", 0) or 0), int(getattr(cfg, "novelty_label_k", 0) or 0))
    return int(calls)


def summarize(d: Dict[str, Any]) -> Dict[str, Any]:
    stats = d.get("skill_stats") or {}
    ok = [s for s, v in stats.items() if not v.get("error") and s != CROSSOVER_SKILL_ID]
    failed = [s for s, v in stats.items() if v.get("error")]
    return {
        "ideas": len(d.get("candidates") or []),
        "duplicates": len(d.get("duplicates") or []),
        "agents_ok": int(d.get("agents_used") or 0) if d.get("engine") == "arena" else len(ok),
        "agents_failed": len(failed),
        "failed": failed,
        "llm_calls": int(d.get("llm_calls") or 0),
        "elapsed_s": float(d.get("elapsed_s") or 0.0),
        "judge_mode": d.get("judge_mode") or "heuristic",
    }


def _skill_plain(skill_id: str) -> str:
    """Emoji, name and the move in one line, for the Power-mode picker."""
    if skill_id in SKILLS:
        sk = SKILLS[skill_id]
        return f"{sk.display}: {sk.operator}"
    return _skill_display(skill_id)


def _skill_display(skill_id: str) -> str:
    if skill_id in SKILLS:
        return SKILLS[skill_id].display
    if skill_id == CROSSOVER_SKILL_ID:
        return "🧬 Crossover"
    return skill_id


# Judge axes in plain words for the score chips.
AXIS_LABELS = {"rigor": "how solid", "novelty": "new", "feasibility": "doable", "impact": "impact",
               "clarity": "clear"}


def _tl(st: Any, key: str, **fmt: Any) -> str:
    """Translated UI string for the viewer's language (i18n.py)."""
    from i18n import t, lang
    return t(key, lang(st), **fmt)


def _is_ar(st: Any) -> bool:
    from i18n import lang
    return lang(st) == "ar"


def preset_may_fill_topic(ss: Any, default: str) -> bool:
    """A preset brings its topic only when the user has not typed one: the
    box is empty, or still shows the default or an earlier preset's topic."""
    typed = str(ss.get("_ob_topic") or "").strip() or str(ss.get("_topic_now") or "").strip()
    return typed in ("", default, ss.get("_topic_of_preset"))


def preset_widget_values(p: Any) -> Dict[str, Any]:
    """A saved or built-in run preset as the sidebar's widget values, each
    moved to the nearest value its widget accepts (app.py writes them to
    session state before the widgets are drawn)."""
    def num(v: Any, lo: float, hi: float, default: float) -> float:
        try:
            return min(hi, max(lo, float(v)))
        except (TypeError, ValueError):
            return default
    weeks = num(p.time_weeks, 2, 52, 12)
    return {
        "run_budget": round(num(p.budget_usd, 0.1, 10.0, 2.0), 1),
        "run_iterations": int(num(p.iterations, 3, 50, 20)),
        "run_debate": bool(p.debate_enabled),
        "knob_creativity": round(round(num(p.creativity, 0.0, 1.0, 0.7) * 20) / 20, 2),
        "knob_time": min(PIPE_WEEKS, key=lambda w: abs(w - weeks)),
        "knob_risk": p.risk if p.risk in PIPE_RISKS else "medium",
        "knob_domain": p.domain if p.domain in PIPE_DOMAINS else "auto",
        "knob_repro": bool(p.enable_repro),
        "knob_fmea": bool(p.enable_fmea),
        "knob_adv": bool(p.enable_adversarial),
    }


PIPE_WEEKS = (2, 4, 8, 12, 24, 52)
PIPE_RISKS = ("low", "medium", "high")
PIPE_DOMAINS = ("auto", "ml", "nlp", "vision", "rl", "bio", "graph", "drug", "robotics")
PIPE_DEFAULTS: Dict[str, Any] = {
    "run_budget": 2.0, "run_iterations": 20, "run_debate": False, "knob_creativity": 0.7, "knob_time": 12,
    "knob_risk": "medium", "knob_domain": "auto", "knob_repro": True, "knob_fmea": True, "knob_adv": False,
}


def _axis_label(st: Any, ax: str) -> str:
    key = "c_" + ax
    s = _tl(st, key)
    return AXIS_LABELS.get(ax, ax) if s == key else s


def _score_chip(label: str, value: float, color: str) -> str:
    return (
        f'<span style="display:inline-block;background:{color}14;border:1px solid {color}55;'
        f'color:{color};border-radius:999px;padding:2px 9px;font-size:11px;font-weight:700;'
        f'margin:2px 4px 2px 0">{label} {value:.2f}</span>'
    )


# ── Plain-language progress ──────────────────────────────────────────────────
# A newcomer should see what the agents are doing in words, not a raw log.

_STAGES: Tuple[Tuple[Tuple[str, ...], float, str], ...] = (
    (("start",), 0.02, "Starting the agents"),
    (("literature",), 0.06, "Reading recent papers so the ideas go beyond them"),
    (("plan",), 0.10, "Splitting your topic into different angles of attack"),
    (("fence",), 0.13, "Writing down the obvious ideas, to steer away from them"),
    (("learn", "allocate", "scout", "skill"), 0.18, "Idea agents are writing, each with a different creative move"),
    (("judge", "critic", "prior_art"), 0.55, "Scoring every idea: how new, how useful, how solid"),
    (("dedupe", "crossover"), 0.65, "Merging look-alikes and combining the best ideas"),
    (("review", "revise"), 0.72, "A reviewer is challenging the top ideas; a reviser fixes them"),
    (("ground",), 0.80, "Checking each top idea names a baseline to beat and a way to prove it wrong"),
    (("tournament", "evolve"), 0.88, "The best ideas compete head to head"),
    (("novelty", "routes"), 0.92, "Checking each top idea against real papers and planning how to do it"),
    (("diversify", "evidence"), 0.96, "Ordering the list and citing nearby papers"),
    (("done",), 1.0, "Done"),
)


_VIA_LABEL = {"live": "live search", "cache": "cache", "web_search": "web search",
              "offline_index": "offline index", "none": "nothing found"}


def lit_searches_summary(d: Dict[str, Any], lang: str = "en") -> str:
    """One line on the searches the agents ran, or "" when the tool was off."""
    log = d.get("lit_searches") or []
    if not log:
        return ""
    by: Dict[str, int] = {}
    for e in log:
        by[e.get("via", "none")] = by.get(e.get("via", "none"), 0) + 1
    parts = ", ".join(f"{n} {_VIA_LABEL.get(v, v)}" for v, n in sorted(by.items(), key=lambda t: -t[1]))
    summ = d.get("lit_summary") or {}
    extra = ""
    if summ.get("baselines_linked"):
        extra = f"; {summ['baselines_linked']} idea(s) name a real paper as the baseline to beat"
    from i18n import t as _t
    if lang != "en":
        extra = ""          # the per-source detail below stays in English
    return _t("searches_line", lang, n=len(log), parts=parts, extra=extra)


def _render_lit_searches(st: Any, d: Dict[str, Any]) -> None:
    line = lit_searches_summary(d)
    if not line:
        return
    with st.expander(_tl(st, "searches_title"), expanded=False):
        from i18n import lang as _lang
        st.caption(lit_searches_summary(d, _lang(st)))
        for e in (d.get("lit_searches") or [])[:60]:
            st.markdown(f"- **{e.get('agent') or 'agent'}** ({e.get('purpose', '')}): `{e.get('query', '')}` "
                        f"→ {e.get('n', 0)} paper(s) via {_VIA_LABEL.get(e.get('via', ''), e.get('via', ''))}"
                        + (f"; top: {e['top']}" if e.get("top") else ""))


def preview_markdown(previews: List[Dict[str, Any]], limit: int = 8) -> str:
    """First drafts shown while the swarm is still checking them."""
    rows = [f"**First ideas ({len(previews)}), still being checked:**"]
    for p_ in previews[:limit]:
        title = re.sub(r"\s+", " ", str(p_.get("title") or "")).strip()
        hyp = re.sub(r"\s+", " ", str(p_.get("hypothesis") or "")).strip()
        if len(hyp) > 160:
            hyp = hyp[:160].rsplit(" ", 1)[0] + " …"
        rows.append(f"- **{title}**" + (f" · {hyp}" if hyp else ""))
    if len(previews) > limit:
        rows.append(f"- … and {len(previews) - limit} more")
    return "\n".join(rows)


def _headline(st: Any, text: str) -> str:
    """The progress headline in the viewer's language; "(3 of 12 replied)" becomes "(3/12)"."""
    from i18n import lang, tr
    L = lang(st)
    m = re.fullmatch(r"(.+) \((\d+) of (\d+) replied\)", text)
    return f"{tr(m.group(1), L)} ({m.group(2)}/{m.group(3)})" if m and L != "en" else tr(text, L)


def progress_view(events: List[Dict[str, Any]], n_agents: int = 12) -> Tuple[float, str]:
    """(fraction 0..1, plain-language headline) for the latest swarm event.
    Agent replies move the bar within the writing stage."""
    if not events:
        return 0.0, "Starting the agents"
    ev = events[-1]
    phase = ev.get("phase", "")
    frac, text = 0.02, "Working"
    for i, (phases, f, t) in enumerate(_STAGES):
        if phase in phases:
            frac, text = f, t
            if phase in ("skill", "scout"):
                replied = sum(1 for e in events if e.get("phase") == "skill")
                nxt = _STAGES[i + 1][1]
                frac = f + (nxt - f) * min(1.0, replied / max(1, n_agents))
                text = f"{t} ({min(replied, n_agents)} of {n_agents} replied)"
            break
    if phase == "done" and ev.get("ok") is False:
        text = "Finished without ideas"
    return round(min(1.0, frac), 3), text


def idea_share_text(topic: str, cand: Dict[str, Any]) -> str:
    """A short Markdown card for one idea, for pasting into chat or email."""
    idea = cand.get("idea") or {}
    lines = [f"**{idea.get('title', 'Untitled')}**", ""]
    if topic:
        lines.append(f"_Topic: {topic}_")
        lines.append("")
    lab = label_of(cand)
    why = cand.get("why_new") or idea.get("why_new") or ""
    lines.append(f"{lab['icon']} **{lab['text']}**" + (f": {why}" if why else ""))
    for p_ in (cand.get("novelty") or {}).get("closest") or []:
        if p_.get("title"):
            lines.append(f"  - Closest paper: {p_['title']}" + (f" ({p_['year']})" if p_.get("year") else "")
                         + (f" {p_['url']}" if p_.get("url") else ""))
            break
    lines.append("")
    if cand.get("plain_summary") or idea.get("plain_summary"):
        lines += [str(cand.get("plain_summary") or idea.get("plain_summary")), ""]
    for k, lbl in (("hypothesis", "Hypothesis"), ("method", "How to test it"),
                   ("baseline_to_beat", "Baseline to beat"), ("impact_claim", "Why it matters"),
                   ("falsification_criterion", "What would prove it wrong")):
        v = str(idea.get(k) or "").strip()
        if v:
            if k == "method" and len(v) > 400:
                v = v[:400].rsplit(" ", 1)[0] + " …"
            lines.append(f"- **{lbl}:** {v}")
    routes = cand.get("routes") or idea.get("method_routes") or []
    if routes:
        lines += ["", "**Ways to do it**"]
        for n_, r in enumerate(routes, 1):
            lines.append(f"{n_}. **{r.get('name', '')}**" + (f" ({r['effort']} effort)" if r.get("effort") else "")
                         + f": {r.get('approach', '')}")
            if r.get("first_experiment"):
                lines.append(f"   - First step: {r['first_experiment']}")
    lines += ["", "Generated with IdeaGraph's Novelty Swarm."]
    return "\n".join(lines)


def label_of(cand: Dict[str, Any]) -> Dict[str, str]:
    """Display text, icon, colour and note for a candidate's novelty label."""
    from idea_cards import LABEL_STYLE, label_key
    idea = cand.get("idea") or {}
    nov = cand.get("novelty") or idea.get("novelty_check") or {}
    key = label_key(nov) or label_key(idea.get("novelty_label")) or "unchecked"
    out = dict(LABEL_STYLE[key])
    out["key"] = key
    if key == "unchecked" and nov.get("method") == "not_searched":
        out["note"] = "Not checked against papers in this run."
    return out


# ── Idea map (Phase 2) ──────────────────────────────────────────────────────
# The 7 x 3 MAP-Elites grid (models/archive.py) in plain words: what kind of
# work an idea is, and how big a step it takes.
MAP_ROWS: Tuple[Tuple[str, str], ...] = (
    ("empirical_study", "Test it with an experiment"),
    ("theoretical_analysis", "Explain it with theory"),
    ("system_design", "Build a system"),
    ("dataset_creation", "Make a new dataset"),
    ("survey_meta_analysis", "Review what is known"),
    ("tool_library", "Make a tool others use"),
    ("interdisciplinary_bridge", "Bridge two fields"),
)
MAP_COLS: Tuple[Tuple[str, str], ...] = (
    ("incremental", "Small step"), ("moderate", "Clear step"), ("substantial", "Big leap"),
)


def idea_map(cands: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Where each ranked idea sits on the grid. cells[(row, col)] lists
    (rank, title, label key); ideas without a kind or step size are counted
    in `unplaced`."""
    rows = {r for r, _ in MAP_ROWS}
    cols = {c for c, _ in MAP_COLS}
    cells: Dict[Tuple[str, str], List[Tuple[int, str, str]]] = {}
    unplaced = 0
    for i, c in enumerate(cands or [], 1):
        idea = c.get("idea") or {}
        r, col = idea.get("methodology_type"), idea.get("novelty_level")
        if r in rows and col in cols:
            cells.setdefault((r, col), []).append((i, str(idea.get("title") or "Untitled"), label_of(c)["key"]))
        else:
            unplaced += 1
    size = len(MAP_ROWS) * len(MAP_COLS)
    return {"cells": cells, "filled": len(cells), "size": size,
            "coverage": round(len(cells) / size, 4), "unplaced": unplaced}


def idea_map_html(cands: List[Dict[str, Any]], lang: str = "en") -> str:
    """A compact grid that fits a phone: one row per kind of work, one
    column per step size, each filled cell lists the idea numbers in it."""
    from i18n import t as _t
    m = idea_map(cands)
    col_keys = {"incremental": "small_step", "moderate": "clear_step", "substantial": "big_leap"}
    head = "".join(f'<th style="padding:4px 6px;font-weight:700;text-align:center">'
                   f'{html.escape(_t(col_keys[c], lang))}</th>' for c, _ in MAP_COLS)
    body = []
    for r, _rt in MAP_ROWS:
        rt = _t("row_" + r, lang)
        tds = []
        for col, _ in MAP_COLS:
            ideas = m["cells"].get((r, col), [])
            if ideas:
                chips = " ".join(
                    f'<span title="{html.escape(t)}" style="display:inline-block;background:#10b981;color:#fff;'
                    f'border-radius:999px;padding:0 7px;margin:1px;font-weight:700">#{n}</span>'
                    for n, t, _k in ideas[:6])
                tds.append(f'<td style="background:#ecfdf5;border:1px solid #a7f3d0;padding:4px;text-align:center">'
                           f'{chips}</td>')
            else:
                tds.append('<td style="background:#f8fafc;border:1px dashed #cbd5e1;padding:4px;'
                           f'text-align:center;color:#94a3b8">{html.escape(_t("open", lang))}</td>')
        body.append(f'<tr><th style="padding:4px 6px;text-align:left;font-weight:600">{html.escape(rt)}</th>'
                    + "".join(tds) + "</tr>")
    note = _t("map_note", lang, filled=m["filled"], size=m["size"])
    return ('<div style="overflow-x:auto"><table style="border-collapse:separate;border-spacing:3px;'
            'width:100%;font-size:12px;color:#0f172a;min-width:300px">'
            f'<tr><th></th>{head}</tr>' + "".join(body) + '</table></div>'
            f'<div style="font-size:12px;color:#475569;margin-top:2px">{html.escape(note)}</div>')


def _render_gaps(st: Any, d: Dict[str, Any]) -> None:
    gaps = d.get("gaps") or []
    if not gaps:
        return
    with st.expander(_tl(st, "gaps_title", n=len(gaps)), expanded=False):
        st.caption("Places where papers disagree, a combination nobody tried, or a thread that went "
                   "quiet. \"Backed by papers\" means both sides cite a real paper the search returned; "
                   "\"Hypothesised\" means no paper was found to back it yet.")
        for g in gaps:
            status = _tl(st, "gap_found") if str(g.get("status") or "") == "found" else _tl(st, "gap_guess")
            st.markdown(f"- **{html.escape(str(g.get('gap') or ''))}** · {status}"
                        + (f"  \n  {_tl(st, 'gap_test')} {html.escape(str(g['deciding_experiment']))}"
                           if g.get("deciding_experiment") else "")
                        + "".join(f"  \n  {html.escape(str(e.get('claim') or ''))} {_paper_link(e['paper'])}"
                                  for e in (g.get("evidence") or [])[:3]
                                  if isinstance(e, dict) and isinstance(e.get("paper"), dict)),
                        unsafe_allow_html=True)


# ── Lineage learning (Phase 2) ───────────────────────────────────────────────

def lineage_track(st: Any, d: Dict[str, Any], c: Dict[str, Any], action: str) -> bool:
    """Record what the person did with an idea (save, export, share, keep,
    upvote, dismiss) so the operators behind kept ideas rank higher next
    time. Demo runs and runs that were not recorded are skipped."""
    run_id = d.get("lineage_run_id")
    if not run_id or is_demo_result(d):
        return False
    try:
        import lineage
        title = (c.get("idea") or {}).get("title") or ""
        return lineage.record_outcome_by_title(title, run_id, action, st.session_state.get("user_id"))
    except Exception:  # noqa: BLE001 — learning is a bonus, never a failure
        return False


def lineage_weights_for(user_id: Any) -> Optional[Dict[str, float]]:
    """This person's operator weights, or None when they have no history yet."""
    if not user_id:
        return None
    try:
        import lineage
        w = lineage.operator_weights(int(user_id))
    except Exception:  # noqa: BLE001
        return None
    return w if any(abs(v - 1.0) > 1e-6 for v in w.values()) else None


def record_lineage_run(result: Any, d_out: Dict[str, Any], user_id: Any) -> None:
    """Remember where each idea of a real run came from."""
    if d_out.get("demo"):
        return
    try:
        import uuid
        import lineage
        run_id = "swarm-" + uuid.uuid4().hex[:12]
        lineage.record_run(result, run_id, int(user_id) if user_id else None)
        d_out["lineage_run_id"] = run_id
    except Exception:  # noqa: BLE001
        pass


# ── Agent panel engine (novelty_agents, PR #23) ──────────────────────────────

AGENT_PRESETS: Dict[str, Dict[str, Any]] = {
    "quick": {"n_angles": 3, "n_gaps": 2, "n_analogy": 1, "n_triz": 1, "keep": 8, "method_top_k": 3,
              "synth_pairs": 1},
    "balanced": {},
    "deep": {"rounds": 2, "keep": 16, "method_top_k": 6, "synth_pairs": 3},
}


def agents_config_for(preset_id: str) -> Any:
    import novelty_agents as na
    return na.AgentsConfig(**AGENT_PRESETS.get(preset_id, {}))


def normalize_agents_result(d: Dict[str, Any]) -> Dict[str, Any]:
    """The agent panel stamps cards on the idea; copy them where the cards look."""
    from idea_cards import first_sentence
    for c in d.get("candidates") or []:
        idea = c.get("idea") or {}
        if not c.get("why_new"):
            src = idea.get("why_new") or idea.get("plain_summary") or c.get("why_novel") or ""
            c["why_new"] = first_sentence(str(src)) if src else ""
        if not c.get("routes") and idea.get("method_routes"):
            c["routes"] = list(idea["method_routes"])
        if not c.get("plain_summary") and idea.get("plain_summary"):
            c["plain_summary"] = idea["plain_summary"]
    return d


def _paper_link(p_: Dict[str, Any]) -> str:
    t = html.escape(str(p_.get("title") or "paper"))
    url = safe_url(p_.get("url"))
    y = f" ({int(p_['year'])})" if isinstance(p_.get("year"), int) else ""
    return (f'<a href="{html.escape(url)}" target="_blank" rel="noopener">{t}</a>{y}' if url else f"{t}{y}")


def safe_url(u: Any) -> str:
    u = str(u or "").strip()
    return u if re.match(r"(?i)^https?://", u) else ""


def novelty_badge_html(cand: Dict[str, Any], lang: str = "en") -> str:
    from i18n import t, tr
    lab = label_of(cand)
    lab["text"] = t(f"label_{lab['key']}", lang)
    nov = cand.get("novelty") or (cand.get("idea") or {}).get("novelty_check") or {}
    closest = [p_ for p_ in (nov.get("closest") or []) if p_.get("title")]
    srcs = ", ".join(nov.get("sources") or [])
    near = (f'<div style="margin-top:3px">{t("closest", lang)}: {_paper_link(closest[0])}</div>'
            if closest else "")
    checked = f'<span style="color:#64748b"> · {t("searched", lang)} {html.escape(srcs)}</span>' if srcs else ""
    return (f'<div style="border-left:4px solid {lab["color"]};background:{lab["color"]}10;border-radius:6px;'
            f'padding:6px 10px;margin:4px 0 8px 0;font-size:13px;color:#0f172a">'
            f'<b style="color:{lab["color"]}">{lab["icon"]} {lab["text"]}</b> · {html.escape(tr(lab["note"], lang))}'
            f'{checked}{near}</div>')


def effort_text(level: Any, lang: str = "en") -> str:
    """"low effort", "جهد منخفض"."""
    from i18n import STRINGS, t
    key = f"effort_{str(level or '').strip().lower()}"
    return t(key, lang) if key in STRINGS else f"{level} {t('effort', lang)}"


def routes_html(routes: List[Dict[str, Any]], lang: str = "en") -> str:
    """Method routes as small cards that wrap on a phone."""
    from i18n import t
    if not routes:
        return ""
    cells = []
    for n_, r in enumerate(routes, 1):
        r = {**r, "trade_off": r.get("trade_off") or r.get("tradeoff") or ""}
        rows = "".join(
            f'<div style="margin-top:3px"><b>{lbl}</b> {html.escape(str(r.get(k) or ""))}</div>'
            for k, lbl in (("trade_off", t("trade_off", lang)), ("data_needed", t("needs", lang)),
                           ("main_risk", t("risk", lang)), ("first_experiment", t("first_step", lang))) if r.get(k))
        effort = (f' <span style="color:#64748b;font-weight:400">· {html.escape(effort_text(r["effort"], lang))}</span>'
                  if r.get("effort") else "")
        cells.append(
            '<div style="flex:1 1 220px;min-width:0;border:1px solid #e2e8f0;border-radius:10px;padding:8px 10px;'
            'background:#f8fafc;color:#0f172a;font-size:13px">'
            f'<div style="font-weight:800">{n_}. {html.escape(str(r.get("name") or ""))}{effort}</div>'
            f'<div style="margin-top:2px">{html.escape(str(r.get("approach") or ""))}</div>{rows}</div>')
    return (f'<div style="font-weight:800;font-size:14px;margin:6px 0 4px 0">{t("ways", lang)}</div>'
            '<div style="display:flex;flex-wrap:wrap;gap:8px;margin-bottom:16px">' + "".join(cells) + "</div>")


def _share_row(st: Any, d: Dict[str, Any], c: Dict[str, Any], key: str) -> None:
    """Download, copy and share-link buttons for one idea."""
    from i18n import t, lang as _lang
    L = _lang(st)
    idea = c.get("idea") or {}
    text = idea_share_text(d.get("topic", ""), c)
    slug = re.sub(r"[^a-z0-9]+", "_", str(idea.get("title") or "idea").lower())[:40].strip("_") or "idea"
    b1, b2, b3 = st.columns(3)
    b1.download_button(t("download", L), data=text, file_name=f"ideagraph_{slug}.md",
                       mime="text/markdown", use_container_width=True, key=f"{key}_dl",
                       on_click=lineage_track, args=(st, d, c, "export"))
    with b2.popover(t("copy", L), use_container_width=True):
        st.caption(t("copy_hint", L))
        st.code(text, language="markdown")
    uid = st.session_state.get("user_id")
    if is_demo_result(d):
        b3.button(t("share", L), disabled=True, use_container_width=True, key=f"{key}_share",
                  help="Share links are for real runs, not demo ideas.")
    elif not uid:
        b3.button(t("share", L), disabled=True, use_container_width=True, key=f"{key}_share",
                  help="Log in to create a public link to this idea.")
    elif b3.button(t("share", L), use_container_width=True, key=f"{key}_share",
                   help="Creates a public page for this idea with a dated novelty check."):
        lineage_track(st, d, c, "share")
        try:
            import sharing
            st.session_state[f"{key}_url"] = sharing.create_share_url(int(uid), dict(idea), d.get("topic", ""))
        except Exception as e:  # noqa: BLE001
            st.warning(friendly_error(e))
    if st.session_state.get(f"{key}_url"):
        import sharing
        sharing.render_owner_link(int(uid or 0), f"{key}_url", L)


def _render_card_top(st: Any, d: Dict[str, Any], c: Dict[str, Any], i: int) -> None:
    """Plain card first: the novelty label with its closest paper, one line
    on why it is new, a plain summary, ways to do it, and share buttons."""
    from i18n import t, lang as _lang
    L = _lang(st)
    idea = c.get("idea") or {}
    st.markdown(novelty_badge_html(c, L), unsafe_allow_html=True)
    why = c.get("why_new") or idea.get("why_new")
    if why:
        st.markdown(f'<div style="font-size:14px;margin:2px 0 6px 0;color:#0f172a"><b>{t("why_new", L)}</b> '
                    f'{html.escape(str(why))}</div>', unsafe_allow_html=True)
    sharp = c.get("sharpened") or idea.get("sharpened")
    if sharp:
        from idea_cards import sharpen_line
        st.markdown(f'<div style="font-size:13px;margin:0 0 6px 0;color:#065f46">✂️ '
                    f'{html.escape(sharpen_line(sharp, L))}</div>', unsafe_allow_html=True)
    summary = c.get("plain_summary") or idea.get("plain_summary")
    if summary:
        st.markdown(str(summary))
    elif idea.get("hypothesis"):
        st.markdown(f"**{t('the_idea', L)}** {str(idea['hypothesis'])[:400]}")
    routes = c.get("routes") or idea.get("method_routes") or []
    if routes:
        st.markdown(routes_html(routes, L), unsafe_allow_html=True)
    _share_row(st, d, c, key=f"_swarm_card_{i}")


def _render_best_idea(st: Any, d: Dict[str, Any]) -> None:
    """The first thing a newcomer sees: the top idea, why it is new, and
    one-click ways to keep or share it."""
    cands = d.get("candidates") or []
    if not cands:
        return
    c = cands[0]
    idea = c.get("idea") or {}
    rows = ""
    for k, lbl in (("hypothesis", "hypothesis"), ("baseline_to_beat", "baseline"),
                   ("impact_claim", "why_matters"), ("falsification_criterion", "prove_wrong")):
        v = str(idea.get(k) or "").strip()
        if v:
            rows += (f'<div style="margin:4px 0"><b>{_tl(st, lbl)}.</b> {html.escape(v[:420])}'
                     f'{" …" if len(v) > 420 else ""}</div>')
    why = str(c.get("why_new") or idea.get("why_new") or c.get("why_novel") or "").strip()
    first_why = re.split(r"(?<=\.)\s", why, maxsplit=1)[0] if why else ""
    lab = label_of(c)
    st.markdown(
        '<div style="background:linear-gradient(135deg,#ecfeff,#f0fdf4);border:2px solid #10b981;'
        'border-radius:14px;padding:14px 18px;margin:8px 0 10px 0;color:#0f172a;font-size:14px">'
        f'<div style="font-size:12px;font-weight:800;letter-spacing:.06em;color:#047857">{_tl(st, "best_idea")}'
        f' <span style="color:{lab["color"]};letter-spacing:0">· {lab["icon"]} {_tl(st, "label_" + lab["key"])}</span></div>'
        f'<div style="font-size:19px;font-weight:800;margin:2px 0 6px 0">{html.escape(str(idea.get("title", "Untitled")))}</div>'
        + rows
        + (f'<div style="margin-top:6px;color:#14532d;font-size:13px"><b>{_tl(st, "why_it_new")}</b> '
           f'{html.escape(first_why[:300])}</div>' if first_why else "")
        + '</div>',
        unsafe_allow_html=True,
    )
    text = idea_share_text(d.get("topic", ""), c)
    b1, b2, b3 = st.columns(3)
    b1.download_button(_tl(st, "download_best"), data=text, file_name="ideagraph_best_idea.md",
                       mime="text/markdown", use_container_width=True, key="_swarm_best_dl",
                       on_click=lineage_track, args=(st, d, c, "export"))
    with b2.popover(_tl(st, "copy_share"), use_container_width=True):
        st.caption(_tl(st, "copy_hint"))
        st.code(text, language="markdown")
    uid = st.session_state.get("user_id")
    if is_demo_result(d):
        b3.button(_tl(st, "share"), disabled=True, use_container_width=True, key="_swarm_best_share",
                  help="Share links are for real runs, not demo ideas.")
    elif not uid:
        b3.button(_tl(st, "share"), disabled=True, use_container_width=True, key="_swarm_best_share",
                  help="Log in to create a public link to this idea.")
    elif b3.button(_tl(st, "share"), use_container_width=True, key="_swarm_best_share",
                   help="Creates a public page for this idea with a dated novelty check."):
        lineage_track(st, d, c, "share")
        try:
            import sharing
            st.session_state["_swarm_best_url"] = sharing.create_share_url(int(uid), dict(idea), d.get("topic", ""))
        except Exception as e:  # noqa: BLE001
            st.warning(friendly_error(e))
    if st.session_state.get("_swarm_best_url"):
        import sharing
        from i18n import lang as _lang
        sharing.render_owner_link(int(uid or 0), "_swarm_best_url", _lang(st))


# ── Panel ────────────────────────────────────────────────────────────────────

def render_swarm_mode(st: Any, results: Dict[str, Any], ideas: List[Dict[str, Any]],
                      autorun_demo: bool = False, allow_add: bool = True,
                      autorun: bool = False, simple: bool = False) -> None:
    """The panel. ``autorun_demo=True`` launches one run with the stand-in
    model straight away (the home screen's "Try demo mode" button).
    ``simple=True`` (the home screen) shows only the topic and the button,
    with effort, agents and demo mode folded into one Options expander."""
    if simple:
        from i18n import t as _tr, lang as _lang
        if _lang(st) == "ar":
            st.caption(_tr("swarm_intro", "ar"))
        else:
            st.caption("Twelve idea agents work on your topic at once, a judge ranks what they write, "
                       "and you get the best ideas first, each with why it is new.")
    else:
        _render_intro(st)
    _render_panel(st, results, ideas, autorun_demo=autorun_demo, allow_add=allow_add,
                  autorun=autorun, simple=simple)


def _render_intro(st: Any) -> None:
    st.markdown(
        '<div style="background:linear-gradient(135deg,#fffbeb,#fef3c7);border:2px solid #f59e0b;'
        'border-radius:12px;padding:14px 18px;margin:6px 0 12px 0;color:#78350f;font-size:13px">'
        '<div style="font-size:17px;font-weight:800;margin-bottom:4px">🐝 Novelty Swarm</div>'
        'A strategist splits your topic into distinct angles, then up to twelve specialised idea agents '
        'work on it at the same time, each with a different creative move. A judge scores every '
        'idea, near-duplicates are folded, the best ideas from different agents are cross-bred, and '
        'a novelty reviewer challenges the top ideas before a reviser strengthens them. A consensus '
        'agent first lists the obvious ideas so the others steer away from them, the top ideas meet '
        'head to head, and the swarm remembers which agents deliver across runs on this app. You get one '
        'ranked list with a plain-language reason each idea is new. One click, no settings needed.'
        '</div>',
        unsafe_allow_html=True,
    )


_SWARM_MARK = re.compile(r"^\[swarm( demo)?[^\]]*\]\s*")


def is_swarm_run(run: Any) -> bool:
    """True for a run opened or saved from the swarm (the run, or its row in the list)."""
    return isinstance(run, dict) and (run.get("mode") == "novelty_swarm"
                                      or bool(_SWARM_MARK.match(str(run.get("topic") or ""))))


def plain_run(run: Dict[str, Any]) -> bool:
    """Show a swarm run under its own topic: the "[swarm demo]" mark moves to
    run["demo"]. Returns is_swarm_run. Changes `run` itself, only once."""
    if not is_swarm_run(run):
        return False
    m = _SWARM_MARK.match(str(run.get("topic") or ""))
    if m:
        run["demo"] = bool(m.group(1))
        run["topic"] = str(run["topic"])[m.end():]
        run["mode"] = "novelty_swarm"
    return True


def run_topic(run: Dict[str, Any]) -> str:
    """A saved run's topic as the user wrote it, without the swarm mark."""
    return _SWARM_MARK.sub("", str(run.get("topic") or "")).strip()


def saved_name(run: Dict[str, Any]) -> str:
    """The name in the list of saved runs, with the mark that tells swarm runs apart."""
    topic = str(run.get("topic") or "Untitled")
    if not is_swarm_run(run) or _SWARM_MARK.match(topic):
        return topic
    return f"[swarm{' demo' if run.get('demo') else ''}] {topic}"


def workspace_result(d: Dict[str, Any]) -> Dict[str, Any]:
    """The swarm's ideas in the shape the results workspace and the saved list use."""
    return {
        "topic": d.get("topic", ""), "demo": is_demo_result(d),
        "ideas": [dict(c.get("idea") or {}) for c in d.get("candidates") or []],
        "coverage": 0.0, "mode": "novelty_swarm",
        "stats": {"elapsed_seconds": d.get("elapsed_s", 0), "estimated_cost_usd": 0},
    }


def keep_ideas(ss: Any, d: Dict[str, Any]) -> str:
    """Put real ideas in the user's saved list, once per run. Returns "saved",
    "failed" (tried again on the next page run) or "" (nothing to save).
    The row's id stays on `d`, so no other save makes a second copy."""
    uid = ss.get("user_id")
    if not uid or not d.get("candidates") or is_demo_result(d):
        return ""
    if d.get("_saved_id"):
        return "saved"
    try:
        import db
        run = workspace_result(d)
        d["_saved_id"] = db.save_result(user_id=uid, topic=saved_name(run), coverage=0.0,
                                        ideas_count=len(run["ideas"]), results_dict=run)
    except Exception:  # noqa: BLE001 - a full disk must not hide the ideas
        return "failed"
    try:
        import db_cache
        db_cache.invalidate_user_results()
    except Exception:  # noqa: BLE001
        pass
    return "saved"


_RESULT_SEED = "_swarm_result_seed"


def result_is_for(ss: Any, topic: str) -> bool:
    """False when the ideas in memory were made while the page was on another topic."""
    d = ss.get("_swarm_result")
    if not d:
        return False
    norm = lambda s: re.sub(r"\s+", " ", _SWARM_MARK.sub("", str(s or ""))).strip().lower()   # noqa: E731
    seed = ss.get(_RESULT_SEED)
    return seed is None or norm(seed) == norm(topic) or norm(d.get("topic")) == norm(topic)


def experimental_engines_allowed(user_id: Any, env: Optional[Dict[str, str]] = None) -> bool:
    """The agent panel and the 1000-agent arena: on a one-person install
    (IDEAGRAPH_SINGLE_USER=1) always; on a shared server only for the admins
    in ADMIN_USER_IDS, or for everyone when IDEAGRAPH_EXPERIMENTAL_FOR_ALL=1."""
    env = os.environ if env is None else env
    if str(env.get("IDEAGRAPH_SINGLE_USER", "0")).strip() == "1":
        return True
    if str(env.get("IDEAGRAPH_EXPERIMENTAL_FOR_ALL", "0")).strip() == "1":
        return True
    try:
        import billing
        return user_id is not None and int(user_id) in billing._admin_ids(env)
    except (TypeError, ValueError):
        return False


def _render_panel(st: Any, results: Dict[str, Any], ideas: List[Dict[str, Any]],
                  autorun_demo: bool, allow_add: bool, autorun: bool, simple: bool) -> None:
    import contextlib
    # Seed the topic through session_state (not `value=`) so the home screen's
    # example-topic buttons can fill it; re-seed when the caller's topic changes.
    seed = (results or {}).get("topic", "") if isinstance(results, dict) else ""
    # Runs opened or saved from the swarm carry a "[swarm]" / "[swarm demo]" label.
    seed = re.sub(r"^\[swarm[^\]]*\]\s*", "", str(seed or ""))
    if "_swarm_topic" not in st.session_state or st.session_state.get("_swarm_topic_seed") != seed:
        st.session_state["_swarm_topic"] = seed
        st.session_state["_swarm_topic_seed"] = seed
    topic = st.text_input(
        _tl(st, "topic"), key="_swarm_topic", autocomplete="off",
        placeholder=_tl(st, "topic_ph"),
    )
    if autorun_demo and not topic.strip():
        topic = EXAMPLE_TOPICS[0][1]
    opts = st.expander(_tl(st, "options"), expanded=False) if simple \
        else contextlib.nullcontext()
    opts.__enter__()
    # A caller may preselect the preset via session_state; passing index too
    # would make Streamlit print a conflicting-default warning.
    _preset_kw = ({} if "_swarm_preset" in st.session_state
                  else {"index": list(PRESETS.keys()).index(DEFAULT_PRESET)})
    preset = st.radio(
        _tl(st, "effort_label"), options=list(PRESETS.keys()),
        format_func=PRESET_LINE_AR.get if _is_ar(st) else (
            lambda k: f"{PRESETS[k]['label']} — {PRESETS[k]['blurb']}"),
        key="_swarm_preset", **_preset_kw,
    )
    # The experimental engines can spend several dollars a run (the arena up to
    # its own cap), so on a shared server only its owners see them.
    owner_tools = experimental_engines_allowed(st.session_state.get("user_id"))
    if not owner_tools:
        st.session_state["_swarm_engine_agents"] = False
        st.session_state["_swarm_engine_arena"] = False
    engine_agents = owner_tools and st.toggle(
        "🧪 Agent panel with gap mining (experimental)", value=False, key="_swarm_engine_agents",
        help="Nine named agents instead of the twelve-operator swarm: a Gap Miner reads real papers for "
             "contradictions and untried combinations, four judges score each idea and an idea that "
             "splits them but looks new is kept, and losing ideas are kept as seeds. Not yet the "
             "default: it has not beaten the standard swarm in a fair test.")
    engine_arena = owner_tools and st.toggle(
        "🏟️ Arena: up to 1000 agents (experimental)", value=False, key="_swarm_engine_arena",
        help="Hundreds of small agents, each a different mix of a far field (ecology, game design, "
             "law…), a creative move (invert, revive, push to an extreme…) and a goal (bold, cheap, "
             "people-first). A quick judge screens every idea, the best 32 from different fields meet "
             "head to head for 5 rounds, and the winners are checked against real papers. The best "
             "agents are also cloned (each clone changes one trait) and three judges replay the top 4. "
             "Not yet the default: it still needs a fair test against the standard swarm.")
    arena_n, arena_cap, arena_smart = 1000, 5.0, True
    if engine_arena:
        import arena as _arena
        ac1, ac2 = st.columns(2)
        arena_n = ac1.select_slider("Agents", options=[100, 250, 500, 750, 1000], value=1000,
                                    key="_swarm_arena_n")
        arena_cap = float(ac2.number_input("Stop spending at ($)", min_value=0.5, max_value=50.0,
                                           value=5.0, step=0.5, key="_swarm_arena_cap",
                                           help="Generation stops at 70% of this; the rest pays for judging."))
        arena_smart = st.checkbox(
            "Clone the best agents and use a 3-judge jury", value=True, key="_swarm_arena_smart",
            help="The 12 best agents get 3 clones each, every clone changing one trait (field, move or "
                 "goal). Three judges who care about novelty, rigor and impact then replay the top 4, "
                 "and each finalist is searched three ways before it can be called New.")

    # The Advanced widgets are keyed per preset. A changed key is a new widget
    # to Streamlit, so switching presets always shows that preset's defaults;
    # popping session_state is not enough because the browser re-sends the
    # old widget values on every rerun.
    k = lambda name: f"{name}__{preset}"  # noqa: E731

    overrides: Dict[str, Any] = {}
    diversity_off = False
    with st.expander(_tl(st, "advanced"), expanded=False):
        base = PRESETS[preset]
        chosen = st.multiselect(
            "Creative moves (one agent each)", options=list(SKILLS.keys()),
            default=list(base["skills"]), format_func=_skill_plain, key=k("_swarm_skills"),
            help="Each agent makes one kind of creative move. The first twelve are the tested "
                 "line-up; SCAMPER, Option matrix and Revive are newer and optional. Revive needs "
                 "the paper search on, because it only revives work it can cite.",
        )
        c1, c2, c3 = st.columns(3)
        n_per = c1.slider("Ideas per agent", 1, 4, int(base["n_per_skill"]), key=k("_swarm_n"))
        rounds = c2.slider("Rounds", 1, 3, int(base["rounds"]), key=k("_swarm_rounds"),
                           help="Round 2+ gives more budget to the agents whose ideas scored best.")
        pairs = c3.slider("Cross-breeds", 0, 6, int(base["crossover_pairs"]), key=k("_swarm_pairs"))
        c4, c5, c6 = st.columns(3)
        judge = c4.toggle("Judge agent", value=bool(base["judge"]), key=k("_swarm_judge"),
                          help="One LLM call per idea. Off = transparent heuristic scoring.")
        critic = c5.toggle("Adversarial critic", value=bool(base["critic"]), key=k("_swarm_critic"),
                           help="Attacks each idea's originality. Doubles the cost.")
        prior = c6.toggle("Check existing papers", value=bool(base["prior_art"]), key=k("_swarm_prior"),
                          help="Searches arXiv / Semantic Scholar / OpenAlex for the nearest existing work. Needs network.")
        c7, c8, c9 = st.columns(3)
        plan = c7.toggle("Planner", value=bool(base.get("plan", False)), key=k("_swarm_plan"),
                         help="One call maps the topic into distinct angles and spreads the agents across them.")
        review_k = c8.slider("Review + revise top", 0, 8, int(base.get("review_top_k", 0)),
                             key=k("_swarm_review"),
                             help="A novelty reviewer examines the top ideas (verdict, nearest competitor, "
                                  "threats with fixes) and a reviser rewrites them to answer the threats.")
        diverse = c9.toggle("Order for variety", value=base.get("diversity_lambda") is not None,
                            key=k("_swarm_mmr"),
                            help="Moves near-variants of a higher idea down the list.")
        overrides = {
            "skills": tuple(chosen) if chosen else None, "n_per_skill": n_per, "rounds": rounds,
            "crossover_pairs": pairs, "judge": judge, "critic": critic, "prior_art": prior,
            "plan": plan, "review_top_k": review_k,
        }
        c10, c11, c12 = st.columns(3)
        overrides["fence"] = c10.toggle(
            "Obvious-idea fence", value=bool(base.get("fence", False)), key=k("_swarm_fence"),
            help="One call lists the ideas most of the field would propose first. Agents are told "
                 "to avoid them and each idea is scored on its distance from the nearest one.")
        overrides["tournament_top_k"] = c11.slider(
            "Tournament top", 0, _ns.MAX_TOURNAMENT, int(base.get("tournament_top_k", 0)),
            key=k("_swarm_tourney"),
            help="The top ideas meet head to head; each pair is judged twice with the order "
                 "swapped so the judge cannot favour whichever idea it reads first.")
        overrides["learn"] = c12.toggle(
            "Learn from past runs", value=True, key=k("_swarm_learn"),
            help="Gives more of the same budget to the agents whose ideas keep reaching the "
                 "top across runs on this app and earn 👍 votes. Every agent always keeps at least one idea.")
        overrides["lit_tool"] = st.toggle(
            "Agents search real papers", value=bool(base.get("lit_tool", False)), key=k("_swarm_littool"),
            help="Scouts, the critic and the reviewer look up papers on arXiv, Semantic Scholar, OpenAlex, "
                 "Crossref and PubMed while they work (free, cached). Each top idea shows its nearest real papers "
                 "and, when one fits, a real paper as the baseline to beat. No extra AI calls unless the "
                 "reviewer asks for a second search.")
        overrides["evidence"] = st.toggle(
            "Cite nearest papers (offline)", value=bool(base.get("evidence", False)), key=k("_swarm_evidence"),
            help="Lists the closest papers from a local index for each idea. No AI calls, no network. "
                 "The index grows every time a live prior-art check runs.")
        c13, c14 = st.columns(2)
        overrides["literature"] = c13.toggle(
            "Read recent papers first", value=bool(base.get("literature", False)), key=k("_swarm_lit"),
            help="One web search for recent work on the topic (Anthropic web search, or arXiv / "
                 "Semantic Scholar / OpenAlex). Agents are told to go beyond these papers, and an idea "
                 "that restates one is scored as obvious.")
        overrides["ground_top_k"] = c14.slider(
            "Grounding check on top", 0, 16, int(base.get("ground_top_k", 0)), key=k("_swarm_ground"),
            help="Each top idea must name a concrete baseline to beat, say why it matters and how, and "
                 "state what result would prove it wrong. Missing parts are filled in; ideas that still "
                 "fail, or that a cheap baseline would match, are moved out of the list.")
        overrides["quality_bar"] = st.toggle(
            "Bolder brief (quality bar)", value=bool(base.get("quality_bar", False)), key=k("_swarm_qbar"),
            help="Every agent, the planner and the reviser get the bar three blind judges rewarded: "
                 "name the mechanism, who changes what they do, the metric and smallest effect that "
                 "matters, what would refute it, one-year scope, no repeated theme. In a 4-topic test "
                 "it raised judged novelty (+0.4 of 10) and won 2 of 4 topics side by side, but "
                 "testability and impact per idea dipped, so it is off by default.")
        _sharp_on = st.toggle(
            "Sharpen ideas that sit next to a paper", value=int(base.get("sharpen_top_k", 0) or 0) > 0,
            key=k("_swarm_sharpen"),
            help="When a top idea comes back Known or Adjacent, one rewrite sees its closest papers and "
                 "changes the mechanism, problem, data or test so it is clearly different. The rewrite "
                 "is searched and labelled again and judged again; it only replaces the idea when it is "
                 "further from the papers and scores no worse. About 3 extra AI calls per idea sharpened.")
        overrides["sharpen_top_k"] = int(base.get("sharpen_top_k", 0) or 3) if _sharp_on else 0
        overrides["evolve_generations"] = st.slider(
            "Evolve the winner (generations)", 0, 5, int(base.get("evolve_generations", 0)),
            key=k("_swarm_evolve"),
            help="Mutates the top idea (far-domain transfer, inversion, extremum, sharpening, "
                 "fusion). A child replaces it only by winning head to head in both orders.")
        # config_for drops None overrides, so "off" is spelled as the field itself.
        diversity_off = not diverse
    cfg = config_for(preset, overrides)
    if overrides:
        if diversity_off:
            cfg.diversity_lambda = None
        elif cfg.diversity_lambda is None:
            cfg.diversity_lambda = 0.75
    if engine_arena:
        acfg_arena = _arena.ArenaConfig(n_agents=int(arena_n), cost_cap_usd=arena_cap,
                                        **({} if arena_smart else _arena.PLAIN))
        e_h = _arena.estimate(acfg_arena, "claude-haiku-4-5")
        e_s = _arena.estimate(acfg_arena, "claude-sonnet-4-6")
        st.caption(f"{arena_n} agents · ≈ {e_h['calls']} AI calls · about ${e_h['usd']:.2f} on Haiku 4.5, "
                   f"${e_s['usd']:.2f} on Sonnet 4.6 · free in demo mode")
    elif engine_agents:
        import novelty_agents as _na
        acfg = agents_config_for(preset)
        st.caption(f"9 named agents · {acfg.rounds} round(s) · ≈ {_na.estimate_calls(acfg)} AI calls")
    else:
        st.caption(_tl(st, "swarm_plan", agents=len(cfg.skills), per=cfg.n_per_skill, rounds=cfg.rounds,
                       calls=estimate_calls(cfg)))

    ready = provider_ready()
    if not ready:
        st.info(_tl(st, "demo_info"))
    demo = st.toggle(
        _tl(st, "demo_toggle"), value=not ready, key="_swarm_demo",
        help="Runs the whole swarm against a local stand-in model. Free and instant, "
             "but the text is placeholder prose, not research.",
    )
    opts.__exit__(None, None, None)

    run_col, clear_col = st.columns([3, 1])
    run_clicked = run_col.button(
        _tl(st, "generate") if simple else "🐝 Launch the swarm", type="primary", use_container_width=True,
        disabled=not topic.strip(), key="_swarm_run",
    )
    if autorun_demo:
        run_clicked, demo = True, True
    elif autorun and topic.strip():
        run_clicked = True      # "Quick brainstorm" was the click; don't ask twice
    if clear_col.button(_tl(st, "clear"), use_container_width=True, key="_swarm_clear"):
        st.session_state.pop("_swarm_result", None)
        st.rerun()

    if run_clicked and not demo:
        # Demo runs hit the local stand-in model and cost nothing; real runs are capped
        # per user per hour (IDEAGRAPH_SWARM_RUNS_PER_HOUR / IDEAGRAPH_RUNS_PER_HOUR).
        from run_guard import check_run_allowed, session_key
        rg_key = session_key(st.session_state)
        allowed, why = check_run_allowed("swarm", rg_key)
        if not allowed:
            st.warning(why)
            run_clicked = False
    plan_reserved = False
    if run_clicked and not demo:
        # A real swarm run uses the plan's monthly runs like a pipeline run
        # (IDEAGRAPH_SWARM_COUNTS_AS_RUN=0 turns that off). Demo runs are free.
        ok_plan, why_plan, plan_reserved = reserve_plan_run(st.session_state.get("user_id"))
        if not ok_plan:
            st.warning(why_plan)
            from run_guard import refund_run
            refund_run("swarm", rg_key)
            run_clicked = False
    if run_clicked:
        with st.status(_tl(st, "swarm_start"), expanded=True) as status:
            bar = st.progress(0.0, text=_headline(st, "Starting the agents"))
            log_box = st.empty()
            preview_box = st.empty()
            previews: List[Dict[str, Any]] = []
            lines: List[str] = []
            seen_events: List[Dict[str, Any]] = []

            def on_event(ev: Dict[str, Any]) -> None:
                seen_events.append(ev)
                frac, headline = progress_view(seen_events, n_agents=len(cfg.skills))
                try:
                    bar.progress(frac, text=_headline(st, headline))
                except Exception:  # noqa: BLE001 — the log below still updates
                    pass
                icon = {"skill": "🤖", "judge": "⚖️", "critic": "🎯", "prior_art": "🔎",
                        "dedupe": "🧹", "crossover": "🧬", "allocate": "📊", "scout": "🚀",
                        "start": "🐝", "done": "✅", "plan": "🧭", "review": "🧐",
                        "revise": "✍️", "diversify": "🌈", "fence": "🚧",
                        "tournament": "🏆", "learn": "📈", "evolve": "🧬", "evidence": "📚",
                        "literature": "🌐", "ground": "⚓"}.get(ev.get("phase"), "•")
                if ev.get("ok") is False:
                    icon = "⚠️"
                lines.append(f"{icon} {ev.get('msg','')}")
                log_box.caption("  \n".join(lines[-8:]))
                if ev.get("preview"):
                    previews.extend(ev["preview"])
                    try:
                        preview_box.markdown(preview_markdown(previews))
                    except Exception:  # noqa: BLE001 — a preview is a bonus
                        pass
                status.update(label=_headline(st, headline) if _is_ar(st) else f"Swarm: {ev.get('msg','')[:70]}")

            produced = False
            try:
                client = demo_client() if demo else _AUTOLOAD
                uid_run = st.session_state.get("user_id")
                from i18n import lang as _lang_run
                if engine_arena:
                    import arena as _arena
                    arena_cfg = _arena.ArenaConfig(n_agents=int(arena_n), cost_cap_usd=arena_cap,
                                        **({} if arena_smart else _arena.PLAIN))
                    if _lang_run(st) == "ar" and not demo:
                        arena_cfg.output_language = "Arabic"
                    result = _arena.run_arena(topic.strip(), arena_cfg, claude_client=client,
                                              on_event=on_event)
                    d_out = result.to_dict()
                elif engine_agents:
                    import novelty_agents as _na
                    acfg_run = agents_config_for(preset)
                    if _lang_run(st) == "ar" and not demo:
                        acfg_run.output_language = "Arabic"
                    result = _na.run_novelty_agents(topic.strip(), acfg_run,
                                                    claude_client=client, on_event=on_event)
                    d_out = normalize_agents_result(result.to_dict())
                else:
                    if cfg.learn and cfg.ledger_path is None:
                        import swarm_ledger
                        cfg.ledger_path = swarm_ledger.default_path(demo=bool(demo))
                    if cfg.learn and not demo:
                        cfg.operator_weights = lineage_weights_for(uid_run)
                    if _lang_run(st) == "ar" and not demo:
                        # The stand-in model can't write Arabic; it would only echo the request.
                        cfg.output_language = "Arabic"
                    result = run_swarm(topic.strip(), cfg, claude_client=client, on_event=on_event)
                    d_out = result.to_dict()
                d_out["demo"] = bool(demo)
                record_lineage_run(result, d_out, uid_run)
                st.session_state["_swarm_result"] = d_out
                st.session_state[_RESULT_SEED] = seed
                produced = bool(result.candidates)
                if result.error and not result.candidates:
                    if not demo:
                        from run_guard import refund_run
                        refund_run("swarm", rg_key)    # every agent failed; don't count it
                    status.update(label="Swarm finished with no ideas", state="error", expanded=True)
                else:
                    status.update(label=_tl(st, "swarm_done", n=len(result.candidates)),
                                  state="complete", expanded=False)
            except SwarmError as e:
                if not demo:
                    from run_guard import refund_run
                    refund_run("swarm", rg_key)    # nothing ran; don't count it
                status.update(label="Swarm could not start", state="error")
                st.error(str(e))
                return
            except Exception as e:  # noqa: BLE001 — never leave the user with a traceback
                if not demo:
                    from run_guard import refund_run
                    refund_run("swarm", rg_key)    # crashed; don't count it
                status.update(label="Swarm failed", state="error")
                st.error(friendly_error(e))
                return
            finally:
                if plan_reserved:
                    # Only a run that produced ideas uses up a plan run.
                    release_plan_run(st.session_state.get("user_id"), produced)

    d = st.session_state.get("_swarm_result")
    if not d or (simple and not result_is_for(st.session_state, seed)):
        return
    _render_result(st, d, ideas, allow_add=allow_add)


def arena_funnel(d: Dict[str, Any]) -> str:
    """One plain line: how many agents and ideas, how the winner got there."""
    if (d or {}).get("engine") != "arena":
        return ""
    st_ = d.get("standings") or []
    seats = len(st_)
    rounds = max([m.get("round", 0) for m in d.get("matches") or []] or [0])
    n_cl = int(((d.get("clone_gain") or {}).get("clones_written")) or 0)
    who = (f"{d.get('agents_used', 0) - n_cl} agents and {n_cl} clones" if n_cl
           else f"{d.get('agents_used', 0)} agents")
    line = (f"{who} wrote {d.get('ideas_generated', 0)} ideas → "
            f"{d.get('after_dedupe', 0)} after removing near-copies → {seats} from "
            f"{len({(s.get('agent') or '').split(' · ')[0] for s in st_})} fields met head to head")
    if st_ and rounds:
        w = st_[0]
        line += (f" for {rounds} rounds. The winner scored {w.get('points', 0):g} of {w.get('games', 0)}"
                 f" ({w.get('agent', '')}).")
    else:
        line += "."
    if d.get("stopped_for_cost"):
        line += " Stopped early at your spending limit."
    return line


def arena_notes(d: Dict[str, Any]) -> List[str]:
    """Plain lines on the clones and the jury, under the funnel line."""
    out: List[str] = []
    g = (d or {}).get("clone_gain") or {}
    if g.get("clones_written"):
        cm, fm = g.get("clone_mean"), g.get("first_wave_mean")
        better = ""
        if cm is not None and fm is not None:
            better = (" Clones scored higher on average than the first wave." if cm > fm
                      else " Clones did not score higher than the first wave.")
        out.append(f"🧬 The {g.get('parents', 0)} "
                   f"best agents were cloned {g['clones_written']} times, each clone changing one trait. "
                   f"{g.get('clones_in_arena', 0)} clones won an arena seat and {g.get('beat_parent', 0)} "
                   f"beat their parent.{better}")
    j = (d or {}).get("jury") or {}
    if j.get("pairs"):
        pct = round(100 * float(j.get("agreement") or 0))
        sure = "a clear verdict" if pct >= 80 else "a split verdict, so treat the top order as close" \
            if pct < 65 else "a fairly clear verdict"
        out.append(f"⚖️ {len(j.get('jurors') or [])} judges (novelty, rigor, impact) replayed the top "
                   f"{j.get('ideas', 0)}: they agreed on {pct}% of votes, {sure}."
                   + (" The jury changed the top order." if j.get("order_changed") else ""))
    return out


def _render_arena(st: Any, d: Dict[str, Any]) -> None:
    line = arena_funnel(d)
    if not line:
        return
    st.info("🏟️ " + line)
    for note in arena_notes(d):
        st.caption(note)
    with st.expander("Arena standings", expanded=False):
        rows = [{"#": s["rank"], "Idea": s["title"][:90], "Agent": s.get("agent", ""),
                 "Points": s.get("points", 0), "Duels": s.get("games", 0),
                 "Jury": "" if s.get("jury") is None else s.get("jury")} for s in d.get("standings") or []]
        if rows:
            st.dataframe(rows, use_container_width=True, hide_index=True)
        for m in (d.get("matches") or [])[-5:]:
            if m.get("reason"):
                st.caption(f"Round {m['round']}: {m['winner'][:60]} — {m['reason'][:160]}")


def _render_result(st: Any, d: Dict[str, Any], ideas: List[Dict[str, Any]],
                   allow_add: bool = True) -> None:
    s = summarize(d)
    st.markdown("---")
    if is_demo_result(d):
        st.warning(_tl(st, "demo_run"))
    if d.get("error") and not d.get("candidates"):
        st.error(d["error"])
        failed = [(sid, v.get("error")) for sid, v in (d.get("skill_stats") or {}).items() if v.get("error")]
        if failed:
            with st.expander("What each agent reported", expanded=True):
                for sid, err in failed:
                    st.caption(f"{_skill_display(sid)}: {err}")
        if not is_demo_result(d):
            st.info("Want to see the swarm work while you fix the provider connection? "
                    "Switch on **Demo mode** above and launch again. No key needed.")
        return
    _render_best_idea(st, d)
    if d.get("candidates"):
        from i18n import t as _t, lang as _lang
        with st.expander(_t("map_title", _lang(st)), expanded=True):
            st.markdown(idea_map_html(d["candidates"], _lang(st)), unsafe_allow_html=True)
    _render_gaps(st, d)
    _render_arena(st, d)
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric(_tl(st, "m_ideas"), s["ideas"])
    m2.metric(_tl(st, "m_agents"), str(s["agents_ok"]) if _is_ar(st) else f"{s['agents_ok']} ok", delta=(f"-{s['agents_failed']} failed" if s["agents_failed"] else None),
              delta_color="inverse")
    m3.metric(_tl(st, "m_calls"), s["llm_calls"])
    m4.metric(_tl(st, "m_time"), f"{s['elapsed_s']:.0f}" + (" ث" if _is_ar(st) else "s"))
    m5.metric(_tl(st, "m_judge"), ("نموذج" if _is_ar(st) else "AI") if s["judge_mode"] == "llm"
              else ("قواعد" if _is_ar(st) else "rules"))
    if s["failed"]:
        st.warning("Some agents failed and were skipped: "
                   + ", ".join(_skill_display(x) for x in s["failed"])
                   + ". The ranking still covers every agent that answered.")

    with st.expander(_tl(st, "scoreboard"), expanded=False):
        rows = []
        for sid, v in (d.get("skill_stats") or {}).items():
            rows.append({
                "Agent": _skill_display(sid), "Requested": v.get("requested", 0),
                "Produced": v.get("produced", 0), "Kept": v.get("kept", 0),
                "Mean score": round(float(v.get("mean_composite") or 0), 2),
                "Best": round(float(v.get("best_composite") or 0), 2),
                "Status": "ok" if not v.get("error") else f"failed: {v['error'][:60]}",
            })
        rows.sort(key=lambda r: r["Best"], reverse=True)
        st.dataframe(rows, use_container_width=True, hide_index=True)
        with st.expander(_tl(st, "swarm_log"), expanded=False):
            for ev in d.get("events") or []:
                st.caption(f"{ev.get('t', 0):>6.1f}s · {ev.get('phase','')} · {ev.get('msg','')}")

    if d.get("angles"):
        with st.expander(f"🧭 {len(d['angles'])} angles of attack the planner assigned", expanded=False):
            for a in d["angles"]:
                extra = " · ".join(x for x in (
                    f"breaks: {a.get('assumption_to_break')}" if a.get("assumption_to_break") else "",
                    f"borrows from: {a.get('far_domain')}" if a.get("far_domain") else "") if x)
                st.markdown(f"- **{a.get('angle','')}**" + (f"  \n  {extra}" if extra else ""))

    if d.get("obvious"):
        with st.expander(f"🚧 {len(d['obvious'])} obvious ideas the swarm steered away from", expanded=False):
            st.caption("A consensus agent wrote down what most of the field would propose first. "
                       "Each ranked idea shows how far it lands from the closest of these.")
            for o in d["obvious"]:
                st.markdown(f"- **{o.get('title','')}**" + (f"  \n  {o['summary']}" if o.get("summary") else ""))
    if d.get("literature"):
        src = "web search" if d.get("literature_source") == "web_search" else "paper search"
        with st.expander(f"🌐 {len(d['literature'])} recent papers the agents were told to go beyond ({src})",
                         expanded=False):
            for p_ in d["literature"]:
                name = f"[{p_['title']}]({p_['url']})" if p_.get("url") else p_.get("title", "")
                st.markdown(f"- {name}" + (f" ({p_['year']})" if p_.get("year") else "")
                            + (f"  \n  {p_['finding']}" if p_.get("finding") else ""))
    if d.get("pruned"):
        with st.expander(f"⚓ {len(d['pruned'])} idea(s) removed by the grounding check", expanded=False):
            st.caption("These could not name a concrete baseline, a reason they matter, or a result "
                       "that would prove them wrong, or their own check said a cheap baseline would match them.")
            for c_ in d["pruned"]:
                i_ = c_.get("idea") or {}
                st.markdown(f"- **{i_.get('title', '')}**"
                            + (f"  \n  {i_['grounding_note']}" if i_.get("grounding_note") else ""))
    if d.get("matches"):
        _render_tournament(st, d)
    _render_leaderboard(st, d)

    _render_lit_searches(st, d)
    cands = d.get("candidates") or []
    st.markdown("### " + _tl(st, "n_ranked", n=len(cands)))
    for i, c in enumerate(cands, 1):
        idea = c.get("idea") or {}
        sc = c.get("scores") or {}
        comp = float(c.get("composite") or 0)
        color = "#10b981" if comp >= 0.7 else "#f59e0b" if comp >= 0.5 else "#64748b"
        lab = label_of(c)
        with st.expander(
            f"#{i} · {lab['icon']} {_tl(st, 'label_' + lab['key'])} · {idea.get('title','Untitled')}",
            expanded=(i == 1),
        ):
            _render_card_top(st, d, c, i)
            details = st.expander(_tl(st, "details"), expanded=False)
            details.__enter__()
            chips = _score_chip(_tl(st, "c_overall"), comp, color)
            for ax in JUDGE_AXES:
                if ax in sc:
                    chips += _score_chip(_axis_label(st, ax), float(sc[ax]), "#0ea5e9")
            if "prior_art" in sc:
                chips += _score_chip(_tl(st, "c_prior_art"), float(sc["prior_art"]), "#8b5cf6")
            if "beyond_obvious" in sc:
                chips += _score_chip(_tl(st, "c_beyond_obvious"), float(sc["beyond_obvious"]), "#ea580c")
            tr = c.get("tournament") or {}
            if tr.get("games"):
                chips += (f'<span style="display:inline-block;background:#fef9c314;border:1px solid #ca8a0455;'
                          f'color:#a16207;border-radius:999px;padding:2px 9px;font-size:11px;font-weight:700;'
                          f'margin:2px 4px 2px 0">🏆 {tr["wins"]}W {tr["losses"]}L {tr["draws"]}D · '
                          f'Elo {float(tr["elo"]):.0f}</span>')
            st.markdown(chips, unsafe_allow_html=True)
            if c.get("why_novel"):
                st.markdown(
                    f'<div style="background:#f0fdf4;border-left:4px solid #10b981;border-radius:6px;'
                    f'padding:8px 12px;font-size:13px;color:#14532d;margin:6px 0 10px 0">'
                    f'<b>{_tl(st, "how_made")}</b> {html.escape(str(c["why_novel"]))}</div>',
                    unsafe_allow_html=True,
                )
            if c.get("parents"):
                st.caption(_tl(st, "parents") + " × ".join(c["parents"]))
            pw = c.get("prior_work") or []
            if pw:
                offline = all(p_.get("via") == "offline_index" for p_ in pw)
                with st.expander(_tl(st, "near_real", n=len(pw))
                                 + _tl(st, "via_offline" if offline else "via_search"),
                                 expanded=False):
                    st.caption(_tl(st, "apis_down" if offline else "found_by"))
                    for p_ in pw:
                        name = f"[{p_.get('title', '')}]({p_['url']})" if p_.get("url") else p_.get("title", "")
                        st.markdown(f"- {name}" + (f" · {p_['year']}" if p_.get("year") else "")
                                    + (f" · {str(p_['venue'])[:60]}" if p_.get("venue") else "")
                                    + (f" · {_tl(st, 'similarity')} {float(p_['similarity']):.2f}"
                                       if isinstance(p_.get("similarity"), (int, float)) else ""))
            ev_papers = [] if pw else (c.get("evidence") or [])
            if ev_papers:
                with st.expander(_tl(st, "near_offline", n=len(ev_papers),
                                     size=int(d.get('evidence_index_size') or 0)), expanded=False):
                    st.caption(_tl(st, "lexical_note"))
                    for p_ in ev_papers:
                        name = f"[{p_['title']}]({p_['url']})" if p_.get("url") else p_["title"]
                        st.markdown(f"- {name}" + (f" · {p_['year']}" if p_.get("year") else "")
                                    + (f" · {p_['venue'][:60]}" if p_.get("venue") else "")
                                    + f" · {_tl(st, 'similarity')} {float(p_['similarity']):.2f}")
            evo = c.get("evolution") or []
            if evo:
                n_ok = sum(1 for e in evo if e.get("accepted"))
                with st.expander(f"🧬 Evolution: {n_ok} of {len(evo)} generation(s) accepted", expanded=False):
                    for e in evo:
                        mark = "✅ accepted" if e.get("accepted") else f"❌ discarded ({e.get('wins', 0)}/2 wins)"
                        st.markdown(f"**Gen {e['generation']} · {e.get('operator','')}** · {mark}"
                                    + (f"  \n{e['title']}" if e.get("title") else "")
                                    + (f"  \n_{e['note']}_" if e.get("note") else ""))
            for k, lbl in (("motivation", _tl(st, "f_motivation")), ("hypothesis", _tl(st, "hypothesis")),
                           ("method", _tl(st, "f_method")), ("expected_outcome", _tl(st, "f_expected")),
                           ("risk_assessment", _tl(st, "f_risks")),
                           ("falsification_criterion", _tl(st, "prove_wrong")),
                           ("baseline_to_beat", _tl(st, "baseline")),
                           ("impact_claim", _tl(st, "why_matters"))):
                if idea.get(k):
                    st.markdown(f"**{lbl}.** {idea[k]}")
                    bp = idea.get("baseline_paper") or {}
                    if k == "baseline_to_beat" and bp.get("title"):
                        link = f"[{bp['title']}]({bp['url']})" if bp.get("url") else bp["title"]
                        st.caption(_tl(st, "baseline_paper") + link + (f" ({bp['year']})" if bp.get("year") else ""))
            rv = c.get("review") or {}
            if rv:
                badge = (_tl(st, "v_" + str(rv.get("verdict"))) if rv.get("verdict") in ("proceed", "revise", "stop")
                         else rv.get("verdict", ""))
                with st.expander(_tl(st, "review_title", badge=badge) + (_tl(st, "revised") if c.get("revised") else ""),
                                 expanded=False):
                    rchips = ""
                    for ax in ("problem_novelty", "method_novelty", "artifact_novelty", "feasibility_risk"):
                        lbl = _tl(st, "c_" + ax)
                        if ax in rv:
                            rchips += _score_chip(lbl, float(rv[ax]), "#f59e0b" if ax == "feasibility_risk" else "#6366f1")
                    if rchips:
                        st.markdown(rchips, unsafe_allow_html=True)
                    if rv.get("nearest_competitor"):
                        st.markdown(f"**{_tl(st, 'nearest_comp')}** {rv['nearest_competitor']}")
                        ncp = rv.get("nearest_competitor_paper") or {}
                        if ncp.get("url"):
                            st.caption(f"📄 [{ncp.get('title', 'paper')}]({ncp['url']})")
                    if rv.get("strongest_contribution"):
                        st.markdown(f"**{_tl(st, 'novelty_lives')}** {rv['strongest_contribution']}")
                    for t in rv.get("threats") or []:
                        st.markdown(f"- **{_tl(st, 'threat')}** {t.get('threat','')}"
                                    + (f"  \n  **{_tl(st, 'fix')}** {t['fix']}" if t.get("fix") else ""))
                    if c.get("revised") and idea.get("revision_note"):
                        st.caption(_tl(st, "revision") + str(idea['revision_note']))
            details.__exit__(None, None, None)
            b_add, b_up, b_down = st.columns([4, 1, 1])
            # On the home screen there is no Ideas tab yet; the caller offers
            # "Open in the full workspace" instead (allow_add=False).
            if allow_add and b_add.button(_tl(st, "add_one"), key=f"_swarm_add_{i}",
                                          use_container_width=True):
                ideas.append(dict(idea))
                lineage_track(st, d, c, "keep")
                st.success(_tl(st, "added_one"))
            if b_up.button("👍", key=f"_swarm_up_{i}", use_container_width=True, help=_tl(st, "useful")):
                lineage_track(st, d, c, "upvote")
                _record_feedback(st, d, idea.get("title", ""), "useful", skill=c.get("skill", ""))
            if b_down.button("👎", key=f"_swarm_down_{i}", use_container_width=True, help=_tl(st, "not_useful")):
                lineage_track(st, d, c, "dismiss")
                _record_feedback(st, d, idea.get("title", ""), "not_useful", skill=c.get("skill", ""))

    _render_run_feedback(st, d)

    a1, a2, a3, a4 = st.columns(4)
    if allow_add and a1.button(_tl(st, "add_all"), use_container_width=True, key="_swarm_add_all"):
        ideas.extend(dict(c.get("idea") or {}) for c in cands)
        st.success(_tl(st, "added_all", n=len(cands)))
        st.rerun()
    if a2.button(_tl(st, "save_run"), use_container_width=True, key="_swarm_save"):
        try:
            import db
            uid = st.session_state.get("user_id")
            if not uid:
                st.info("Log in to save runs.")
            elif d.get("_saved_id"):         # saved when the run ended
                st.success(_tl(st, "saved_run", rid=d["_saved_id"]))
            else:
                payload = {
                    "topic": f"[swarm{' demo' if is_demo_result(d) else ''}] {d.get('topic','')}",
                    "ideas": [c.get("idea") for c in cands],
                    "coverage": 0.0, "mode": "novelty_swarm", "demo": bool(is_demo_result(d)),
                    "swarm": {k: d.get(k) for k in ("skill_stats", "llm_calls", "elapsed_s", "judge_mode", "config")},
                    "stats": {"elapsed_seconds": d.get("elapsed_s", 0), "estimated_cost_usd": 0},
                }
                rid = db.save_result(user_id=uid, topic=payload["topic"], coverage=0.0,
                                     ideas_count=len(cands), results_dict=payload)
                try:
                    import db_cache
                    db_cache.invalidate_user_results()
                except Exception:
                    pass
                if not is_demo_result(d):
                    d["_saved_id"] = rid
                st.success(_tl(st, "saved_run", rid=rid))
        except Exception as e:  # noqa: BLE001
            from run_guard import show_error
            show_error(st, "Save failed", e)
    a3.download_button("📥 JSON", data=json.dumps(d, ensure_ascii=False, indent=2),
                       file_name=f"novelty_swarm_{int(time.time())}.json", mime="application/json",
                       use_container_width=True, key="_swarm_dl_json")
    try:
        from novelty_swarm import SwarmResult, SwarmCandidate, SkillStats
        md_src = SwarmResult(
            topic=d.get("topic", ""),
            candidates=[SwarmCandidate(**{k: v for k, v in c.items() if k in SwarmCandidate.__dataclass_fields__})
                        for c in cands],
            duplicates=[SwarmCandidate(**{k: v for k, v in c.items() if k in SwarmCandidate.__dataclass_fields__})
                        for c in (d.get("duplicates") or [])],
            skill_stats={k: SkillStats(**v) for k, v in (d.get("skill_stats") or {}).items()},
            elapsed_s=float(d.get("elapsed_s") or 0), llm_calls=int(d.get("llm_calls") or 0),
            judge_mode=d.get("judge_mode") or "heuristic",
            angles=list(d.get("angles") or []),
            obvious=list(d.get("obvious") or []),
        )
        md = result_to_markdown(md_src)
    except Exception:
        md = f"# Novelty Swarm — {d.get('topic','')}\n\n(markdown export unavailable)"
    a4.download_button("📥 Markdown", data=md, file_name=f"novelty_swarm_{int(time.time())}.md",
                       mime="text/markdown", use_container_width=True, key="_swarm_dl_md")


def swarm_counts_as_run() -> bool:
    import os
    # On by default (owner's decision, 2026-10-13); =0 makes swarm runs free.
    return os.environ.get("IDEAGRAPH_SWARM_COUNTS_AS_RUN", "1").strip().lower() not in ("0", "false", "no", "off")


def reserve_plan_run(user_id: Any) -> Tuple[bool, str, bool]:
    """Reserve one monthly plan run for a real swarm run.
    Returns (allowed, message, reserved). Signed-out users and installs
    with IDEAGRAPH_SWARM_COUNTS_AS_RUN=0 are allowed without a reservation;
    a failing quota service never blocks the swarm."""
    if not user_id or not swarm_counts_as_run():
        return True, "", False
    try:
        from production_optimization import get_quota_enforcer
        ok, msg = get_quota_enforcer().try_acquire_run(int(user_id))
    except Exception:  # noqa: BLE001
        return True, "", False
    if not ok:
        return False, msg + " Demo mode still works without using a run.", False
    return True, "", True


def release_plan_run(user_id: Any, produced: bool) -> None:
    try:
        from production_optimization import get_quota_enforcer
        get_quota_enforcer().release_run(int(user_id), success=bool(produced))
    except Exception:  # noqa: BLE001
        pass


def _render_tournament(st: Any, d: Dict[str, Any]) -> None:
    matches = d.get("matches") or []
    splits = sum(1 for m in matches if m.get("split"))
    with st.expander(f"🏆 Head-to-head tournament: {len(matches)} match(es), {splits} split", expanded=False):
        st.caption("Each pair was judged twice with the order swapped. A pair the judge decided "
                   "differently depending on which idea came first counts as a draw.")
        rows = []
        for c in d.get("candidates") or []:
            t = c.get("tournament") or {}
            if t.get("games"):
                rows.append({"Idea": (c.get("idea") or {}).get("title", "")[:80],
                             "W": t["wins"], "L": t["losses"], "D": t["draws"],
                             "Win rate": t["win_rate"], "Elo": round(float(t["elo"]))})
        rows.sort(key=lambda r: (r["Win rate"], r["Elo"]), reverse=True)
        st.dataframe(rows, use_container_width=True, hide_index=True)
        for m in matches:
            res = "draw (order-dependent)" if m.get("split") else f"winner: {m.get('winner','')}"
            st.caption(f"{m.get('a','')[:50]} vs {m.get('b','')[:50]} → {res}"
                       + (f" · {m['reason']}" if m.get("reason") else ""))


def _render_leaderboard(st: Any, d: Dict[str, Any]) -> None:
    try:
        import swarm_ledger
        path = swarm_ledger.default_path(demo=is_demo_result(d))
        rows = swarm_ledger.leaderboard(swarm_ledger.load(path))
    except Exception:  # noqa: BLE001
        return
    if not rows:
        return
    learned = d.get("learned_allocation") or {}
    title = _tl(st, "track_record")
    if is_demo_result(d):
        title += _tl(st, "demo_only")
    with st.expander(title, expanded=False):
        if learned:
            st.caption("This run split round 1 by these records: "
                       + ", ".join(f"{_skill_display(s)} {n}" for s, n in
                                   sorted(learned.items(), key=lambda kv: -kv[1])))
        else:
            st.caption(f"Agents need {swarm_ledger.MIN_RUNS} runs of history before their record "
                       "changes how the budget is split. Every agent always keeps at least one idea.")
        st.dataframe([{
            "Agent": _skill_display(r["skill"]), "Runs": r["runs"], "Ideas": r["ideas"],
            "Top-5 rate": r["top_rate"], "Mean score": r["score"],
            "Tournament": r["tournament"] if r["tournament"] is not None else "–",
            "Votes": r["votes"],
            "Track record": r["track_record"], "Steering budget": "yes" if r["learning"] else "not yet",
        } for r in rows], use_container_width=True, hide_index=True)


# ── Feedback (how real users judge the swarm) ────────────────────────────────
# Every rating lands in db.idea_feedback, the same table the Ideas tab uses,
# so admins can read "useful / not useful" rates and run ratings per topic
# with one query: SELECT feedback, COUNT(*) FROM idea_feedback GROUP BY 1.

RUN_FEEDBACK_PREFIX = "[swarm run]"


def _record_feedback(st: Any, d: Dict[str, Any], title: str, verdict: str, comment: str = "",
                     skill: str = "") -> bool:
    uid = st.session_state.get("user_id")
    if not uid:
        st.info("Log in to send feedback. It takes one click and helps us rank agents better.")
        return False
    try:
        import db
        tag = " (demo)" if is_demo_result(d) else ""
        db.save_idea_feedback(int(uid), f"{title}{tag}"[:200], verdict, comment)
        sent = st.session_state.setdefault("_swarm_feedback_sent", set())
        if skill and verdict in ("useful", "not_useful") and title not in sent:
            # One vote per idea per session trains that agent's track record.
            try:
                import swarm_ledger
                swarm_ledger.record_vote(swarm_ledger.default_path(demo=is_demo_result(d)),
                                         skill, verdict == "useful")
            except Exception:  # noqa: BLE001 — the db row is the record of truth
                pass
        sent.add(title)
        st.toast("Thanks, recorded.", icon="✅")
        return True
    except Exception as e:  # noqa: BLE001
        from run_guard import show_error
        show_error(st, "Could not record feedback", e)
        return False


def _render_run_feedback(st: Any, d: Dict[str, Any]) -> None:
    with st.expander(_tl(st, "rate_run"), expanded=False):
        c1, c2 = st.columns([1, 3])
        stars = c1.radio(_tl(st, "rating"), options=[5, 4, 3, 2, 1], index=0, horizontal=True,
                         format_func=lambda n: "⭐" * n, key="_swarm_rating")
        note = c2.text_input(_tl(st, "better_q"), key="_swarm_rating_note",
                             placeholder=_tl(st, "better_ph"))
        if st.button(_tl(st, "send_fb"), key="_swarm_rating_send"):
            if _record_feedback(st, d, f"{RUN_FEEDBACK_PREFIX} {d.get('topic','')}", f"rating:{stars}", note):
                st.success(_tl(st, "thanks"))


# ── First-run onboarding + "no AI provider" banner ───────────────────────────
# app.py's home screen calls these. They live here, next to demo mode, so the
# copy and the demo wiring stay in one place and AppTest can drive them
# without booting the whole app (tests/_onboarding_app.py).

EXAMPLE_TOPICS: Tuple[Tuple[str, str], ...] = (
    ("🩺", "few-shot learning for medical NLP"),
    ("🌍", "early wildfire detection from satellite images"),
    ("🧪", "LLM agents that plan and run lab experiments"),
    ("🎓", "personal tutoring with small language models"),
)
EXAMPLE_TOPICS_AR: Tuple[Tuple[str, str], ...] = (
    ("♻️", "إعادة تدوير البطاريات في المدن الصغيرة"),
    ("🌍", "الكشف المبكر عن حرائق الغابات من صور الأقمار الصناعية"),
    ("🩺", "تشخيص الأمراض من الصور الطبية بقليل من البيانات"),
    ("🎓", "دروس خصوصية بالذكاء الاصطناعي لطلاب المدارس"),
)


def example_topics(lang: str = "en") -> Tuple[Tuple[str, str], ...]:
    return EXAMPLE_TOPICS_AR if lang == "ar" else EXAMPLE_TOPICS

ONBOARD_DISMISSED_KEY = "_ob_dismissed"


def onboarding_flags(*, has_results: bool, running: bool, dismissed: bool,
                     provider_ok: bool, swarm_open: bool = False) -> Dict[str, bool]:
    """Which first-run pieces to show. Pure, so the rules are unit-tested.

    show_card        the "Start here" card: idle, nothing to show yet, not
                     dismissed, and the home-screen swarm is not open
    show_banner      the slim "no AI provider" banner: never when a provider
                     is configured, and not while the card or the open swarm
                     panel (which both say the same thing) is up
    banner_demo_btn  the banner's own "Try demo mode" button: only on the idle
                     home screen with the card hidden and the swarm closed
    """
    idle = not has_results and not running
    show_card = idle and not dismissed and not swarm_open
    show_banner = (not provider_ok) and not show_card and not swarm_open
    return {
        "show_card": show_card,
        "show_banner": show_banner,
        "banner_demo_btn": show_banner and idle and not swarm_open,
    }


_ERR_PREFIX_RE = re.compile(r"^(?:[A-Za-z_][\w.]*(?:Error|Exception|Warning)):\s*")


def friendly_error(raw: Any) -> str:
    """One plain sentence a non-developer can act on, plus the next step.

    Takes an exception or a raw message (tracebacks included), keeps the last
    meaningful line, runs it through novelty_swarm.humanize_llm_error, drops
    Python class-name prefixes and appends what to do next."""
    text = str(raw or "").strip()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if lines:
        text = lines[-1]
    low_raw = text.lower()
    text = _ERR_PREFIX_RE.sub("", text)
    msg = _ns.humanize_llm_error(text).strip().rstrip(".")
    if len(msg) < 12 or msg[:1] in "'\"([{":     # KeyError('ideas') and friends mean nothing to a user
        msg = "the run stopped unexpectedly"
    low = msg.lower()
    if any(s in low_raw for s in ("api key", "api_key", "not configured", "no llm provider",
                                   "authentication", "unauthorized", "invalid x-api-key")) \
            and "rejected" not in low:
        nxt = "Add a working API key (Admin Dashboard → LLM Provider or `.env`), or try demo mode."
    elif "rejected" in low:
        nxt = "Then press Retry."
    elif "cannot reach" in low:
        nxt = "Check your internet connection or proxy, then press Retry."
    elif "timed out" in low or "outage" in low:
        nxt = "Wait a minute and press Retry, or pick a faster model in the sidebar."
    elif "rate limit" in low:
        nxt = "Wait a minute, then press Retry."
    else:
        nxt = "Press Retry; if it keeps happening, try demo mode to check the app itself works."
    return f"Something went wrong: {msg}. {nxt}"


def _pick_example(st: Any, topic: str) -> None:
    # on_click callback: runs before the script, so the sidebar's topic box
    # (seeded from these keys in app.py) shows the example on this rerun.
    st.session_state["_preset_topic"] = topic
    st.session_state["_onboard_example"] = topic


def render_provider_banner(st: Any, *, offer_demo: bool, key: str = "_ob_banner_demo") -> bool:
    """Slim banner shown while no LLM provider is configured. Returns True
    when its "Try demo mode" button was clicked."""
    clicked = False
    text_col, btn_col = st.columns([5, 1.4]) if offer_demo else (st.container(), None)
    text_col.markdown(
        '<div role="status" style="background:#fffbeb;border:1px solid #fcd34d;border-radius:10px;'
        'padding:9px 14px;font-size:13.5px;color:#78350f;line-height:1.5">'
        '<b>🔌 No AI provider connected.</b> Idea generation needs an AI model. '
        + ("You can still try the app in <b>demo mode</b> (placeholder ideas, free). " if offer_demo else
           "Demo mode still works: the Novelty Swarm (in results: Novelty Lab) runs with "
           "placeholder ideas. ")
        + 'For real ideas add an API key in <b>Admin Dashboard → LLM Provider</b> or the '
        '<code>.env</code> file.</div>',
        unsafe_allow_html=True,
    )
    if btn_col is not None:
        clicked = btn_col.button("🐝 Try demo mode", key=key, use_container_width=True,
                                 help="Runs the Novelty Swarm with a built-in stand-in model. "
                                      "No key, no cost; the ideas are placeholder text.")
    return bool(clicked)


def render_view_settings(st: Any) -> Tuple[str, str]:
    """Language and guided/power mode, for the top of the sidebar.
    Returns (lang, mode); Arabic also flips the page right to left."""
    from i18n import LANGUAGES, LANG_KEY, MODE_KEY, keep_view, rtl_css, t, lang as _lang
    keep_view(st)
    st.selectbox(t("language", _lang(st)), options=list(LANGUAGES), format_func=LANGUAGES.get,
                 key=LANG_KEY)
    L = _lang(st)
    mode = st.radio(t("mode", L), options=["guided", "power"], key=MODE_KEY,
                    format_func=lambda m: t(f"mode_{m}", L), horizontal=True)
    if L == "ar":
        st.markdown(rtl_css(), unsafe_allow_html=True)
    return L, str(mode or "guided")


def is_power_mode(st: Any) -> bool:
    from i18n import MODE_KEY
    try:
        return st.session_state.get(MODE_KEY, "guided") == "power"
    except Exception:  # noqa: BLE001
        return False


def _start_example(st: Any, topic: str) -> None:
    # on_click: fill the topic everywhere and ask the card to start the run.
    _pick_example(st, topic)
    st.session_state["_ob_topic"] = topic
    st.session_state["_ob_go"] = True


def render_start_here(st: Any, *, provider_ok: bool) -> Optional[str]:
    """The first-run card: one topic box, one button, or one tap on an
    example. Returns "demo" (no provider: run with placeholder ideas),
    "swarm" (Quick brainstorm with the configured provider) or None."""
    from i18n import t as _tr, lang as _lang
    L = _lang(st)
    action: Optional[str] = None
    with st.container(border=True):
        st.markdown(
            '<div style="font-size:21px;font-weight:800;color:#0c4a6e;margin-bottom:2px">'
            f'{_tr("ask", L)}</div>'
            '<div style="font-size:14.5px;color:#334155;margin-bottom:6px">'
            f'{_tr("ask_sub", L)}</div>',
            unsafe_allow_html=True,
        )
        if "_ob_topic" not in st.session_state:
            st.session_state["_ob_topic"] = st.session_state.get("_onboard_example", "")
        # A form, so Enter submits and the typed text counts on the first click.
        # Plain widgets, not st.form: importing app.py outside a Streamlit run
        # (tests do this) would leave a form context open and break later pages.
        topic = st.text_input(_tr("your_topic", L), key="_ob_topic", autocomplete="off",
                              placeholder=_tr("eg", L) + example_topics(L)[0][1],
                              label_visibility="collapsed")
        go = st.button(
            _tr("find_both", L) + ("" if provider_ok else _tr("generate_demo", L)),
            type="primary", use_container_width=True, key="_ob_go_btn",
            help=_tr("go_help", L) if provider_ok else _tr("go_help_demo", L),
        )
        if go and not str(topic or "").strip():
            st.warning(_tr("type_first", L))
        st.caption(_tr("or_example", L))
        _examples = example_topics(L)
        for row in range(0, len(_examples), 2):
            cols = st.columns(2)
            for j, (icon, t) in enumerate(_examples[row:row + 2]):
                cols[j].button(f"{icon} {t}", key=f"_ob_ex_{row + j}", use_container_width=True,
                               on_click=_start_example, args=(st, t))
        if st.session_state.pop("_ob_go", False):
            go = True
            topic = st.session_state.get("_ob_topic", "")
        if go and str(topic or "").strip():
            # The sidebar topic box and the swarm both read _preset_topic.
            st.session_state["_preset_topic"] = str(topic).strip()
            st.session_state["_onboard_example"] = str(topic).strip()
            action = "swarm" if provider_ok else "demo"
        if not provider_ok:
            st.markdown(
                '<div style="background:#fffbeb;border:1px solid #fcd34d;border-radius:8px;'
                f'padding:8px 12px;font-size:13px;color:#78350f;margin:6px 0">{_tr("no_provider", L)}</div>',
                unsafe_allow_html=True,
            )
        with st.expander(_tr("more_ways", L), expanded=False):
            st.markdown(_tr("more_ways_body", L))
            if st.button(_tr("hide_guide", L), key="_ob_hide"):
                st.session_state[ONBOARD_DISMISSED_KEY] = True
                st.rerun()
    return action
