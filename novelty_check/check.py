"""One idea through the new check, in the brief's order:
B10 (the gap), B1, B2, B13, B3, B4, B5, B6, B9, B8, B11.

Planted titles (Part C) enter at B4 with enter_at_b4=True: they skip B1-B3 and
the model names their must-cite papers from the title alone.
"""
from __future__ import annotations

import datetime as _dt
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from novelty_check import blank, judge, label, memory, record, routes, seats, shape, text
from novelty_check.controls import TopicControls
from novelty_check.llm import Asker


@dataclass
class Context:
    """What the topic knows: learned cuts, control results, ruler, counts."""
    cuts: routes.Cuts = field(default_factory=routes.Cuts)
    controls: Optional[TopicControls] = None
    found: int = 0                 # the topic's ideas for which a route found the same study
    not_found: int = 0             # the topic's ideas checked to the end with nothing found
    overlap_alarm: bool = False
    ruler_kept: int = 0
    ruler_n: int = 0
    df: Counter = field(default_factory=Counter)      # word counts over the topic's paper titles
    n_docs: int = 0
    seat_cut: Optional[float] = None
    gap_line: str = ""
    race: Optional[tuple] = None
    # The ruler (Sonnet 4.6, 2027-01-01) kept 29 of 30 reworded papers with titles
    # alone and 24 of 30 with abstracts, so B5 uses titles alone (brief: B5).
    with_abstract: bool = False
    rare_words: bool = True        # route 1b
    field_wording: bool = False    # off by default (Part C step 18, Part E step 7)
    before: Optional[str] = None
    drop: Optional[Callable[[Dict[str, Any]], bool]] = None


def run(idea: shape.Idea, ask: Asker, ctx: Context, *, user_id: str = "", line: str = "",
        enter_at_b4: bool = False, field_ask: Optional[Asker] = None, save: bool = True) -> Dict[str, Any]:
    f: Dict[str, Any] = {"date": _dt.date.today().isoformat(), "parent": idea.parent, "gap_line": ctx.gap_line,
                         "race": ctx.race}
    # B6 first look: a later title of a line that was caught before
    if line:
        hit = memory.check(line, idea.title, ask)
        if hit:
            f.update(taken_by=hit, taken_reason="same study as the paper that caught an earlier idea of this line")
            return _finish(idea, f, ctx, save, line)
    if not enter_at_b4:
        # B1 / B2
        why = shape.check_shape(idea)
        if why:
            return {"label": "Rejected", "reasons": [why]}
        shape.cut(idea)
        if idea.rejected or shape.same_thing(idea, ask):
            return {"label": "Rejected", "reasons": [idea.rejected]}
        # B13 seat count
        s = seats.seat(idea.parent.get("id", ""), idea.change["left"], idea.change["came"])
        f["others"] = seats.others(s, user_id, ctx.seat_cut)
        f["seat"] = s
        # B3
        b = blank.blank_search(idea.parent, idea.change["left"], before=ctx.before)
        f["blank_passed"], f["blank_reason"] = b["passed"], b["reason"]
        _, f["grade"] = judge.grade(idea.change["left"], idea.change["came"], ask)
    else:
        f["blank_passed"], f["blank_reason"] = True, ""
    if not idea.must_cite:
        idea.must_cite, idea.must_cite_status = shape.name_must_cite(idea.title, ask)
    f["must_cite"] = [{"id": w["id"], "title": w["title"]} for w in idea.must_cite]
    f["must_cite_found"] = len(idea.must_cite)
    # B4
    field_title = None
    if ctx.field_wording and field_ask:
        field_title = field_ask("You rewrite research titles in the words of their field. Reply with the title only.",
                                f"Rewrite this title in the words of the field, same study:\n{idea.title}").strip() or None
    rare = text.rare_candidates(idea.title) if ctx.rare_words else None
    rr = routes.run(idea.title, parent_id=idea.parent.get("id") or None,
                    must_cite_ids=[w["id"] for w in idea.must_cite] if len(idea.must_cite) >= 2 else [],
                    cuts=ctx.cuts, before=ctx.before, drop=ctx.drop, field_title=field_title, rare=rare)
    f.update(routes=rr.to_dict(), sizes=rr.sizes, readset_size=rr.readset_size,
             sight_strong=routes.sight_strong(rr, ctx.cuts), routes_ran=rr.ran_to_end())
    # B5, every kept paper alone; all routes to their end
    read = rr.read()
    f["papers_read"] = len(read)
    close, verdicts = [], []
    for p in read:
        v = judge.compare(idea.title, p, ask, df=ctx.df, with_abstract=ctx.with_abstract)
        verdicts.append({"paper": {"id": p["id"], "title": p["title"], "year": p.get("year")}, "lists": p["lists"],
                         **v.to_dict()})
        if v.outcome == "taken" and not f.get("taken_by"):
            f.update(taken_by=p, taken_reason=v.reason + (f": {v.sentence}" if v.sentence else ""),
                     catching_routes=p["lists"])
        elif v.outcome == "cannot tell" and not f.get("judge_cannot_tell"):
            f["judge_cannot_tell"] = f"{v.reason}: {p['title']}"
        elif v.outcome == "failed":
            f["judge_failed"] = True
        elif v.outcome == "close":
            close.append(p)
    f["verdicts"] = verdicts
    f["close"] = [{"id": p["id"], "title": p["title"], "year": p.get("year")} for p in close]
    f["closest"] = (close or sorted(read, key=lambda p: p.get("cos", 0), reverse=True) or [{}])[0]
    # B7 numbers for the label
    c = ctx.controls
    f["controls_enough"] = bool(c and c.enough())
    if c and c.scored:
        f.update(ctrl_missed=c.missed, ctrl_scored=c.scored, ctrl_high=c.highest(), ctrl_miss_rate=c.miss_rate())
        f.update(label.chance_triplet(ctx.found, ctx.not_found, c.miss_rate(), c.lowest(), c.highest()))
    f["overlap_alarm"] = ctx.overlap_alarm
    f["ruler_kept"], f["ruler_n"] = ctx.ruler_kept, ctx.ruler_n
    # B9, only for an idea about to be New
    pre = label.decide(dict(f, final_look="ok"))
    if pre["label"] == "New":
        fl = label.final_look(idea.title, ask, before=ctx.before, drop=ctx.drop, with_abstract=ctx.with_abstract)
        f["final_look"] = fl["status"]
        if fl["taken_by"]:
            f.update(taken_by=fl["taken_by"], taken_reason="found by the final look in the second database",
                     catching_routes=["crossref"])
    else:
        f["final_look"] = "not run"
    return _finish(idea, f, ctx, save, line)


def _finish(idea: shape.Idea, f: Dict[str, Any], ctx: Context, save: bool, line: str) -> Dict[str, Any]:
    d = label.decide(f)
    f["label"], f["reasons"], f["catching"] = d["label"], d["reasons"], d["catching"]
    if d["label"] == "Taken" and line and d["catching"]:
        memory.remember(line, idea.title, d["catching"])
    if d["label"] == "New":
        f["text"] = label.layout_new(f)
    if save:
        key = f"{idea.parent.get('id', '')}|{idea.title.lower()}"
        record.save(key, d["label"], {k: v for k, v in f.items() if k != "verdicts"}, reason="; ".join(d["reasons"]))
    return f
