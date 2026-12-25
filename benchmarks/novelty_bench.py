"""
benchmarks/novelty_bench.py — measure the Novelty Swarm and compare it with
any other idea generator (Manus, Kimi, ChatGPT, a colleague) on equal terms.

Why this exists: "as good as Manus / Kimi" is a claim, and a claim needs a
protocol anyone can re-run. This module scores *sets of ideas* with the
same transparent, LLM-free metrics regardless of where they came from, so
the comparison is apples to apples. The metrics are deliberately simple
and inspectable; they measure breadth, distinctness and write-up quality,
not whether an idea will win a grant.

Metrics per idea set (all in 0..1 unless noted)
  n              number of ideas
  distinct       share of ideas that survive near-duplicate folding
                 (lexical cosine ≥ 0.80 to an earlier idea = duplicate)
  diversity      mean pairwise lexical distance (1 − cosine), higher = broader
  completeness   share of ideas carrying title, hypothesis, method, motivation,
                 expected outcome and risks — i.e. ready to act on
  quality        mean heuristic judge composite (novelty_swarm.heuristic_judge)
  best           best heuristic judge composite
  prior_art      optional: mean prior-art novelty (1 − max similarity to the
                 nearest published work) when run with --prior-art and network
  score          0.25·distinct + 0.25·diversity + 0.25·completeness + 0.25·quality
  falsifiable    share of ideas that state what result would refute them (an
                 explicit falsification criterion, or a hypothesis/outcome with
                 a number to hit) — reported, not part of score
  baseline       share of ideas that name a baseline to beat — reported only

Arms (--arms): compare swarm configurations on the same topics.
  v1        the swarm as first shipped: 12 agents, judge, dedupe, cross-breeds
  v2        v1 + strategist angles, novelty review and revision of the
            top 3, diversity-aware order (Balanced as of PR #2)
  v3        Balanced as of PR #16: v2 + obvious-idea fence, top-4
            head-to-head tournament, one generation of evolution for the
            winner, offline nearest-paper evidence
  v4        round two: v3 without evolution, plus the literature scout and
            the grounding gate (named baseline, impact mechanism, refutation
            test on the top 10; failures pruned); fence weight halved
  balanced  whatever the Balanced preset is now
  deep      the Deep preset
  agents    novelty_agents.py: nine named agents with skill files (Explorer,
            Gap Miner, Analogist, Contrarian, Novelty / Feasibility judges,
            UX Critic, Synthesizer, Method Designer), a 4-seat judge panel
            that rewards surprise, a 7x3 MAP-Elites map, losers kept as seeds
  agents2   the same with two rounds (round 2 revives round 1's losers and
            aims the Explorer at empty map cells)
  arena     arena.py: 1000 agents (field x creative move x goal) in panels,
            dedupe, a batch screening judge, 32 ideas from different fields
            in 5 Swiss rounds of order-balanced duels; top 12 kept
  arena250  the same with 250 agents and a 16-idea arena (cheaper)
  baseline  one agent asked for the same number of ideas

LLM judges (--pairwise A B, needs a real provider key). The 2026-10-17 run
showed a pick-the-winner judge prefers whichever set it reads second (9 of 10
calls), so the judges are built to cancel or avoid order effects:
  per-idea     each of the top 8 ideas of each set is rated alone (1-10 for
               novelty, testability, impact). No order exists. Primary measure.
  side-by-side the judge scores both sets in one call, in both orders; each
               set's score is its mean over the two orders, so a fixed
               position preference adds the same amount to both and cancels.
               The leftover "position effect" is reported.
  whole-set    each set rated alone, as in the first run.
--reuse DIR reuses idea sets already saved in DIR (only new arms are paid for).

Protocol for a head-to-head
  1. Pick topics. Run the swarm:   python -m benchmarks.novelty_bench --topics "T1" "T2"
     (add --demo to use the built-in stand-in model when no key is set)
  2. Give the *same* topic to the other tool with this prompt:
        "Give me 12 novel research ideas on <topic>. Return JSON: a list of
         objects with title, motivation, hypothesis, method, expected_outcome,
         risk_assessment."
     Save its answer as JSON ({"topic": "...", "ideas": [...]}, or a bare
     list; strings are accepted and treated as titles).
  3. Compare:  python -m benchmarks.novelty_bench --compare swarm=results/x.json manus=manus.json kimi=kimi.json
  4. The Markdown table is written to benchmarks/results/ and printed.

Public API
  score_idea_set(ideas, topic="", prior_art=False) → dict
  run_swarm_bench(topics, preset="balanced", client=_AUTOLOAD, baseline=True) → list[dict]
  load_idea_set(path) → (topic, ideas)
  compare({name: ideas}, topic="") → list[dict]
  to_markdown(rows) → str
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from itertools import combinations
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelty_swarm import (  # noqa: E402
    SKILLS, SwarmConfig, _AUTOLOAD, heuristic_judge, composite_score, run_swarm,
)
from prior_art import _idea_text, _tf_vector, cosine  # noqa: E402

REQUIRED_FIELDS = ("title", "hypothesis", "method", "motivation", "expected_outcome", "risk_assessment")
DUP_THRESHOLD = 0.80
RESULTS_DIR = Path(__file__).resolve().parent / "results"


# ── Scoring ──────────────────────────────────────────────────────────────────

def _coerce(idea: Any) -> Dict[str, Any]:
    if isinstance(idea, dict):
        return idea
    s = str(idea or "").strip()
    return {"title": s[:120], "method": s}


def _judge_composite(idea: Dict[str, Any]) -> float:
    axes = heuristic_judge(idea)
    quality = sum(axes.get(k, 0.0) for k in ("feasibility", "impact", "clarity", "rigor")) / 4.0
    return composite_score({"quality": quality, "originality": axes.get("novelty", 0.5)})


_NUM_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:%|pp|points?|x|×)?")


def _is_falsifiable(idea: Dict[str, Any]) -> bool:
    if str(idea.get("falsification_criterion") or "").strip():
        return True
    text = f"{idea.get('hypothesis', '')} {idea.get('expected_outcome', '')}".lower()
    return bool(_NUM_RE.search(text)) and any(
        w in text for w in ("at least", "more than", "less than", "fewer", "reduce", "improve",
                            "increase", "decrease", "outperform", "within", "margin", "refute", "fail"))


def _names_baseline(idea: Dict[str, Any]) -> bool:
    if str(idea.get("baseline_to_beat") or "").strip():
        return True
    return "baseline" in _idea_text(idea).lower()


def score_idea_set(ideas: Iterable[Any], topic: str = "", prior_art: bool = False) -> Dict[str, Any]:
    items = [_coerce(i) for i in ideas]
    n = len(items)
    if n == 0:
        return {"n": 0, "distinct": 0.0, "diversity": 0.0, "completeness": 0.0,
                "quality": 0.0, "best": 0.0, "score": 0.0}
    vecs = [_tf_vector(_idea_text(i)) for i in items]

    def _sim(a: int, b: int) -> float:
        # Two content-free ideas (e.g. "a") are identical, not infinitely diverse.
        if not vecs[a] or not vecs[b]:
            return 1.0 if (not vecs[a] and not vecs[b]) else 0.0
        return cosine(vecs[a], vecs[b])

    kept: List[int] = []
    for i in range(n):
        if all(_sim(i, j) < DUP_THRESHOLD for j in kept):
            kept.append(i)
    distinct = len(kept) / n
    pairs = list(combinations(range(n), 2))
    diversity = (sum(1.0 - _sim(a, b) for a, b in pairs) / len(pairs)) if pairs else 1.0
    completeness = sum(all(str(i.get(f) or "").strip() for f in REQUIRED_FIELDS) for i in items) / n
    comps = [_judge_composite(i) for i in items]
    out: Dict[str, Any] = {
        "n": n, "distinct": round(distinct, 3), "diversity": round(diversity, 3),
        "completeness": round(completeness, 3), "quality": round(sum(comps) / n, 3),
        "best": round(max(comps), 3),
        "falsifiable": round(sum(_is_falsifiable(i) for i in items) / n, 3),
        "baseline": round(sum(_names_baseline(i) for i in items) / n, 3),
    }
    if prior_art:
        try:
            from prior_art import generate_prior_art_report
            novs = []
            for i in items:
                rep = generate_prior_art_report(i, topic=topic, top_k=3, stamp=False)
                if rep.hits:
                    novs.append(1.0 - max(h.similarity for h in rep.hits))
            if novs:
                out["prior_art"] = round(sum(novs) / len(novs), 3)
        except Exception as e:  # noqa: BLE001 — network optional
            out["prior_art_error"] = f"{type(e).__name__}: {str(e)[:80]}"
    out["score"] = round(0.25 * (distinct + diversity + completeness + out["quality"]), 3)
    return out


# ── Running the swarm ────────────────────────────────────────────────────────

def _preset_config(preset: str) -> SwarmConfig:
    from novelty_swarm_ui import config_for
    return config_for(preset)


def run_swarm_bench(topics: List[str], preset: str = "balanced", client: Any = _AUTOLOAD,
                    baseline: bool = True, prior_art: bool = False,
                    save_dir: Optional[Path] = RESULTS_DIR) -> List[Dict[str, Any]]:
    """Run the swarm on each topic and score it. With baseline=True also run
    one single skill agent (analogy) asked for the same number of ideas, so the
    table shows what the swarm adds over a plain 'generate N ideas' call."""
    rows: List[Dict[str, Any]] = []
    cfg = _preset_config(preset)
    for topic in topics:
        res = run_swarm(topic, cfg, claude_client=client)
        ideas = [c.idea for c in res.candidates]
        row = {"set": "swarm", "topic": topic, **score_idea_set(ideas, topic, prior_art),
               "agents_ok": sum(1 for s, v in res.skill_stats.items() if not v.error and s in SKILLS),
               "llm_calls": res.llm_calls, "elapsed_s": round(res.elapsed_s, 1)}
        rows.append(row)
        if save_dir:
            save_dir.mkdir(parents=True, exist_ok=True)
            p = save_dir / f"swarm_{_slug(topic)}_{int(time.time())}.json"
            p.write_text(json.dumps({"topic": topic, "ideas": ideas, "config": cfg.to_dict()},
                                    ensure_ascii=False, indent=2))
            row["file"] = str(p)
        if baseline:
            n_total = max(1, len(cfg.skills) * cfg.n_per_skill)
            t0 = time.time()
            base_cfg = SwarmConfig(skills=("analogy",), n_per_skill=min(n_total, 12), rounds=1,
                                   judge=False, critic=False, prior_art=False, crossover_pairs=0,
                                   dedupe_threshold=1.01)
            try:
                bres = run_swarm(topic, base_cfg, claude_client=client)
                bideas = [c.idea for c in bres.candidates]
                rows.append({"set": "single-agent baseline", "topic": topic,
                             **score_idea_set(bideas, topic, prior_art),
                             "agents_ok": 1, "llm_calls": bres.llm_calls,
                             "elapsed_s": round(time.time() - t0, 1)})
            except Exception as e:  # noqa: BLE001
                rows.append({"set": "single-agent baseline", "topic": topic, "error": str(e)[:120]})
    return rows


def _spend(client: Any) -> Optional[Tuple[float, int]]:
    """(USD, tokens) the client has spent so far, when it keeps a tally."""
    t = getattr(client, "usage_totals", None)
    if not isinstance(t, dict):
        return None
    return float(t.get("cost_usd", 0.0)), int(t.get("input_tokens", 0)) + int(t.get("output_tokens", 0))


from novelty_swarm import DEFAULT_WEIGHTS  # noqa: E402

V4_WEIGHTS = dict(DEFAULT_WEIGHTS, beyond_obvious=0.10)


def arm_config(arm: str) -> SwarmConfig:
    """Swarm configuration for a named benchmark arm."""
    if arm == "v1":
        # The swarm as first shipped, before strategist / review / MMR.
        return SwarmConfig(n_per_skill=2, rounds=1, judge=True, critic=False, prior_art=False,
                           crossover_pairs=2)
    if arm == "v2":
        # Balanced as of PR #2: strategist, review + revision of the top 3,
        # diversity order. Pinned so later presets don't silently change it.
        return SwarmConfig(n_per_skill=2, rounds=1, judge=True, critic=False, prior_art=False,
                           crossover_pairs=2, plan=True, review_top_k=3, revise=True,
                           diversity_lambda=0.75)
    if arm == "v2ops":
        # v2 plus the two opt-in operators from Phase 2 (SCAMPER, option
        # matrix): tests whether new creative moves widen the idea map.
        cfg = arm_config("v2")
        from novelty_swarm import DEFAULT_SKILLS, OPT_IN_SKILLS
        cfg.skills = tuple(DEFAULT_SKILLS) + tuple(OPT_IN_SKILLS)
        return cfg
    if arm == "v2p":
        # Round five: v2 with the quality bar in the scout, strategist and
        # reviser prompts (SwarmConfig.quality_bar). Same agents, same stages.
        cfg = arm_config("v2")
        cfg.quality_bar = True
        return cfg
    if arm.startswith("v2+"):
        # v2 plus one named operator, so each creative move can be scored on its own.
        from novelty_swarm import DEFAULT_SKILLS
        extra = arm[3:]
        if extra not in SKILLS:
            raise ValueError(f"unknown operator {extra!r} in arm {arm!r}")
        cfg = arm_config("v2")
        cfg.skills = tuple(DEFAULT_SKILLS) + ((extra,) if extra not in DEFAULT_SKILLS else ())
        return cfg
    if arm == "v3":
        # Balanced as of PR #16: v2 + obvious-idea fence, top-4 tournament, one
        # generation of evolution and offline nearest-paper evidence. Pinned.
        return SwarmConfig(n_per_skill=2, rounds=1, judge=True, critic=False, prior_art=False,
                           crossover_pairs=2, plan=True, review_top_k=3, revise=True,
                           diversity_lambda=0.75, fence=True, tournament_top_k=4,
                           evolve_generations=1, evidence=True)
    if arm == "v4":
        # Round two: v3 without evolution, plus the literature scout and the
        # grounding gate (named baseline, impact mechanism, refutation test on
        # the top 10; failures pruned), with the fence's weight halved.
        return SwarmConfig(n_per_skill=2, rounds=1, judge=True, critic=False, prior_art=False,
                           crossover_pairs=2, plan=True, review_top_k=3, revise=True,
                           diversity_lambda=0.75, fence=True, tournament_top_k=4,
                           evolve_generations=0, evidence=True, literature=True, ground_top_k=10,
                           weights=dict(V4_WEIGHTS))
    if arm == "balanced":
        cfg = _preset_config("balanced")
        cfg.ledger_path = None
        return cfg
    if arm == "balanced_r9":
        # Balanced as of round nine: one search per labelled idea, no sharpening.
        cfg = _preset_config("balanced")
        cfg.ledger_path = None
        cfg.novelty_queries = 1
        cfg.sharpen_top_k = 0
        return cfg
    if arm == "deep":
        return _preset_config("deep")
    raise ValueError(f"unknown arm {arm!r}; choose from {', '.join(ARMS)}")


AGENT_ARMS = ("agents", "agents2")
ARENA_ARMS = ("arena", "arena_plain", "arena250")
ARMS = ("v1", "v2", "v2ops", "v2p", "v3", "v4", "balanced", "balanced_r9", "deep", "baseline") + AGENT_ARMS + ARENA_ARMS


def arena_config(arm: str) -> Any:
    """arena.py configuration for a named arm: 12 ideas kept, like v2."""
    from arena import PLAIN, ArenaConfig
    if arm == "arena":
        return ArenaConfig(n_agents=1000, keep=12, final_k=8, cost_cap_usd=8.0)
    if arm == "arena_plain":            # round seven: no clones, no jury, one search
        return ArenaConfig(n_agents=1000, keep=12, final_k=8, cost_cap_usd=8.0, **PLAIN)
    if arm == "arena250":
        return ArenaConfig(n_agents=250, keep=12, final_k=8, arena_size=16, swiss_rounds=4,
                           cost_cap_usd=4.0)
    raise ValueError(f"unknown arena arm {arm!r}")


def agents_config(arm: str) -> Any:
    """novelty_agents configuration for a named arm. About 12 ideas, like v2."""
    from novelty_agents import AgentsConfig
    if arm == "agents":
        return AgentsConfig(rounds=1)
    if arm == "agents2":
        return AgentsConfig(rounds=2)
    raise ValueError(f"unknown agents arm {arm!r}")


def _agents_ok(skill_stats: Dict[str, Any]) -> int:
    """Agents that ran without an error (swarm skills or named agents)."""
    from novelty_agents import AGENT_ORDER
    ok = 0
    for k, v in (skill_stats or {}).items():
        err = v.get("error") if isinstance(v, dict) else getattr(v, "error", None)
        if not err and (k in SKILLS or k in AGENT_ORDER):
            ok += 1
    return ok


def run_arms(topics: List[str], arms: List[str], client: Any = _AUTOLOAD,
             prior_art: bool = False, save_dir: Optional[Path] = RESULTS_DIR,
             reuse: Optional[Dict[str, Dict[str, Dict[str, Any]]]] = None,
             ) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, List[Dict[str, Any]]]]]:
    """Run every arm on every topic. Returns (rows, {topic: {arm: ideas}}).
    reuse ({topic: {arm: saved file dict}}, see load_arm_files) supplies sets
    that were already generated, so a rerun only pays for the new arms."""
    rows: List[Dict[str, Any]] = []
    sets: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
    reuse = reuse or {}
    n_target = 12
    from novelty_swarm import _resolve_client
    client = _resolve_client(client)
    for topic in topics:
        sets[topic] = {}
        for arm in arms:
            saved = reuse.get(topic, {}).get(arm)
            if saved:
                ideas = list(saved.get("ideas") or [])
                sets[topic][arm] = ideas
                st = saved.get("skill_stats") or {}
                rows.append({"set": arm, "topic": topic, **score_idea_set(ideas, topic, prior_art),
                             "agents_ok": _agents_ok(st),
                             "llm_calls": saved.get("llm_calls"), "cost_usd": saved.get("cost_usd"),
                             "elapsed_s": saved.get("elapsed_s", ""), "file": saved.get("_path", ""),
                             "reused": True})
                continue
            t0 = time.time()
            spent0 = _spend(client)
            try:
                if arm == "baseline":
                    cfg = SwarmConfig(skills=("analogy",), n_per_skill=n_target, rounds=1, judge=False,
                                      critic=False, prior_art=False, crossover_pairs=0,
                                      dedupe_threshold=1.01)
                elif arm in AGENT_ARMS:
                    from novelty_agents import run_novelty_agents
                    cfg = agents_config(arm)
                elif arm in ARENA_ARMS:
                    cfg = arena_config(arm)
                else:
                    cfg = arm_config(arm)
                if arm in AGENT_ARMS:
                    res = run_novelty_agents(topic, cfg, claude_client=client)
                elif arm in ARENA_ARMS:
                    from arena import run_arena
                    res = run_arena(topic, cfg, claude_client=client)
                else:
                    res = run_swarm(topic, cfg, claude_client=client)
            except Exception as e:  # noqa: BLE001
                rows.append({"set": arm, "topic": topic, "error": str(e)[:120]})
                continue
            ideas = [c.idea for c in res.candidates]
            if arm in ARENA_ARMS:
                ideas = ideas[:n_target]
                for c, i in zip(res.candidates, ideas):     # cards the judge and map read
                    i.setdefault("novelty_label", ((c.novelty or {}).get("label") or "unchecked").title())
                    if c.routes:
                        i.setdefault("method_routes", list(c.routes))
            sets[topic][arm] = ideas
            row = {"set": arm, "topic": topic, **score_idea_set(ideas, topic, prior_art),
                   "agents_ok": _agents_ok(res.skill_stats),
                   "llm_calls": res.llm_calls, "elapsed_s": round(time.time() - t0, 1)}
            # Idea-map coverage (7 x 3 grid) and card fields, for every arm.
            labels = [str(i.get("novelty_label") or "Unchecked") for i in ideas]
            try:
                from benchmarks.engine_baseline import grid_coverage
                row["map_coverage"] = round(grid_coverage(ideas), 4)
            except Exception:  # noqa: BLE001
                row["map_coverage"] = float(getattr(res, "map", {}).get("coverage", 0.0))
            row["verified_new"] = round(labels.count("New") / len(labels), 3) if labels else 0.0
            row["with_routes"] = sum(1 for i in ideas if i.get("method_routes"))
            if arm not in AGENT_ARMS + ARENA_ARMS:
                ops = {}
                for c in res.candidates:
                    ops[c.skill] = ops.get(c.skill, 0) + 1
                row["operators_kept"] = len(ops)
            spent1 = _spend(client)
            if spent0 is not None and spent1 is not None:
                row["cost_usd"] = round(spent1[0] - spent0[0], 3)
                row["tokens_k"] = round((spent1[1] - spent0[1]) / 1000, 1)
            rows.append(row)
            if save_dir:
                save_dir.mkdir(parents=True, exist_ok=True)
                p = save_dir / f"{arm}_{_slug(topic)}_{int(time.time())}.json"
                d = res.to_dict()
                p.write_text(json.dumps({"topic": topic, "arm": arm, "ideas": ideas,
                                         "config": cfg.to_dict(), "llm_calls": res.llm_calls,
                                         "cost_usd": row.get("cost_usd"), "elapsed_s": row.get("elapsed_s"),
                                         "pruned": [c.title for c in res.pruned],
                                         "literature": res.literature,
                                         "skill_stats": d.get("skill_stats"),
                                         "events": d.get("events")},
                                        ensure_ascii=False, indent=2, default=str))
                row["file"] = str(p)
    return rows, sets


_PAIRWISE_SYSTEM = (
    "You compare two sets of research ideas on the same topic, as a senior "
    "researcher choosing which set to hand a new PhD student. Score each set 1-10 "
    "for how genuinely novel its best ideas are (not the obvious next paper), 1-10 "
    "for how specific and testable they are, and 1-10 for likely impact if they work. "
    "Judge the content only: ignore length, formatting and which set is listed first. "
    "Return ONLY JSON: "
    '{"set1": {"novelty": n, "testability": n, "impact": n}, '
    '"set2": {"novelty": n, "testability": n, "impact": n}, "reason": "<one sentence>"}'
)
AXES = ("novelty", "testability", "impact")
TIE_MARGIN = 0.5           # mean-score gap (1-10 scale) below which a topic is a tie


def _set_block(ideas: List[Any], k: int = 8) -> str:
    out = []
    for j, i in enumerate([_coerce(x) for x in ideas][:k], 1):
        out.append(f"{j}. {i.get('title', '')}\n   Hypothesis: {str(i.get('hypothesis', ''))[:300]}"
                   f"\n   Method: {str(i.get('method', ''))[:300]}")
    return "\n".join(out) or "(empty)"


def _axis_scores(obj: Any) -> Optional[Dict[str, float]]:
    if not isinstance(obj, dict):
        return None
    out: Dict[str, float] = {}
    for k in AXES:
        try:
            out[k] = max(1.0, min(10.0, float(obj[k])))
        except (KeyError, TypeError, ValueError):
            return None
    out["mean"] = round(sum(out[k] for k in AXES) / len(AXES), 3)
    return out


def _judge_json(client: Any, system: str, user: str, model: Optional[str], max_tokens: int = 300) -> Dict[str, Any]:
    kw: Dict[str, Any] = {"model_override": model} if model else {}
    try:
        resp = client.call(system=system, user=user, max_tokens=max_tokens, temperature=0.0,
                           json_mode=True, **kw)
        m = re.search(r"\{.*\}", getattr(resp, "text", "") or "", flags=re.S)
        obj = json.loads(m.group(0)) if m else {}
        return obj if isinstance(obj, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def pairwise_judge(topic: str, a: List[Any], b: List[Any], client: Any,
                   model: Optional[str] = None) -> Dict[str, Any]:
    """Position-balanced comparison. The judge scores both sets (1-10 on
    novelty, testability, impact) in one call, and the call is made twice with
    the order swapped. Each set's score is the mean over both orders, so every
    set is seen once in each position and a fixed preference for "Set 2"
    cancels out instead of deciding the result. winner is 'a' or 'b' when the
    order-averaged means differ by at least TIE_MARGIN, else 'tie'.

    Also returned: votes (which set scored higher in each order, the old
    binary verdict), position_effect (mean score of the set shown second minus
    the set shown first; 0 means no position bias) and the per-axis averages."""
    per: Dict[str, List[Dict[str, float]]] = {"a": [], "b": []}
    votes: List[str] = []
    reasons: List[str] = []
    pos_effects: List[float] = []
    for first, second, label in ((a, b, ("a", "b")), (b, a, ("b", "a"))):
        user = f"Topic: {topic}\n\nSet 1:\n{_set_block(first)}\n\nSet 2:\n{_set_block(second)}\n"
        obj = _judge_json(client, _PAIRWISE_SYSTEM, user, model, max_tokens=400)
        s1, s2 = _axis_scores(obj.get("set1")), _axis_scores(obj.get("set2"))
        if s1 is None or s2 is None:
            votes.append("error")
            reasons.append("")
            continue
        per[label[0]].append(s1)
        per[label[1]].append(s2)
        votes.append(label[0] if s1["mean"] > s2["mean"] else label[1] if s2["mean"] > s1["mean"] else "tie")
        pos_effects.append(s2["mean"] - s1["mean"])
        reasons.append(str(obj.get("reason", "") or "").strip())

    def _avg(rows: List[Dict[str, float]]) -> Optional[Dict[str, float]]:
        if not rows:
            return None
        return {k: round(sum(r[k] for r in rows) / len(rows), 3) for k in AXES + ("mean",)}

    sa, sb = _avg(per["a"]), _avg(per["b"])
    winner = "tie"
    # Only a complete, position-balanced pair can name a winner.
    if sa and sb and len(per["a"]) == 2 and len(per["b"]) == 2:
        gap = sa["mean"] - sb["mean"]
        winner = "a" if gap >= TIE_MARGIN else "b" if gap <= -TIE_MARGIN else "tie"
    return {"topic": topic, "winner": winner, "votes": votes, "reasons": reasons,
            "scores": {"a": sa, "b": sb},
            "position_effect": round(sum(pos_effects) / len(pos_effects), 3) if pos_effects else None}


def pairwise_table(sets: Dict[str, Dict[str, List[Dict[str, Any]]]], arm_a: str, arm_b: str,
                   client: Any, model: Optional[str] = None) -> List[Dict[str, Any]]:
    rows = []
    for topic, by_arm in sets.items():
        if arm_a in by_arm and arm_b in by_arm:
            r = pairwise_judge(topic, by_arm[arm_a], by_arm[arm_b], client, model=model)
            names = {"a": arm_a, "b": arm_b}
            rows.append({"topic": topic, "a": arm_a, "b": arm_b,
                         "winner": names.get(r["winner"], "tie"),
                         "votes": "/".join(names.get(v, v) for v in r["votes"]),
                         "reasons": r["reasons"], "scores": r["scores"],
                         "position_effect": r["position_effect"]})
    return rows


_RATE_SYSTEM = (
    "You rate one set of research ideas on a topic, as a senior researcher deciding "
    "whether to hand it to a new PhD student. Score 1-10 for how genuinely novel the "
    "best ideas are (not the obvious next paper), 1-10 for how specific and testable "
    "they are, and 1-10 for likely impact if they work. Ignore length and formatting. "
    'Return ONLY JSON: {"novelty": n, "testability": n, "impact": n, "reason": "<one sentence>"}'
)

_IDEA_RATE_SYSTEM = (
    "You rate one research idea, as a senior researcher and area chair. Score 1-10 for "
    "novelty (10 = nobody in the field would propose this, yet it makes sense; 5 = a "
    "reasonable next paper; 1 = already standard), 1-10 for testability (a concrete "
    "experiment, a named baseline, a result that would refute it) and 1-10 for impact "
    "(how much practice or understanding changes if it works). Use the full scale and "
    "be skeptical. Ignore length and polish. Return ONLY JSON: "
    '{"novelty": n, "testability": n, "impact": n, "reason": "<one sentence>"}'
)


def rate_set(topic: str, ideas: List[Any], client: Any, model: Optional[str] = None) -> Dict[str, Any]:
    """Absolute 1-10 rating of one set, seen alone (no position to be biased by)."""
    obj = _judge_json(client, _RATE_SYSTEM, f"Topic: {topic}\n\nIdeas:\n{_set_block(ideas)}\n", model)
    out: Dict[str, Any] = {}
    for k in AXES:
        try:
            out[k] = float(obj[k])
        except (KeyError, TypeError, ValueError):
            out[k] = None
    vals = [v for v in out.values() if v is not None]
    out["mean"] = round(sum(vals) / len(vals), 2) if vals else None
    out["reason"] = str(obj.get("reason", "") or "")
    return out


def _idea_block(idea: Any) -> str:
    i = _coerce(idea)
    parts = [f"Title: {i.get('title', '')}"]
    for k, lbl in (("hypothesis", "Hypothesis"), ("method", "Method"),
                   ("expected_outcome", "Expected outcome"), ("baseline_to_beat", "Baseline to beat"),
                   ("impact_claim", "Impact claim"), ("falsification_criterion", "Would be refuted by")):
        if str(i.get(k) or "").strip():
            parts.append(f"{lbl}: {str(i[k])[:500]}")
    return "\n".join(parts)


def rate_ideas(topic: str, ideas: List[Any], client: Any, model: Optional[str] = None,
               k: int = 8, workers: int = 4) -> Dict[str, Any]:
    """Rate each of the top k ideas alone (one call each), so neither order nor
    the other set can sway the score. Returns per-axis means over the ideas,
    the overall mean, the mean of the best 3, and the per-idea rows."""
    from concurrent.futures import ThreadPoolExecutor
    top = [_coerce(x) for x in ideas][:k]

    def _one(idea: Dict[str, Any]) -> Optional[Dict[str, float]]:
        obj = _judge_json(client, _IDEA_RATE_SYSTEM, f"Topic: {topic}\n\n{_idea_block(idea)}\n", model)
        return _axis_scores(obj)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        got = list(pool.map(_one, top))
    rows = [dict(r, title=str(i.get("title", ""))[:120]) for r, i in zip(got, top) if r]
    out: Dict[str, Any] = {"n": len(rows), "rows": rows}
    if rows:
        for ax in AXES + ("mean",):
            out[ax] = round(sum(r[ax] for r in rows) / len(rows), 3)
        best = sorted((r["mean"] for r in rows), reverse=True)[:3]
        out["top3"] = round(sum(best) / len(best), 3)
    return out


def load_arm_sets(directory: str | Path) -> Dict[str, Dict[str, List[Dict[str, Any]]]]:
    """{topic: {arm: ideas}} from the <arm>_<topic>_<ts>.json files run_arms saves.
    When a topic/arm was saved more than once, the newest file wins."""
    sets: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
    for p in sorted(Path(directory).glob("*.json"), key=lambda q: q.stat().st_mtime):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if isinstance(d, dict) and d.get("arm") and d.get("topic"):
            sets.setdefault(str(d["topic"]), {})[str(d["arm"])] = list(d.get("ideas") or [])
    return sets


def load_arm_files(directory: str | Path) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """{topic: {arm: saved file dict (with "_path")}}; newest file wins."""
    out: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for p in sorted(Path(directory).glob("*.json"), key=lambda q: q.stat().st_mtime):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if isinstance(d, dict) and d.get("arm") and d.get("topic"):
            d["_path"] = str(p)
            out.setdefault(str(d["topic"]), {})[str(d["arm"])] = d
    return out


def judge_markdown(sets: Dict[str, Dict[str, List[Dict[str, Any]]]], arm_a: str, arm_b: str,
                   client: Any, model: Optional[str] = None, per_idea: bool = True,
                   summary: Optional[Dict[str, Any]] = None) -> List[str]:
    """Position-balanced pairwise scores, per-idea absolute ratings and
    whole-set ratings, as Markdown lines. When summary is a dict it is filled
    with the headline numbers (for tests and the PR write-up)."""
    judge = model or "the generating model"
    fmt = lambda v: "?" if v is None else f"{v:g}"  # noqa: E731
    topics = [t for t, by in sets.items() if arm_a in by and arm_b in by]
    md: List[str] = []

    # 1. Per-idea ratings: the primary measure.
    idea_rows: List[Tuple[str, Dict[str, Any], Dict[str, Any]]] = []
    if per_idea:
        md += ["", f"## Per-idea ratings (each idea rated alone, 1-10, judge: {judge})", "",
               "Every one of the top 8 ideas of each set is scored on its own, so the judge never sees "
               "two sets side by side and has no order to prefer. This is the primary measure.", "",
               f"| topic | {arm_a} novelty/testability/impact | {arm_a} mean | {arm_a} best 3 | "
               f"{arm_b} novelty/testability/impact | {arm_b} mean | {arm_b} best 3 |",
               "|---|---|---|---|---|---|---|"]
        for t in topics:
            ra = rate_ideas(t, sets[t][arm_a], client, model=model)
            rb = rate_ideas(t, sets[t][arm_b], client, model=model)
            idea_rows.append((t, ra, rb))
            cell = lambda r: (f"{fmt(r.get('novelty'))}/{fmt(r.get('testability'))}/{fmt(r.get('impact'))} | "  # noqa: E731
                              f"{fmt(r.get('mean'))} | {fmt(r.get('top3'))}")
            md.append(f"| {t} | {cell(ra)} | {cell(rb)} |")
        ok = [(ra, rb) for _, ra, rb in idea_rows if ra.get("mean") is not None and rb.get("mean") is not None]
        if ok:
            def _m(key: str, side: int) -> float:
                return round(sum(p[side][key] for p in ok) / len(ok), 2)
            diffs = [rb["mean"] - ra["mean"] for ra, rb in ok]
            mean_d = sum(diffs) / len(diffs)
            sd = (sum((d - mean_d) ** 2 for d in diffs) / (len(diffs) - 1)) ** 0.5 if len(diffs) > 1 else 0.0
            se = sd / len(diffs) ** 0.5 if len(diffs) > 1 else 0.0
            wins_b = sum(1 for d in diffs if d > 0)
            md += ["", f"Mean over {len(ok)} topics: {arm_a} {_m('mean', 0)} "
                       f"(novelty {_m('novelty', 0)}, testability {_m('testability', 0)}, impact {_m('impact', 0)}, "
                       f"best 3 {_m('top3', 0)}); {arm_b} {_m('mean', 1)} (novelty {_m('novelty', 1)}, "
                       f"testability {_m('testability', 1)}, impact {_m('impact', 1)}, best 3 {_m('top3', 1)}).",
                   f"{arm_b} minus {arm_a}: {mean_d:+.2f} per topic (standard error {se:.2f}); "
                   f"{arm_b} higher on {wins_b} of {len(diffs)} topics."]
            if summary is not None:
                summary["per_idea"] = {
                    arm_a: {k: _m(k, 0) for k in AXES + ("mean", "top3")},
                    arm_b: {k: _m(k, 1) for k in AXES + ("mean", "top3")},
                    "diff": round(mean_d, 3), "se": round(se, 3), "b_higher": wins_b, "topics": len(diffs)}

    # 2. Position-balanced pairwise.
    pw = pairwise_table(sets, arm_a, arm_b, client, model=model)
    md += ["", f"## Side-by-side, position-balanced: {arm_a} vs {arm_b}", "",
           f"Judge: {judge}. The judge scores both sets in one call, twice with the order swapped; each "
           f"set's score is its mean over both orders, so a preference for whichever set comes second "
           f"cancels out. A topic is a tie when the means differ by less than {TIE_MARGIN}.", "",
           f"| topic | winner | {arm_a} mean | {arm_b} mean | higher per order | position effect | judge's reasons |",
           "|---|---|---|---|---|---|---|"]
    for r in pw:
        sa, sb = (r["scores"] or {}).get("a"), (r["scores"] or {}).get("b")
        md.append(f"| {r['topic']} | {r['winner']} | {fmt(sa and sa['mean'])} | {fmt(sb and sb['mean'])} | "
                  f"{r['votes']} | {fmt(r['position_effect'])} | "
                  + " / ".join(x.replace("|", "/") for x in r["reasons"] if x) + " |")
    wins = {k: sum(r["winner"] == k for r in pw) for k in (arm_a, arm_b, "tie")}
    pe = [r["position_effect"] for r in pw if r["position_effect"] is not None]
    second = sum(1 for r in pw for v, pos in zip(r["votes"].split("/"), (arm_b, arm_a)) if v == pos)
    md += ["", "Totals: " + ", ".join(f"{k} {v}" for k, v in wins.items()),
           f"Position check: the set shown second scored higher in {second} of {2 * len(pw)} calls; "
           f"mean position effect {(sum(pe) / len(pe)) if pe else 0:+.2f} points (removed by the order average)."]
    if summary is not None:
        summary["pairwise"] = {"wins": wins, "position_effect": round(sum(pe) / len(pe), 3) if pe else None,
                               "second_wins": second, "calls": 2 * len(pw)}

    # 3. Whole-set ratings (kept for comparison with the 2026-10-17 run).
    md += ["", f"## Whole-set ratings (each set rated alone, 1-10, judge: {judge})", "",
           f"| topic | {arm_a} novelty/testability/impact | {arm_a} mean | "
           f"{arm_b} novelty/testability/impact | {arm_b} mean |", "|---|---|---|---|---|"]
    means: Dict[str, List[float]] = {arm_a: [], arm_b: []}
    for t in topics:
        cells = []
        for arm in (arm_a, arm_b):
            r = rate_set(t, sets[t][arm], client, model=model)
            if r["mean"] is not None:
                means[arm].append(r["mean"])
            cells += [f"{fmt(r['novelty'])}/{fmt(r['testability'])}/{fmt(r['impact'])}", fmt(r["mean"])]
        md.append(f"| {t} | " + " | ".join(cells) + " |")
    avg = {k: (round(sum(v) / len(v), 2) if v else None) for k, v in means.items()}
    md += ["", f"Mean rating: {arm_a} {avg[arm_a]}, {arm_b} {avg[arm_b]}"]
    if summary is not None:
        summary["set_rating"] = avg
    return md


# ── Comparing sets from anywhere ─────────────────────────────────────────────

def load_idea_set(path: str | Path) -> Tuple[str, List[Any]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        ideas = data.get("ideas") or data.get("candidates") or []
        ideas = [c.get("idea", c) if isinstance(c, dict) and "idea" in c else c for c in ideas]
        return str(data.get("topic") or ""), list(ideas)
    if isinstance(data, list):
        return "", data
    raise ValueError(f"{path}: expected a JSON object with 'ideas' or a JSON list")


def compare(sets: Dict[str, List[Any]], topic: str = "", prior_art: bool = False) -> List[Dict[str, Any]]:
    rows = [{"set": name, "topic": topic, **score_idea_set(ideas, topic, prior_art)}
            for name, ideas in sets.items()]
    rows.sort(key=lambda r: r.get("score", 0), reverse=True)
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows


# ── Output ───────────────────────────────────────────────────────────────────

_COLS = ("rank", "set", "topic", "n", "distinct", "diversity", "completeness", "quality", "best",
         "prior_art", "score", "falsifiable", "baseline", "map_coverage", "verified_new", "with_routes", "operators_kept",
         "agents_ok", "llm_calls", "tokens_k", "cost_usd",
         "elapsed_s", "error")


def to_markdown(rows: List[Dict[str, Any]], title: str = "Novelty benchmark") -> str:
    cols = [c for c in _COLS if any(c in r for r in rows)]
    lines = [f"# {title}", "", f"_Generated {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}_", "",
             "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        lines.append("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |")
    lines += ["", "Metrics: distinct = share surviving near-duplicate folding; diversity = mean pairwise "
              "lexical distance; completeness = share with all six fields; quality/best = heuristic judge "
              "composite; score = mean of distinct, diversity, completeness, quality; falsifiable = share "
              "stating what would refute them; baseline = share naming a baseline to beat. See the "
              "module docstring for the head-to-head protocol."]
    return "\n".join(lines) + "\n"


def _slug(s: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in s.lower())[:40].strip("_") or "topic"


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--topics", nargs="*", default=[], help="run the swarm on these topics")
    ap.add_argument("--preset", default="balanced", choices=("quick", "balanced", "deep"))
    ap.add_argument("--demo", action="store_true", help="use the built-in stand-in model (no key)")
    ap.add_argument("--no-baseline", action="store_true")
    ap.add_argument("--prior-art", action="store_true", help="also score prior-art novelty (network)")
    ap.add_argument("--compare", nargs="*", default=[], metavar="NAME=PATH",
                    help="score saved idea sets side by side")
    ap.add_argument("--arms", default="", help="comma list of arms to run on --topics: v1,v2,v2ops,"
                    "v2+<operator>,deep,agents,baseline (replaces the default swarm-vs-baseline run)")
    ap.add_argument("--pairwise", nargs=2, metavar=("ARM_A", "ARM_B"), default=None,
                    help="blind LLM pairwise judge between two arms (needs a real provider)")
    ap.add_argument("--judge-model", default="", help="model for the pairwise judge (default: the "
                    "generating model)")
    ap.add_argument("--reuse", default="", metavar="DIR",
                    help="with --arms: reuse idea sets already saved in DIR instead of regenerating them")
    ap.add_argument("--rejudge", default="", metavar="DIR",
                    help="re-run only the judges (--pairwise A B) on idea sets saved in DIR")
    ap.add_argument("--out", default="", help="markdown output path (default: benchmarks/results/<ts>.md)")
    args = ap.parse_args(argv)
    if args.rejudge:
        if not args.pairwise:
            ap.error("--rejudge needs --pairwise ARM_A ARM_B")
        from novelty_swarm import _resolve_client
        md = "\n".join(["# Re-judged idea sets", "", f"_Sets from {args.rejudge}, judged "
                         f"{time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}_"]
                        + judge_markdown(load_arm_sets(args.rejudge), args.pairwise[0], args.pairwise[1],
                                         _resolve_client(_AUTOLOAD), model=args.judge_model or None)) + "\n"
        out = Path(args.out) if args.out else RESULTS_DIR / f"rejudge_{int(time.time())}.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        print(md)
        return 0
    if args.pairwise and (args.demo or not args.arms):
        ap.error("--pairwise needs --arms and a real provider (the stand-in model cannot judge)")

    rows: List[Dict[str, Any]] = []
    extra_md: List[str] = []
    title = "Novelty benchmark"
    out = Path(args.out) if args.out else RESULTS_DIR / f"bench_{int(time.time())}.md"
    if args.topics:
        client: Any = _AUTOLOAD
        if args.demo:
            from novelty_swarm_ui import demo_client
            client = demo_client()
            title += " (stand-in model: placeholder text, structure only)"
        if args.arms:
            arms = [a.strip() for a in args.arms.split(",") if a.strip()]
            bad = [a for a in arms if a not in ARMS and not (a.startswith("v2+") and a[3:] in SKILLS)]
            if bad:
                ap.error(f"unknown arm(s) {bad}; choose from {', '.join(ARMS)}")
            reuse = load_arm_files(args.reuse) if args.reuse else None
            arm_rows, sets_by_topic = run_arms(args.topics, arms, client, args.prior_art, out.parent,
                                               reuse=reuse)
            rows += arm_rows
            title = "Arms: " + " vs ".join(arms) + (title[len("Novelty benchmark"):] if args.demo else "")
            if args.pairwise:
                from novelty_swarm import _resolve_client
                extra_md = judge_markdown(sets_by_topic, args.pairwise[0], args.pairwise[1],
                                          _resolve_client(_AUTOLOAD), model=args.judge_model or None)
        else:
            rows += run_swarm_bench(args.topics, args.preset, client, baseline=not args.no_baseline,
                                    prior_art=args.prior_art, save_dir=out.parent)
    if args.compare:
        sets: Dict[str, List[Any]] = {}
        topic = ""
        for spec in args.compare:
            name, _, path = spec.partition("=")
            if not path:
                ap.error(f"--compare expects NAME=PATH, got {spec!r}")
            t, ideas = load_idea_set(path)
            topic = topic or t
            sets[name] = ideas
        rows += compare(sets, topic, args.prior_art)
        title = "Head-to-head: " + " vs ".join(sets)
    if not rows:
        ap.error("nothing to do: pass --topics and/or --compare")
    md = to_markdown(rows, title) + ("\n".join(extra_md) + "\n" if extra_md else "")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(md)
    print(f"written: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
