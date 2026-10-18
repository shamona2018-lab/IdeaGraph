"""
novelty_swarm.py — one-click multi-agent novelty swarm.

The Novelty Lab exposes 19 creative operators (analogy transfer, heresy,
inversion, extremum, future-back, failure-mode antibodies, TRIZ
contradictions, counterfactual literature, underserved cohorts, null
results, composable primitives, stakeholder Pareto …). Each is a strong
single lens, but a user has to pick one, run it, read, pick the next.
Frontier agent products (Manus, Kimi Researcher) instead fan a task out
to many specialised workers, judge the results, recombine the best and
hand back one ranked list with reasons.

This module does that over the existing skills, without rewriting them:

  scout        every selected skill runs in its own worker thread and
               returns n ideas (round 1); later rounds re-allocate n to
               the skills whose ideas scored best (softmax over mean
               composite, floor 1) — a cheap bandit.
  judge        one JSON call per candidate scores novelty, feasibility,
               impact, clarity and rigor (0..1). Without an LLM, a
               transparent heuristic scores completeness so the swarm
               still ranks.
  critic       optional: agents.novelty_critic attacks each idea and
               calibrates an originality score.
  prior art    optional: prior_art.generate_prior_art_report checks the
               nearest existing works (network).
  dedupe       lexical near-duplicates (TF cosine ≥ threshold) are folded
               into the higher-scoring survivor.
  cross-breed  the top ideas from *different* skills are crossed with
               genetic_ideation.crossover; children are judged like any
               other candidate.
  rank         composite = quality, originality, prior-art novelty and a
               small skill-coverage bonus so the top of the list spans
               operators instead of one skill's echoes.

Every candidate carries execution_meta["swarm"] with its skill, round,
parents, all scores and a one-paragraph "why novel" built from the
operator, the critic verdict and the prior-art verdict.

Nothing here raises for a single failing skill, judge call or network
hiccup: failures are recorded on the result and the swarm continues.

Public API:
    SKILLS                                  → Dict[id, SwarmSkill]
    SwarmConfig, SwarmCandidate, SwarmResult
    run_swarm(topic, config=None, claude_client=_AUTOLOAD, on_event=None)
    result_to_markdown(result)              → str
    composite_score(scores, weights)        → float
"""
from __future__ import annotations

import importlib
import json
import math
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait as _fut_wait
from dataclasses import dataclass, field, asdict
from typing import Any, Callable, Dict, List, Optional, Tuple

_AUTOLOAD = object()


# ── Skill registry ───────────────────────────────────────────────────────────

@dataclass(frozen=True)
class SwarmSkill:
    id: str
    label: str
    emoji: str
    module: str
    fn: str
    code: str                 # source_strategy letter the module stamps
    operator: str             # one line: what creative move this skill makes
    kwargs: Tuple[Tuple[str, Any], ...] = ()

    @property
    def display(self) -> str:
        return f"{self.emoji} {self.label}"


SKILLS: Dict[str, SwarmSkill] = {s.id: s for s in [
    SwarmSkill("analogy", "Analogy bridge", "🌉", "analogy_ideation", "analogy_batch", "M",
               "transplants a working mechanism from a far domain"),
    SwarmSkill("heretic", "Heretic", "🪖", "heretic_ideation", "generate_heretic_batch", "H",
               "targets a belief the field treats as settled and designs its falsification"),
    SwarmSkill("inversion", "Inversion", "🔄", "inversion_ideation", "inversion_batch", "I",
               "starts from a surprising answer and derives the question that would produce it"),
    SwarmSkill("extremum", "Extremum", "🚀", "extremum_ideation", "extremum_batch", "T",
               "pins one design axis to its limit and builds for that regime"),
    SwarmSkill("future_back", "Future-back", "🔮", "future_back_ideation", "future_back_batch", "U",
               "imagines the field in 2040 and back-propagates the missing step"),
    SwarmSkill("failure_mode", "Failure antibody", "🛡️", "failure_mode_ideation", "failure_mode_batch", "Y",
               "enumerates how current methods fail and designs immunity in"),
    SwarmSkill("contradiction", "Contradiction (TRIZ)", "⚔️", "contradiction_ideation",
               "generate_from_contradictions_batch", "C",
               "names two forces the field trades off and resolves both at once"),
    SwarmSkill("counterfactual", "Counterfactual literature", "🔍", "counterfactual_literature",
               "counterfactual_batch", "L",
               "picks up a thread the literature abandoned and asks what if it had continued"),
    SwarmSkill("underserved_cohort", "Underserved cohort", "🤝", "underserved_cohort_ideation",
               "underserved_cohort_batch", "W",
               "anchors the research to a specific population current work ignores"),
    SwarmSkill("null_result", "Null-result lab", "🅾️", "null_result_ideation", "null_result_batch", "Z",
               "designs a pre-registered clean negative that would change practice"),
    SwarmSkill("composable_primitive", "Composable primitive", "🧩", "composable_primitive_ideation",
               "composable_primitive_batch", "D",
               "builds the reusable building block instead of the one-off paper"),
    SwarmSkill("stakeholder_pareto", "Stakeholder Pareto", "🤹", "stakeholder_pareto_ideation",
               "stakeholder_pareto_batch", "S",
               "finds a design where every stakeholder measurably wins"),
]}

DEFAULT_SKILLS: Tuple[str, ...] = tuple(SKILLS.keys())
CROSSOVER_SKILL_ID = "crossover"

# Composite weights. prior_art only counts when it ran; weights renormalise.
DEFAULT_WEIGHTS: Dict[str, float] = {
    "quality": 0.45, "originality": 0.35, "prior_art": 0.20,
}
COVERAGE_BONUS = 0.05


# ── Data model ───────────────────────────────────────────────────────────────

@dataclass
class SwarmConfig:
    skills: Tuple[str, ...] = DEFAULT_SKILLS
    n_per_skill: int = 2
    rounds: int = 1
    judge: bool = True
    critic: bool = False
    prior_art: bool = False
    crossover_pairs: int = 2
    max_workers: int = 12               # one thread per skill by default
    skill_timeout_s: float = 180.0      # wall-clock budget for one scouting round
    dedupe_threshold: float = 0.80
    seed: Optional[int] = None
    weights: Dict[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SwarmCandidate:
    idea: Dict[str, Any]
    skill: str
    round: int = 1
    parents: List[str] = field(default_factory=list)
    scores: Dict[str, float] = field(default_factory=dict)   # quality, originality, prior_art, judge axes
    composite: float = 0.0
    why_novel: str = ""
    duplicate_of: Optional[str] = None
    notes: List[str] = field(default_factory=list)

    @property
    def title(self) -> str:
        return str(self.idea.get("title") or "Untitled")

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        return d


@dataclass
class SkillStats:
    skill: str
    requested: int = 0
    produced: int = 0
    kept: int = 0
    mean_composite: float = 0.0
    best_composite: float = 0.0
    elapsed_s: float = 0.0
    error: Optional[str] = None


@dataclass
class SwarmResult:
    topic: str
    candidates: List[SwarmCandidate] = field(default_factory=list)   # ranked, duplicates removed
    duplicates: List[SwarmCandidate] = field(default_factory=list)
    skill_stats: Dict[str, SkillStats] = field(default_factory=dict)
    events: List[Dict[str, Any]] = field(default_factory=list)
    elapsed_s: float = 0.0
    llm_calls: int = 0
    judge_mode: str = "heuristic"       # "llm" | "heuristic"
    config: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None

    @property
    def ideas(self) -> List[Dict[str, Any]]:
        return [c.idea for c in self.candidates]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "topic": self.topic,
            "candidates": [c.to_dict() for c in self.candidates],
            "duplicates": [c.to_dict() for c in self.duplicates],
            "skill_stats": {k: asdict(v) for k, v in self.skill_stats.items()},
            "events": list(self.events),
            "elapsed_s": self.elapsed_s,
            "llm_calls": self.llm_calls,
            "judge_mode": self.judge_mode,
            "config": dict(self.config),
            "error": self.error,
        }


class SwarmError(RuntimeError):
    """Raised only for whole-swarm failures (no client, no skills)."""


# ── Helpers ──────────────────────────────────────────────────────────────────

# Tokenisation, stop list and TF-cosine are shared with prior_art so the
# swarm's dedupe and the prior-art lexical fallback never drift apart.
from prior_art import (  # noqa: E402
    _STOP, _TOKEN_RE, _tf_vector as _tf, cosine as _cos, _idea_text,
)


def _as_dict(idea: Any) -> Optional[Dict[str, Any]]:
    if isinstance(idea, dict):
        return dict(idea)
    if hasattr(idea, "to_dict"):
        try:
            return dict(idea.to_dict())
        except Exception:
            return None
    return None


def _unit(x: Any, default: float = 0.0) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return default
    if math.isnan(v):
        return default
    return max(0.0, min(1.0, v))


def _resolve_client(claude_client: Any) -> Any:
    if claude_client is not _AUTOLOAD:
        return claude_client
    try:
        from claude_provider import get_claude_client
        return get_claude_client()
    except Exception:
        return None


def _client_ready(client: Any) -> bool:
    if client is None:
        return False
    chk = getattr(client, "is_configured", None)
    if callable(chk):
        try:
            return bool(chk())
        except Exception:
            return False
    return True


def composite_score(scores: Dict[str, float], weights: Optional[Dict[str, float]] = None) -> float:
    """Weighted mean over the score keys present. Missing keys drop out and
    the remaining weights renormalise, so a swarm that skipped prior art
    is still comparable within itself."""
    w = dict(weights or DEFAULT_WEIGHTS)
    num = den = 0.0
    for k, wt in w.items():
        if k in scores and scores[k] is not None:
            num += wt * _unit(scores[k])
            den += wt
    return round(num / den, 4) if den > 0 else 0.0


# ── Skill execution ──────────────────────────────────────────────────────────

def _resolve_skill_fn(skill: SwarmSkill) -> Callable[..., Any]:
    mod = importlib.import_module(skill.module)
    return getattr(mod, skill.fn)


def humanize_llm_error(raw: str) -> str:
    """Turn a transport/API error into one line a non-developer can act on."""
    raw = (raw or "").strip()
    low = raw.lower()
    host = re.search(r"host='([^']+)'", raw)
    if host and ("max retries" in low or "proxyerror" in low or "connection" in low or "tunnel" in low):
        return f"cannot reach {host.group(1)} (network, firewall or proxy blocks it)"
    m = re.search(r"\bAPI (\d{3})\b", raw)
    if m:
        code = m.group(1)
        if code in ("401", "403"):
            return f"API key rejected (HTTP {code}); check the key in Admin → LLM Provider"
        if code == "429":
            return "rate limit or quota exhausted (HTTP 429); wait or raise the plan"
        if code.startswith("5"):
            return f"provider outage (HTTP {code}); try again shortly"
        return f"provider returned HTTP {code}: {raw[:120]}"
    if "timeout" in low or "timed out" in low:
        return "request timed out; the provider is slow or unreachable"
    return raw[:160]


class _ErrorRecorder:
    """Wraps the LLM client so a skill that swallows a failed call still
    leaves the reason behind (unreachable host, bad key, budget) for the
    scoreboard instead of a bare 'returned 0 ideas'."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.last_error: Optional[str] = None

    def call(self, *args: Any, **kwargs: Any) -> Any:
        resp = self._inner.call(*args, **kwargs)
        if not getattr(resp, "success", True):
            self.last_error = humanize_llm_error(str(getattr(resp, "error", "") or "request failed"))
        return resp

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def _run_skill(skill: SwarmSkill, topic: str, n: int, client: Any,
               rnd: int) -> Tuple[List[SwarmCandidate], Optional[str], float]:
    t0 = time.time()
    rec = _ErrorRecorder(client)
    try:
        fn = _resolve_skill_fn(skill)
        kwargs: Dict[str, Any] = {"claude_client": rec, "n": int(n)}
        kwargs.update(dict(skill.kwargs))
        raw = fn(topic, **kwargs) or []
    except Exception as e:  # noqa: BLE001 — a skill must never sink the swarm
        return [], f"{type(e).__name__}: {str(e)[:200]}", time.time() - t0
    out: List[SwarmCandidate] = []
    for item in raw:
        d = _as_dict(item)
        if not d or not str(d.get("title") or "").strip():
            continue
        if not d.get("source_strategy"):
            d["source_strategy"] = skill.code
        out.append(SwarmCandidate(idea=d, skill=skill.id, round=rnd))
    if not out:
        why = rec.last_error or "empty or unparseable answer"
        return out, f"returned 0 ideas: {why}", time.time() - t0
    return out, None, time.time() - t0


def _pmap(fn: Callable[[Any], Any], items: List[Any], workers: int,
          on_progress: Optional[Callable[[int, int], None]] = None) -> List[Any]:
    """Apply fn to items in a thread pool, preserving order. An exception
    becomes the item's result so one failure never hides the others."""
    if not items:
        return []
    out: List[Any] = [None] * len(items)

    def _one(ix: int) -> Any:
        try:
            return fn(items[ix])
        except Exception as e:  # noqa: BLE001
            return e

    done = 0
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(items)))) as pool:
        for ix, res in zip(range(len(items)), pool.map(_one, range(len(items)))):
            out[ix] = res
            done += 1
            if on_progress:
                on_progress(done, len(items))
    return out


# ── Judge ────────────────────────────────────────────────────────────────────

JUDGE_AXES: Tuple[str, ...] = ("novelty", "feasibility", "impact", "clarity", "rigor")

_JUDGE_SYSTEM = (
    "You are the judge agent of a research-ideation swarm. Score the idea on "
    "five axes from 0.0 to 1.0 with calibrated, skeptical standards used by "
    "a top-venue area chair: novelty (not already standard practice), "
    "feasibility (a small team could run it in a year), impact (would "
    "change practice if it worked), clarity (hypothesis and method are "
    "specific and testable), rigor (controls, baselines and failure cases "
    "are considered). Return ONLY a JSON object: "
    '{"novelty":0.0,"feasibility":0.0,"impact":0.0,"clarity":0.0,"rigor":0.0,'
    '"one_line_verdict":"..."}'
)


def _judge_prompt(idea: Dict[str, Any], topic: str) -> str:
    return (
        f"Topic: {topic}\n\n"
        f"Title: {idea.get('title','')}\n"
        f"Motivation: {idea.get('motivation','')}\n"
        f"Hypothesis: {idea.get('hypothesis','')}\n"
        f"Method: {idea.get('method','')}\n"
        f"Expected outcome: {idea.get('expected_outcome','')}\n"
        f"Risks: {idea.get('risk_assessment','')}\n"
    )


def _parse_json(raw: str) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    txt = raw.strip()
    m = re.search(r"\{.*\}", txt, flags=re.S)
    if m:
        txt = m.group(0)
    try:
        obj = json.loads(txt)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def heuristic_judge(idea: Dict[str, Any]) -> Dict[str, float]:
    """Transparent, LLM-free scoring: rewards specific, complete, testable
    write-ups. Used when no client is configured or a judge call fails."""
    def _len(k: str) -> int:
        return len(str(idea.get(k) or "").split())

    def _ramp(words: int, full: int) -> float:
        return _unit(words / float(full))

    hyp, meth, mot = _len("hypothesis"), _len("method"), _len("motivation")
    risk, outc = _len("risk_assessment"), _len("expected_outcome")
    text = _idea_text(idea).lower()
    specific = sum(1 for kw in ("dataset", "benchmark", "baseline", "metric", "ablation",
                                "control", "evaluate", "measure", "compare") if kw in text)
    numbers = len(re.findall(r"\b\d+(?:\.\d+)?%?\b", text))
    clarity = 0.5 * _ramp(hyp, 25) + 0.5 * _ramp(meth, 40)
    rigor = _unit(0.4 * _ramp(risk, 25) + 0.4 * min(1.0, specific / 4.0) + 0.2 * min(1.0, numbers / 3.0))
    feasibility = _unit(0.6 * _ramp(meth, 40) + 0.4 * (1.0 if idea.get("resources") else 0.4))
    impact = _unit(0.5 * _ramp(mot, 30) + 0.5 * _ramp(outc, 20))
    # Without an LLM we cannot judge originality; reward a specific title
    # (more distinct content words) mildly and leave the rest to the critic.
    title_terms = {t.lower() for t in _TOKEN_RE.findall(str(idea.get("title") or ""))} - _STOP
    novelty = _unit(0.45 + 0.03 * len(title_terms))
    return {
        "novelty": round(novelty, 4), "feasibility": round(feasibility, 4),
        "impact": round(impact, 4), "clarity": round(clarity, 4), "rigor": round(rigor, 4),
    }


def judge_candidate(cand: SwarmCandidate, topic: str, client: Any) -> Tuple[Dict[str, float], bool]:
    """Returns (axis scores, used_llm)."""
    if _client_ready(client):
        try:
            resp = client.call(
                system=_JUDGE_SYSTEM, user=_judge_prompt(cand.idea, topic),
                max_tokens=300, temperature=0.2, json_mode=True,
            )
            if getattr(resp, "success", False):
                obj = _parse_json(getattr(resp, "text", "") or "")
                if obj and all(k in obj for k in JUDGE_AXES):
                    scores = {k: round(_unit(obj.get(k)), 4) for k in JUDGE_AXES}
                    verdict = str(obj.get("one_line_verdict") or "").strip()
                    if verdict:
                        cand.notes.append(f"Judge: {verdict}")
                    return scores, True
        except Exception as e:  # noqa: BLE001
            cand.notes.append(f"judge call failed: {type(e).__name__}")
    return heuristic_judge(cand.idea), False


# ── Allocation (round ≥ 2) ───────────────────────────────────────────────────

def allocate(stats: Dict[str, SkillStats], skills: List[str], total: int,
             floor: int = 1, temperature: float = 0.15) -> Dict[str, int]:
    """Softmax over mean composite → integer counts summing to `total`,
    each at least `floor`. Skills that errored get the floor only."""
    if not skills or total <= 0:
        return {}
    base = {s: floor for s in skills}
    remaining = total - floor * len(skills)
    if remaining <= 0:
        return base
    means = []
    for s in skills:
        st = stats.get(s)
        ok = st is not None and st.error is None and st.produced > 0
        means.append(st.mean_composite if ok else -1.0)
    mx = max(means)
    exps = [math.exp((m - mx) / temperature) if m >= 0 else 0.0 for m in means]
    z = sum(exps)
    if z <= 0:
        # Nothing scored yet (every skill failed): spread the budget evenly.
        shares = [1.0 / len(skills)] * len(skills)
    else:
        shares = [e / z for e in exps]
    # Largest-remainder apportionment keeps the total exact.
    raw = [sh * remaining for sh in shares]
    counts = [int(math.floor(r)) for r in raw]
    left = remaining - sum(counts)
    order = sorted(range(len(skills)), key=lambda i: raw[i] - counts[i], reverse=True)
    i = 0
    while left > 0:
        counts[order[i % len(order)]] += 1
        left -= 1
        i += 1
    for s, c in zip(skills, counts):
        base[s] += c
    return base


# ── Why-novel narrative ──────────────────────────────────────────────────────

def _why_novel(cand: SwarmCandidate, critique: Optional[Any], prior: Optional[Dict[str, Any]]) -> str:
    bits: List[str] = []
    skill = SKILLS.get(cand.skill)
    if skill:
        bits.append(f"Produced by the {skill.label} agent, which {skill.operator}.")
    elif cand.skill == CROSSOVER_SKILL_ID and cand.parents:
        bits.append(
            "Cross-bred from two top ideas that came from different operators: "
            + " × ".join(cand.parents[:2]) + "."
        )
    if critique is not None:
        verdict = getattr(critique, "overall_verdict", "") or ""
        orig = getattr(critique, "originality_score", None)
        if verdict:
            bits.append(f"Adversarial critic verdict: {verdict}"
                        + (f" (originality {orig:.2f})." if isinstance(orig, (int, float)) else "."))
        pivots = list(getattr(critique, "pivots", []) or [])[:1]
        if pivots:
            bits.append(f"Suggested pivot: {pivots[0]}")
    if prior:
        lbl = prior.get("verdict_label") or ""
        hits = prior.get("hits") or []
        if lbl and prior.get("verdict") != "unchecked":
            near = f" Nearest existing work: {hits[0].get('title')}." if hits else ""
            bits.append(f"Prior-art check: {lbl}.{near}")
        elif lbl:
            bits.append("Prior-art check could not run (no source answered).")
    judge_note = next((n for n in cand.notes if n.startswith("Judge:")), None)
    if judge_note:
        bits.append(judge_note)
    return " ".join(bits)


# ── Main entry point ─────────────────────────────────────────────────────────

def run_swarm(
    topic: str,
    config: Optional[SwarmConfig] = None,
    claude_client: Any = _AUTOLOAD,
    on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> SwarmResult:
    """Run the novelty swarm for `topic`. Returns a SwarmResult whose
    `candidates` are ranked best-first. Raises SwarmError only when the
    swarm cannot start at all (empty topic, no skills, no LLM client)."""
    cfg = config or SwarmConfig()
    topic = (topic or "").strip()
    t_start = time.time()
    result = SwarmResult(topic=topic, config=cfg.to_dict())
    lock = threading.Lock()

    def emit(phase: str, msg: str, **extra: Any) -> None:
        ev = {"t": round(time.time() - t_start, 2), "phase": phase, "msg": msg, **extra}
        with lock:
            result.events.append(ev)
        if on_event:
            try:
                on_event(ev)
            except Exception:
                pass

    if not topic:
        raise SwarmError("Give the swarm a topic first.")
    skills = [s for s in cfg.skills if s in SKILLS]
    if not skills:
        raise SwarmError("No valid skills selected.")
    client = _resolve_client(claude_client)
    if not _client_ready(client):
        raise SwarmError(
            "No LLM provider is configured. Set IDEAGRAPH_PROVIDER and the "
            "matching API key in .env (or Admin → LLM Provider), then rerun."
        )
    calls_before = getattr(client, "_calls_made", None)
    rng = random.Random(cfg.seed)
    n_per_skill = max(1, int(cfg.n_per_skill))
    workers = max(1, int(cfg.max_workers))
    for s in skills:
        result.skill_stats.setdefault(s, SkillStats(skill=s))
    emit("start", f"Swarm of {len(skills)} skill agents on “{topic}”",
         skills=skills, rounds=cfg.rounds, n_per_skill=n_per_skill)

    all_cands: List[SwarmCandidate] = []
    used_llm_judge = False

    def _score_batch(cands: List[SwarmCandidate], label: str) -> None:
        """Judge every candidate (in parallel) and fill quality / originality."""
        nonlocal used_llm_judge
        if not cands:
            return

        def _judge_one(c: SwarmCandidate) -> Tuple[Dict[str, float], bool]:
            if cfg.judge:
                return judge_candidate(c, topic, client)
            return heuristic_judge(c.idea), False

        def _progress(done: int, total: int) -> None:
            if done == total or done % 8 == 0:
                emit("judge", f"{label}: judged {done}/{total}", done=done, total=total)

        outs = _pmap(_judge_one, cands, workers, _progress)
        for c, res in zip(cands, outs):
            if isinstance(res, Exception):
                c.notes.append(f"judge failed: {type(res).__name__}")
                axes, used = heuristic_judge(c.idea), False
            else:
                axes, used = res
            used_llm_judge = used_llm_judge or used
            if used:
                with lock:
                    result.llm_calls += 1
            c.scores.update(axes)
            c.scores["quality"] = round(sum(axes[k] for k in ("feasibility", "impact", "clarity", "rigor")) / 4.0, 4)
            c.scores["originality"] = axes["novelty"]
            c.composite = composite_score(c.scores, cfg.weights)

    # ── Scout rounds ────────────────────────────────────────────────────
    for rnd in range(1, max(1, int(cfg.rounds)) + 1):
        if rnd == 1:
            alloc = {s: n_per_skill for s in skills}
        else:
            alloc = allocate(result.skill_stats, skills, n_per_skill * len(skills))
            emit("allocate", "Re-allocating effort to the skills that scored best",
                 round=rnd, allocation=alloc)
        emit("scout", f"Round {rnd}: {len(skills)} agents scouting in parallel", round=rnd)
        round_cands: List[SwarmCandidate] = []
        # No `with`: the context manager would wait for a hung thread. We
        # bound the whole round by wall clock, then abandon stragglers.
        pool = ThreadPoolExecutor(max_workers=workers)
        futs = {}
        for s in skills:
            n = alloc.get(s, 0)
            if n <= 0:
                continue
            st = result.skill_stats[s]
            st.requested += n
            st.error = None            # a new round gets a clean slate
            futs[pool.submit(_run_skill, SKILLS[s], topic, n, client, rnd)] = s
        done_set, pending = _fut_wait(list(futs), timeout=cfg.skill_timeout_s)
        for fut in done_set:
            s = futs[fut]
            st = result.skill_stats[s]
            try:
                cands, err, el = fut.result()
            except Exception as e:  # noqa: BLE001
                cands, err, el = [], f"{type(e).__name__}: {str(e)[:160]}", 0.0
            st.elapsed_s += el
            st.produced += len(cands)
            if err:
                st.error = err
                emit("skill", f"{SKILLS[s].display} failed: {err}", skill=s, ok=False)
            else:
                emit("skill", f"{SKILLS[s].display} returned {len(cands)} idea(s)",
                     skill=s, ok=True, n=len(cands), elapsed=round(el, 1))
            round_cands.extend(cands)
        for fut in pending:
            s = futs[fut]
            st = result.skill_stats[s]
            st.error = f"timed out after {cfg.skill_timeout_s:.0f}s"
            st.elapsed_s += cfg.skill_timeout_s
            emit("skill", f"{SKILLS[s].display} {st.error}", skill=s, ok=False)
        pool.shutdown(wait=False, cancel_futures=True)
        _score_batch(round_cands, f"Round {rnd}")
        all_cands.extend(round_cands)
        # Per-skill running means for the allocator.
        for s in skills:
            mine = [c.composite for c in all_cands if c.skill == s]
            st = result.skill_stats[s]
            st.mean_composite = round(sum(mine) / len(mine), 4) if mine else 0.0
            st.best_composite = round(max(mine), 4) if mine else 0.0

    if not all_cands:
        failed = [s for s in skills if result.skill_stats[s].error]
        result.error = (
            "No agent produced an idea. "
            + (f"{len(failed)} of {len(skills)} agents reported errors. " if failed else "")
            + "Usually the LLM provider is unreachable, the API key is invalid, or the budget "
              "is exhausted. Check Admin → LLM Provider (or IDEAGRAPH_PROVIDER / the key in .env) "
              "and run again."
        )
        result.elapsed_s = round(time.time() - t_start, 2)
        emit("done", result.error, kept=0, ok=False)
        return result

    # ── Critic (optional) ───────────────────────────────────────────────
    critiques: Dict[int, Any] = {}

    def _run_critic(cands: List[SwarmCandidate], offset: int) -> None:
        try:
            from agents.novelty_critic import critique_novelty
        except Exception as e:  # noqa: BLE001
            emit("critic", f"critic unavailable: {e}", ok=False)
            return

        def _progress(done: int, total: int) -> None:
            if done == total or done % 8 == 0:
                emit("critic", f"critic reviewed {done}/{total}", done=done, total=total)

        outs = _pmap(lambda c: critique_novelty(c.idea, claude_client=client), cands, workers, _progress)
        for k, (c, cr) in enumerate(zip(cands, outs)):
            if isinstance(cr, Exception):
                c.notes.append(f"critic failed: {type(cr).__name__}")
            elif getattr(cr, "error", None):
                c.notes.append(f"critic: {cr.error}")
            else:
                critiques[offset + k] = cr
                c.scores["originality"] = round(_unit(getattr(cr, "originality_score", 0.0)), 4)
                with lock:
                    result.llm_calls += 1
            c.composite = composite_score(c.scores, cfg.weights)

    if cfg.critic:
        emit("critic", f"Adversarial critic attacking {len(all_cands)} idea(s)")
        _run_critic(all_cands, 0)

    # ── Prior art (optional, network) ───────────────────────────────────
    priors: Dict[int, Dict[str, Any]] = {}

    def _run_prior_art(cands: List[SwarmCandidate], offset: int) -> None:
        try:
            from prior_art import generate_prior_art_report
        except Exception as e:  # noqa: BLE001
            emit("prior_art", f"prior_art unavailable: {e}", ok=False)
            return

        def _progress(done: int, total: int) -> None:
            if done == total or done % 4 == 0:
                emit("prior_art", f"prior art checked {done}/{total}", done=done, total=total)

        # The three source adapters each rate-limit themselves, so running
        # candidates concurrently only overlaps their waits.
        outs = _pmap(lambda c: generate_prior_art_report(c.idea, topic=topic, top_k=3, stamp=True).to_dict(),
                     cands, min(workers, 4), _progress)
        for k, (c, d) in enumerate(zip(cands, outs)):
            if isinstance(d, Exception):
                c.notes.append(f"prior art failed: {type(d).__name__}")
            else:
                priors[offset + k] = d
                if d.get("verdict") != "unchecked":
                    c.scores["prior_art"] = round(_unit(d.get("novelty_score")), 4)
                else:
                    c.notes.append("prior art unchecked")
            c.composite = composite_score(c.scores, cfg.weights)

    if cfg.prior_art:
        emit("prior_art", f"Checking nearest existing works for {len(all_cands)} idea(s)")
        _run_prior_art(all_cands, 0)

    # ── Dedupe ──────────────────────────────────────────────────────────
    ranked = sorted(all_cands, key=lambda c: c.composite, reverse=True)
    kept: List[SwarmCandidate] = []
    kept_vecs: List[Dict[str, float]] = []
    for c in ranked:
        v = _tf(_idea_text(c.idea))
        dup_of = None
        for k, kv in zip(kept, kept_vecs):
            if _cos(v, kv) >= cfg.dedupe_threshold:
                dup_of = k.title
                break
        if dup_of:
            c.duplicate_of = dup_of
            result.duplicates.append(c)
        else:
            kept.append(c)
            kept_vecs.append(v)
    if result.duplicates:
        emit("dedupe", f"Folded {len(result.duplicates)} near-duplicate(s)")

    # ── Cross-breed top ideas from different skills ─────────────────────
    children: List[SwarmCandidate] = []
    if cfg.crossover_pairs > 0 and len(kept) >= 2:
        try:
            from genetic_ideation import crossover as _crossover
        except Exception as e:  # noqa: BLE001
            _crossover = None
            emit("crossover", f"crossover unavailable: {e}", ok=False)
        if _crossover is not None:
            pairs: List[Tuple[SwarmCandidate, SwarmCandidate]] = []
            seen_pairs: set = set()
            for a in kept:
                for b in kept:
                    if a is b or a.skill == b.skill:
                        continue
                    key = tuple(sorted((a.title, b.title)))
                    if key in seen_pairs:
                        continue
                    seen_pairs.add(key)
                    pairs.append((a, b))
                    if len(pairs) >= cfg.crossover_pairs:
                        break
                if len(pairs) >= cfg.crossover_pairs:
                    break
            emit("crossover", f"Cross-breeding {len(pairs)} pair(s) of top ideas from different skills")
            for a, b in pairs:
                try:
                    child = _crossover(a.idea, b.idea, claude_client=client, rng=rng)
                    with lock:
                        result.llm_calls += 1
                except Exception as e:  # noqa: BLE001
                    emit("crossover", f"pair failed: {type(e).__name__}", ok=False)
                    continue
                d = _as_dict(child)
                if not d or not str(d.get("title") or "").strip():
                    continue
                d.setdefault("source_strategy", "G")
                d["parent_title"] = f"{a.title} × {b.title}"
                cc = SwarmCandidate(idea=d, skill=CROSSOVER_SKILL_ID, round=0,
                                    parents=[a.title, b.title])
                children.append(cc)
            if children:
                # Children go through exactly the same checks as scouted ideas.
                offset = len(all_cands)
                all_cands.extend(children)
                _score_batch(children, "Cross-breeds")
                if cfg.critic:
                    _run_critic(children, offset)
                if cfg.prior_art:
                    _run_prior_art(children, offset)
                kept.extend(children)
                st = result.skill_stats.setdefault(CROSSOVER_SKILL_ID, SkillStats(skill=CROSSOVER_SKILL_ID))
                st.requested += len(pairs)
                st.produced += len(children)
                vals = [c.composite for c in children]
                st.mean_composite = round(sum(vals) / len(vals), 4)
                st.best_composite = round(max(vals), 4)

    # ── Final ranking with a small coverage bonus ───────────────────────
    kept.sort(key=lambda c: c.composite, reverse=True)
    seen_skill: set = set()
    for c in kept:
        bonus = 0.0
        if c.skill not in seen_skill:
            seen_skill.add(c.skill)
            bonus = COVERAGE_BONUS
        c.scores["coverage_bonus"] = bonus
        c.composite = round(min(1.0, c.composite + bonus), 4)
    kept.sort(key=lambda c: c.composite, reverse=True)

    # ── Narrative + stamping ────────────────────────────────────────────
    idx_of = {id(c): i for i, c in enumerate(all_cands)}
    for rank, c in enumerate(kept, 1):
        i = idx_of.get(id(c))
        c.why_novel = _why_novel(c, critiques.get(i) if i is not None else None,
                                 priors.get(i) if i is not None else None)
        meta = c.idea.get("execution_meta")
        if not isinstance(meta, dict):
            meta = {}
        meta["swarm"] = {
            "skill": c.skill, "round": c.round, "rank": rank, "parents": list(c.parents),
            "scores": dict(c.scores), "composite": c.composite,
            "why_novel": c.why_novel, "topic": topic,
        }
        c.idea["execution_meta"] = meta
        # Surface the composite where the rest of the app looks for quality.
        if not c.idea.get("quality_score"):
            c.idea["quality_score"] = c.composite
    for s, st in result.skill_stats.items():
        st.kept = sum(1 for c in kept if c.skill == s)

    result.candidates = kept
    result.judge_mode = "llm" if used_llm_judge else "heuristic"
    result.elapsed_s = round(time.time() - t_start, 2)
    emit("done", f"{len(kept)} ranked idea(s) from {len(skills)} skill agents in {result.elapsed_s:.0f}s",
         kept=len(kept), llm_calls=result.llm_calls)
    calls_after = getattr(client, "_calls_made", None)
    if isinstance(calls_before, int) and isinstance(calls_after, int):
        # Clients that count their own calls give the true total (skills included).
        result.llm_calls = max(result.llm_calls, calls_after - calls_before)
    return result


# ── Export ───────────────────────────────────────────────────────────────────

def result_to_markdown(result: SwarmResult) -> str:
    lines = [
        f"# Novelty Swarm — {result.topic}",
        "",
        f"{len(result.candidates)} ranked ideas · {len(result.skill_stats)} agents · "
        f"{result.llm_calls} LLM calls · {result.elapsed_s:.0f}s · judge: {result.judge_mode}",
        "",
        "## Skill agents",
        "",
        "| Agent | Requested | Produced | Kept | Mean score | Best | Status |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for s, st in result.skill_stats.items():
        label = SKILLS[s].display if s in SKILLS else "🧬 Crossover"
        status = "ok" if not st.error else f"failed: {st.error}"
        lines.append(f"| {label} | {st.requested} | {st.produced} | {st.kept} | "
                     f"{st.mean_composite:.2f} | {st.best_composite:.2f} | {status} |")
    lines += ["", "## Ranked ideas", ""]
    for i, c in enumerate(result.candidates, 1):
        label = SKILLS[c.skill].display if c.skill in SKILLS else "🧬 Crossover"
        lines.append(f"### {i}. {c.title}")
        lines.append(f"**Score {c.composite:.2f}** · {label}"
                     + (f" · parents: {' × '.join(c.parents)}" if c.parents else ""))
        axes = ", ".join(f"{k} {c.scores[k]:.2f}" for k in JUDGE_AXES if k in c.scores)
        if axes:
            lines.append(f"_{axes}_")
        if c.why_novel:
            lines.append(f"> {c.why_novel}")
        for k in ("motivation", "hypothesis", "method", "expected_outcome", "risk_assessment"):
            if c.idea.get(k):
                lines.append(f"- **{k.replace('_', ' ').title()}.** {c.idea[k]}")
        lines.append("")
    if result.duplicates:
        lines.append("## Folded near-duplicates")
        for c in result.duplicates:
            lines.append(f"- {c.title} (duplicate of: {c.duplicate_of})")
    return "\n".join(lines)
