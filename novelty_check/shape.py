"""B1 shape and B2 same-thing question.

Every idea = parent + old part + new part. The old part is copied exactly
from the parent title; the new part comes from a quoted gap. Code cuts the
change down to the words that left and the words that came in. Three
must-cite papers are named and looked up; names the database does not have
are dropped, at least 2 of 3 must exist (else ask once more; else list B is
"not read" and the label cannot be New).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from novelty_check import sources, text
from novelty_check.llm import Asker, choice

MUST_CITE = 3
MUST_EXIST = 2
MATCH_MIN = 0.8        # share of the named title's content words that the found title must hold


@dataclass
class Idea:
    title: str
    parent: Dict[str, Any] = field(default_factory=dict)   # {"id","title","year"}
    old_part: str = ""
    new_part: str = ""
    gap: Dict[str, Any] = field(default_factory=dict)      # {"sentence","paper_id","year","line"}
    must_cite: List[Dict[str, Any]] = field(default_factory=list)
    must_cite_status: str = ""                             # "ok" | "too few" | "failed"
    change: Dict[str, List[str]] = field(default_factory=dict)
    rejected: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return dict(self.__dict__)


def check_shape(idea: Idea) -> str:
    """"" when the shape holds, else the reason."""
    if not idea.parent.get("title"):
        return "no parent"
    if not idea.old_part or idea.old_part not in idea.parent["title"]:
        return "old part is not copied exactly from the parent title"
    if not idea.new_part:
        return "no new part"
    return ""


def cut(idea: Idea) -> Idea:
    idea.change = text.cut_change(idea.old_part, idea.new_part)
    if not idea.change["came"]:
        idea.rejected = "the new part adds no word"
    return idea


def title_match(named: str, found: str) -> float:
    a, b = set(text.content(named)), set(text.content(found))
    return len(a & b) / max(1, len(a))


def lookup(named_title: str, search: Callable[..., Dict[str, Any]] = sources.search) -> Dict[str, Any]:
    """{"status": "found"|"not found"|"failed", "work": {...}}."""
    res = search(named_title, 5)
    if res["status"] != "ok":
        return {"status": "failed", "work": None}
    best = max(res["works"], key=lambda w: title_match(named_title, w["title"]), default=None)
    if best and title_match(named_title, best["title"]) >= MATCH_MIN:
        return {"status": "found", "work": best}
    return {"status": "not found", "work": None}


MUST_SYSTEM = "You name earlier research papers. Give real published titles only. If unsure, give fewer."


def must_prompt(title: str) -> str:
    return (f"Research idea:\n{title}\n\nName the three earlier published papers that any study of this idea "
            "would have to cite. One exact title per line, nothing else.")


def name_must_cite(title: str, ask: Asker, search: Callable[..., Dict[str, Any]] = sources.search,
                   tries: int = 2) -> "tuple[List[Dict[str, Any]], str]":
    """(papers found, status). status "ok" with at least 2 found, "too few", or
    "failed" when the lookups failed (a failed lookup is never "not found")."""
    found: List[Dict[str, Any]] = []
    failed = False
    for _ in range(tries):
        names = [re.sub(r"^[\s\-\d\.\)\*]+", "", x).strip().strip('"“”') for x in ask(MUST_SYSTEM, must_prompt(title)).splitlines()]
        for n in [x for x in names if len(x.split()) >= 3][:MUST_CITE]:
            r = lookup(n, search)
            if r["status"] == "failed":
                failed = True
            elif r["status"] == "found" and r["work"]["id"] not in {w["id"] for w in found}:
                found.append(r["work"])
        if len(found) >= MUST_EXIST:
            return found[:MUST_CITE], "ok"
    return found, ("failed" if failed else "too few")


SAME_SYSTEM = "You compare two phrases from research titles. Answer YES or NO only."


def same_thing_prompt(old: str, new: str, left: List[str], came: List[str]) -> str:
    return (f"Old part: {old}\nNew part: {new}\nWords that left: {', '.join(left) or 'none'}\n"
            f"Words that came in: {', '.join(came) or 'none'}\n\n"
            "Do the old part and the new part mean the same thing? Answer YES or NO.")


def same_thing(idea: Idea, ask: Asker) -> bool:
    """B2: True = the old and new part mean the same thing; the idea is rejected."""
    ans = choice(ask(SAME_SYSTEM, same_thing_prompt(idea.old_part, idea.new_part,
                                                    idea.change.get("left", []), idea.change.get("came", []))),
                 ["YES", "NO"])
    if ans == "YES":
        idea.rejected = "old part and new part mean the same thing"
        return True
    return False
