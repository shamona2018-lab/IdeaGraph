"""B11 record: everything behind a label, saved; never deleted.

A label that changes gets a new version; the old one stays with the reason.
"""
from __future__ import annotations

import datetime as _dt
import json
from typing import Any, Dict, List, Optional

from novelty_check import store

FIELDS = ("date", "parent", "must_cite", "sizes", "routes", "catching", "catching_routes", "closest", "grade",
          "chance", "chance_low", "chance_high", "ctrl_miss_rate", "ruler", "seat_count", "readset_size",
          "read", "languages", "gap_line", "race_line", "catch_rate")


def save(idea_key: str, label: str, record: Dict[str, Any], reason: str = "") -> int:
    rows = store.execute("SELECT MAX(version) FROM labels WHERE idea_key=?", (idea_key,))
    v = (rows[0][0] or 0) + 1
    rec = dict(record)
    rec.setdefault("date", _dt.date.today().isoformat())
    store.execute("INSERT INTO labels VALUES (?,?,?,?,?,?)",
                  (idea_key, v, rec["date"], label, reason, store.dumps(rec)))
    return v


def history(idea_key: str) -> List[Dict[str, Any]]:
    rows = store.execute("SELECT version, at, label, reason, record_json FROM labels WHERE idea_key=? ORDER BY version",
                         (idea_key,))
    return [{"version": v, "date": at, "label": lb, "reason": r, "record": json.loads(j)} for v, at, lb, r, j in rows]


def current(idea_key: str) -> Optional[Dict[str, Any]]:
    h = history(idea_key)
    return h[-1] if h else None


def new_labels() -> List[str]:
    rows = store.execute("SELECT idea_key, label, MAX(version) FROM labels GROUP BY idea_key")
    return [k for k, lb, _ in rows if lb == "New"]
