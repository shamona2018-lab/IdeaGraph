"""B12 monthly job: run the routes again for every New label and read the new papers.

A same study withdraws the label (Taken; the old label stays in the record)
and the user is told. Withdrawn labels are sorted by the catching paper's date:
  before the label's date -> missed by the check (the real error rate; the idea
                             moves from not found to found);
  after it                -> overtaken (stays in not found).
race rate = overtaken / (New labels x years watched), with its highest value.
"""
from __future__ import annotations

import datetime as _dt
from typing import Any, Callable, Dict, List, Optional

from novelty_check import record, stats


def sort_withdrawn(label_date: str, catching_date: str) -> str:
    return "missed" if (catching_date or "9999") < label_date else "overtaken"


def run(recheck: Callable[[Dict[str, Any]], Optional[Dict[str, Any]]],
        notify: Callable[[str, Dict[str, Any]], None] = lambda k, p: None) -> Dict[str, Any]:
    """recheck(record) -> the catching paper if a new paper in the lists is the same study."""
    out = {"checked": 0, "missed": [], "overtaken": []}
    for key in record.new_labels():
        cur = record.current(key)
        out["checked"] += 1
        paper = recheck(cur["record"])
        if not paper:
            continue
        kind = sort_withdrawn(cur["date"], str(paper.get("date") or paper.get("year") or ""))
        rec = dict(cur["record"], catching=paper, withdrawn=kind, date=_dt.date.today().isoformat())
        record.save(key, "Taken", rec, reason=f"monthly job: {kind}; same study as {paper.get('title')}")
        out[kind].append(key)
        notify(key, paper)
    return out


def race(overtaken: int, new_labels: int, years: float) -> Dict[str, float]:
    exposure = new_labels * years
    if exposure <= 0:
        return {"rate": 0.0, "highest": 1.0}
    # exact limit on a count of events per idea-year, taken on the binomial of ideas watched one year
    n = max(1, int(round(exposure)))
    return {"rate": overtaken / exposure, "highest": stats.cp_upper(min(overtaken, n), n)}


def stale(label_date: str, today: Optional[str] = None, months: int = 6) -> bool:
    t = _dt.date.fromisoformat(today) if today else _dt.date.today()
    return (t - _dt.date.fromisoformat(label_date)).days > months * 30.5
