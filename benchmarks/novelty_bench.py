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
  v3        the current Balanced preset: v2 + obvious-idea fence, top-4
            head-to-head tournament, one generation of evolution for the
            winner, offline nearest-paper evidence
  deep      the Deep preset
  baseline  one agent asked for the same number of ideas

Blind pairwise judge (--pairwise A B, needs a real provider key): for each
topic an LLM sees the two idea sets as "Set 1" and "Set 2" in both orders and
picks the one with more novel, more actionable ideas. A set wins a topic only
when it wins both orders; the output is a win/tie/loss count per topic. This
is the closest the harness gets to "which would a researcher rather have".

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
    if arm == "v3":
        # Current Balanced: v2 + obvious-idea fence, top-4 tournament, one
        # generation of evolution and offline nearest-paper evidence. No
        # ledger, so every topic starts from the same even split.
        cfg = _preset_config("balanced")
        cfg.ledger_path = None
        return cfg
    if arm == "deep":
        return _preset_config("deep")
    raise ValueError(f"unknown arm {arm!r}; choose from v1, v2, v3, deep, baseline")


ARMS = ("v1", "v2", "v3", "deep", "baseline")


def run_arms(topics: List[str], arms: List[str], client: Any = _AUTOLOAD,
             prior_art: bool = False, save_dir: Optional[Path] = RESULTS_DIR,
             ) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, List[Dict[str, Any]]]]]:
    """Run every arm on every topic. Returns (rows, {topic: {arm: ideas}})."""
    rows: List[Dict[str, Any]] = []
    sets: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
    n_target = 12
    from novelty_swarm import _resolve_client
    client = _resolve_client(client)
    for topic in topics:
        sets[topic] = {}
        for arm in arms:
            t0 = time.time()
            spent0 = _spend(client)
            try:
                if arm == "baseline":
                    cfg = SwarmConfig(skills=("analogy",), n_per_skill=n_target, rounds=1, judge=False,
                                      critic=False, prior_art=False, crossover_pairs=0,
                                      dedupe_threshold=1.01)
                else:
                    cfg = arm_config(arm)
                res = run_swarm(topic, cfg, claude_client=client)
            except Exception as e:  # noqa: BLE001
                rows.append({"set": arm, "topic": topic, "error": str(e)[:120]})
                continue
            ideas = [c.idea for c in res.candidates]
            sets[topic][arm] = ideas
            row = {"set": arm, "topic": topic, **score_idea_set(ideas, topic, prior_art),
                   "agents_ok": sum(1 for s, v in res.skill_stats.items() if not v.error and s in SKILLS),
                   "llm_calls": res.llm_calls, "elapsed_s": round(time.time() - t0, 1)}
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
                                         "cost_usd": row.get("cost_usd"),
                                         "skill_stats": d.get("skill_stats"),
                                         "events": d.get("events")},
                                        ensure_ascii=False, indent=2, default=str))
                row["file"] = str(p)
    return rows, sets


_PAIRWISE_SYSTEM = (
    "You compare two sets of research ideas on the same topic, as a senior "
    "researcher choosing which set to hand a new PhD student. Prefer the set "
    "whose best ideas are more genuinely novel (not the obvious next paper), "
    "more specific and testable, and more likely to matter if they work. "
    "Ignore length and formatting. Return ONLY JSON: "
    '{"winner": "1" or "2" or "tie", "reason": "<one sentence>"}'
)


def _set_block(ideas: List[Any], k: int = 8) -> str:
    out = []
    for j, i in enumerate([_coerce(x) for x in ideas][:k], 1):
        out.append(f"{j}. {i.get('title', '')}\n   Hypothesis: {str(i.get('hypothesis', ''))[:300]}"
                   f"\n   Method: {str(i.get('method', ''))[:300]}")
    return "\n".join(out) or "(empty)"


def pairwise_judge(topic: str, a: List[Any], b: List[Any], client: Any,
                   model: Optional[str] = None) -> Dict[str, Any]:
    """Blind A/B in both orders. winner is 'a', 'b' or 'tie' ('tie' unless
    one set wins both orders). A call that fails or returns no verdict is an
    'error' vote, which also makes the topic a tie. model, when given, is
    passed as model_override so a different model can judge."""
    votes: List[str] = []
    reasons: List[str] = []
    for first, second, label in ((a, b, ("a", "b")), (b, a, ("b", "a"))):
        user = (f"Topic: {topic}\n\nSet 1:\n{_set_block(first)}\n\nSet 2:\n{_set_block(second)}\n")
        kw: Dict[str, Any] = {"model_override": model} if model else {}
        try:
            resp = client.call(system=_PAIRWISE_SYSTEM, user=user, max_tokens=300,
                               temperature=0.0, json_mode=True, **kw)
            txt = getattr(resp, "text", "") or ""
            m = re.search(r"\{.*\}", txt, flags=re.S)
            obj = json.loads(m.group(0)) if m else {}
        except Exception:  # noqa: BLE001
            obj = {}
        w = str(obj.get("winner", "")).strip().strip('"')
        votes.append(label[0] if w == "1" else label[1] if w == "2" else "tie" if w == "tie" else "error")
        reasons.append(str(obj.get("reason", "") or "").strip())
    winner = votes[0] if votes[0] == votes[1] and votes[0] in ("a", "b") else "tie"
    return {"topic": topic, "winner": winner, "votes": votes, "reasons": reasons}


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
                         "reasons": r["reasons"]})
    return rows


_RATE_SYSTEM = (
    "You rate one set of research ideas on a topic, as a senior researcher deciding "
    "whether to hand it to a new PhD student. Score 1-10 for how genuinely novel the "
    "best ideas are (not the obvious next paper), 1-10 for how specific and testable "
    "they are, and 1-10 for likely impact if they work. Ignore length and formatting. "
    'Return ONLY JSON: {"novelty": n, "testability": n, "impact": n, "reason": "<one sentence>"}'
)


def rate_set(topic: str, ideas: List[Any], client: Any, model: Optional[str] = None) -> Dict[str, Any]:
    """Absolute 1-10 rating of one set, seen alone. Complements the pairwise
    judge, which can be position-biased (always preferring 'Set 2')."""
    kw: Dict[str, Any] = {"model_override": model} if model else {}
    try:
        resp = client.call(system=_RATE_SYSTEM, user=f"Topic: {topic}\n\nIdeas:\n{_set_block(ideas)}\n",
                           max_tokens=300, temperature=0.0, json_mode=True, **kw)
        m = re.search(r"\{.*\}", getattr(resp, "text", "") or "", flags=re.S)
        obj = json.loads(m.group(0)) if m else {}
    except Exception:  # noqa: BLE001
        obj = {}
    out: Dict[str, Any] = {}
    for k in ("novelty", "testability", "impact"):
        try:
            out[k] = float(obj[k])
        except (KeyError, TypeError, ValueError):
            out[k] = None
    vals = [v for v in out.values() if v is not None]
    out["mean"] = round(sum(vals) / len(vals), 2) if vals else None
    out["reason"] = str(obj.get("reason", "") or "")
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


def judge_markdown(sets: Dict[str, Dict[str, List[Dict[str, Any]]]], arm_a: str, arm_b: str,
                   client: Any, model: Optional[str] = None) -> List[str]:
    """Pairwise (both orders) plus absolute ratings, as Markdown lines."""
    pw = pairwise_table(sets, arm_a, arm_b, client, model=model)
    judge = model or "the generating model"
    md = ["", f"## Blind pairwise judge: {arm_a} vs {arm_b}", "",
          f"Judge: {judge}. Each topic is judged twice with the set order swapped; "
          "a set wins a topic only when it wins both orders.", "",
          "| topic | winner | votes (order 1 / order 2) | judge's reasons |", "|---|---|---|---|"]
    md += [f"| {r['topic']} | {r['winner']} | {r['votes']} | "
           + " / ".join(x.replace("|", "/") for x in r["reasons"] if x) + " |" for r in pw]
    wins = {k: sum(r["winner"] == k for r in pw) for k in (arm_a, arm_b, "tie")}
    md += ["", "Totals: " + ", ".join(f"{k} {v}" for k, v in wins.items())]
    second = sum(1 for r in pw for v, pos in zip(r["votes"].split("/"), (arm_b, arm_a)) if v == pos)
    md += [f"Position check: the judge picked whichever set was shown second in {second} of "
           f"{2 * len(pw)} calls."]
    md += ["", f"## Absolute ratings (each set rated alone, 1-10, judge: {judge})", "",
           f"| topic | {arm_a} novelty/testability/impact | {arm_a} mean | "
           f"{arm_b} novelty/testability/impact | {arm_b} mean |", "|---|---|---|---|---|"]
    means: Dict[str, List[float]] = {arm_a: [], arm_b: []}
    for topic, by_arm in sets.items():
        if arm_a not in by_arm or arm_b not in by_arm:
            continue
        cells = []
        for arm in (arm_a, arm_b):
            r = rate_set(topic, by_arm[arm], client, model=model)
            if r["mean"] is not None:
                means[arm].append(r["mean"])
            fmt = lambda v: "?" if v is None else f"{v:g}"  # noqa: E731
            cells += [f"{fmt(r['novelty'])}/{fmt(r['testability'])}/{fmt(r['impact'])}", fmt(r["mean"])]
        md.append(f"| {topic} | " + " | ".join(cells) + " |")
    avg = {k: (round(sum(v) / len(v), 2) if v else None) for k, v in means.items()}
    md += ["", f"Mean rating: {arm_a} {avg[arm_a]}, {arm_b} {avg[arm_b]}"]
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
         "prior_art", "score", "falsifiable", "baseline", "agents_ok", "llm_calls", "tokens_k", "cost_usd",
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
    ap.add_argument("--arms", default="", help="comma list of arms to run on --topics: "
                    "v1,v2,deep,baseline (replaces the default swarm-vs-baseline run)")
    ap.add_argument("--pairwise", nargs=2, metavar=("ARM_A", "ARM_B"), default=None,
                    help="blind LLM pairwise judge between two arms (needs a real provider)")
    ap.add_argument("--judge-model", default="", help="model for the pairwise judge (default: the "
                    "generating model)")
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
            bad = [a for a in arms if a not in ARMS]
            if bad:
                ap.error(f"unknown arm(s) {bad}; choose from {', '.join(ARMS)}")
            arm_rows, sets_by_topic = run_arms(args.topics, arms, client, args.prior_art, out.parent)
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
