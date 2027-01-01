"""B13 seats: one change of one parent, cut to the words that left and came in.

The count is of users who SAVED the seat (showing does not count), printed as
"N other users have this idea". Two seats of one parent are the same idea when
their added words are equal; otherwise the added words are compared with the
sentence model, only when the words that left overlap or one seat removes
nothing. The cut is learned on pairs with a known answer (leave one parent
out). No model is asked about pairs near the cut. Taken seats are kept out of
the writer's prompt; a repeated seat is drawn again in code (at most 4 times),
and a parent with 5 saved seats is left for another.
"""
from __future__ import annotations

import datetime as _dt
from typing import Any, Callable, Dict, List, Optional, Sequence

from novelty_check import embed, store, text

REDRAWS = 4
FULL = 5


def seat(parent_id: str, left: Sequence[str], came: Sequence[str]) -> Dict[str, Any]:
    norm = lambda ws: sorted({text.stem(w) for w in ws if w.lower() not in text.SMALL})
    return {"parent": parent_id, "left": norm(left), "came": norm(came)}


def same_seat(a: Dict[str, Any], b: Dict[str, Any], cut: Optional[float]) -> bool:
    if a["parent"] != b["parent"]:
        return False
    if a["came"] == b["came"]:
        return True
    if cut is None:
        return False
    if not (set(a["left"]) & set(b["left"]) or not a["left"] or not b["left"]):
        return False
    return embed.scores(" ".join(a["came"]), [" ".join(b["came"])])[0] >= cut


def learn_cut(pairs: List[Dict[str, Any]]) -> Optional[float]:
    """pairs: {"a": seat, "b": seat, "same": bool}. The cosine cut with the fewest
    errors, learned with one parent left out at a time; the median of those cuts."""
    parents = sorted({p["a"]["parent"] for p in pairs})
    cuts: List[float] = []
    for held in parents:
        train = [p for p in pairs if p["a"]["parent"] != held]
        scored = [(embed.scores(" ".join(p["a"]["came"]), [" ".join(p["b"]["came"])])[0], p["same"]) for p in train]
        if not scored:
            continue
        best, err = None, len(scored) + 1
        for c, _ in scored:
            e = sum(1 for s, y in scored if (s >= c) != y)
            if e < err:
                best, err = c, e
        if best is not None:
            cuts.append(best)
    if not cuts:
        return None
    cuts.sort()
    return cuts[len(cuts) // 2]


def save(s: Dict[str, Any], user_id: str) -> None:
    store.execute("INSERT OR IGNORE INTO seats VALUES (?,?,?,?,?)",
                  (s["parent"], " ".join(s["left"]), " ".join(s["came"]), str(user_id), _dt.date.today().isoformat()))


def saved(parent_id: str) -> List[Dict[str, Any]]:
    rows = store.execute("SELECT left_words, came_words, user_id FROM seats WHERE parent=?", (parent_id,))
    return [{"parent": parent_id, "left": l.split(), "came": c.split(), "user": u} for l, c, u in rows]


def others(s: Dict[str, Any], user_id: str, cut: Optional[float]) -> int:
    """At least this many OTHER users saved the same seat."""
    return len({r["user"] for r in saved(s["parent"]) if r["user"] != str(user_id) and same_seat(s, r, cut)})


def parent_full(parent_id: str) -> bool:
    return len({(" ".join(r["left"]), " ".join(r["came"])) for r in saved(parent_id)}) >= FULL


def draw(write: Callable[[int], Dict[str, Any]], user_id: str, cut: Optional[float]) -> Dict[str, Any]:
    """write(seed) -> seat. Draw again with a new seed while another user has the seat
    (at most 4 times). {"seat", "others", "redraws", "free": bool}."""
    s = write(0)
    for k in range(1, REDRAWS + 1):
        if others(s, user_id, cut) == 0:
            return {"seat": s, "others": 0, "redraws": k - 1, "free": True}
        s = write(k)
    n = others(s, user_id, cut)
    return {"seat": s, "others": n, "redraws": REDRAWS, "free": n == 0}
