"""B6 catch memory, for the whole line of an idea (every idea from the same gap).

A Taken idea must get a different change; it is never reworded and checked
again. Before a later title of the line gets a label, it is compared with every
paper that caught an earlier idea of the line (title and abstract): the same
study -> it stays Taken. Moving to another parent does not empty the memory.
The idea can go on only with a named change against the catching paper, which
becomes its new parent.
"""
from __future__ import annotations

import datetime as _dt
import json
from typing import Any, Dict, List, Optional

from novelty_check import store
from novelty_check.llm import Asker, choice

SYSTEM = "You compare a research title with a published paper. Answer YES or NO only."


def remember(line: str, idea_title: str, paper: Dict[str, Any]) -> None:
    store.execute("INSERT INTO catches VALUES (?,?,?,?)",
                  (line, idea_title, store.dumps({k: paper.get(k) for k in ("id", "doi", "title", "abstract", "year", "date")}),
                   _dt.date.today().isoformat()))


def catchers(line: str) -> List[Dict[str, Any]]:
    seen, out = set(), []
    for (pj,) in store.execute("SELECT paper_json FROM catches WHERE line=? ORDER BY rowid", (line,)):
        p = json.loads(pj)
        k = p.get("id") or p.get("title")
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out


def _same(title: str, p: Dict[str, Any], ask: Asker, paper_first: bool) -> bool:
    a = f"Title: {title}"
    b = f"Paper title: {p.get('title')}\nPaper abstract: {p.get('abstract') or 'not found'}"
    body = (b + "\n\n" + a) if paper_first else (a + "\n\n" + b)
    return choice(ask(SYSTEM, body + "\n\nIs this title the same study as the paper? Answer YES or NO."),
                  ["YES", "NO"]) == "YES"


def check(line: str, title: str, ask: Asker, both_orders: bool = True) -> Optional[Dict[str, Any]]:
    """The catching paper this title is the same study as, or None.
    Asked in both orders: the 20-pair test (2027-01-01) had the two orders
    disagree on 6 of 20 pairs, so a disagreement counts as close (not the same)."""
    for p in catchers(line):
        if _same(title, p, ask, False) and (not both_orders or _same(title, p, ask, True)):
            return p
    return None


def next_parent(line: str) -> Optional[Dict[str, Any]]:
    """The latest catching paper: the idea goes on only with a named change against it."""
    c = catchers(line)
    return c[-1] if c else None
