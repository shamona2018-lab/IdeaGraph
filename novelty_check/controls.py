"""B7 control papers: how often the check misses in the user's own topic.

Control papers come from outside the citation lists the routes read (a recent
review's reference list, or a topic search in the second database). Each is
reworded by the app's model (field words, not a close rewording) and sent
through B4 as an idea with no parent (list A skipped); the model names its
must-cite papers from the title alone. It is never searched by its own title.

Scoring is in 5 folds (titles of one paper stay in one fold): every cut is
learned on four folds and the fifth is run with it, so no control paper is
scored with a cut it helped to learn.

A geometry row, one per control title, is what learning reads:
  {"pid": paper id, "lists": {name: {"cos": [every cosine, high to low], "own": cosine of
   the own paper or None}}, "sight": int, "judge_taken": bool (the judge calls the own paper
   the same study when it is read)}
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence

from novelty_check import stats
from novelty_check.routes import KEEP, KEEP_DEEP, Cuts

MIN_SCORED = 60          # caught + missed needed for any New label in the topic
MAX_DRAW = 150
READSET_TARGET = 0.9     # about 9 of 10 control papers reach the read-set cut
READSET_MAX = 20
GUARD_SHARE = 0.1        # at most 1 control paper in 10 with a read-set over 20
MEAN_READ = 10           # reading depth: mean papers read per list
LISTS = ("listA", "listB", "listC")


def folds(rows: List[Dict[str, Any]], k: int = 5, seed: int = 20270101) -> List[List[Dict[str, Any]]]:
    pids = sorted({r["pid"] for r in rows})
    random.Random(seed).shuffle(pids)
    which = {p: i % k for i, p in enumerate(pids)}
    out: List[List[Dict[str, Any]]] = [[] for _ in range(k)]
    for r in rows:
        out[which[r["pid"]]].append(r)
    return out


def _kept(cosines: List[float], own: Optional[float], cuts: Cuts) -> "tuple[bool, int, int]":
    """(own paper kept, papers read, read-set size) for one list."""
    if not cosines:
        return False, 0, 0
    n = KEEP_DEEP if (cuts.depth is not None and cosines[0] < cuts.depth) else KEEP
    rs = sum(1 for c in cosines if cuts.readset is not None and c >= cuts.readset)
    read = max(min(n, len(cosines)), rs)
    if own is None:
        return False, read, rs
    rank = sum(1 for c in cosines if c > own)
    kept = rank < n or (cuts.readset is not None and own >= cuts.readset)
    return kept, read, rs


def geometry(row: Dict[str, Any], cuts: Cuts) -> Dict[str, Any]:
    kept, read, rs = False, [], 0
    for name in LISTS:
        L = row["lists"].get(name)
        if not L:
            continue
        k, n, r = _kept(L["cos"], L.get("own"), cuts)
        kept |= k
        read.append(n)
        rs += r
    kept |= bool(row.get("own_in_route1"))
    return {"kept": kept, "read": read, "readset": rs}


def learn_cuts(train: List[Dict[str, Any]]) -> "tuple[Cuts, Dict[str, Any]]":
    notes: Dict[str, Any] = {}
    # read-set: the cosine that about 9 of 10 control papers reach (own paper found by a route)
    owns = sorted(max([L["own"] for L in r["lists"].values() if L.get("own") is not None] or [None], key=lambda x: x or -1)
                  for r in train)
    owns = [o for o in owns if o is not None]
    readset = None
    if owns:
        readset = owns[int((1 - READSET_TARGET) * len(owns))]
        # guard: raise the cut until at most 1 in 10 would read more than 20 papers
        cand = sorted({c for r in train for L in r["lists"].values() for c in L["cos"] if c >= readset})
        raised = False
        for c in [readset] + cand:
            big = sum(1 for r in train if geometry(r, Cuts(readset=c))["readset"] > READSET_MAX)
            if big <= GUARD_SHARE * len(train):
                raised = c > readset
                readset = c
                break
        notes["guard_raised"] = raised
    # reading depth: the value that catches most control papers at a mean of 10 papers read per list
    bests = sorted({L["cos"][0] for r in train for L in r["lists"].values() if L["cos"]})
    depth, best_catch = None, -1
    for d in [None] + bests:
        g = [geometry(r, Cuts(depth=d, readset=readset)) for r in train]
        reads = [x for gg in g for x in gg["read"]]
        if reads and sum(reads) / len(reads) > MEAN_READ:
            continue
        catch = sum(1 for gg in g if gg["kept"])
        if catch > best_catch:
            depth, best_catch = d, catch
    # sight score: the cut that best separates caught from not caught (Youden)
    caught = [geometry(r, Cuts(depth, readset))["kept"] and r.get("judge_taken") for r in train]
    sights = [int(r.get("sight") or 0) for r in train]
    sight, best_j = None, -1.0
    pos, neg = sum(caught), len(caught) - sum(caught)
    for s in sorted(set(sights)):
        tp = sum(1 for c, x in zip(caught, sights) if c and x >= s)
        fp = sum(1 for c, x in zip(caught, sights) if not c and x >= s)
        j = (tp / pos if pos else 0) - (fp / neg if neg else 0)
        if j > best_j:
            sight, best_j = s, j
    return Cuts(depth=depth, readset=readset, sight=sight), notes


@dataclass
class TopicControls:
    caught: int = 0
    missed: int = 0
    cannot_tell: int = 0
    drawn: int = 0
    outcomes: List[Dict[str, Any]] = field(default_factory=list)
    cuts_all: Optional[Cuts] = None
    notes: Dict[str, Any] = field(default_factory=dict)

    @property
    def scored(self) -> int:
        return self.caught + self.missed

    def enough(self) -> bool:
        return self.scored >= MIN_SCORED

    def miss_rate(self) -> float:
        return self.missed / self.scored if self.scored else 1.0

    def highest(self) -> float:
        return stats.cp_upper(self.missed, self.scored)

    def lowest(self) -> float:
        return stats.cp_lower(self.missed, self.scored)

    def line(self) -> str:
        return (f"Missed {self.missed} of {self.scored} planted papers of this topic (highest miss rate "
                f"{self.highest():.0%}); {self.cannot_tell} more ended Cannot tell.")


def score(rows: List[Dict[str, Any]], run_one: Callable[[Dict[str, Any], Cuts], str], k: int = 5) -> TopicControls:
    """run_one(row, cuts) -> "caught" | "missed" | "cannot tell" runs one control title
    through B4, B5 and B9 with the given cuts."""
    out = TopicControls(drawn=len({r["pid"] for r in rows}))
    fs = folds(rows, k)
    for i, test in enumerate(fs):
        train = [r for j, f in enumerate(fs) if j != i for r in f]
        cuts, notes = learn_cuts(train)
        if notes.get("guard_raised"):
            out.notes.setdefault("guard_raised_in_folds", []).append(i)
        for r in test:
            o = run_one(r, cuts)
            out.outcomes.append({"pid": r["pid"], "fold": i, "outcome": o})
            if o == "caught":
                out.caught += 1
            elif o == "missed":
                out.missed += 1
            else:
                out.cannot_tell += 1
    out.cuts_all, n = learn_cuts(rows)          # cuts for the app's own ideas
    out.notes["guard_raised_all"] = n.get("guard_raised", False)
    return out


def overlap_alarm(ctrl: TopicControls, found_by: Sequence["tuple[bool, bool]"]) -> Dict[str, Any]:
    """Alarm when the overlap miss rate (5th percentile) is above the highest control miss rate."""
    p5 = stats.overlap_p5(found_by)
    return {"overlap_p5": p5, "alarm": p5 is not None and p5 > ctrl.highest()}
