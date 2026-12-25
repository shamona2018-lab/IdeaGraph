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

Optional frontier stages (off by default; the Balanced and Frontier
presets in novelty_swarm_ui switch them on):

  strategist   one call maps the topic into distinct angles of attack, each
               naming a settled assumption to break and a far domain to
               borrow from. Scouts are spread across the angles so twelve
               agents do not converge on the same obvious idea.
  reviewer     the top-k ideas get a supervisor-panel novelty review (the
               rubric of the novelty-review skill): proceed / revise / stop,
               a scorecard, the nearest competitor, the strongest latent
               contribution, and concrete threats with fixes (cheap baseline
               that would win, no falsification criterion, too few arms,
               undefined core mechanism).
  reviser      rewrites each reviewed idea to answer its threats and adds a
               falsification criterion and the baseline to beat. The rewrite
               is judged again and only replaces the original when it scores
               at least as well.
  diversify    final order by maximal marginal relevance: each next pick
               trades score against similarity to the ideas already shown.
  fence        a consensus agent first writes the ideas most of the field
               would propose. Scouts are told to steer clear of them, and
               every candidate is scored on how far it lands from the
               nearest one ("beyond obvious"), with that idea named.
  tournament   the top-k ideas meet in a round robin of pairwise matches.
               Each pair is judged twice with the order swapped, so a judge
               that prefers whichever idea comes first only produces draws.
               The standings decide the order of those k ideas, shown
               as a win-loss record with the judge's best reason.
  evolve       the champion is mutated for a few generations (far-domain
               transfer, inversion, extremum, sharpening, fusion); a child
               replaces it only by beating it head to head in both orders.
  evidence     each ranked idea cites its nearest papers from the offline
               paper index (paper_index.py: bundled seed plus every paper a
               live prior-art search has returned). Shown as evidence only;
               it never becomes a novelty score, since the index is small.
  learn        a ledger (swarm_ledger.py) keeps each agent's track record
               across runs; round 1 splits the same idea budget towards the
               agents that keep reaching the top. Every agent keeps at
               least one idea, so a demoted agent can earn its budget back.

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
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait as _fut_wait
from dataclasses import dataclass, field, asdict, replace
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
               "targets a belief the field treats as settled and designs the test that could prove it wrong"),
    SwarmSkill("inversion", "Inversion", "🔄", "inversion_ideation", "inversion_batch", "I",
               "starts from a surprising answer and derives the question that would produce it"),
    SwarmSkill("extremum", "Extremum", "🚀", "extremum_ideation", "extremum_batch", "T",
               "pins one design axis to its limit and builds for that regime"),
    SwarmSkill("future_back", "Future-back", "🔮", "future_back_ideation", "future_back_batch", "U",
               "imagines the field in 2040 and back-propagates the missing step"),
    SwarmSkill("failure_mode", "Failure antibody", "🛡️", "failure_mode_ideation", "failure_mode_batch", "Y",
               "enumerates how current methods fail and designs immunity in"),
    SwarmSkill("contradiction", "Trade-off breaker", "⚔️", "contradiction_ideation",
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
    SwarmSkill("stakeholder_pareto", "Everyone wins", "🤹", "stakeholder_pareto_ideation",
               "stakeholder_pareto_batch", "S",
               "finds a design where every stakeholder measurably wins"),
    # Opt-in operators (creative_ops.py): not in DEFAULT_SKILLS until a paid
    # benchmark shows they beat the v2 line-up.
    SwarmSkill("scamper", "SCAMPER", "🛠️", "creative_ops", "scamper_batch", "J",
               "applies one SCAMPER move (substitute, combine, adapt, modify, other use, eliminate, reverse)"),
    SwarmSkill("option_matrix", "Option matrix", "🔢", "creative_ops", "option_matrix_batch", "O",
               "splits the problem into design dimensions and builds from combinations nobody tries"),
    SwarmSkill("revive", "Revive a failed idea", "🌱", "creative_ops", "revive_batch", "V",
               "takes a published idea that stalled, says what has changed since, and designs the new attempt"),
]}

OPT_IN_SKILLS: Tuple[str, ...] = ("scamper", "option_matrix", "revive")
# The benchmarked line-up (v2, PRs #19/#20). New skills join it only after a benchmark.
DEFAULT_SKILLS: Tuple[str, ...] = tuple(k for k in SKILLS if k not in OPT_IN_SKILLS)
CROSSOVER_SKILL_ID = "crossover"

# Composite weights. prior_art only counts when it ran; weights renormalise.
DEFAULT_WEIGHTS: Dict[str, float] = {
    "quality": 0.45, "originality": 0.35, "prior_art": 0.20, "beyond_obvious": 0.20,
    "grounded": 0.15,   # only present when the grounding gate ran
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
    stage_timeout_s: float = 300.0      # wall-clock budget for each later parallel stage
    dedupe_threshold: float = 0.80
    seed: Optional[int] = None
    weights: Dict[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    plan: bool = False                  # strategist maps the topic into angles first
    review_top_k: int = 0               # novelty-review the top k ideas (0 = off)
    revise: bool = True                 # rewrite reviewed ideas to answer their threats
    diversity_lambda: Optional[float] = None   # MMR final order; None keeps score order
    fence: bool = False                 # consensus agent writes the obvious ideas to steer away from
    fence_size: int = 5
    tournament_top_k: int = 0           # pairwise round robin among the top k (0 = off)
    ledger_path: Optional[str] = None   # cross-run agent track record (swarm_ledger); None = off
    learn: bool = True                  # use the ledger to split the round-1 budget
    evolve_generations: int = 0         # mutate the champion this many times (0 = off)
    evidence: bool = False              # cite the nearest papers from the offline index (no calls)
    literature: bool = False            # literature scout: one web search for recent work on the topic
    literature_max: int = 8             # recent papers the scout keeps
    ground_top_k: int = 0               # grounding gate on the top k: baseline, impact, falsification (0 = off)
    ground_prune: bool = True           # ideas that still fail the gate leave the ranked list
    lit_tool: bool = False              # agents search real papers (arXiv, S2, OpenAlex, Crossref) while they work
    lit_prior_work_k: int = 12          # the top k ideas each get a live search for their nearest papers
    lit_web_budget: int = 3             # web searches a run may spend when every paper API is unreachable
    lit_scouts: bool = True             # with lit_tool: scouts also search for their angle before writing
    # Idea cards (idea_cards.py, Phase 1 of docs/idea-engine/plan.md)
    novelty_label_k: int = 0            # label the top k Known / Adjacent / New / Unchecked from their papers
    routes_top_k: int = 0               # 3 method routes + a plain summary for the top k (one call each)
    card_model: Optional[str] = "claude-haiku-4-5"   # cheaper model for card calls when the provider has it
    stream_previews: bool = True        # scout events carry their ideas so the UI can show them at once
    # Lineage learning (lineage.py): operator -> weight from what this person
    # saved, shared or dismissed before. None = off. The nudge is at most
    # ±lineage_strength on the 0..1 composite, and 0 when there is no history.
    operator_weights: Optional[Dict[str, float]] = None
    lineage_strength: float = 0.1
    # Language the ideas and cards are written in ("" = whatever the model
    # picks, usually the topic's language). The UI sets "Arabic" for Arabic.
    output_language: str = ""
    # Quality bar (round five): every scout, the strategist and the reviser
    # get the bar the blind judges rewarded over three paid rounds. Off by
    # default until the v2p benchmark arm shows it beats v2.
    quality_bar: bool = False
    # Round ten. novelty_queries: searches per labelled idea (title, mechanism,
    # hypothesis; merged), as the arena's finalists have had since round eight.
    # sharpen_top_k: the top k labelled ideas that came back Known or Adjacent
    # get one rewrite that sees their closest papers; the rewrite is searched
    # and labelled again, re-judged, and kept only when it is further from the
    # literature and scores no worse (idea_cards.sharpen_idea / sharpen_gain).
    novelty_queries: int = 1
    sharpen_top_k: int = 0
    sharpen_max_quality_drop: float = 0.05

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
    angle: str = ""
    review: Dict[str, Any] = field(default_factory=dict)
    revised: bool = False
    nearest_obvious: str = ""
    tournament: Dict[str, Any] = field(default_factory=dict)
    evolution: List[Dict[str, Any]] = field(default_factory=list)
    evidence: List[Dict[str, Any]] = field(default_factory=list)   # nearest papers (offline index)
    prior_work: List[Dict[str, Any]] = field(default_factory=list) # nearest papers a live search found
    novelty: Dict[str, Any] = field(default_factory=dict)        # idea_cards label: known/adjacent/new/unchecked
    why_new: str = ""                    # one plain line for the card
    routes: List[Dict[str, str]] = field(default_factory=list)   # method routes (idea_cards.design_routes)
    plain_summary: str = ""
    sharpened: Dict[str, Any] = field(default_factory=dict)      # set when a sharpened rewrite was kept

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
    angles: List[Dict[str, str]] = field(default_factory=list)
    obvious: List[Dict[str, str]] = field(default_factory=list)
    matches: List[Dict[str, Any]] = field(default_factory=list)
    learned_allocation: Dict[str, int] = field(default_factory=dict)
    evidence_index_size: int = 0
    literature: List[Dict[str, Any]] = field(default_factory=list)   # recent papers the scout found
    literature_source: str = ""          # "web_search" | "paper_search" | ""
    pruned: List[SwarmCandidate] = field(default_factory=list)       # failed the grounding gate
    lit_searches: List[Dict[str, Any]] = field(default_factory=list) # every search an agent ran
    sharpen: Dict[str, int] = field(default_factory=dict)           # round ten: {"tried", "kept"}
    lit_summary: Dict[str, Any] = field(default_factory=dict)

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
            "angles": list(self.angles),
            "obvious": list(self.obvious),
            "matches": list(self.matches),
            "learned_allocation": dict(self.learned_allocation),
            "evidence_index_size": self.evidence_index_size,
            "literature": list(self.literature),
            "literature_source": self.literature_source,
            "pruned": [c.to_dict() for c in self.pruned],
            "lit_searches": list(self.lit_searches),
            "lit_summary": dict(self.lit_summary),
            "sharpen": dict(self.sharpen),
        }


class SwarmError(RuntimeError):
    """Raised only for whole-swarm failures (no client, no skills)."""


# ── Helpers ──────────────────────────────────────────────────────────────────

# Tokenisation, stop list and TF-cosine are shared with prior_art so the
# swarm's dedupe and the prior-art lexical fallback never drift apart.
from prior_art import (  # noqa: E402
    _STOP, _TOKEN_RE, _tf_vector as _tf, cosine as _cos, _idea_text,
)


# Hard length caps the skill modules apply to idea fields. Real models often
# write past them, which left text cut mid-word ("...that d").
_FIELD_CAPS = {300, 500, 800, 1000, 1200, 1500, 2000}
_TEXT_FIELDS = ("motivation", "hypothesis", "method", "expected_outcome", "risk_assessment",
                "resources", "falsification_criterion", "baseline_to_beat", "impact_claim")


def _tidy_cut(text: str) -> str:
    """If text looks hard-truncated at a field cap, end it at the last full
    sentence (or word) and mark the cut with an ellipsis."""
    if len(text) not in _FIELD_CAPS or text.rstrip()[-1:] in ".!?)\"'”":
        return text
    head = text
    cut = max(head.rfind(". "), head.rfind("; "), head.rfind("! "), head.rfind("? "))
    if cut >= len(text) * 0.6:
        return head[: cut + 1] + " …"
    sp = head.rfind(" ")
    return (head[:sp] if sp > 0 else head).rstrip(" ,;:-") + " …"


def _as_dict(idea: Any) -> Optional[Dict[str, Any]]:
    d: Optional[Dict[str, Any]] = None
    if isinstance(idea, dict):
        d = dict(idea)
    elif hasattr(idea, "to_dict"):
        try:
            d = dict(idea.to_dict())
        except Exception:
            return None
    if d is not None:
        for k in _TEXT_FIELDS:
            v = d.get(k)
            if isinstance(v, str) and v:
                d[k] = _tidy_cut(v)
    return d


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


# One model on the user's own computer answers one or two requests at a time.
LOCAL_MAX_WORKERS = 2
LOCAL_AGENT_S = 600.0       # share of the scouting budget each agent adds
LOCAL_STAGE_S = 1800.0


def _limits_for(client: Any, cfg: SwarmConfig, n_agents: int) -> SwarmConfig:
    """For a local model: fewer agents at once and longer time budgets, or
    twelve agents wait in one queue and all time out with nothing. A limit
    the caller changed from the default is kept."""
    if getattr(client, "provider_name", None) != "local":
        return cfg
    new: Dict[str, Any] = {}
    if cfg.max_workers == SwarmConfig.max_workers:
        new["max_workers"] = LOCAL_MAX_WORKERS
    if cfg.skill_timeout_s == SwarmConfig.skill_timeout_s:
        rows = -(-n_agents // max(1, int(new.get("max_workers", cfg.max_workers))))
        new["skill_timeout_s"] = LOCAL_AGENT_S * max(1, rows)
    if cfg.stage_timeout_s == SwarmConfig.stage_timeout_s:
        new["stage_timeout_s"] = LOCAL_STAGE_S
    return replace(cfg, **new)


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


def _failed_response(error: str) -> Any:
    try:
        from claude_provider import ClaudeResponse
        return ClaudeResponse(success=False, text="", error=error)
    except Exception:  # noqa: BLE001
        from types import SimpleNamespace
        return SimpleNamespace(success=False, text="", error=error, input_tokens=0,
                               output_tokens=0, cost_usd=0.0, model="")


class _ErrorRecorder:
    """Wraps the LLM client so a skill that swallows a failed call still
    leaves the reason behind (unreachable host, bad key, budget) for the
    scoreboard instead of a bare 'returned 0 ideas'."""

    def __init__(self, inner: Any, cancel: Optional[threading.Event] = None) -> None:
        self._inner = inner
        self.last_error: Optional[str] = None
        # Set once the round timed out: an abandoned skill thread must not
        # keep making paid calls nobody will read.
        self.cancel = cancel or threading.Event()

    def call(self, *args: Any, **kwargs: Any) -> Any:
        if self.cancel.is_set():
            self.last_error = "cancelled after the round timed out"
            return _failed_response(self.last_error)
        resp = self._inner.call(*args, **kwargs)
        if not getattr(resp, "success", True):
            self.last_error = humanize_llm_error(str(getattr(resp, "error", "") or "request failed"))
        return resp

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def _run_skill(skill: SwarmSkill, topic: str, n: int, client: Any,
               rnd: int, angle: str = "", base_topic: str = "",
               cancel: Optional[threading.Event] = None) -> Tuple[List[SwarmCandidate], Optional[str], float]:
    t0 = time.time()
    rec = _ErrorRecorder(client, cancel)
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
        if angle:
            d.setdefault("swarm_angle", angle)
        # Skills stamp the topic they were given (with any angle or fence
        # appended); keep the user's topic on the idea.
        if base_topic and topic != base_topic and d.get("topic") == topic:
            d["topic"] = base_topic
        out.append(SwarmCandidate(idea=d, skill=skill.id, round=rnd, angle=angle))
    if not out:
        why = rec.last_error or "empty or unparseable answer"
        return out, f"returned 0 ideas: {why}", time.time() - t0
    return out, None, time.time() - t0


def _pmap(fn: Callable[[Any], Any], items: List[Any], workers: int,
          on_progress: Optional[Callable[[int, int], None]] = None,
          timeout_s: Optional[float] = None) -> List[Any]:
    """Apply fn to items in a thread pool, preserving order. An exception
    becomes the item's result so one failure never hides the others. With
    timeout_s, items still unfinished at the wall-clock deadline get a
    TimeoutError result and their threads are abandoned (a hung provider
    must not block the caller forever)."""
    if not items:
        return []
    out: List[Any] = [None] * len(items)

    def _one(ix: int) -> Any:
        try:
            return fn(items[ix])
        except Exception as e:  # noqa: BLE001
            return e

    # No `with`: the context manager would wait for a hung thread.
    pool = ThreadPoolExecutor(max_workers=max(1, min(workers, len(items))))
    futs = {pool.submit(_one, ix): ix for ix in range(len(items))}
    deadline = None if timeout_s is None else time.time() + max(0.0, float(timeout_s))
    done = 0
    pending = set(futs)
    try:
        while pending:
            left = None if deadline is None else max(0.0, deadline - time.time())
            finished, pending = _fut_wait(pending, timeout=left, return_when=FIRST_COMPLETED)
            if not finished:
                break                                   # deadline passed
            for fut in finished:
                out[futs[fut]] = fut.result()
                done += 1
                if on_progress:
                    on_progress(done, len(items))
        for fut in pending:
            out[futs[fut]] = TimeoutError(f"no answer within {float(timeout_s or 0):.0f}s")
    finally:
        pool.shutdown(wait=not pending, cancel_futures=True)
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
    extra = ""
    if idea.get("falsification_criterion"):
        extra += f"Falsification criterion: {idea['falsification_criterion']}\n"
    if idea.get("baseline_to_beat"):
        extra += f"Baseline to beat: {idea['baseline_to_beat']}\n"
    if idea.get("impact_claim"):
        extra += f"Impact claim: {idea['impact_claim']}\n"
    return (
        f"Topic: {topic}\n\n"
        f"Title: {idea.get('title','')}\n"
        f"Motivation: {idea.get('motivation','')}\n"
        f"Hypothesis: {idea.get('hypothesis','')}\n"
        f"Method: {idea.get('method','')}\n"
        f"Expected outcome: {idea.get('expected_outcome','')}\n"
        f"Risks: {idea.get('risk_assessment','')}\n"
        + extra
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


# ── Strategist (optional) ────────────────────────────────────────────────────

_STRATEGIST_SYSTEM = (
    "You are the strategist agent of a research-ideation swarm. Before any "
    "idea is written you map where the non-obvious ideas on a topic hide. "
    "Each angle of attack must question one assumption the field treats as "
    "settled and name one distant field whose working mechanism might "
    "transfer. Angles must not overlap, and none may be the obvious next "
    "paper everyone in the field is already writing."
)


def _strategist_prompt(topic: str, n: int) -> str:
    return (
        f"Topic: {topic}\n\n"
        f"Propose {n} distinct angles of attack on this topic.\n"
        "Return JSON:\n"
        '{"angles": [{"angle": "<a one-line angle of attack>", '
        '"assumption_to_break": "<the settled assumption this angle questions>", '
        '"far_domain": "<a distant field whose mechanism may transfer>"}, ...]}'
    )


def plan_angles(topic: str, client: Any, n: int, quality: bool = False) -> List[Dict[str, str]]:
    """One strategist call → up to n angles. Empty list on any failure, so
    the swarm simply scouts the bare topic."""
    if n <= 0 or not _client_ready(client):
        return []
    system = _STRATEGIST_SYSTEM + (_STRATEGIST_QUALITY if quality else "")
    try:
        resp = client.call(system=system, user=_strategist_prompt(topic, n),
                           max_tokens=700, temperature=0.8, json_mode=True)
    except Exception:  # noqa: BLE001
        return []
    if not getattr(resp, "success", False):
        return []
    obj = _parse_json(getattr(resp, "text", "") or "") or {}
    out: List[Dict[str, str]] = []
    seen: set = set()
    for a in obj.get("angles") or []:
        if not isinstance(a, dict):
            continue
        angle = re.sub(r"\s+", " ", str(a.get("angle") or "")).strip()
        if not angle or angle.lower() in seen:
            continue
        seen.add(angle.lower())
        out.append({
            "angle": angle[:200],
            "assumption_to_break": re.sub(r"\s+", " ", str(a.get("assumption_to_break") or "")).strip()[:200],
            "far_domain": re.sub(r"\s+", " ", str(a.get("far_domain") or "")).strip()[:80],
        })
        if len(out) >= n:
            break
    return out


def language_note(language: str) -> str:
    """Suffix that asks agents to write in `language` ("" = no suffix)."""
    lang = str(language or "").strip()
    if not lang or lang.lower() == "english":
        return ""
    return (f" (write every field of your answer in {lang}; keep JSON keys and the allowed option "
            f"values in English; keep a technical term in English when {lang} has no common word for it)")


QUALITY_BAR = (
    "Quality bar for every idea: (1) the core mechanism in one sentence a reviewer can check, "
    "not a new name for two well-known techniques glued together; (2) who does what differently "
    "if the result holds, a named group, not 'the field'; (3) the primary metric, the strongest "
    "cheap baseline, and the smallest effect that would matter; (4) the result that would refute "
    "it; (5) a scope one small team can finish in a year; (6) a different mechanism from the "
    "other ideas you write, no repeated theme with a new coat of paint"
)


def quality_note(on: bool) -> str:
    """Suffix that holds scouts to the quality bar ("" when off)."""
    return f" ({QUALITY_BAR})" if on else ""


_STRATEGIST_QUALITY = (
    " Each angle must name a different class of mechanism; two angles that share a theme "
    "count as one. Prefer angles whose result would make a named group change what it does."
)

_REVISE_QUALITY = (
    " Sharpen impact: name the group whose practice changes if the hypothesis holds and what "
    "they do differently. State the primary metric and the smallest effect size that would "
    "matter, and cut scope until one small team can run the study in a year. Add no machinery "
    "that the hypothesis does not need."
)


def angled_topic(topic: str, angle: Optional[Dict[str, str]]) -> str:
    """The topic string a scout sees when it is assigned an angle."""
    if not angle:
        return topic
    bits = [f"angle: {angle['angle']}"]
    if angle.get("assumption_to_break"):
        bits.append(f"question the assumption that {angle['assumption_to_break']}")
    if angle.get("far_domain"):
        bits.append(f"consider borrowing from {angle['far_domain']}")
    return f"{topic} ({'; '.join(bits)})"


# ── Novelty reviewer + reviser (optional) ────────────────────────────────────
# The reviewer applies the supervisor-panel rubric of the novelty-review
# skill to a single idea: verdict first, a scorecard, the nearest
# competitor, where the real contribution lives, and threats that each come
# with a concrete fix. The reviser then answers those threats.

REVIEW_VERDICTS: Tuple[str, ...] = ("proceed", "revise", "stop")
REVIEW_AXES: Tuple[str, ...] = ("problem_novelty", "method_novelty", "artifact_novelty", "feasibility_risk")
STOP_PENALTY = 0.85        # a "stop" verdict that no revision rescued demotes the idea

_REVIEW_SYSTEM = (
    "You are a supervisor panel reviewing one research idea for novelty, as "
    "an area chair would before a student commits a year to it. Be specific "
    "and skeptical; every criticism must be checkable. Look hard for these "
    "failure modes: the core mechanism is described but never defined; a "
    "cheap baseline (retrieval, an off-the-shelf model, prompting with no "
    "training, a simple heuristic) would plausibly match it; too few "
    "experimental arms to isolate the claimed effect; a hypothesis with no "
    "falsification criterion or margin; a metric that is invalid for this "
    "setting; no dataset size or statistics. Name the nearest existing work "
    "you know of, and say where the strongest contribution actually lives "
    "(it is often a dataset, benchmark or evaluation artifact rather than "
    "the headline method). Verdict: proceed, revise or stop. "
    "Scorecard values are 0.0 to 1.0; for feasibility_risk higher means riskier."
)


def _review_prompt(idea: Dict[str, Any], topic: str) -> str:
    return (
        _judge_prompt(idea, topic)
        + "\nReturn JSON:\n"
        '{"verdict": "<one of: proceed, revise, stop>", '
        '"problem_novelty": <0..1 problem novelty>, "method_novelty": <0..1 method novelty>, '
        '"artifact_novelty": <0..1 artifact novelty>, "feasibility_risk": <0..1 feasibility risk>, '
        '"nearest_competitor": "<the closest existing work and how it differs>", '
        '"strongest_contribution": "<where the real novelty of this idea lives>", '
        '"threats": [{"threat": "<a specific weakness>", "fix": "<a concrete fix>"}, ...], '
        '"reframed_claim": "<the novelty claim rewritten to what survives review>", '
        '"baseline_to_beat": "<the strongest existing method or result this idea must beat, '
        'named concretely (cite a paper above as [P#] when one is it)>"}'
    )


PRIOR_WORK_MIN_SIM = 0.05   # a "nearest paper" sharing less than this with the idea is noise


def review_candidate(cand: SwarmCandidate, topic: str, client: Any,
                     tool: Any = None) -> Optional[Dict[str, Any]]:
    """One reviewer call. Returns a normalised review dict or None.

    With a literature `tool` the reviewer sees the real papers a search found
    for the idea, may ask for one more search, and must cite the nearest
    competitor as one of them; the cited paper comes back in
    review["nearest_competitor_paper"] and review["calls"] counts the calls."""
    if not _client_ready(client):
        return None
    papers: List[Dict[str, Any]] = []
    calls = 1
    try:
        if tool is not None:
            import literature
            seeds = [literature.idea_query(cand.idea)]
            resp, obj, papers, calls = literature.call_with_literature(
                client, tool, system=_REVIEW_SYSTEM, user=_review_prompt(cand.idea, topic),
                seed_queries=seeds, agent="reviewer", max_tokens=900, temperature=0.3, json_mode=True)
            papers = literature.merge(papers, cand.prior_work, cap=8)
        else:
            resp = client.call(system=_REVIEW_SYSTEM, user=_review_prompt(cand.idea, topic),
                               max_tokens=900, temperature=0.3, json_mode=True)
            obj = None
    except Exception as e:  # noqa: BLE001
        cand.notes.append(f"review failed: {type(e).__name__}")
        return None
    if not getattr(resp, "success", False):
        return None
    if obj is None and tool is None:
        obj = _parse_json(getattr(resp, "text", "") or "")
    if not obj:
        return None
    verdict = str(obj.get("verdict") or "").strip().lower()
    if verdict not in REVIEW_VERDICTS:
        verdict = "revise"
    threats = []
    for t in obj.get("threats") or []:
        if isinstance(t, dict) and str(t.get("threat") or "").strip():
            threats.append({"threat": str(t["threat"]).strip()[:300],
                            "fix": str(t.get("fix") or "").strip()[:300]})
    review: Dict[str, Any] = {"verdict": verdict, "threats": threats[:5]}
    for k in REVIEW_AXES:
        if k in obj:
            review[k] = round(_unit(obj.get(k)), 4)
    if papers:
        import literature
        near = literature.citation(literature.resolve_citation(obj.get("nearest_competitor"), papers))
        if near:
            review["nearest_competitor_paper"] = near
        bp = literature.citation(literature.resolve_citation(obj.get("baseline_to_beat"), papers))
        if bp:
            review["baseline_paper"] = bp
        review["papers"] = [literature.citation(p) for p in papers]
        for t in review["threats"]:
            t["threat"] = literature.expand_refs(t["threat"], papers)
            t["fix"] = literature.expand_refs(t["fix"], papers)
    for k in ("nearest_competitor", "strongest_contribution", "reframed_claim", "baseline_to_beat"):
        v = str(obj.get(k) or "").strip()
        if papers:
            import literature
            v = literature.expand_refs(v, papers)
        if v:
            review[k] = v[:400]
    review["calls"] = calls
    return review


_REVISE_SYSTEM = (
    "You are the reviser agent of a research-ideation swarm. Rewrite the "
    "idea so it survives the review: answer every threat with a concrete "
    "change, define the core mechanism, add a falsification criterion with "
    "a number, and name the strongest cheap baseline it must beat. Keep the "
    "original creative core; do not retreat to a safer, more ordinary idea."
)


def _revise_prompt(idea: Dict[str, Any], review: Dict[str, Any], topic: str) -> str:
    threats = "\n".join(f"- {t['threat']} → fix: {t.get('fix','')}" for t in review.get("threats") or [])
    return (
        _judge_prompt(idea, topic)
        + f"\nReview verdict: {review.get('verdict','revise')}\n"
        + (f"Reframed claim: {review['reframed_claim']}\n" if review.get("reframed_claim") else "")
        + (f"Nearest competitor: {review['nearest_competitor']}\n" if review.get("nearest_competitor") else "")
        + f"Threats:\n{threats or '- none listed'}\n"
        + _papers_for_baseline(review.get("papers") or [])
        + "\nReturn JSON:\n"
        '{"title": "<revised title>", "motivation": "<revised motivation>", '
        '"hypothesis": "<revised hypothesis>", "method": "<revised method with the core mechanism defined>", '
        '"expected_outcome": "<revised expected outcome>", "risk_assessment": "<revised risks and controls>", '
        '"falsification_criterion": "<the measurable result that would refute the hypothesis>", '
        '"baseline_to_beat": "<the strongest cheap baseline and why it may fail>", '
        '"changes_made": "<one sentence on what changed and why>"}'
    )


def _papers_for_baseline(papers: List[Dict[str, Any]]) -> str:
    if not papers:
        return ""
    lines = "\n".join(f"[P{i}] {p.get('title', '')}" + (f" ({p['year']})" if p.get("year") else "")
                      for i, p in enumerate(papers[:8], 1))
    return ("Real papers a literature search found (when one is the right baseline, name it in "
            "baseline_to_beat as [P#]; do not invent a citation):\n" + lines + "\n")


_REVISION_FIELDS = ("title", "motivation", "hypothesis", "method", "expected_outcome",
                    "risk_assessment", "falsification_criterion", "baseline_to_beat")


def revise_candidate(cand: SwarmCandidate, review: Dict[str, Any], topic: str,
                     client: Any, quality: bool = False) -> Optional[Dict[str, Any]]:
    """One reviser call → a new idea dict (original fields kept where the
    reviser returned nothing), or None."""
    if not _client_ready(client):
        return None
    try:
        resp = client.call(system=_REVISE_SYSTEM + (_REVISE_QUALITY if quality else ""),
                           user=_revise_prompt(cand.idea, review, topic),
                           max_tokens=1200, temperature=0.5, json_mode=True)
    except Exception as e:  # noqa: BLE001
        cand.notes.append(f"revision failed: {type(e).__name__}")
        return None
    if not getattr(resp, "success", False):
        return None
    obj = _parse_json(getattr(resp, "text", "") or "")
    if not obj or not str(obj.get("title") or "").strip():
        return None
    new = dict(cand.idea)
    for k in _REVISION_FIELDS:
        v = obj.get(k)
        if isinstance(v, str) and v.strip():
            new[k] = v.strip()
    if str(obj.get("changes_made") or "").strip():
        new["revision_note"] = str(obj["changes_made"]).strip()[:300]
    new["revised_from"] = cand.title
    if new.get("baseline_to_beat") != cand.idea.get("baseline_to_beat"):
        new.pop("baseline_paper", None)        # the old link described the old baseline
    papers = [p for p in review.get("papers") or [] if p]
    if papers:
        import literature
        bp = literature.citation(literature.resolve_citation(new.get("baseline_to_beat"), papers))
        if bp:
            new["baseline_paper"] = bp
        if new.get("baseline_to_beat"):
            new["baseline_to_beat"] = literature.expand_refs(new["baseline_to_beat"], papers)
    return new


# ── Diversity-aware final order ──────────────────────────────────────────────

def mmr_order(cands: List[SwarmCandidate], lam: float) -> List[SwarmCandidate]:
    """Maximal marginal relevance: repeatedly pick the candidate with the
    best lam·composite − (1−lam)·(max similarity to anything already picked).
    lam=1 is plain score order; lower values push near-variants down."""
    lam = _unit(lam, 1.0)
    pool = sorted(cands, key=lambda c: c.composite, reverse=True)
    vecs = {id(c): _tf(_idea_text(c.idea)) for c in pool}
    picked: List[SwarmCandidate] = []
    while pool:
        best, best_val = None, -1e9
        for c in pool:
            sim = max((_cos(vecs[id(c)], vecs[id(p)]) for p in picked), default=0.0)
            val = lam * c.composite - (1.0 - lam) * sim
            if val > best_val:
                best, best_val = c, val
        picked.append(best)
        pool.remove(best)
    return picked


# ── Obvious-idea fence (optional) ────────────────────────────────────────────
# Novel is relative to what the field would do anyway. One consensus call
# writes those default ideas down; scouts are told to avoid them, and each
# candidate is scored on its distance from the nearest one.

FENCE_PENALTY_AT = 0.55    # obviousness at or above this is flagged as a restatement

_FENCE_SYSTEM = (
    "You are the consensus agent of a research-ideation swarm. Write down the "
    "ideas that most researchers in this field would propose first on the "
    "topic: the incremental, already-crowded next papers. Be concrete and "
    "honest; do not try to be creative. The swarm will use your list as a "
    "fence to steer away from."
)


def _fence_prompt(topic: str, n: int, papers: Optional[List[Dict[str, Any]]] = None) -> str:
    lit = ""
    if papers:
        lit = ("Recently published work on this topic (ideas that merely extend these are obvious):\n"
               + "\n".join(f"- {p['title']}" for p in papers[:8]) + "\n\n")
    return (
        f"Topic: {topic}\n\n" + lit +
        f"List the {n} most obvious research ideas on this topic.\n"
        "Return JSON:\n"
        '{"obvious": [{"title": "<an obvious idea title>", '
        '"summary": "<one sentence on the obvious method and claim>"}, ...]}'
    )


def predict_obvious(topic: str, client: Any, n: int,
                    papers: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, str]]:
    """One consensus call → up to n obvious ideas. Empty on any failure."""
    if n <= 0 or not _client_ready(client):
        return []
    try:
        resp = client.call(system=_FENCE_SYSTEM, user=_fence_prompt(topic, n, papers),
                           max_tokens=700, temperature=0.3, json_mode=True)
    except Exception:  # noqa: BLE001
        return []
    if not getattr(resp, "success", False):
        return []
    obj = _parse_json(getattr(resp, "text", "") or "") or {}
    out: List[Dict[str, str]] = []
    seen: set = set()
    for o in obj.get("obvious") or []:
        if not isinstance(o, dict):
            continue
        title = re.sub(r"\s+", " ", str(o.get("title") or "")).strip()
        if not title or title.lower() in seen:
            continue
        seen.add(title.lower())
        out.append({"title": title[:160],
                    "summary": re.sub(r"\s+", " ", str(o.get("summary") or "")).strip()[:300]})
        if len(out) >= n:
            break
    return out


def fenced_topic(topic: str, obvious: List[Dict[str, str]],
                 papers: Optional[List[Dict[str, Any]]] = None) -> str:
    """The topic a scout sees when the fence is up and/or recent work is known."""
    bits = []
    if obvious:
        bits.append(f"avoid the obvious: {'; '.join(o['title'] for o in obvious[:5])}")
    if papers:
        bits.append(f"already published, go beyond: {literature_brief(papers)}")
    return f"{topic} ({'; '.join(bits)})" if bits else topic


def obviousness(idea: Dict[str, Any], obvious: List[Dict[str, str]],
                vecs: Optional[List[Dict[str, float]]] = None) -> Tuple[float, str]:
    """(max lexical similarity to any obvious idea, that idea's title)."""
    if not obvious:
        return 0.0, ""
    v = _tf(_idea_text(idea))
    vecs = vecs or [_tf(f"{o['title']} {o.get('summary', '')}") for o in obvious]
    best, title = 0.0, ""
    for o, ov in zip(obvious, vecs):
        sim = _cos(v, ov)
        if sim > best:
            best, title = sim, o["title"]
    return round(best, 4), title


def apply_fence(cands: List[SwarmCandidate], obvious: List[Dict[str, str]],
                weights: Optional[Dict[str, float]] = None) -> int:
    """Score every candidate's distance from the fence. Returns how many
    were flagged as restating an obvious idea."""
    if not obvious:
        return 0
    vecs = [_tf(f"{o['title']} {o.get('summary', '')}") for o in obvious]
    flagged = 0
    for c in cands:
        sim, title = obviousness(c.idea, obvious, vecs)
        c.scores["obviousness"] = sim
        c.scores["beyond_obvious"] = round(1.0 - sim, 4)
        c.nearest_obvious = title
        if sim >= FENCE_PENALTY_AT:
            flagged += 1
            if not any(n.startswith("fence:") for n in c.notes):
                c.notes.append(f"fence: close to the obvious idea “{title}”")
        c.composite = composite_score(c.scores, weights)
    return flagged


# ── Literature scout (optional) ──────────────────────────────────────────────
# "Novel" means new relative to what exists, and the model's memory stops at
# its training cutoff. One scout call looks up recent work on the topic:
# Anthropic's server-side web search when the provider supports it, else the
# free paper APIs prior_art uses (arXiv, Semantic Scholar, OpenAlex). The
# papers feed the fence (published work counts as "obvious"), the scouts'
# brief, the grounding gate (real baselines to name) and each idea's evidence.

LITERATURE_MODEL = "claude-haiku-4-5"   # cheap model reads the search results
LITERATURE_MAX_SEARCHES = 2

_LIT_PROMPT = (
    "Search the web for the most relevant research papers and preprints from the last "
    "two years on this topic: {topic}\n\n"
    "Return ONLY a JSON object, no prose: "
    '{{"papers": [{{"title": "<exact paper title>", "year": <year or null>, '
    '"url": "<link>", "finding": "<one sentence: what it did and found>"}}, ...]}} '
    "with up to {n} papers, most relevant first. Only list papers you saw in the search results."
)


def _lit_from_web(topic: str, client: Any, n: int) -> List[Dict[str, Any]]:
    fn = getattr(client, "web_search", None)
    if not callable(fn):
        return []
    kw: Dict[str, Any] = {"max_uses": LITERATURE_MAX_SEARCHES, "max_tokens": 1800}
    model = getattr(client, "model", "")
    try:
        from claude_provider import AVAILABLE_MODELS
        if LITERATURE_MODEL in AVAILABLE_MODELS and model != LITERATURE_MODEL:
            kw["model_override"] = LITERATURE_MODEL
    except Exception:  # noqa: BLE001
        pass
    res = fn(_LIT_PROMPT.format(topic=topic, n=n), **kw)
    if not isinstance(res, dict) or not res.get("success"):
        return []
    urls = {str(x.get("url") or "") for x in res.get("sources") or []}
    obj = _parse_json(res.get("text") or "") or {}
    out: List[Dict[str, Any]] = []
    for p in obj.get("papers") or []:
        if not isinstance(p, dict) or not str(p.get("title") or "").strip():
            continue
        url = str(p.get("url") or "").strip()
        out.append({
            "title": re.sub(r"\s+", " ", str(p["title"])).strip()[:300],
            "year": p.get("year") if isinstance(p.get("year"), int) else None,
            "url": url if re.match(r"(?i)^https?://", url) else "",
            "finding": re.sub(r"\s+", " ", str(p.get("finding") or "")).strip()[:400],
            "seen_in_search": url in urls,
            "source": "web_search",
        })
    if not out:
        # The model answered in prose: keep the raw search results instead.
        out = [{"title": x["title"], "year": None, "url": x["url"], "finding": "",
                "seen_in_search": True, "source": "web_search"}
               for x in res.get("sources") or [] if x.get("title")]
    return out[:n]


def _lit_from_paper_apis(topic: str, n: int) -> List[Dict[str, Any]]:
    try:
        import prior_art
        runnable = [("arxiv", prior_art._from_arxiv), ("semantic_scholar", prior_art._from_semantic_scholar),
                    ("openalex", prior_art._from_openalex)]
        try:
            import literature
            dl = literature.deadline_s() or 8.0
        except Exception:  # noqa: BLE001
            dl = 8.0
        # A deadline here too: without one the topic scout waited for the
        # slowest (often rate-limited) source.
        results = prior_art._run_sources(runnable, topic, max(3, n), deadline_s=dl)
    except Exception:  # noqa: BLE001
        return []
    hits = []
    for _src, r in results:
        if isinstance(r, list):
            hits.extend(r)
    try:
        import prior_art
        hits = prior_art.dedupe_hits(hits)
    except Exception:  # noqa: BLE001
        pass
    hits.sort(key=lambda h: (h.year or 0), reverse=True)
    return [{"title": h.title[:300], "year": h.year, "url": h.url,
             "finding": (h.abstract or "")[:300], "seen_in_search": True, "source": h.source}
            for h in hits[:n]]


def scout_literature(topic: str, client: Any, n: int = 8) -> Tuple[List[Dict[str, Any]], str]:
    """(recent papers, how they were found). Empty list when nothing answered."""
    if n <= 0:
        return [], ""
    papers = _lit_from_web(topic, client, n) if _client_ready(client) else []
    if papers:
        return papers, "web_search"
    papers = _lit_from_paper_apis(topic, n)
    return (papers, "paper_search") if papers else ([], "")


def literature_brief(papers: List[Dict[str, Any]], k: int = 4) -> str:
    return "; ".join(p["title"][:90] for p in papers[:k])


# ── Grounding gate (optional) ────────────────────────────────────────────────
# The real-model benchmark (2026-10-17) found the fence and tournament push
# ideas away from the obvious but also away from concrete, testable claims:
# fewer ideas named a baseline, and a blind judge rated their impact lower.
# The gate makes every top idea state (1) a named baseline it must beat,
# (2) an impact claim with a mechanism (who changes what, and why it would
# work), and (3) a measurable result that would refute it. One call fills
# what is missing without touching the creative core; ideas that still fail,
# or whose own grounding says the cheap baseline would win, leave the list.

GROUNDED_WEIGHT = 0.15
BASELINE_WINS_PENALTY = 0.80
MIN_KEEP_AFTER_PRUNE = 8

_GENERIC_BASELINES = (
    "existing method", "existing approach", "current method", "current approach",
    "standard method", "standard approach", "state of the art", "state-of-the-art",
    "prior work", "previous work", "traditional method", "conventional method",
    "baseline method", "existing baseline", "the baseline", "n/a", "none",
)
_MECHANISM_WORDS = re.compile(r"\b(because|by|via|through|so that|which|since|mechanism|making|thereby|enabl\w+|allow\w*|lets?|caus\w+|leads? to)\b", re.I)
_SPECIFIC_TOKEN = re.compile(r"(\d|\b[A-Za-z]*[a-z][A-Z]\w*|\b[A-Z]{2,}|\w-\w)")


def _has_specific(text: str) -> bool:
    """A number, acronym, CamelCase or hyphenated name, or a capitalised word
    that does not just start a sentence ("BM25", "GPT-4", "LoRA", "Med-PaLM",
    "Retrieval with Contriever")."""
    if _SPECIFIC_TOKEN.search(text or ""):
        return True
    toks = re.findall(r"[A-Za-z][\w']*|[.!?;:]", text or "")
    for prev, tok in zip(toks, toks[1:]):
        if tok[0].isupper() and prev not in (".", "!", "?", ";", ":"):
            return True
    return False


def _words(text: Any) -> int:
    return len(str(text or "").split())


def grounding_gaps(idea: Dict[str, Any]) -> List[str]:
    """Which of "baseline", "impact", "falsification" the idea lacks.

    baseline       baseline_to_beat names something concrete: at least three
                   words, a capitalised name, acronym or number, and not only
                   a generic phrase like "existing methods"
    impact         impact_claim of at least eight words with a mechanism word
                   (because, by, via, so that, enables ...)
    falsification  falsification_criterion of at least six words"""
    gaps: List[str] = []
    base = str(idea.get("baseline_to_beat") or "").strip()
    base_low = base.lower()
    generic_only = any(g in base_low for g in _GENERIC_BASELINES) and not _has_specific(
        re.sub("|".join(re.escape(g) for g in _GENERIC_BASELINES), "", base, flags=re.I))
    if _words(base) < 3 or generic_only or not _has_specific(base):
        gaps.append("baseline")
    imp = str(idea.get("impact_claim") or "").strip()
    if _words(imp) < 8 or not _MECHANISM_WORDS.search(imp):
        gaps.append("impact")
    if _words(idea.get("falsification_criterion")) < 6:
        gaps.append("falsification")
    return gaps


def grounded_score(idea: Dict[str, Any]) -> float:
    return round(1.0 - len(grounding_gaps(idea)) / 3.0, 4)


_GROUND_SYSTEM = (
    "You are the grounding agent of a research-ideation swarm. A bold idea is only "
    "useful if a researcher can tell whether it worked and why it matters. For the idea "
    "below, write: the strongest concrete baseline it must beat (a named method, model, "
    "system or published result, not 'existing methods'); an impact claim that says who "
    "would change what if it works and the mechanism that makes it work; and the "
    "measurable result that would refute it, with a number. Keep the idea's creative "
    "core exactly as it is. Be honest: if that cheap baseline would plausibly match the "
    "idea, say so."
)


def _ground_prompt(idea: Dict[str, Any], topic: str, papers: List[Dict[str, Any]]) -> str:
    lit = ""
    if papers:
        lit = ("Real related work a literature search found (when one is the right baseline, "
               "name it in baseline_to_beat as [P#]; do not invent a citation):\n" + "\n".join(
                   f"[P{i}] {p['title']}" + (f" ({p['year']})" if p.get("year") else "")
                   + (f": {(p.get('finding') or p.get('abstract') or '')[:200]}"
                      if (p.get("finding") or p.get("abstract")) else "")
                   for i, p in enumerate(papers[:6], 1)) + "\n\n")
    return (
        lit + _judge_prompt(idea, topic)
        + "\nReturn JSON:\n"
        '{"baseline_to_beat": "<named baseline and the number it reaches, if known>", '
        '"impact_claim": "<who changes what if this works, and the mechanism>", '
        '"falsification_criterion": "<the measurable result that would refute it>", '
        '"baseline_likely_wins": <true or false>, '
        '"why": "<one sentence on the honest comparison>"}'
    )


def ground_candidate(cand: SwarmCandidate, topic: str, client: Any,
                     papers: Optional[List[Dict[str, Any]]] = None) -> Optional[Dict[str, Any]]:
    """One grounding call. Returns the parsed fields or None."""
    if not _client_ready(client):
        return None
    try:
        resp = client.call(system=_GROUND_SYSTEM, user=_ground_prompt(cand.idea, topic, papers or []),
                           max_tokens=700, temperature=0.3, json_mode=True)
    except Exception as e:  # noqa: BLE001
        cand.notes.append(f"grounding failed: {type(e).__name__}")
        return None
    if not getattr(resp, "success", False):
        return None
    obj = _parse_json(getattr(resp, "text", "") or "")
    if not obj:
        return None
    out: Dict[str, Any] = {}
    for k in ("baseline_to_beat", "impact_claim", "falsification_criterion", "why"):
        v = obj.get(k)
        if isinstance(v, str) and v.strip():
            out[k] = re.sub(r"\s+", " ", v).strip()[:600]
    blw = obj.get("baseline_likely_wins")
    out["baseline_likely_wins"] = blw is True or str(blw).strip().lower() == "true"
    if papers and out.get("baseline_to_beat"):
        import literature
        shown = list(papers[:6])
        bp = literature.citation(literature.resolve_citation(out["baseline_to_beat"], shown))
        if bp:
            out["baseline_paper"] = bp
        out["baseline_to_beat"] = literature.expand_refs(out["baseline_to_beat"], shown)
    return out


def apply_grounding(cand: SwarmCandidate, g: Dict[str, Any]) -> None:
    """Fill only the fields the idea lacks (or has in a generic form)."""
    gaps = grounding_gaps(cand.idea)
    field_of = {"baseline": "baseline_to_beat", "impact": "impact_claim",
                "falsification": "falsification_criterion"}
    for gap in gaps:
        k = field_of[gap]
        if g.get(k):
            cand.idea[k] = g[k]
            if k == "baseline_to_beat" and g.get("baseline_paper"):
                cand.idea["baseline_paper"] = g["baseline_paper"]
    if g.get("why"):
        cand.idea["grounding_note"] = g["why"]
    cand.idea["baseline_likely_wins"] = bool(g.get("baseline_likely_wins"))


# ── Pairwise novelty tournament (optional) ───────────────────────────────────
# Absolute 0..1 scores from one judge call are noisy and compress at the
# top. Head-to-head comparisons are easier to judge and harder to game, so
# the top-k ideas play a round robin. Every pair is played twice with the
# order swapped; a judge that always prefers the first idea it reads only
# produces draws, never a fake winner.

ELO_START = 1000.0
ELO_K = 24.0
MAX_TOURNAMENT = 8          # 8 players = 28 pairs = 56 short calls

_TOURNAMENT_SYSTEM = (
    "You are the tournament judge of a research-ideation swarm. Two ideas "
    "on the same topic meet head to head. Pick the one a top-venue area "
    "chair would call more genuinely novel while still testable within a "
    "year. Ignore length and polish; reward a non-obvious mechanism, a "
    "falsifiable claim and a real gap. Ties are not allowed."
)


def _match_prompt(a: Dict[str, Any], b: Dict[str, Any], topic: str) -> str:
    def _brief(d: Dict[str, Any]) -> str:
        return (f"Title: {d.get('title', '')}\n"
                f"Hypothesis: {d.get('hypothesis', '')}\n"
                f"Method: {str(d.get('method', ''))[:600]}\n")
    return (
        f"Topic: {topic}\n\n"
        f"Idea A\n{_brief(a)}\nIdea B\n{_brief(b)}\n"
        "Return JSON:\n"
        '{"winner": "<one of: A, B>", "reason": "<one sentence on why the winner is more novel>"}'
    )


def judge_match(a: SwarmCandidate, b: SwarmCandidate, topic: str, client: Any) -> Optional[Tuple[str, str]]:
    """One ordered match: ('A' | 'B', reason) or None when the call failed."""
    try:
        resp = client.call(system=_TOURNAMENT_SYSTEM, user=_match_prompt(a.idea, b.idea, topic),
                           max_tokens=200, temperature=0.2, json_mode=True)
    except Exception:  # noqa: BLE001
        return None
    if not getattr(resp, "success", False):
        return None
    obj = _parse_json(getattr(resp, "text", "") or "") or {}
    w = str(obj.get("winner") or "").strip().upper()[:1]
    if w not in ("A", "B"):
        return None
    return w, str(obj.get("reason") or "").strip()[:300]


def _elo(ra: float, rb: float, score_a: float) -> Tuple[float, float]:
    ea = 1.0 / (1.0 + 10 ** ((rb - ra) / 400.0))
    return ra + ELO_K * (score_a - ea), rb + ELO_K * ((1.0 - score_a) - (1.0 - ea))


def run_tournament(players: List[SwarmCandidate], topic: str, client: Any,
                   workers: int = 4, timeout_s: Optional[float] = None) -> List[Dict[str, Any]]:
    """Round robin with swapped replays. Fills each player's .tournament
    ({elo, wins, losses, draws, games, win_rate, best_win}) and returns the
    match log (each entry's "votes" counts the judge calls that answered).
    A pair whose two calls disagree, or where one failed, is a draw (not
    counted when both calls failed)."""
    pairs = [(i, j) for i in range(len(players)) for j in range(i + 1, len(players))]
    jobs = [(i, j, False) for i, j in pairs] + [(i, j, True) for i, j in pairs]

    def _play(job: Tuple[int, int, bool]) -> Optional[Tuple[str, str]]:
        i, j, swapped = job
        a, b = (players[j], players[i]) if swapped else (players[i], players[j])
        return judge_match(a, b, topic, client)

    outs = _pmap(_play, jobs, workers, timeout_s=timeout_s)
    by_pair: Dict[Tuple[int, int], List[Tuple[Optional[int], str]]] = {p: [] for p in pairs}
    for (i, j, swapped), res in zip(jobs, outs):
        if isinstance(res, Exception) or not res:
            by_pair[(i, j)].append((None, ""))
            continue
        w, reason = res
        first, second = (j, i) if swapped else (i, j)
        by_pair[(i, j)].append((first if w == "A" else second, reason))

    rec = {k: {"elo": ELO_START, "wins": 0, "losses": 0, "draws": 0, "games": 0, "best_win": ""}
           for k in range(len(players))}
    log: List[Dict[str, Any]] = []
    for (i, j) in pairs:                       # deterministic order → reproducible Elo
        votes = [v for v, _ in by_pair[(i, j)] if v is not None]
        if not votes:
            continue
        reasons = [r for v, r in by_pair[(i, j)] if v is not None and r]
        if len(votes) == 2 and votes[0] == votes[1]:
            winner = votes[0]
        else:
            winner = None                      # flipped with the order, or one call failed: a draw
        score_i = 1.0 if winner == i else 0.0 if winner == j else 0.5
        rec[i]["elo"], rec[j]["elo"] = _elo(rec[i]["elo"], rec[j]["elo"], score_i)
        for k in (i, j):
            rec[k]["games"] += 1
        if winner is None:
            rec[i]["draws"] += 1
            rec[j]["draws"] += 1
        else:
            loser = j if winner == i else i
            rec[winner]["wins"] += 1
            rec[loser]["losses"] += 1
            if reasons and not rec[winner]["best_win"]:
                rec[winner]["best_win"] = f"beat “{players[loser].title}”: {reasons[0]}"
        log.append({"a": players[i].title, "b": players[j].title,
                    "winner": players[winner].title if winner is not None else None,
                    "split": winner is None, "reason": reasons[0] if reasons else "",
                    "votes": len(votes)})
    for k, p in enumerate(players):
        r = rec[k]
        r["elo"] = round(r["elo"], 1)
        r["win_rate"] = round((r["wins"] + 0.5 * r["draws"]) / r["games"], 3) if r["games"] else 0.5
        p.tournament = r
    return log


# ── Evolve the winner (optional) ─────────────────────────────────────────────
# The tournament names a champion; evolution keeps pushing it. Each
# generation applies two different mutation operators, judges the children
# like any idea, and lets the best child challenge its parent head to head
# (twice, order swapped). A child replaces the parent only when it wins
# both orders, so the champion can only move to something a judge
# consistently prefers.

MUTATIONS: Dict[str, str] = {
    "far_transfer": "Rebuild the core mechanism around a working mechanism from a distant field "
                    "(biology, economics, physics, logistics, linguistics); name the field and the mapping.",
    "invert": "Reverse the key assumption the idea still shares with the field and redesign the "
              "study so the reversed assumption is what gets tested.",
    "extreme": "Push one design axis (data scale, latency, cost, population, time horizon) to its "
               "limit and redesign the idea for that regime.",
    "sharpen": "Keep the idea but make its claim sharper: a numeric falsification criterion, the "
               "cheapest experiment that could kill it in a week, and the baseline it must beat.",
    "combine": "Fuse the idea with the most surprising neighbouring idea listed below so the "
               "result does something neither does alone.",
}

_MUTATE_SYSTEM = (
    "You are the mutation agent of a research-ideation swarm. You take the current champion "
    "idea and apply exactly one mutation operator to produce a bolder variant. Keep it "
    "testable within a year; do not retreat to a safer, more ordinary idea."
)


def _mutate_prompt(idea: Dict[str, Any], op: str, topic: str, neighbours: List[str],
                   obvious: List[Dict[str, str]]) -> str:
    extra = ""
    if op == "combine" and neighbours:
        extra += "Neighbouring ideas:\n" + "\n".join(f"- {t}" for t in neighbours[:4]) + "\n"
    if obvious:
        extra += "Stay away from these obvious ideas:\n" + "\n".join(f"- {o['title']}" for o in obvious[:5]) + "\n"
    return (
        _judge_prompt(idea, topic)
        + f"\nMutation operator ({op}): {MUTATIONS[op]}\n" + extra
        + "Return JSON:\n"
        '{"title": "<mutated title>", "motivation": "<motivation>", "hypothesis": "<hypothesis>", '
        '"method": "<method with the core mechanism defined>", "expected_outcome": "<expected outcome>", '
        '"risk_assessment": "<risks and controls>", '
        '"falsification_criterion": "<the measurable result that would refute it>", '
        '"mutation_note": "<one sentence on what the mutation changed>"}'
    )


def mutate_candidate(cand: SwarmCandidate, op: str, topic: str, client: Any,
                     neighbours: Optional[List[str]] = None,
                     obvious: Optional[List[Dict[str, str]]] = None) -> Optional[Dict[str, Any]]:
    """One mutation call → a child idea dict, or None."""
    try:
        resp = client.call(system=_MUTATE_SYSTEM,
                           user=_mutate_prompt(cand.idea, op, topic, neighbours or [], obvious or []),
                           max_tokens=1100, temperature=0.8, json_mode=True)
    except Exception:  # noqa: BLE001
        return None
    if not getattr(resp, "success", False):
        return None
    obj = _parse_json(getattr(resp, "text", "") or "")
    if not obj or not str(obj.get("title") or "").strip():
        return None
    child = dict(cand.idea)
    for k in _REVISION_FIELDS:
        v = obj.get(k)
        if isinstance(v, str) and v.strip():
            child[k] = v.strip()
    child["mutation_operator"] = op
    if str(obj.get("mutation_note") or "").strip():
        child["mutation_note"] = str(obj["mutation_note"]).strip()[:300]
    child["evolved_from"] = cand.title
    return child


def _duel(a: SwarmCandidate, b: SwarmCandidate, topic: str, client: Any) -> Tuple[int, str]:
    """a vs b twice (order swapped). Returns (wins of a in 0..2, a reason)."""
    wins, reason = 0, ""
    r1 = judge_match(a, b, topic, client)
    if r1 and r1[0] == "A":
        wins, reason = wins + 1, r1[1]
    r2 = judge_match(b, a, topic, client)
    if r2 and r2[0] == "B":
        wins, reason = wins + 1, reason or r2[1]
    return wins, reason


# ── Why-novel narrative ──────────────────────────────────────────────────────

def _why_novel(cand: SwarmCandidate, critique: Optional[Any], prior: Optional[Dict[str, Any]]) -> str:
    bits: List[str] = []
    skill = SKILLS.get(cand.skill)
    if skill:
        bits.append(f"Produced by the {skill.label} agent, which {skill.operator}.")
    elif cand.skill == CROSSOVER_SKILL_ID and cand.parents:
        bits.append(
            "Combined from two top ideas that came from different agents: "
            + " × ".join(cand.parents[:2]) + "."
        )
    if critique is not None:
        verdict = getattr(critique, "overall_verdict", "") or ""
        orig = getattr(critique, "originality_score", None)
        if verdict:
            bits.append(f"Adversarial critic verdict: {verdict}"
                        + (f" (originality {orig:.2f})." if isinstance(orig, (int, float)) else "."))
        cited = list(getattr(critique, "prior_work_papers", []) or [])[:1]
        if cited and cited[0].get("title"):
            bits.append(f"The critic found it echoes “{cited[0]['title']}”.")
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
    if cand.angle:
        bits.append(f"Angle of attack: {cand.angle}.")
    if "beyond_obvious" in cand.scores and cand.nearest_obvious:
        bits.append(f"Distance from the obvious: {cand.scores['beyond_obvious']:.2f} "
                    f"(closest obvious idea: “{cand.nearest_obvious}”).")
    if cand.prior_work:
        top = cand.prior_work[0]
        bits.append(f"Nearest paper a literature search found: “{top.get('title', '')}”"
                    + (f" ({top['year']})" if top.get("year") else "")
                    + (f", similarity {top['similarity']:.2f}" if isinstance(top.get("similarity"), (int, float)) else "")
                    + ".")
    bp = cand.idea.get("baseline_paper") if isinstance(cand.idea, dict) else None
    if bp and bp.get("title"):
        bits.append(f"Baseline to beat is a real paper: “{bp['title']}”"
                    + (f" ({bp['year']})" if bp.get("year") else "") + ".")
    if cand.evidence and not cand.prior_work and not (prior and prior.get("verdict") not in (None, "unchecked")):
        top = cand.evidence[0]
        bits.append(f"Nearest paper in the offline index: “{top['title']}”"
                    + (f" ({top['year']})" if top.get("year") else "")
                    + f", similarity {top['similarity']:.2f}; a live search may find closer work.")
    evo = [e for e in (cand.evolution or []) if e.get("accepted")]
    if evo:
        bits.append(f"Evolved over {len(evo)} accepted generation(s) ("
                    + " → ".join(e["operator"] for e in evo) + "), each child beating its parent "
                    "head to head in both orders"
                    + (f"; last change: {evo[-1]['note']}" if evo[-1].get("note") else "") + ".")
    t = cand.tournament or {}
    if t.get("games"):
        bits.append(f"Head-to-head: {t['wins']} win(s), {t['losses']} loss(es), {t['draws']} draw(s)"
                    + (f"; {t['best_win']}" if t.get("best_win") else "") + ".")
    rv = cand.review or {}
    if rv:
        line = f"Novelty review: {rv.get('verdict', 'revise')}."
        if rv.get("strongest_contribution"):
            line += f" Strongest contribution: {rv['strongest_contribution']}."
        if rv.get("nearest_competitor"):
            line += f" Nearest competitor: {rv['nearest_competitor']}."
        bits.append(line)
        if cand.revised:
            note = cand.idea.get("revision_note")
            bits.append("Revised to answer the review" + (f": {note}" if note else "."))
    judge_note = next((n for n in cand.notes if n.startswith("Judge:")), None)
    if judge_note:
        bits.append(judge_note)
    return " ".join(bits)


# ── Main entry point ─────────────────────────────────────────────────────────

def _estimate_calls(cfg: SwarmConfig) -> int:
    try:
        from novelty_swarm_ui import estimate_calls
        return int(estimate_calls(cfg))
    except Exception:  # noqa: BLE001
        return len(cfg.skills) * max(1, int(cfg.n_per_skill)) * max(1, int(cfg.rounds)) * 4 + 20


def _ensure_headroom(client: Any, cfg: SwarmConfig) -> None:
    """A client with a lifetime call budget (claude_provider) bricks a
    long-lived server once spent. Give this run room for about twice the
    estimated calls (the estimate is rough); run_swarm still meters the
    run itself via _calls_made before/after."""
    budget = getattr(client, "call_budget", None)
    made = getattr(client, "_calls_made", None)
    if not isinstance(budget, int) or not isinstance(made, int):
        return
    need = 2 * _estimate_calls(cfg) + 20
    lk = getattr(client, "_lock", None)
    try:
        if lk is not None:
            with lk:
                if client.call_budget - client._calls_made < need:
                    client.call_budget = client._calls_made + need
        elif budget - made < need:
            client.call_budget = made + need
    except Exception:  # noqa: BLE001 — headroom is best effort
        pass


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
    cfg = _limits_for(client, cfg, len(skills))
    result.config = cfg.to_dict()
    _ensure_headroom(client, cfg)
    calls_before = getattr(client, "_calls_made", None)
    lit_tool = None
    if cfg.lit_tool:
        try:
            import literature
            lit_tool = literature.LiteratureTool(client, web_budget=cfg.lit_web_budget)
        except Exception:  # noqa: BLE001 — the swarm runs without it
            lit_tool = None
    stage_timeout = cfg.stage_timeout_s
    rng = random.Random(cfg.seed)
    n_per_skill = max(1, int(cfg.n_per_skill))
    workers = max(1, int(cfg.max_workers))
    for s in skills:
        result.skill_stats.setdefault(s, SkillStats(skill=s))
    emit("start", f"Swarm of {len(skills)} skill agents on “{topic}”",
         skills=skills, rounds=cfg.rounds, n_per_skill=n_per_skill)

    all_cands: List[SwarmCandidate] = []
    used_llm_judge = False

    # ── Strategist (optional) ───────────────────────────────────────────
    skill_angle: Dict[str, Dict[str, str]] = {}
    if cfg.plan:
        emit("plan", "Planner mapping angles of attack")
        angles = plan_angles(topic, client, n=min(len(skills), 6), quality=cfg.quality_bar)
        if angles:
            result.llm_calls += 1
            result.angles = angles
            for i, s in enumerate(skills):
                skill_angle[s] = angles[i % len(angles)]
            emit("plan", f"{len(angles)} angle(s): " + " · ".join(a["angle"][:60] for a in angles),
                 angles=angles)
        else:
            emit("plan", "Strategist returned no angles; scouting the bare topic", ok=False)

    # ── Literature scout (optional) ─────────────────────────────────────
    if cfg.literature:
        emit("literature", "Literature scout searching for recent work on the topic")
        try:
            result.literature, result.literature_source = scout_literature(
                topic, client, max(1, int(cfg.literature_max)))
        except Exception as e:  # noqa: BLE001 — the swarm runs without it
            result.literature, result.literature_source = [], ""
            emit("literature", f"literature scout failed: {type(e).__name__}", ok=False)
        if result.literature_source == "web_search":
            result.llm_calls += 1
        if result.literature:
            emit("literature", f"Found {len(result.literature)} recent paper(s) "
                 f"({'web search' if result.literature_source == 'web_search' else 'paper search'}): "
                 + " · ".join(p["title"][:50] for p in result.literature[:3]),
                 papers=len(result.literature))
            try:
                import paper_index
                paper_index.remember([{"title": p["title"], "abstract": p.get("finding", ""),
                                       "year": p.get("year"), "url": p.get("url", ""),
                                       "source": p.get("source", "live")} for p in result.literature])
            except Exception:  # noqa: BLE001
                pass
        else:
            emit("literature", "No recent papers found (search unavailable); continuing without", ok=False)

    # ── Literature tool: each scout looks up its own angle (optional) ───
    skill_papers: Dict[str, List[Dict[str, Any]]] = {}
    if lit_tool is not None and cfg.lit_scouts:
        import literature
        emit("literature", "Scouts searching arXiv, Semantic Scholar, OpenAlex and Crossref for their angles")
        queries: Dict[str, str] = {}
        for s in skills:
            ang = skill_angle.get(s)
            q = topic if not ang else " ".join(f"{topic} {ang['angle']}".split()[:16])
            queries[s] = q
        uniq = list(dict.fromkeys(queries.values()))
        outs = _pmap(lambda q: lit_tool.search(q, limit=5, agent="scout", purpose="ideation"), uniq,
                     min(workers, 4), timeout_s=stage_timeout)
        found = {q: (o if isinstance(o, list) else []) for q, o in zip(uniq, outs)}
        for s, q in queries.items():
            skill_papers[s] = found.get(q, [])
        topic_papers = found.get(topic) or literature.merge(*found.values(), cap=6)
        if not result.literature:
            live = [p for p in topic_papers if p.get("via") != "offline_index"]
            if live:
                result.literature = [{"title": p["title"], "year": p.get("year"), "url": p.get("url", ""),
                                      "finding": p.get("abstract", "")[:300], "seen_in_search": True,
                                      "source": p.get("source", "")} for p in live]
                result.literature_source = "paper_search"
        n_found = len({p["title"] for v in found.values() for p in v})
        vias = sorted({p.get("via", "") for v in found.values() for p in v} - {""})
        emit("literature", f"Scouts found {n_found} paper(s) to go beyond"
             + (f" (via {', '.join(vias)})" if vias else " (no source answered)"),
             ok=bool(n_found), papers=n_found)

    # ── Obvious-idea fence (optional) ───────────────────────────────────
    if cfg.fence:
        emit("fence", "Consensus agent listing the ideas everyone would propose first")
        result.obvious = predict_obvious(topic, client, max(1, int(cfg.fence_size)), result.literature)
        if result.obvious:
            result.llm_calls += 1
            emit("fence", f"Steering away from {len(result.obvious)} obvious idea(s): "
                 + " · ".join(o["title"][:50] for o in result.obvious), obvious=result.obvious)
        else:
            emit("fence", "Consensus agent returned nothing; no fence this run", ok=False)

    # ── Learned round-1 split (optional, no LLM calls) ──────────────────
    learned: Dict[str, int] = {}
    if cfg.ledger_path and cfg.learn and cfg.rounds >= 1:
        try:
            import swarm_ledger
            priors = swarm_ledger.prior_scores(swarm_ledger.load(cfg.ledger_path), skills)
        except Exception as e:  # noqa: BLE001
            priors = {}
            emit("learn", f"agent ledger unavailable: {type(e).__name__}", ok=False)
        if priors:
            prior_stats = {s: SkillStats(skill=s, produced=1, mean_composite=v) for s, v in priors.items()}
            learned = allocate(prior_stats, skills, n_per_skill * len(skills))
            result.learned_allocation = dict(learned)
            emit("learn", "Splitting round 1 by each agent's track record from past runs",
                 allocation=learned)

    # Published work counts as "obvious" for the distance score, so an idea
    # that restates a recent paper is flagged like one that restates the fence.
    fence_items: List[Dict[str, str]] = list(result.obvious) + [
        {"title": p["title"], "summary": p.get("finding", "")} for p in result.literature] \
        if (cfg.fence and result.obvious) else []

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

        outs = _pmap(_judge_one, cands, workers, _progress, timeout_s=stage_timeout)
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
        if fence_items:
            apply_fence(cands, fence_items, cfg.weights)

    # ── Scout rounds ────────────────────────────────────────────────────
    for rnd in range(1, max(1, int(cfg.rounds)) + 1):
        if rnd == 1:
            alloc = learned or {s: n_per_skill for s in skills}
        else:
            alloc = allocate(result.skill_stats, skills, n_per_skill * len(skills))
            emit("allocate", "Re-allocating effort to the skills that scored best",
                 round=rnd, allocation=alloc)
        emit("scout", f"Round {rnd}: {len(skills)} agents scouting in parallel", round=rnd)
        round_cands: List[SwarmCandidate] = []
        # No `with`: the context manager would wait for a hung thread. We
        # bound the whole round by wall clock, then abandon stragglers.
        pool = ThreadPoolExecutor(max_workers=workers)
        cancel = threading.Event()
        futs = {}
        for s in skills:
            n = alloc.get(s, 0)
            if n <= 0:
                continue
            st = result.skill_stats[s]
            st.requested += n
            st.error = None            # a new round gets a clean slate
            ang = skill_angle.get(s)
            brief_papers = result.literature
            if skill_papers.get(s):
                brief_papers = [{"title": p["title"]} for p in skill_papers[s]] + list(result.literature)
            futs[pool.submit(_run_skill, SKILLS[s],
                             fenced_topic(angled_topic(topic, ang), result.obvious, brief_papers)
                             + quality_note(cfg.quality_bar) + language_note(cfg.output_language),
                             n, client, rnd,
                             ang["angle"] if ang else "", topic, cancel)] = s
        def _scout_done(fut: Any) -> None:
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
                extra: Dict[str, Any] = {}
                if cfg.stream_previews and cands:
                    # Unjudged first drafts, so the UI can show ideas while the rest run.
                    extra["preview"] = [{"title": c.title,
                                         "hypothesis": str(c.idea.get("hypothesis") or "")[:300],
                                         "skill": s} for c in cands]
                emit("skill", f"{SKILLS[s].display} returned {len(cands)} idea(s)",
                     skill=s, ok=True, n=len(cands), elapsed=round(el, 1), **extra)
            round_cands.extend(cands)

        # Handle each scout as it finishes (not all at the end), bounded by
        # one wall-clock deadline for the round.
        deadline = time.time() + float(cfg.skill_timeout_s)
        pending = set(futs)
        while pending:
            left = max(0.0, deadline - time.time())
            finished, pending = _fut_wait(pending, timeout=left, return_when=FIRST_COMPLETED)
            if not finished:
                break                                    # deadline passed
            for fut in finished:
                _scout_done(fut)
        for fut in pending:
            s = futs[fut]
            st = result.skill_stats[s]
            st.error = f"timed out after {cfg.skill_timeout_s:.0f}s"
            st.elapsed_s += cfg.skill_timeout_s
            emit("skill", f"{SKILLS[s].display} {st.error}", skill=s, ok=False)
        if pending:
            cancel.set()               # stragglers' next LLM call fails fast instead of billing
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

        def _crit(c: SwarmCandidate) -> Any:
            if lit_tool is None:
                return critique_novelty(c.idea, claude_client=client)
            import literature
            papers = lit_tool.search(literature.idea_query(c.idea), limit=5, agent="critic", purpose="review")
            return critique_novelty(c.idea, claude_client=client, papers=papers)

        outs = _pmap(_crit, cands, workers, _progress, timeout_s=stage_timeout)
        for k, (c, cr) in enumerate(zip(cands, outs)):
            if isinstance(cr, Exception):
                c.notes.append(f"critic failed: {type(cr).__name__}")
            elif getattr(cr, "error", None):
                c.notes.append(f"critic: {cr.error}")
            else:
                critiques[offset + k] = cr
                c.scores["originality"] = round(_unit(getattr(cr, "originality_score", 0.0)), 4)
                c.scores["critic_originality"] = c.scores["originality"]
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
                     cands, min(workers, 4), _progress, timeout_s=stage_timeout)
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
            emit("crossover", f"Combining {len(pairs)} pair(s) of top ideas from different agents")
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
                _score_batch(children, "Combined ideas")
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

    # ── Literature tool: nearest real papers for the top ideas ──────────
    pw_title: Dict[int, str] = {}       # the title each candidate's search was run for
    pw_raw: Dict[int, Tuple[List[Dict[str, Any]], Dict[str, Any]]] = {}   # unfiltered papers + search status

    def _attach_prior_work(cands: List[SwarmCandidate], label: str) -> None:
        import literature
        todo = [c for c in cands if pw_title.get(id(c)) != c.title]
        if not todo:
            return
        outs = _pmap(lambda c: lit_tool.search_with_status(literature.idea_query(c.idea), limit=5,
                                                           agent="prior-work", purpose=label),
                     todo, min(workers, 4), timeout_s=stage_timeout)
        for c, out in zip(todo, outs):
            if isinstance(out, Exception) or not isinstance(out, tuple):
                c.notes.append("prior-work search failed")
                continue
            papers, status = out
            pw_raw[id(c)] = (papers, status)
            c.prior_work = [literature.citation(p) | {"similarity": p.get("similarity", 0.0)}
                            for p in papers if float(p.get("similarity") or 0.0) >= PRIOR_WORK_MIN_SIM][:3]
            pw_title[id(c)] = c.title

    k_pw = min(max(0, int(cfg.lit_prior_work_k)), len(kept))
    if lit_tool is not None and k_pw:
        top_pw = sorted(kept, key=lambda c: c.composite, reverse=True)[:k_pw]
        emit("literature", f"Searching real papers nearest to the top {k_pw} idea(s)")
        _attach_prior_work(top_pw, "prior work")
        n_with = sum(1 for c in top_pw if c.prior_work)
        emit("literature", f"{n_with} of {k_pw} idea(s) have a nearest paper from a search",
             ok=bool(n_with))

    # ── Novelty review + revision of the top ideas (optional) ───────────
    if cfg.review_top_k > 0 and kept:
        top = sorted(kept, key=lambda c: c.composite, reverse=True)[:int(cfg.review_top_k)]
        emit("review", f"Novelty reviewer examining the top {len(top)} idea(s)")
        reviews = _pmap(lambda c: review_candidate(c, topic, client, lit_tool), top, workers,
                        timeout_s=stage_timeout)
        to_revise: List[Tuple[SwarmCandidate, Dict[str, Any]]] = []
        for c, rv in zip(top, reviews):
            if isinstance(rv, Exception) or not rv:
                c.notes.append("novelty review unavailable")
                continue
            with lock:
                result.llm_calls += int(rv.pop("calls", 1) or 1)
            c.review = rv
            for k in REVIEW_AXES:
                if k in rv:
                    c.scores[f"review_{k}"] = rv[k]
            if cfg.revise:
                to_revise.append((c, rv))
        verdicts = [c.review.get("verdict") for c in top if c.review]
        if verdicts:
            emit("review", "Verdicts: " + ", ".join(f"{verdicts.count(v)} {v}" for v in REVIEW_VERDICTS
                                                   if verdicts.count(v)))
        revisions: List[Any] = []
        if to_revise:
            emit("revise", f"Reviser answering the threats in {len(to_revise)} idea(s)")
            revisions = _pmap(lambda pr: revise_candidate(pr[0], pr[1], topic + language_note(cfg.output_language), client,
                                                          quality=cfg.quality_bar), to_revise, workers,
                              timeout_s=stage_timeout)
        accepted = 0
        for (c, rv), new in zip(to_revise, revisions):
            if isinstance(new, Exception) or not new:
                continue
            with lock:
                result.llm_calls += 1
            trial = SwarmCandidate(idea=new, skill=c.skill, round=c.round, parents=list(c.parents),
                                   angle=c.angle)
            _score_batch([trial], "Revisions")
            # The critic and prior-art checks were not re-run on the rewrite;
            # keep their verdicts, since the revision targets rigor, not the core claim.
            if "prior_art" in c.scores:
                trial.scores["prior_art"] = c.scores["prior_art"]
            if "critic_originality" in c.scores:
                trial.scores["originality"] = c.scores.get("originality", trial.scores["originality"])
            trial.composite = composite_score(trial.scores, cfg.weights)
            if trial.composite + 1e-9 >= c.composite:
                old_title = c.title
                c.idea = trial.idea
                for k, v in trial.scores.items():
                    c.scores[k] = v
                c.composite = trial.composite
                c.revised = True
                c.notes.append(f"revised from: {old_title}")
                accepted += 1
            else:
                c.notes.append("revision scored lower; original kept")
        for c in top:
            # The reviewer names a baseline for every idea it reads; ideas whose
            # rewrite was not kept still get it.
            if c.review.get("baseline_to_beat") and not c.idea.get("baseline_to_beat"):
                c.idea["baseline_to_beat"] = c.review["baseline_to_beat"]
                if c.review.get("baseline_paper"):
                    c.idea["baseline_paper"] = c.review["baseline_paper"]
            if c.review.get("verdict") == "stop" and not c.revised:
                c.composite = round(c.composite * STOP_PENALTY, 4)
                c.notes.append("demoted: reviewer verdict stop")
        if to_revise:
            emit("revise", f"{accepted} of {len(to_revise)} revision(s) scored at least as well and replaced the original")

    # ── Second fold: cross-breeds and rewrites can land on a kept idea ──
    if children or any(c.revised for c in kept):
        survivors: List[SwarmCandidate] = []
        surv_vecs: List[Dict[str, float]] = []
        for c in sorted(kept, key=lambda c: c.composite, reverse=True):
            v = _tf(_idea_text(c.idea))
            twin = next((k for k, kv in zip(survivors, surv_vecs)
                         if _cos(v, kv) >= cfg.dedupe_threshold), None)
            if twin is not None:
                c.duplicate_of = twin.title
                result.duplicates.append(c)
            else:
                survivors.append(c)
                surv_vecs.append(v)
        if len(survivors) < len(kept):
            emit("dedupe", f"Folded {len(kept) - len(survivors)} combined idea(s) or revision(s) "
                           "that converged on another idea")
        kept = survivors

    # ── Grounding gate on the top ideas (optional) ──────────────────────
    k_g = min(int(cfg.ground_top_k or 0), len(kept))
    if k_g > 0:
        top_g = sorted(kept, key=lambda c: c.composite, reverse=True)[:k_g]
        need = [c for c in top_g if grounding_gaps(c.idea)]
        emit("ground", f"Grounding agent checking the top {k_g} idea(s) for a named baseline, an impact "
                       f"mechanism and a refutation test; {len(need)} need work")
        def _ground_papers(c: SwarmCandidate) -> List[Dict[str, Any]]:
            if lit_tool is None:
                return result.literature
            import literature
            return literature.merge(c.prior_work, result.literature, cap=6)

        outs = _pmap(lambda c: ground_candidate(c, topic + language_note(cfg.output_language), client, _ground_papers(c)), need, workers,
                     timeout_s=stage_timeout)
        for c, g in zip(need, outs):
            if isinstance(g, Exception) or not g:
                c.notes.append("grounding unavailable")
                continue
            with lock:
                result.llm_calls += 1
            apply_grounding(c, g)
        failing: List[SwarmCandidate] = []
        top_ids = {id(c) for c in top_g}
        for c in kept:
            c.scores["grounded"] = grounded_score(c.idea)
            if c.idea.get("baseline_likely_wins"):
                c.notes.append("grounding: a cheap baseline would plausibly match it")
                c.scores["grounded"] = round(c.scores["grounded"] * BASELINE_WINS_PENALTY, 4)
            c.composite = composite_score(c.scores, cfg.weights)
            if id(c) in top_ids and (grounding_gaps(c.idea) or c.idea.get("baseline_likely_wins")):
                failing.append(c)
        pruned_n = 0
        if cfg.ground_prune and failing:
            for c in sorted(failing, key=lambda c: c.composite):
                if len(kept) <= MIN_KEEP_AFTER_PRUNE:
                    break
                kept = [k for k in kept if k is not c]
                c.notes.append("pruned: failed the grounding gate")
                result.pruned.append(c)
                pruned_n += 1
        emit("ground", f"{k_g - len(failing)} of {k_g} top idea(s) pass the gate"
                       + (f"; pruned {pruned_n}" if pruned_n else ""))

    # ── Lineage nudge: operators whose ideas this person keeps rank a bit higher
    if cfg.operator_weights:
        try:
            import lineage
            nudged = 0
            for c in kept:
                b = lineage.selection_bonus(lineage.operator_of(c), cfg.operator_weights,
                                            strength=float(cfg.lineage_strength))
                if b:
                    c.scores["lineage_bonus"] = b
                    c.composite = round(max(0.0, min(1.0, c.composite + b)), 4)
                    nudged += 1
            if nudged:
                emit("learn", f"Your saves and shares nudged {nudged} idea(s) in the ranking")
        except Exception as e:  # noqa: BLE001 — learning is a bonus, never a failure
            emit("learn", f"could not apply lineage weights: {type(e).__name__}", ok=False)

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

    # ── Pairwise tournament among the top ideas (optional) ──────────────
    k_t = min(int(cfg.tournament_top_k or 0), MAX_TOURNAMENT, len(kept))
    if k_t >= 2:
        players = kept[:k_t]
        n_pairs = k_t * (k_t - 1) // 2
        emit("tournament", f"Top {k_t} ideas play {n_pairs} head-to-head match(es), each twice with the order swapped")
        result.matches = run_tournament(players, topic, client, workers=min(workers, 8),
                                        timeout_s=stage_timeout)
        played = sum(1 for _ in result.matches)
        with lock:
            result.llm_calls += sum(int(m.get("votes", 0)) for m in result.matches)
        # The tournament decides the order inside the top-k block: players
        # swap score slots, so nothing outside the block moves and a later
        # diversity pass still sees the tournament's order.
        slots = sorted((p.composite for p in players), reverse=True)
        standing = sorted(players, key=lambda p: (p.tournament.get("win_rate", 0.5),
                                                  p.tournament.get("elo", ELO_START), p.composite),
                          reverse=True)
        for p, slot in zip(standing, slots):
            if p.tournament.get("games"):
                p.scores["tournament"] = p.tournament["win_rate"]
            p.scores["pre_tournament"] = p.composite
            p.composite = slot
        kept[:k_t] = standing
        splits = sum(1 for m in result.matches if m["split"])
        if played:
            champ = max(players, key=lambda p: (p.tournament.get("win_rate", 0), p.tournament.get("elo", 0)))
            emit("tournament", f"{played} pair(s) decided, {splits} split by order; "
                               f"most wins: {champ.title[:60]}")
        else:
            emit("tournament", "No match could be judged; ranking unchanged", ok=False)

    # ── Evolve the champion (optional) ──────────────────────────────────
    gens = max(0, int(cfg.evolve_generations or 0))
    if gens and kept:
        champ = kept[0]
        emit("evolve", f"Evolving the champion for {gens} generation(s): {champ.title[:60]}")
        accepted_n = 0
        for g in range(1, gens + 1):
            ops = [o for o in MUTATIONS if o != "combine" or len(kept) > 1]
            picks = rng.sample(ops, k=min(2, len(ops)))
            neighbours = [c.title for c in kept[1:5]]
            outs = _pmap(lambda op: mutate_candidate(champ, op, topic + language_note(cfg.output_language), client, neighbours, result.obvious),
                         picks, workers, timeout_s=stage_timeout)
            kids: List[SwarmCandidate] = []
            for op, child in zip(picks, outs):
                if isinstance(child, Exception) or not child:
                    continue
                with lock:
                    result.llm_calls += 1
                kids.append(SwarmCandidate(idea=child, skill=champ.skill, round=champ.round,
                                           parents=[champ.title], angle=champ.angle))
            if not kids:
                champ.evolution.append({"generation": g, "operator": ",".join(picks), "accepted": False,
                                        "title": "", "wins": 0, "reason": "mutation calls failed"})
                emit("evolve", f"Generation {g}: no child was produced", ok=False)
                continue
            _score_batch(kids, f"Generation {g}")
            best = max(kids, key=lambda c: c.composite)
            wins, reason = _duel(best, champ, topic, client)
            with lock:
                result.llm_calls += 2
            ok = wins == 2
            champ.evolution.append({
                "generation": g, "operator": best.idea.get("mutation_operator", ""),
                "title": best.title, "accepted": ok, "wins": wins, "reason": reason,
                "note": best.idea.get("mutation_note", ""), "replaced": champ.title if ok else "",
            })
            if ok:
                accepted_n += 1
                champ.idea = best.idea
                for k2, v in best.scores.items():
                    if k2 not in ("coverage_bonus", "tournament", "pre_tournament"):
                        champ.scores[k2] = v
                champ.composite = round(min(1.0, composite_score(champ.scores, cfg.weights)
                                            + float(champ.scores.get("coverage_bonus", 0.0) or 0.0)), 4)
                champ.nearest_obvious = best.nearest_obvious or champ.nearest_obvious
                champ.notes.append(f"evolved (gen {g}, {best.idea.get('mutation_operator','')})")
            emit("evolve", f"Generation {g}: {best.idea.get('mutation_operator','')} child "
                           + ("beat the champion in both orders and replaced it" if ok
                              else f"won {wins} of 2 and was discarded"))
        emit("evolve", f"{accepted_n} of {gens} generation(s) improved the champion")

    if cfg.diversity_lambda is not None and len(kept) > 2:
        kept = mmr_order(kept, cfg.diversity_lambda)
        emit("diversify", "Ordered the list so near-variants of a higher idea move down")

    # ── Literature tool: refresh rewritten ideas, link baselines ────────
    if lit_tool is not None and kept:
        import literature
        top_ids = {id(c) for c in kept[:k_pw]} if k_pw else set()
        _attach_prior_work([c for c in kept if id(c) in top_ids or c.prior_work], "prior work (rewritten ideas)")
        linked = 0
        for c in kept:
            if c.prior_work and c.idea.get("baseline_to_beat") and not c.idea.get("baseline_paper"):
                bp = literature.citation(literature.resolve_citation(c.idea["baseline_to_beat"], c.prior_work))
                if bp:
                    c.idea["baseline_paper"] = bp
            if c.idea.get("baseline_paper"):
                linked += 1
        result.lit_searches = list(lit_tool.log)
        result.lit_summary = lit_tool.summary()
        result.lit_summary["baselines_linked"] = linked
        result.lit_summary["ideas_with_prior_work"] = sum(1 for c in kept if c.prior_work)
        emit("literature", f"Agents ran {result.lit_summary['searches']} literature search(es); "
                           f"{result.lit_summary['ideas_with_prior_work']} idea(s) cite a nearest paper, "
                           f"{linked} name a real paper as the baseline to beat")

    # ── Round ten helpers: several searches per idea, sharpening ────────
    def _search_many(idea: Dict[str, Any], papers: List[Dict[str, Any]],
                     status: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """idea_cards.search_idea merged with the papers already found."""
        import idea_cards
        more, st2 = idea_cards.search_idea(lit_tool, idea, max(1, int(cfg.novelty_queries or 1)),
                                           limit=5, agent="novelty-check")
        seen: Dict[str, Dict[str, Any]] = {}
        for p in list(more) + list(papers or []):
            key = str(p.get("title") or "").strip().lower()
            if key and (key not in seen or float(p.get("similarity") or 0) > float(seen[key].get("similarity") or 0)):
                seen[key] = p
        merged = sorted(seen.values(), key=lambda p: float(p.get("similarity") or 0), reverse=True)[:5]
        st = dict(st2)
        ans = list(st2.get("answered") or [])
        for s_ in (status or {}).get("answered") or []:
            if s_ not in ans:
                ans.append(s_)
        if ans:
            st["answered"] = ans
        return merged, st

    def _sharpen(labelled: List[SwarmCandidate], k: int, card_kw: Dict[str, Any]) -> None:
        """Rewrite the top k Known / Adjacent ideas away from their closest
        paper; keep a rewrite only when a fresh check says it moved away and
        the judge scores it no worse (cfg.sharpen_max_quality_drop)."""
        import idea_cards
        if lit_tool is None:
            return
        todo = [c for c in labelled if idea_cards.label_key(c.novelty) in ("known", "adjacent")][:k]
        if not todo:
            emit("sharpen", "No top idea came back Known or Adjacent, so none needed sharpening")
            return
        emit("sharpen", f"Sharpening {len(todo)} idea(s) that sit next to a paper, "
                        "then checking them again")
        lang_topic = topic + language_note(cfg.output_language)

        def _one(c: SwarmCandidate) -> Optional[Tuple[Dict[str, Any], Dict[str, Any], Any]]:
            papers, _status = pw_raw.get(id(c), ([], {}))
            new = idea_cards.sharpen_idea(c.idea, c.novelty, papers, lang_topic, client)
            if not new:
                return None
            p2, s2 = idea_cards.search_idea(lit_tool, new, max(1, int(cfg.novelty_queries or 1)),
                                            limit=5, agent="sharpen")
            lab = idea_cards.check_novelty(new, p2, s2, client, lang_topic, **card_kw)
            return new, lab, (p2, s2)

        outs = _pmap(_one, todo, min(workers, 6), timeout_s=stage_timeout)
        kept_n = 0
        for c, out in zip(todo, outs):
            if isinstance(out, Exception) or not out:
                c.notes.append("sharpen: no usable rewrite")
                continue
            new, lab, raw = out
            with lock:
                result.llm_calls += 1 + (1 if lab.get("method") == "model" else 0)
            if not idea_cards.sharpen_gain(c.novelty, lab):
                c.notes.append("sharpen: the rewrite was no further from the papers; original kept")
                continue
            trial = SwarmCandidate(idea=new, skill=c.skill, round=c.round, parents=list(c.parents),
                                   angle=c.angle)
            _score_batch([trial], "Sharpened")
            q_old = float(c.scores.get("quality", 0.0) or 0.0)
            q_new = float(trial.scores.get("quality", 0.0) or 0.0)
            if q_new + 1e-9 < q_old - float(cfg.sharpen_max_quality_drop):
                c.notes.append(f"sharpen: rewrite moved away but scored lower ({q_new:.2f} < {q_old:.2f}); original kept")
                continue
            info = dict(new.get("sharpened") or {})
            info.update(to_label=lab.get("label"), from_similarity=c.novelty.get("max_similarity"),
                        to_similarity=lab.get("max_similarity"))
            new["sharpened"] = info
            for k2, v in trial.scores.items():
                if k2 not in ("coverage_bonus", "tournament", "pre_tournament"):
                    c.scores[k2] = v
            c.composite = round(max(c.composite, composite_score(c.scores, cfg.weights)), 4)
            c.idea = new
            c.novelty = lab
            c.sharpened = info
            pw_raw[id(c)] = raw
            pw_title[id(c)] = c.title
            c.prior_work = [_cite_pw(p) for p in raw[0] if float(p.get("similarity") or 0.0) >= PRIOR_WORK_MIN_SIM][:3]
            c.notes.append(f"sharpened from: {info.get('from_title', '')}")
            kept_n += 1
        emit("sharpen", f"{kept_n} of {len(todo)} sharpened idea(s) moved away from the papers "
                        "and kept their score", ok=True, kept=kept_n, tried=len(todo))
        result.sharpen = {"tried": len(todo), "kept": kept_n}

    def _cite_pw(p: Dict[str, Any]) -> Dict[str, Any]:
        import literature
        return literature.citation(p) | {"similarity": p.get("similarity", 0.0)}

    # ── Idea cards: novelty label, method routes, one-line why ──────────
    if kept and (cfg.novelty_label_k > 0 or cfg.routes_top_k > 0):
        import idea_cards
        card_kw: Dict[str, Any] = {}
        if cfg.card_model:
            try:
                from claude_provider import AVAILABLE_MODELS
                if (cfg.card_model in AVAILABLE_MODELS and getattr(client, "provider_name", None) is None
                        and str(getattr(client, "model", "")).startswith("claude")
                        and getattr(client, "model", "") != cfg.card_model):
                    card_kw["model_override"] = cfg.card_model
            except Exception:  # noqa: BLE001
                pass
        k_lab = min(max(0, int(cfg.novelty_label_k)), len(kept))
        if k_lab:
            to_label = kept[:k_lab]
            if lit_tool is not None:
                missing = [c for c in to_label if id(c) not in pw_raw]
                if missing:
                    _attach_prior_work(missing, "novelty label")
            emit("novelty", f"Labelling the top {k_lab} idea(s) Known, Adjacent or New from the papers found")

            n_q = max(1, int(cfg.novelty_queries or 1))
            if lit_tool is not None and n_q > 1:
                emit("novelty", f"Searching {n_q} ways per idea (title, mechanism, hypothesis) "
                                "so a paper that uses other words is not missed")

            def _label(c: SwarmCandidate) -> Dict[str, Any]:
                papers, status = pw_raw.get(id(c), ([], {}))
                if lit_tool is not None and n_q > 1:
                    papers, status = _search_many(c.idea, papers, status)
                    pw_raw[id(c)] = (papers, status)
                return idea_cards.check_novelty(c.idea, papers, status, client,
                                                topic + language_note(cfg.output_language), **card_kw)
            labels = _pmap(_label, to_label, min(workers, 6), timeout_s=stage_timeout)
            for c, lab in zip(to_label, labels):
                if isinstance(lab, dict):
                    c.novelty = lab
                    if lab.get("method") == "model":
                        result.llm_calls += 1
            counts = {k: sum(1 for c in to_label if (c.novelty or {}).get("label") == k) for k in idea_cards.LABELS}
            emit("novelty", ", ".join(f"{v} {idea_cards.LABEL_STYLE[k]['text'].lower()}"
                                      for k, v in counts.items() if v) or "no labels",
                 ok=counts["unchecked"] < k_lab, counts=counts)
        k_sh = min(max(0, int(cfg.sharpen_top_k or 0)), k_lab)
        if k_sh:
            _sharpen(kept[:k_lab], k_sh, card_kw)
        for c in kept:
            if not c.novelty:
                c.novelty = {"label": "unchecked", "why": "", "closest": [], "method": "not_searched", "sources": []}
        k_rt = min(max(0, int(cfg.routes_top_k)), len(kept))
        if k_rt:
            to_route = kept[:k_rt]
            emit("routes", f"Method designer writing {idea_cards.N_ROUTES} routes for the top {k_rt} idea(s)")
            outs = _pmap(lambda c: idea_cards.design_routes(c.idea, topic + language_note(cfg.output_language),
                                                            client, **card_kw), to_route,
                         min(workers, 6), timeout_s=stage_timeout)
            n_ok = 0
            for c, o in zip(to_route, outs):
                if isinstance(o, dict) and o.get("routes"):
                    c.routes = list(o["routes"])
                    c.plain_summary = str(o.get("plain_summary") or "")
                    n_ok += 1
            result.llm_calls += len(to_route)
            emit("routes", f"{n_ok} of {k_rt} idea(s) have method routes", ok=bool(n_ok))

    if lit_tool is not None and result.lit_searches:
        result.lit_searches = list(lit_tool.log)    # include the label and sharpen searches

    # ── Offline evidence: nearest papers (optional, no LLM calls) ───────
    evidence: Dict[int, List[Dict[str, Any]]] = {}
    if cfg.evidence and kept:
        try:
            import paper_index
            papers = paper_index.load()
            for c in kept:
                evidence[id(c)] = paper_index.nearest(_idea_text(c.idea), k=3, papers=papers)
            result.evidence_index_size = len(papers)
            n_cited = sum(1 for v in evidence.values() if v)
            emit("evidence", f"Cited nearest papers for {n_cited} of {len(kept)} idea(s) "
                             f"from an offline index of {len(papers)} papers")
        except Exception as e:  # noqa: BLE001
            emit("evidence", f"paper index unavailable: {type(e).__name__}", ok=False)

    # ── Narrative + stamping ────────────────────────────────────────────
    idx_of = {id(c): i for i, c in enumerate(all_cands)}
    for rank, c in enumerate(kept, 1):
        i = idx_of.get(id(c))
        c.evidence = evidence.get(id(c), [])
        c.why_novel = _why_novel(c, critiques.get(i) if i is not None else None,
                                 priors.get(i) if i is not None else None)
        try:
            import idea_cards
            c.why_new = idea_cards.one_line_why({"novelty": c.novelty, "angle": c.angle,
                                                 "why_novel": c.why_novel})
        except Exception:  # noqa: BLE001
            c.why_new = ""
        # Copied onto the idea so exports, share pages and the workspace see them.
        if c.why_new:
            c.idea["why_new"] = c.why_new
        if c.routes:
            c.idea["method_routes"] = list(c.routes)
        if c.plain_summary:
            c.idea["plain_summary"] = c.plain_summary
        if c.sharpened:
            c.idea["sharpened"] = dict(c.sharpened)
        if c.novelty:
            # Display string under the same key novelty_agents (PR #23) uses;
            # the full check (closest papers, sources, why) sits next to it.
            c.idea["novelty_label"] = idea_cards.LABEL_STYLE.get(c.novelty.get("label"), idea_cards.LABEL_STYLE["unchecked"])["text"]
            c.idea["novelty_check"] = dict(c.novelty)
        meta = c.idea.get("execution_meta")
        if not isinstance(meta, dict):
            meta = {}
        meta["swarm"] = {
            "skill": c.skill, "round": c.round, "rank": rank, "parents": list(c.parents),
            "scores": dict(c.scores), "composite": c.composite,
            "why_novel": c.why_novel, "topic": topic,
            "angle": c.angle, "review": dict(c.review), "revised": c.revised,
            "nearest_obvious": c.nearest_obvious, "tournament": dict(c.tournament),
            "evolution": list(c.evolution), "evidence": list(c.evidence),
            "prior_work": list(c.prior_work),
            "baseline_paper": c.idea.get("baseline_paper"),
            "novelty": dict(c.novelty), "why_new": c.why_new,
            "sharpened": dict(c.sharpened),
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
    if cfg.ledger_path:
        try:
            import swarm_ledger
            swarm_ledger.record(cfg.ledger_path, result.to_dict())
        except Exception as e:  # noqa: BLE001 — memory is a bonus, never a failure
            emit("learn", f"could not update the agent ledger: {type(e).__name__}", ok=False)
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
    if result.angles:
        lines += ["", "## Angles of attack (strategist)", ""]
        for a in result.angles:
            extra = "; ".join(x for x in (
                f"breaks: {a['assumption_to_break']}" if a.get("assumption_to_break") else "",
                f"borrows from: {a['far_domain']}" if a.get("far_domain") else "") if x)
            lines.append(f"- **{a['angle']}**" + (f" ({extra})" if extra else ""))
    if result.obvious:
        lines += ["", "## Obvious ideas the swarm steered away from", ""]
        for o in result.obvious:
            lines.append(f"- **{o['title']}**" + (f": {o['summary']}" if o.get("summary") else ""))
    lines += ["", "## Ranked ideas", ""]
    for i, c in enumerate(result.candidates, 1):
        label = SKILLS[c.skill].display if c.skill in SKILLS else "🧬 Crossover"
        lines.append(f"### {i}. {c.title}")
        lines.append(f"**Score {c.composite:.2f}** · {label}"
                     + (f" · parents: {' × '.join(c.parents)}" if c.parents else ""))
        axes = ", ".join(f"{k} {c.scores[k]:.2f}" for k in JUDGE_AXES + ("beyond_obvious",)
                         if k in c.scores)
        t = c.tournament or {}
        if t.get("games"):
            axes += (", " if axes else "") + f"tournament {t['wins']}-{t['losses']}-{t['draws']} (Elo {t['elo']:.0f})"
        if axes:
            lines.append(f"_{axes}_")
        if c.why_novel:
            lines.append(f"> {c.why_novel}")
        for k in ("motivation", "hypothesis", "method", "expected_outcome", "risk_assessment",
                  "falsification_criterion", "baseline_to_beat"):
            if c.idea.get(k):
                lines.append(f"- **{k.replace('_', ' ').title()}.** {c.idea[k]}")
        for p in c.prior_work or []:
            lines.append(f"- **Prior work (search).** {p.get('title', '')}" + (f" ({p['year']})" if p.get("year") else "")
                         + (f" {p['url']}" if p.get("url") else "")
                         + (f" · similarity {p['similarity']:.2f}" if isinstance(p.get("similarity"), (int, float)) else ""))
        bp = c.idea.get("baseline_paper") or {}
        if bp.get("title"):
            lines.append(f"- **Baseline paper.** {bp['title']}" + (f" ({bp['year']})" if bp.get("year") else "")
                         + (f" {bp['url']}" if bp.get("url") else ""))
        for p in ([] if c.prior_work else (c.evidence or [])):
            lines.append(f"- **Nearby paper.** {p['title']}" + (f" ({p['year']})" if p.get("year") else "")
                         + (f" {p['url']}" if p.get("url") else "") + f" · similarity {p['similarity']:.2f}")
        for e in c.evolution or []:
            lines.append(f"- **Evolution gen {e['generation']}.** {e.get('operator','')}: "
                         + ("accepted" if e.get("accepted") else f"discarded ({e.get('wins', 0)}/2 wins)")
                         + (f". {e['note']}" if e.get("note") else ""))
        rv = c.review or {}
        if rv:
            lines.append(f"- **Novelty review.** {rv.get('verdict', 'revise')}"
                         + (" · revised to answer it" if c.revised else ""))
            for t in rv.get("threats") or []:
                lines.append(f"  - Threat: {t['threat']}" + (f" Fix: {t['fix']}" if t.get("fix") else ""))
        lines.append("")
    if result.duplicates:
        lines.append("## Folded near-duplicates")
        for c in result.duplicates:
            lines.append(f"- {c.title} (duplicate of: {c.duplicate_of})")
    return "\n".join(lines)
