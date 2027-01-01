"""B8 label (New / Taken / Cannot tell) and B9 final look in the second database.

New needs every one of: blank search passed; at least 2 of 3 must-cite papers;
all routes ran to their end with no kept paper the same study and none Cannot
tell; a strong sight score and a read-set of at most 20; at least 60 control
papers caught or missed; highest chance 10% or less; overlap alarm off; the
final look found nothing. Taken: the same study, a broader study with a proof
sentence, or the final look. Everything else is Cannot tell, with the exact reason.
A New label is never printed without its numbers.
"""
from __future__ import annotations

import datetime as _dt
from typing import Any, Callable, Dict, List, Optional

from novelty_check import embed, judge, sources, stats
from novelty_check.llm import Asker

MAX_CHANCE = 0.10
READSET_MAX = 20
FINAL_READ = 5
RACE_DEFAULT = (3, 9)       # until a topic has its own counts (B12)


def final_look(title: str, ask: Asker, *, before: Optional[str] = None,
               drop: Optional[Callable[[Dict[str, Any]], bool]] = None,
               search: Callable[..., Dict[str, Any]] = sources.crossref_search,
               with_abstract: bool = True) -> Dict[str, Any]:
    """B9: one search of the second database for an idea about to be New.
    {"status": "ok"|"failed", "taken_by": paper or None}."""
    drop = drop or (lambda w: False)
    r = search(title, 20, before=before)
    if r["status"] != "ok":
        return {"status": "failed", "taken_by": None}
    cands = [w for w in r["works"] if not drop(w)]
    if not cands:
        return {"status": "ok", "taken_by": None}
    sc = embed.scores(title, [c["title"] for c in cands])
    for c, _ in sorted(zip(cands, sc), key=lambda x: x[1], reverse=True)[:FINAL_READ]:
        if judge.compare(title, c, ask, with_abstract=with_abstract).outcome == "taken":
            return {"status": "ok", "taken_by": c}
    return {"status": "ok", "taken_by": None}


def decide(f: Dict[str, Any]) -> Dict[str, Any]:
    """f holds the facts of one idea (see check.py). Returns {"label", "reasons", "catching"}."""
    if f.get("taken_by"):
        return {"label": "Taken", "reasons": [f.get("taken_reason", "same study")], "catching": f["taken_by"]}
    reasons: List[str] = []
    if not f.get("blank_passed"):
        reasons.append(f.get("blank_reason") or "blank search did not pass")
    if f.get("must_cite_found", 0) < 2:
        reasons.append("fewer than 2 of the 3 must-cite papers exist; list B not read")
    if not f.get("routes_ran"):
        reasons.append("a route failed or did not run to its end")
    if f.get("judge_cannot_tell"):
        reasons.append(f["judge_cannot_tell"])
    if f.get("judge_failed"):
        reasons.append("the judge gave no answer for a kept paper")
    if f.get("sight_strong") is not True:
        reasons.append("weak sight score: the check cannot see this idea well" if f.get("sight_strong") is False
                       else "no learned sight-score cut for this topic")
    if f.get("readset_size", 0) > READSET_MAX:
        reasons.append(f"read-set has {f['readset_size']} papers (over {READSET_MAX})")
    if not f.get("controls_enough"):
        reasons.append("fewer than 60 control papers caught or missed: the check cannot see enough of this topic")
    if f.get("chance_high") is None or f["chance_high"] > MAX_CHANCE:
        reasons.append("highest chance above 10%" if f.get("chance_high") is not None else "no chance: no control papers")
    if f.get("overlap_alarm"):
        reasons.append("overlap alarm: the control papers are too easy")
    if f.get("final_look") != "ok":
        reasons.append("final look in the second database failed" if f.get("final_look") == "failed"
                       else "final look not run")
    return {"label": "Cannot tell" if reasons else "New", "reasons": reasons, "catching": None}


def _pct(x: Optional[float]) -> str:
    return "not found" if x is None else f"{x:.0%}"


def layout_new(f: Dict[str, Any]) -> str:
    """The printed New label. Every line carries its number."""
    d = f.get("date") or _dt.date.today().isoformat()
    race = f.get("race") or RACE_DEFAULT
    closest = f.get("closest") or {}
    lines = [
        f"New: {f.get('grade') or 'grade not found'}. Label date: {d}. Check again after 6 months.",
        f"Not found in 3 routes and a second database. Missed {f['ctrl_missed']} of {f['ctrl_scored']} planted papers "
        f"of this topic (highest miss rate {_pct(f['ctrl_high'])}).",
        f"Chance that it is taken anyway: {_pct(f['chance'])} (lowest {_pct(f['chance_low'])}, highest "
        f"{_pct(f['chance_high'])}). The judge kept {f['ruler_kept']} of {f['ruler_n']} reworded papers.",
        f"Read: {f['papers_read']} papers, titles and abstracts; full texts not read. Checked: English. "
        f"Papers in other languages: not checked." + (f" {f['lang_line']}" if f.get("lang_line") else ""),
        f"Closest paper: {closest.get('title', 'not found')}, {closest.get('year', '')}".rstrip(", "),
        f"{f.get('others', 0)} other users have this idea. About {race[0]} of 100 open ideas of this topic are taken "
        f"by a new paper within a year (highest value {race[1]}).",
        f.get("gap_line") or "Gap: not found.",
        f"Parent: {(f.get('parent') or {}).get('title', 'none')}. Lists read: "
        + ", ".join(f"{k} {v}" for k, v in (f.get("sizes") or {}).items()) + ".",
    ]
    return "\n".join(lines)


def chance_triplet(found: int, not_found: int, miss: float, lo: float, hi: float) -> Dict[str, float]:
    return {"chance": stats.chance(found, not_found, miss), "chance_low": stats.chance(found, not_found, lo),
            "chance_high": stats.chance(found, not_found, hi)}
