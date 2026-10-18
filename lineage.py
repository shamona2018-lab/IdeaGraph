"""
lineage.py — which creative operators produce ideas people actually keep.

Why: swarm_ledger.py learns per *agent* from judge scores and 👍/👎. It
does not know where an idea came from (a crossover of two analogy ideas is
credited to "crossover"; an evolved child to its champion's agent), and it
never sees what people do with ideas afterwards. Saving, exporting or
sharing an idea is the clearest signal that it was worth generating.

This module records, per idea:
    operator    the creative move that produced it: a swarm skill id
                ("analogy", "contradiction" for TRIZ, …), "crossover", or
                "mutate:<op>" for an evolution child (novelty_swarm.MUTATIONS)
    parents     the idea keys it was bred or mutated from
    cell        its MAP-Elites cell "<methodology_type>/<novelty_level>"
                (models/archive.py) when the idea carries one
and, per person, what they did with it (save, export, share, keep, or
dismiss). From both it computes a calibration weight per operator that
the selection step can read: 1.0 is average, above 1 means that operator's
ideas are kept more often than the rest.

Credit flows to ancestors: when a child is kept, each parent's operator
gets PARENT_CREDIT of a keep (halved again per generation), so an operator
whose ideas make good parents is not starved by crossover taking the credit.

Weights are smoothed towards 1.0 with a Beta prior (PRIOR_STRENGTH pseudo
ideas at the global keep rate) and clipped to [MIN_WEIGHT, MAX_WEIGHT], so
one save never swings an operator.

Storage: two small tables in the app's SQLite database (db.py migration 14):
idea_lineage and idea_lineage_events. No idea text beyond the title.

Public API:
    operator_of(idea_or_candidate) → str
    idea_key(title, run_id) → str
    record_run(result, run_id, user_id=None) → List[str]   (idea keys, ranked order)
    record_outcome(key, action, user_id=None) → bool
    record_outcome_by_title(title, run_id, action, user_id=None) → bool
    lineage(key, depth=3) → Dict  (the idea and its ancestors)
    calibration(user_id=None) → Dict[operator, Dict]
    operator_weights(user_id=None) → Dict[operator, float]
    selection_bonus(operator, weights, strength=0.1) → float
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence

KEEP_ACTIONS = frozenset({"keep", "save", "export", "share", "upvote"})
DROP_ACTIONS = frozenset({"dismiss", "downvote"})
ACTIONS = KEEP_ACTIONS | DROP_ACTIONS

PARENT_CREDIT = 0.5      # share of a keep that goes to each parent's operator
MAX_DEPTH = 3            # generations of ancestors that get credit
PRIOR_STRENGTH = 5.0     # pseudo ideas at the global keep rate per operator
DROP_PENALTY = 0.5       # a dismissal counts as this many "not kept" ideas on top
MIN_WEIGHT, MAX_WEIGHT = 0.5, 2.0

CROSSOVER = "crossover"
MUTATE_PREFIX = "mutate:"
UNKNOWN = "unknown"

# Classic-pipeline strategy letters that are not swarm skills.
_LETTER_OPERATORS = {"A": "map_elites", "B": "map_elites", "C": "contradiction"}


def known_operators() -> List[str]:
    """Every operator name this module can produce, from the swarm registry."""
    try:
        import novelty_swarm as ns
        ops = list(ns.SKILLS) + [ns.CROSSOVER_SKILL_ID] + [MUTATE_PREFIX + m for m in ns.MUTATIONS]
    except Exception:  # noqa: BLE001
        ops = [CROSSOVER]
    return ops + ["map_elites"]


def _skill_for_letter(letter: str) -> Optional[str]:
    try:
        import novelty_swarm as ns
        for s in ns.SKILLS.values():
            if s.code == letter:
                return s.id
    except Exception:  # noqa: BLE001
        pass
    return _LETTER_OPERATORS.get(letter)


def _as_idea(obj: Any) -> Dict[str, Any]:
    if isinstance(obj, dict):
        return obj.get("idea") if isinstance(obj.get("idea"), dict) else obj
    idea = getattr(obj, "idea", None)
    return idea if isinstance(idea, dict) else {}


def operator_of(obj: Any) -> str:
    """The creative operator behind an idea dict, a swarm candidate, or a
    candidate's to_dict()."""
    idea = _as_idea(obj)
    mut = idea.get("mutation_operator")
    if mut:
        return MUTATE_PREFIX + str(mut)
    skill = getattr(obj, "skill", None) if not isinstance(obj, dict) else obj.get("skill")
    if not skill:
        meta = idea.get("execution_meta") if isinstance(idea.get("execution_meta"), dict) else {}
        skill = (meta.get("swarm") or {}).get("skill") if isinstance(meta.get("swarm"), dict) else None
    if skill:
        return str(skill)
    letter = str(idea.get("source_strategy") or "").strip()
    if letter:
        return _skill_for_letter(letter[:1].upper()) or letter.lower()
    return UNKNOWN


def _parents_of(obj: Any) -> List[str]:
    idea = _as_idea(obj)
    ps = getattr(obj, "parents", None) if not isinstance(obj, dict) else obj.get("parents")
    if not ps:
        meta = idea.get("execution_meta") if isinstance(idea.get("execution_meta"), dict) else {}
        ps = (meta.get("swarm") or {}).get("parents") if isinstance(meta.get("swarm"), dict) else None
    return [str(p) for p in (ps or []) if str(p).strip()]


def _cell_of(idea: Dict[str, Any]) -> str:
    m, n = idea.get("methodology_type"), idea.get("novelty_level")
    return f"{m}/{n}" if m and n else ""


def _norm_title(t: Any) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip().lower()


def idea_key(title: Any, run_id: Any) -> str:
    """Stable key for one idea in one run."""
    raw = f"{run_id or ''}\x1f{_norm_title(title)}"
    return hashlib.sha1(raw.encode("utf-8", "ignore"), usedforsecurity=False).hexdigest()[:20]


# ── Storage ──────────────────────────────────────────────────────────────────

def _db():
    import db
    return db


def ensure_schema() -> None:
    """Create the lineage tables if they are missing (idempotent)."""
    d = _db()
    with d._lock:
        conn = d._get_conn()
        try:
            conn.executescript(d.LINEAGE_SCHEMA)
            conn.commit()
        finally:
            conn.close()


def _candidates(result: Any) -> List[Any]:
    if isinstance(result, dict):
        return list(result.get("candidates") or result.get("ideas") or [])
    if isinstance(result, (list, tuple)):
        return list(result)
    return list(getattr(result, "candidates", None) or [])


def _generation(c: Any, titles: Dict[str, Any], seen: set) -> int:
    """0 for a scout idea, 1 + the deepest parent found in the same run otherwise."""
    ps = _parents_of(c)
    if not ps:
        return 0
    depth = 0
    for p in ps:
        n = _norm_title(p)
        if n in titles and n not in seen:
            depth = max(depth, _generation(titles[n], titles, seen | {n}))
    return depth + 1


def record_run(result: Any, run_id: Any, user_id: Optional[int] = None) -> List[str]:
    """Record every ranked idea of a run (a SwarmResult, its to_dict(), or a
    list of ideas / candidates). Parents are matched by title within the
    run; a parent that did not survive ranking still gets a key, so its
    operator is credited when the child is kept. Returns the idea keys in
    ranked order. Re-recording a run updates rows instead of duplicating."""
    cands = _candidates(result)
    if not cands:
        return []
    ensure_schema()
    run_id = str(run_id or "")
    rows: List[tuple] = []
    keys: List[str] = []
    titles = {_norm_title(_as_idea(c).get("title")): c for c in cands}
    for c in cands:
        idea = _as_idea(c)
        title = str(idea.get("title") or "Untitled")[:300]
        key = idea_key(title, run_id)
        parents = [idea_key(pt, run_id) for pt in _parents_of(c)]
        gen = _generation(c, titles, set())
        rows.append((key, user_id, run_id, title, operator_of(c), json.dumps(parents), gen, _cell_of(idea)))
        keys.append(key)
    d = _db()
    with d._lock:
        conn = d._get_conn()
        try:
            conn.executemany(
                """INSERT INTO idea_lineage (idea_key, user_id, run_id, title, operator, parents, generation, cell)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(idea_key) DO UPDATE SET
                       operator = excluded.operator, parents = excluded.parents,
                       generation = excluded.generation, cell = excluded.cell,
                       user_id = COALESCE(idea_lineage.user_id, excluded.user_id)""",
                rows)
            conn.commit()
        finally:
            conn.close()
    return keys


def record_outcome(key: str, action: str, user_id: Optional[int] = None) -> bool:
    """Record what a person did with an idea. One row per (idea, person,
    action), so saving twice counts once. Unknown actions are ignored."""
    action = str(action or "").strip().lower()
    if action not in ACTIONS or not key:
        return False
    ensure_schema()
    d = _db()
    with d._lock:
        conn = d._get_conn()
        try:
            cur = conn.execute(
                """INSERT OR IGNORE INTO idea_lineage_events (idea_key, user_id, action)
                   VALUES (?, ?, ?)""", (key, int(user_id) if user_id is not None else 0, action))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def record_outcome_by_title(title: Any, run_id: Any, action: str, user_id: Optional[int] = None) -> bool:
    return record_outcome(idea_key(title, run_id), action, user_id)


def _rows(user_id: Optional[int]) -> tuple:
    ensure_schema()
    d = _db()
    with d._lock:
        conn = d._get_conn()
        try:
            if user_id is None:
                ideas = conn.execute("SELECT idea_key, operator, parents FROM idea_lineage").fetchall()
                events = conn.execute("SELECT idea_key, action FROM idea_lineage_events").fetchall()
            else:
                ideas = conn.execute("SELECT idea_key, operator, parents FROM idea_lineage WHERE user_id = ?",
                                     (user_id,)).fetchall()
                events = conn.execute("SELECT idea_key, action FROM idea_lineage_events WHERE user_id = ?",
                                      (user_id,)).fetchall()
            return [dict(r) for r in ideas], [dict(r) for r in events]
        finally:
            conn.close()


def lineage(key: str, depth: int = MAX_DEPTH) -> Dict[str, Any]:
    """The idea with `key` and its ancestors up to `depth` generations:
    {"key", "title", "operator", "cell", "parents": [same shape …]}.
    A parent with no row (not recorded) appears with operator "unknown"."""
    ensure_schema()
    d = _db()
    with d._lock:
        conn = d._get_conn()
        try:
            def _node(k: str, left: int, seen: frozenset) -> Dict[str, Any]:
                r = conn.execute("SELECT title, operator, parents, cell FROM idea_lineage WHERE idea_key = ?",
                                 (k,)).fetchone()
                if r is None:
                    return {"key": k, "title": "", "operator": UNKNOWN, "cell": "", "parents": []}
                ps = json.loads(r["parents"] or "[]")
                return {"key": k, "title": r["title"], "operator": r["operator"], "cell": r["cell"] or "",
                        "parents": [_node(p, left - 1, seen | {k}) for p in ps if p not in seen]
                        if left > 0 else []}
            return _node(key, max(0, int(depth)), frozenset())
        finally:
            conn.close()


# ── Calibration ──────────────────────────────────────────────────────────────

def calibration(user_id: Optional[int] = None, *, prior_strength: float = PRIOR_STRENGTH) -> Dict[str, Dict[str, float]]:
    """Per operator: ideas, kept (incl. credit from kept descendants),
    dropped, smoothed keep rate and weight. user_id=None pools everyone."""
    ideas, events = _rows(user_id)
    op_of = {r["idea_key"]: r["operator"] for r in ideas}
    parents_of = {r["idea_key"]: json.loads(r["parents"] or "[]") for r in ideas}
    stats: Dict[str, Dict[str, float]] = {}
    for r in ideas:
        s = stats.setdefault(r["operator"], {"ideas": 0.0, "kept": 0.0, "dropped": 0.0})
        s["ideas"] += 1

    kept_keys = {e["idea_key"] for e in events if e["action"] in KEEP_ACTIONS}
    dropped_keys = {e["idea_key"] for e in events if e["action"] in DROP_ACTIONS} - kept_keys
    for k in kept_keys:
        if k not in op_of:
            continue
        stats[op_of[k]]["kept"] += 1.0
        # credit ancestors, once per operator per generation
        frontier, credit, seen = list(parents_of.get(k, [])), PARENT_CREDIT, {k}
        for _ in range(MAX_DEPTH):
            if not frontier:
                break
            nxt: List[str] = []
            for p in frontier:
                if p in seen:
                    continue
                seen.add(p)
                op = op_of.get(p)
                if op is not None:
                    stats[op]["kept"] += credit
                nxt.extend(parents_of.get(p, []))
            frontier, credit = nxt, credit / 2
    for k in dropped_keys:
        if k in op_of:
            stats[op_of[k]]["dropped"] += 1.0

    total_ideas = sum(s["ideas"] for s in stats.values())
    total_kept = sum(min(s["kept"], s["ideas"]) for s in stats.values())
    base = (total_kept / total_ideas) if total_ideas else 0.0
    for s in stats.values():
        denom = s["ideas"] + DROP_PENALTY * s["dropped"] + prior_strength
        rate = (s["kept"] + prior_strength * base) / denom if denom else 0.0
        s["rate"] = round(rate, 4)
        s["weight"] = round(min(MAX_WEIGHT, max(MIN_WEIGHT, rate / base)) if base > 0 else 1.0, 4)
    return stats


def operator_weights(user_id: Optional[int] = None, operators: Optional[Iterable[str]] = None) -> Dict[str, float]:
    """Operator → weight (1.0 = average). Operators never seen get 1.0, so a
    new operator is neither punished nor favoured."""
    cal = calibration(user_id)
    out = {op: s["weight"] for op, s in cal.items()}
    for op in (operators or []):
        out.setdefault(op, 1.0)
    return out


def selection_bonus(operator: str, weights: Dict[str, float], strength: float = 0.1) -> float:
    """Additive nudge for a composite score in 0..1: strength × (weight − 1),
    so at the default strength the largest possible nudge is ±0.1."""
    w = float(weights.get(operator, 1.0))
    return round(float(strength) * (w - 1.0), 4)
