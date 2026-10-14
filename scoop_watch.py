"""
scoop_watch.py — tell a researcher when new papers land close to an idea
they saved.

How it works:
  1. watch_idea(user_id, idea) runs a prior-art search now and records
     every candidate it found as the idea's baseline — every identifying
     key (DOI, source:id, arXiv id, normalised title), plus which sources
     answered. Stored as {"v": 2, "keys": [...], "sources": [...]}; old
     watches stored a plain list of keys, which is still read.
  2. check_watch() repeats the search later. Any paper that wasn't in the
     baseline and scores at least ALERT_SIMILARITY against the idea becomes
     an alert ("someone may have scooped this", or "new related support").
     Every paper seen is added to the baseline, so each one alerts once.
     Papers from a source that was down at baseline time join silently.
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
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

import db

# Papers at or above this similarity are "related but distinct" or closer
# in prior_art.VERDICT_BANDS; anything lower is noise for an alert.
ALERT_SIMILARITY = 0.5
CHECK_INTERVAL_HOURS = 24

Search = Callable[..., Any]


def _default_search(idea: Dict[str, Any], topic: str = "") -> Any:
    from prior_art import ALL_SOURCES, generate_prior_art_report
    # top_k is large so every scored candidate comes back: a new paper that
    # ranks below the old top 15 must still be able to alert.
    return generate_prior_art_report(
        idea, topic=topic, sources=ALL_SOURCES, top_k=200, stamp=False,
    )


# Legacy watches stored only the top-15 keys; the first check after the
# upgrade compares only that many hits, as the old code did.
_LEGACY_TOP_K = 15


def _norm_title(t: str) -> str:
    try:
        from prior_art import _norm_title as nt
        return nt(t)
    except Exception:
        return " ".join((t or "").lower().split())


def _hit_key(hit: Any) -> str:
    """Legacy single key (DOI, else source id, else title). Kept so baselines
    stored by older versions still match."""
    doi = (getattr(hit, "doi", "") or "").lower().strip()
    if doi:
        return f"doi:{doi}"
    hid = (getattr(hit, "id", "") or "").strip()
    if hid:
        return f"{getattr(hit, 'source', '')}:{hid}"
    return "title:" + " ".join((getattr(hit, "title", "") or "").lower().split())


def _hit_keys(hit: Any) -> List[str]:
    """Every key a paper can be recognised by (DOI, source:id, arXiv id,
    normalised title) plus the legacy key. Any match means "seen"."""
    try:
        from prior_art import hit_keys
        keys = list(hit_keys(hit))
    except Exception:
        keys = []
    keys.append(_hit_key(hit))
    return list(dict.fromkeys(k for k in keys if k and k != "title:"))


def _load_baseline(raw: Any) -> Tuple[Set[str], Optional[Set[str]]]:
    """(seen keys, sources that have answered). Old watches stored a plain
    list of keys and no source record → sources None (unknown)."""
    if isinstance(raw, dict):
        return (set(raw.get("keys") or []),
                set(raw.get("sources") or []))
    return set(raw or []), None


def _dump_baseline(keys: Set[str], sources: Set[str]) -> Dict[str, Any]:
    return {"v": 2, "keys": sorted(keys), "sources": sorted(sources)}


def _report_keys(report: Any, hits: List[Any]) -> Set[str]:
    """All keys of every candidate the search saw (not just the hits shown)."""
    keys: Set[str] = set()
    for k in (getattr(report, "candidate_index", None) or {}):
        keys.add(k)
    for h in hits:
        keys.update(_hit_keys(h))
    return keys


def _answered(report: Any, hits: List[Any]) -> Set[str]:
    ans = getattr(report, "sources_answered", None)
    if ans is not None:
        return set(ans)
    # Older/fake reports: infer from the hits.
    return {getattr(h, "source", "") for h in hits if getattr(h, "source", "")}


def watch_idea(
    user_id: int, idea: Dict[str, Any], topic: str = "",
    search: Optional[Search] = None,
) -> Dict[str, Any]:
    """Start watching `idea`. Every paper found now (all candidates, every
    identifying key) is the baseline, so only later arrivals alert.
    Returns {"watch_id", "baseline"} (papers recorded) or {"error"} when no
    source answered (a watch with an empty baseline would alert on every
    existing paper)."""
    report = (search or _default_search)(idea, topic=topic)
    hits = list(getattr(report, "hits", []) or [])
    if not hits and getattr(report, "error", None):
        return {"error": f"Couldn't search the literature yet: {report.error}"}
    keys = _report_keys(report, hits)
    n_papers = int(getattr(report, "candidates_seen", 0) or 0) or len(hits)
    watch_id = db.add_scoop_watch(
        user_id, idea.get("title") or "Untitled", json.dumps(idea, default=str),
        topic, _dump_baseline(keys, _answered(report, hits)),
    )
    return {"watch_id": watch_id, "baseline": n_papers}


def check_watch(watch: Dict[str, Any], search: Optional[Search] = None) -> List[Dict[str, Any]]:
    """Search again for one watch; store and return any new alerts.

    A hit is "seen" when any of its keys is in the baseline. A hit that
    only came from a source which had never answered before (it was down
    when the baseline was taken) is that source's back catalogue, so it
    joins the baseline silently instead of alerting."""
    idea = json.loads(watch["idea_json"])
    report = (search or _default_search)(idea, topic=watch.get("topic") or "")
    hits = list(getattr(report, "hits", []) or [])
    seen, known_sources = _load_baseline(watch.get("baseline"))
    legacy = known_sources is None
    answered = _answered(report, hits)
    # Only trust "which sources answered" when the report states it.
    explicit = getattr(report, "sources_answered", None) is not None
    new_sources = answered - known_sources if (explicit and not legacy) else set()
    index = getattr(report, "candidate_index", None) or {}

    alerts: List[Dict[str, Any]] = []
    ranked = sorted(hits, key=lambda h: -float(getattr(h, "similarity", 0.0) or 0.0))
    for rank, hit in enumerate(ranked):
        keys = _hit_keys(hit)
        if any(k in seen for k in keys):
            seen.update(keys)
            continue
        seen.update(keys)
        if legacy and rank >= _LEGACY_TOP_K:
            continue  # old baseline never stored these ranks
        if new_sources:
            from_srcs = {getattr(hit, "source", "")}
            for k in keys:
                from_srcs.update(index.get(k, []))
            from_srcs.discard("")
            if from_srcs and from_srcs <= new_sources:
                continue  # back catalogue of a source that was down before
        sim = float(getattr(hit, "similarity", 0.0) or 0.0)
        if sim < ALERT_SIMILARITY:
            continue
        paper = hit.to_dict() if hasattr(hit, "to_dict") else dict(hit)
        alert_id = db.add_scoop_alert(watch["id"], watch["user_id"], paper, sim)
        alerts.append({"id": alert_id, "similarity": sim, "paper": paper})
    seen.update(_report_keys(report, hits))
    # A search where every source failed changes nothing and isn't a check.
    if hits or not getattr(report, "error", None):
        sources = (known_sources or set()) | answered
        db.update_scoop_watch(watch["id"], _dump_baseline(seen, sources))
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
