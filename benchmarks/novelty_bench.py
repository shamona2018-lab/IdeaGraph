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
         "prior_art", "score", "agents_ok", "llm_calls", "elapsed_s", "error")


def to_markdown(rows: List[Dict[str, Any]], title: str = "Novelty benchmark") -> str:
    cols = [c for c in _COLS if any(c in r for r in rows)]
    lines = [f"# {title}", "", f"_Generated {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}_", "",
             "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        lines.append("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |")
    lines += ["", "Metrics: distinct = share surviving near-duplicate folding; diversity = mean pairwise "
              "lexical distance; completeness = share with all six fields; quality/best = heuristic judge "
              "composite; score = mean of distinct, diversity, completeness, quality. See the module "
              "docstring for the head-to-head protocol."]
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
    ap.add_argument("--out", default="", help="markdown output path (default: benchmarks/results/<ts>.md)")
    args = ap.parse_args(argv)

    rows: List[Dict[str, Any]] = []
    title = "Novelty benchmark"
    out = Path(args.out) if args.out else RESULTS_DIR / f"bench_{int(time.time())}.md"
    if args.topics:
        client: Any = _AUTOLOAD
        if args.demo:
            from novelty_swarm_ui import demo_client
            client = demo_client()
            title += " (stand-in model: placeholder text, structure only)"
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
    md = to_markdown(rows, title)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(md)
    print(f"written: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
