"""
benchmarks/engine_baseline.py — Phase 0 baseline for the idea-engine plan.

Four numbers the plan promises to move, measured the same way before and
after every change. Nothing here calls a paid model:

  * saved real runs (benchmarks/results/real_*/*.json, written by
    novelty_bench --reuse) are re-read, so the numbers describe what the
    real Claude swarm actually produced;
  * optional stand-in runs (--stub) go through the same swarm code with the
    built-in stub model, which checks plumbing and app overhead only. Stub
    text is template filler, so stub quality numbers mean nothing.

Metrics per run
  verified_new     share of ideas labelled new (no close prior art) by a
                   prior-art check that actually ran, with at least one
                   source listed. Unchecked ideas count as not verified.
  checked          share of ideas whose prior-art check ran at all
  evidence_rel     share of cited evidence papers whose similarity to the
                   idea is >= EVIDENCE_REL_MIN (relevance of what is shown)
  grid_coverage    filled cells / 21 in the 7 x 3 method-type x novelty-level
                   grid (models/archive.py), i.e. how much of the idea map a
                   run spreads over
  map_axes_tagged  share of ideas carrying the plan's extra map axes
                   (risk, data needs, domain); 0 until they exist
  one_line_why     share of ideas whose "why this is new" is one plain line
                   (<= WHY_MAX_WORDS words, one sentence)
  routes_3plus     share of ideas with 3+ method routes; 0 until they exist
  first_ready_s    seconds until the first scout's idea existed
                   (strategist time + fastest scout)
  first_shown_s    seconds until the user can see an idea (today: the end
                   of the run, because results render when the swarm ends)
  done_s           seconds for the whole run

Usage
  python -m benchmarks.engine_baseline                       # saved real runs
  python -m benchmarks.engine_baseline --stub --out FILE.md  # + stand-in runs
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import statistics
import sys
import time
from typing import Any, Dict, Iterable, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from models.idea import METHODOLOGY_TYPES, NOVELTY_LEVELS  # noqa: E402

GRID_CELLS = len(METHODOLOGY_TYPES) * len(NOVELTY_LEVELS)
EVIDENCE_REL_MIN = 0.30
WHY_MAX_WORDS = 30
NEW_VERDICTS = {"open"}              # prior_art.VERDICT_BANDS id for "no close prior art found"
MAP_AXES = ("risk_level", "data_needs", "domain")

STUB_TOPICS = (
    "battery recycling for small towns",
    "early wildfire detection from satellite images",
    "reducing loneliness in older adults",
    "low-cost water quality testing",
    "few-shot learning for medical NLP",
)


# ── metric helpers (pure, unit-tested) ───────────────────────────────────────

def _swarm(idea: Dict[str, Any]) -> Dict[str, Any]:
    return ((idea.get("execution_meta") or {}).get("swarm") or {})


def prior_art_of(idea: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    pa = (idea.get("execution_meta") or {}).get("prior_art")
    return pa if isinstance(pa, dict) else None


def novelty_label_of(idea: Dict[str, Any]) -> str:
    """The idea card's label (idea_cards.py), "" when the run had none."""
    meta = idea.get("execution_meta") or {}
    for v in (idea.get("novelty_check"), idea.get("novelty_label"), (meta.get("swarm") or {}).get("novelty")):
        if isinstance(v, dict):
            v = v.get("label")
        v = str(v or "").strip().lower()
        if v in ("known", "adjacent", "new", "unchecked"):
            # novelty_agents (PR #23) marks a judge-only label as not checked.
            if v != "unchecked" and (meta.get("agents") or {}).get("label_checked") is False:
                return "unchecked"
            return v
    return ""


def is_checked(idea: Dict[str, Any]) -> bool:
    """A check counts only when at least one paper source answered: either
    the card's novelty label (Known / Adjacent / New) or a prior-art report."""
    if novelty_label_of(idea) in ("known", "adjacent", "new"):
        return True
    pa = prior_art_of(idea)
    if not pa or pa.get("offline") or pa.get("verdict") in (None, "", "unchecked"):
        return False
    return bool(pa.get("sources_answered"))


def is_verified_new(idea: Dict[str, Any]) -> bool:
    if novelty_label_of(idea) == "new":
        return True
    return is_checked(idea) and str((prior_art_of(idea) or {}).get("verdict", "")) in NEW_VERDICTS


def grid_coverage(ideas: Iterable[Dict[str, Any]]) -> float:
    cells = {(i.get("methodology_type"), i.get("novelty_level")) for i in ideas
             if i.get("methodology_type") in METHODOLOGY_TYPES
             and i.get("novelty_level") in NOVELTY_LEVELS}
    return len(cells) / GRID_CELLS


def novelty_level_spread(ideas: List[Dict[str, Any]]) -> Dict[str, float]:
    n = max(1, len(ideas))
    return {lvl: sum(1 for i in ideas if i.get("novelty_level") == lvl) / n for lvl in NOVELTY_LEVELS}


def map_axes_tagged(ideas: List[Dict[str, Any]]) -> float:
    if not ideas:
        return 0.0
    return sum(1 for i in ideas if all(i.get(a) for a in MAP_AXES)) / len(ideas)


def evidence_relevance(ideas: List[Dict[str, Any]]) -> Optional[float]:
    sims = [float(e.get("similarity") or 0.0) for i in ideas for e in (_swarm(i).get("evidence") or [])
            if isinstance(e, dict)]
    if not sims:
        return None
    return sum(1 for s in sims if s >= EVIDENCE_REL_MIN) / len(sims)


def why_text(idea: Dict[str, Any]) -> str:
    return str(idea.get("why_new") or _swarm(idea).get("why_novel") or idea.get("why_novel") or "").strip()


def is_one_line(text: str) -> bool:
    if not text:
        return False
    words = len(text.split())
    sentences = len([s for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()])
    return words <= WHY_MAX_WORDS and sentences <= 1


def routes_3plus(ideas: List[Dict[str, Any]]) -> float:
    if not ideas:
        return 0.0
    return sum(1 for i in ideas if len(i.get("method_routes") or []) >= 3) / len(ideas)


def timing(events: List[Dict[str, Any]], elapsed: Optional[float]) -> Dict[str, Optional[float]]:
    """first_ready_s: strategist end + fastest scout. first_shown_s: when
    results reach the screen; the swarm UI renders on 'done', so that is the
    done event unless an event says an idea was streamed earlier."""
    if not events:
        return {"first_ready_s": None, "first_shown_s": None, "done_s": elapsed}
    plan_end = max([e["t"] for e in events if e.get("phase") == "plan"] or [0.0])
    scouts = [e for e in events if e.get("phase") == "skill" and e.get("ok", True) and e.get("n", 1)]
    first_ready = None
    if scouts:
        fastest = min(float(e.get("elapsed") or e["t"]) for e in scouts)
        first_ready = round(plan_end + fastest, 1)
    done = [e["t"] for e in events if e.get("phase") == "done"]
    done_s = round(done[-1], 1) if done else elapsed
    # Scout events that carry their drafts are shown at once by the UI.
    streamed = [e["t"] for e in events if e.get("phase") == "idea_shown"
                or (e.get("phase") == "skill" and e.get("preview"))]
    first_shown = round(min(streamed), 1) if streamed else done_s
    return {"first_ready_s": first_ready, "first_shown_s": first_shown, "done_s": done_s}


def run_metrics(run: Dict[str, Any]) -> Dict[str, Any]:
    ideas = [i for i in (run.get("ideas") or []) if isinstance(i, dict)]
    n = max(1, len(ideas))
    t = timing(run.get("events") or [], run.get("elapsed_s"))
    return {
        "arm": run.get("arm", "?"),
        "topic": run.get("topic", ""),
        "n": len(ideas),
        "verified_new": sum(map(is_verified_new, ideas)) / n,
        "checked": sum(map(is_checked, ideas)) / n,
        "evidence_rel": evidence_relevance(ideas),
        "grid_coverage": grid_coverage(ideas),
        "substantial_share": novelty_level_spread(ideas)["substantial"],
        "map_axes_tagged": map_axes_tagged(ideas),
        "one_line_why": sum(is_one_line(why_text(i)) for i in ideas) / n,
        "why_words": statistics.median([len(why_text(i).split()) for i in ideas]) if ideas else 0,
        "routes_3plus": routes_3plus(ideas),
        "cost_usd": run.get("cost_usd"),
        **t,
    }


# ── sources ──────────────────────────────────────────────────────────────────

def load_saved_runs(pattern: str = os.path.join(HERE, "results", "real_*", "*.json")) -> List[Dict[str, Any]]:
    runs = []
    for f in sorted(glob.glob(pattern)):
        try:
            with open(f, encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            continue
        d["_file"] = os.path.relpath(f, ROOT)
        d["_date"] = os.path.basename(os.path.dirname(f)).replace("real_sonnet46_", "")
        runs.append(d)
    return runs


def stub_runs(presets=("quick", "balanced"), topics=STUB_TOPICS) -> List[Dict[str, Any]]:
    import novelty_swarm as ns
    import novelty_swarm_ui as ui
    client = ui.demo_client()
    out = []
    for preset in presets:
        for topic in topics:
            t0 = time.time()
            res = ns.run_swarm(topic, ui.config_for(preset), claude_client=client)
            out.append({
                "arm": f"stub-{preset}", "topic": topic,
                "ideas": [c.idea for c in res.candidates],
                "events": res.events, "elapsed_s": round(time.time() - t0, 2),
            })
    return out


def relabel_saved(runs: List[Dict[str, Any]], top_k: int = 12) -> List[Dict[str, Any]]:
    """Label the top ideas of saved real runs Known / Adjacent / New with a
    live paper search and the lexical rule only (no model, no cost). Needs
    network access to arXiv / Semantic Scholar / OpenAlex / Crossref; in a
    sandbox without it every idea comes back Unchecked."""
    import copy
    import idea_cards
    import literature
    tool = literature.LiteratureTool(None, web_budget=0)
    out = []
    for r in runs:
        r2 = copy.deepcopy(r)
        r2["arm"] = f"{r.get('arm', '?')}+labels"
        for idea in (r2.get("ideas") or [])[:top_k]:
            papers, status = tool.search_with_status(literature.idea_query(idea), limit=5,
                                                     agent="baseline", purpose="relabel")
            idea["novelty_check"] = idea_cards.lexical_label(papers, status)
        out.append(r2)
    return out


# ── report ───────────────────────────────────────────────────────────────────

def _mean(rows: List[Dict[str, Any]], k: str) -> Optional[float]:
    vals = [r[k] for r in rows if isinstance(r.get(k), (int, float))]
    return round(statistics.mean(vals), 3) if vals else None


COLS = ("n", "verified_new", "checked", "evidence_rel", "grid_coverage", "substantial_share",
        "map_axes_tagged", "one_line_why", "why_words", "routes_3plus",
        "first_ready_s", "first_shown_s", "done_s", "cost_usd")


def summarise(rows: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    by: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        by.setdefault(r["arm"], []).append(r)
    return {arm: {"runs": len(rs), **{k: _mean(rs, k) for k in COLS}} for arm, rs in by.items()}


def to_markdown(summary: Dict[str, Dict[str, Any]]) -> str:
    head = "| arm | runs | " + " | ".join(COLS) + " |"
    sep = "|" + "---|" * (len(COLS) + 2)
    lines = [head, sep]
    for arm, s in summary.items():
        cells = ["" if s[k] is None else str(s[k]) for k in COLS]
        lines.append(f"| {arm} | {s['runs']} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--stub", action="store_true", help="also run Quick and Balanced on the stand-in model")
    ap.add_argument("--relabel", action="store_true",
                    help="also label the top 12 ideas of each saved real run against live papers "
                         "(free, needs network access to the paper APIs)")
    ap.add_argument("--json", default="", help="write per-run rows as JSON here")
    ap.add_argument("--out", default="", help="write the summary table (markdown) here")
    a = ap.parse_args(argv)
    saved = load_saved_runs()
    rows = [run_metrics(r) for r in saved]
    for r, src in zip(rows, saved):
        r["arm"] = f"real-{src.get('arm', '?')}"
    if a.relabel:
        rows += [{**run_metrics(r), "arm": f"real-{r['arm']}"} for r in relabel_saved(saved)]
    if a.stub:
        rows += [run_metrics(r) for r in stub_runs()]
    md = to_markdown(summarise(rows))
    print(md)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(md + "\n")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, indent=1, default=str)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
