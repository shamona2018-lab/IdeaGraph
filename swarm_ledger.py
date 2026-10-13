"""
swarm_ledger.py — the swarm's memory of which agents actually deliver.

Inside one run the swarm already re-allocates effort from round 2 onwards
(novelty_swarm.allocate). Between runs it forgot everything: the twelfth
run started exactly like the first. The ledger keeps a small per-agent
track record across runs and uses it to split the *round-1* budget, so the
swarm gets better at spending its calls the more it is used.

What is stored, per skill id (no idea text, no user data):
    runs          runs the agent took part in
    ideas         ideas it produced in total
    top           runs in which at least one of its ideas landed in the top N
    score_ema     exponential moving average of its mean composite
    t_games       tournament games played (pairwise novelty matches)
    t_points      tournament points (win 1, draw 0.5)
    up / down     👍 / 👎 votes people gave this agent's ideas

How it is used:
    prior_scores(ledger, skills)  → a 0..1 track-record score per skill:
        mostly score_ema, plus a bonus for how often it reaches the top N
        and for its tournament record. Skills with fewer than MIN_RUNS runs
        get the mean of the others, so a new agent is neither punished nor
        favoured before it has a record.
    allocation(...)  → round-1 counts via novelty_swarm.allocate, which
        keeps a floor of one idea per agent: an agent is demoted, never
        silenced, so it can earn its budget back.

The total number of ideas (and so the cost) never changes; only the split.

Public API:
    default_path(demo=False) → str
    load(path) → Dict[skill, Dict]
    record(path, result_dict, top_n=TOP_N) → Dict (the updated ledger)
    prior_scores(ledger, skills) → Dict[skill, float]
    leaderboard(ledger) → List[Dict] sorted best first
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from typing import Any, Dict, List, Optional

MIN_RUNS = 3          # runs before an agent's record moves its budget
TOP_N = 5             # "made the top" means ranked within the first TOP_N
EMA_ALPHA = 0.3       # weight of the newest run in score_ema
TOP_WEIGHT = 0.15     # bonus per unit top-rate
TOURNAMENT_WEIGHT = 0.10
VOTE_WEIGHT = 0.15    # people's votes: (up - down) / (up + down + 2), so one vote moves little

_lock = threading.Lock()


def default_path(demo: bool = False) -> str:
    """Ledger file. Demo runs keep their own ledger so placeholder ideas
    never steer real runs."""
    env = os.environ.get("IDEAGRAPH_SWARM_LEDGER_DEMO" if demo else "IDEAGRAPH_SWARM_LEDGER")
    if env:
        return env
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, "data", "swarm_ledger_demo.json" if demo else "swarm_ledger.json")


def load(path: Optional[str]) -> Dict[str, Dict[str, float]]:
    if not path or not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            obj = json.load(fh)
    except Exception:
        return {}
    skills = obj.get("skills") if isinstance(obj, dict) else None
    return {k: dict(v) for k, v in (skills or {}).items() if isinstance(v, dict)}


def _write(path: str, ledger: Dict[str, Dict[str, float]]) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".ledger-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "skills": ledger}, fh, indent=1, sort_keys=True)
        os.replace(tmp, path)       # atomic: a crash never leaves half a file
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def record(path: Optional[str], result: Dict[str, Any], top_n: int = TOP_N) -> Dict[str, Dict[str, float]]:
    """Fold one finished run (SwarmResult.to_dict()) into the ledger and
    save it. A run with no ranked ideas is not recorded: an outage says
    nothing about which agent is good."""
    cands = result.get("candidates") or []
    if not path or not cands:
        return load(path)
    stats = result.get("skill_stats") or {}
    top_counts: Dict[str, int] = {}
    for c in cands[:max(1, int(top_n))]:
        s = c.get("skill") or ""
        top_counts[s] = top_counts.get(s, 0) + 1
    with _lock:
        ledger = load(path)
        for sid, st in stats.items():
            if (st or {}).get("error") and not st.get("produced"):
                continue                        # failed outright: no signal
            row = ledger.setdefault(sid, {"runs": 0, "ideas": 0, "top": 0, "score_ema": 0.0,
                                          "t_games": 0, "t_points": 0.0})
            mean = float(st.get("mean_composite") or 0.0)
            row["score_ema"] = round(mean if row["runs"] == 0
                                     else (1 - EMA_ALPHA) * row["score_ema"] + EMA_ALPHA * mean, 4)
            row["runs"] += 1
            row["ideas"] += int(st.get("produced") or 0)
            row["top"] += 1 if top_counts.get(sid) else 0     # runs that reached the top N
        for c in cands:
            t = c.get("tournament") or {}
            if not t.get("games"):
                continue
            row = ledger.get(c.get("skill") or "")
            if row is None:
                continue
            row["t_games"] = row.get("t_games", 0) + int(t["games"])
            row["t_points"] = round(row.get("t_points", 0.0) + float(t.get("wins", 0))
                                    + 0.5 * float(t.get("draws", 0)), 2)
        _write(path, ledger)
    return ledger


def record_vote(path: Optional[str], skill: str, useful: bool) -> Dict[str, Dict[str, float]]:
    """Add one 👍 (useful=True) or 👎 to an agent's record and save it."""
    if not path or not skill:
        return load(path)
    with _lock:
        ledger = load(path)
        row = ledger.setdefault(skill, {"runs": 0, "ideas": 0, "top": 0, "score_ema": 0.0,
                                        "t_games": 0, "t_points": 0.0})
        key = "up" if useful else "down"
        row[key] = int(row.get(key) or 0) + 1
        _write(path, ledger)
    return ledger


def _vote_term(row: Dict[str, float]) -> float:
    up, down = int(row.get("up") or 0), int(row.get("down") or 0)
    return (up - down) / float(up + down + 2)


def _raw_score(row: Dict[str, float]) -> float:
    runs = max(1, int(row.get("runs") or 0))
    top_rate = min(1.0, float(row.get("top") or 0) / runs)
    s = float(row.get("score_ema") or 0.0) + TOP_WEIGHT * top_rate
    games = int(row.get("t_games") or 0)
    if games:
        s += TOURNAMENT_WEIGHT * (float(row.get("t_points") or 0.0) / games - 0.5)
    s += VOTE_WEIGHT * _vote_term(row)
    return max(0.0, min(1.0, s))


def prior_scores(ledger: Dict[str, Dict[str, float]], skills: List[str]) -> Dict[str, float]:
    """Track-record score per skill. Empty when no skill has MIN_RUNS yet."""
    known = {s: _raw_score(ledger[s]) for s in skills
             if s in ledger and int(ledger[s].get("runs") or 0) >= MIN_RUNS}
    if not known:
        return {}
    neutral = sum(known.values()) / len(known)
    return {s: round(known.get(s, neutral), 4) for s in skills}


def leaderboard(ledger: Dict[str, Dict[str, float]]) -> List[Dict[str, Any]]:
    rows = []
    for sid, row in ledger.items():
        runs = int(row.get("runs") or 0)
        games = int(row.get("t_games") or 0)
        rows.append({
            "skill": sid, "runs": runs, "ideas": int(row.get("ideas") or 0),
            "top_rate": round(float(row.get("top") or 0) / runs, 2) if runs else 0.0,
            "score": round(float(row.get("score_ema") or 0.0), 3),
            "tournament": round(float(row.get("t_points") or 0.0) / games, 2) if games else None,
            "votes": f"{int(row.get('up') or 0)}👍 {int(row.get('down') or 0)}👎",
            "track_record": round(_raw_score(row), 3),
            "learning": runs >= MIN_RUNS,
        })
    rows.sort(key=lambda r: r["track_record"], reverse=True)
    return rows
