"""
scoop_watch.py — tell a researcher when new papers land close to an idea
they saved.

How it works:
  1. watch_idea(user_id, idea) runs a prior-art search now and records
     every paper it found as the idea's baseline.
  2. check_watch() repeats the search later. Any paper that wasn't in the
     baseline and scores at least ALERT_SIMILARITY against the idea becomes
     an alert ("someone may have scooped this", or "new related support").
     Every paper seen is added to the baseline, so each one alerts once.
  3. run_all() checks every active watch. Run it daily from cron:
        python scoop_watch.py            # checks watches due now
        python scoop_watch.py --all      # ignores the check interval

Searches use prior_art.py (arXiv, Semantic Scholar, OpenAlex). None of
them needs a key, and no LLM is called.

Public API:
    ALERT_SIMILARITY, CHECK_INTERVAL_HOURS
    watch_idea(user_id, idea, topic="", search=None)  → dict
    check_watch(watch, search=None)                   → list[alert dict]
    run_all(force=False, search=None, limit=200)      → dict summary
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Callable, Dict, List, Optional

import db

# Papers at or above this similarity are "related but distinct" or closer
# in prior_art.VERDICT_BANDS; anything lower is noise for an alert.
ALERT_SIMILARITY = 0.5
CHECK_INTERVAL_HOURS = 24

Search = Callable[..., Any]


def _default_search(idea: Dict[str, Any], topic: str = "") -> Any:
    from prior_art import ALL_SOURCES, generate_prior_art_report
    return generate_prior_art_report(
        idea, topic=topic, sources=ALL_SOURCES, top_k=15, stamp=False,
    )


def _hit_key(hit: Any) -> str:
    """Stable id for a paper across searches: DOI, else source id, else title."""
    doi = (getattr(hit, "doi", "") or "").lower().strip()
    if doi:
        return f"doi:{doi}"
    hid = (getattr(hit, "id", "") or "").strip()
    if hid:
        return f"{getattr(hit, 'source', '')}:{hid}"
    return "title:" + " ".join((getattr(hit, "title", "") or "").lower().split())


def watch_idea(
    user_id: int, idea: Dict[str, Any], topic: str = "",
    search: Optional[Search] = None,
) -> Dict[str, Any]:
    """Start watching `idea`. The papers found now are the baseline, so
    only later arrivals alert. Returns {"watch_id", "baseline"} or
    {"error"} when no source answered (a watch with an empty baseline
    would alert on every existing paper)."""
    report = (search or _default_search)(idea, topic=topic)
    hits = list(getattr(report, "hits", []) or [])
    if not hits and getattr(report, "error", None):
        return {"error": f"Couldn't search the literature yet: {report.error}"}
    baseline = sorted({_hit_key(h) for h in hits})
    watch_id = db.add_scoop_watch(
        user_id, idea.get("title") or "Untitled", json.dumps(idea, default=str),
        topic, baseline,
    )
    return {"watch_id": watch_id, "baseline": len(baseline)}


def check_watch(watch: Dict[str, Any], search: Optional[Search] = None) -> List[Dict[str, Any]]:
    """Search again for one watch; store and return any new alerts."""
    idea = json.loads(watch["idea_json"])
    report = (search or _default_search)(idea, topic=watch.get("topic") or "")
    hits = list(getattr(report, "hits", []) or [])
    seen = set(watch.get("baseline") or [])
    alerts: List[Dict[str, Any]] = []
    for hit in hits:
        key = _hit_key(hit)
        if key in seen:
            continue
        seen.add(key)
        sim = float(getattr(hit, "similarity", 0.0) or 0.0)
        if sim < ALERT_SIMILARITY:
            continue
        paper = hit.to_dict() if hasattr(hit, "to_dict") else dict(hit)
        alert_id = db.add_scoop_alert(watch["id"], watch["user_id"], paper, sim)
        alerts.append({"id": alert_id, "similarity": sim, "paper": paper})
    # A search where every source failed changes nothing and isn't a check.
    if hits or not getattr(report, "error", None):
        db.update_scoop_watch(watch["id"], sorted(seen))
    return alerts


def run_all(
    force: bool = False, search: Optional[Search] = None, limit: int = 200,
) -> Dict[str, Any]:
    """Check every active watch that is due (or all of them with force)."""
    hours = 0 if force else CHECK_INTERVAL_HOURS
    watches = db.due_scoop_watches(hours, limit=limit)
    summary = {"checked": 0, "alerts": 0, "errors": 0}
    for w in watches:
        try:
            summary["alerts"] += len(check_watch(w, search=search))
            summary["checked"] += 1
        except Exception as e:  # one bad watch mustn't stop the rest
            summary["errors"] += 1
            print(f"scoop watch {w.get('id')}: {type(e).__name__}: {e}", file=sys.stderr)
    return summary


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--all", action="store_true", help="check every watch now")
    args = ap.parse_args(argv)
    db.init_db()
    s = run_all(force=args.all)
    print(f"checked {s['checked']} watch(es), {s['alerts']} new alert(s), {s['errors']} error(s)")
    return 1 if s["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
