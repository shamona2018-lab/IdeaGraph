"""
novelty_agents.py — a swarm of named novelty agents, each defined by a skill file.

The Novelty Swarm (novelty_swarm.py) fans one topic out to twelve creative
operators and ranks the results with one judge. This module is a different
arm built for the idea-engine plan: nine named agents with distinct jobs and
distinct tastes, whose disagreement is part of the method.

  Explorer           maps the topic into angles (assumption to break, far
                     domain, search query), then writes one off-path idea per
                     angle. From round 2 it also aims at empty cells of the
                     idea map and revives losing seeds.
  Gap Miner          reads the papers the literature tool found, extracts
                     claims, and turns contradictions, empty cells and stale
                     threads into ideas. Every gap cites both sides or is
                     marked "hypothesised". Uses gap_mining.mine_gaps when
                     that module is present.
  Analogist          drives the existing analogy-bridge and TRIZ operators
                     (analogy_ideation, contradiction_ideation).
  Contrarian         attacks every idea: strongest objection, kill test,
                     severity. Its attack is one seat on the panel.
  Novelty Judge      Known / Adjacent / New against real papers (literature
                     tool), plus a surprise score. "Unchecked" when no paper
                     search answered. Never cites a paper it was not given.
  Feasibility Judge  skeptical engineer: feasibility, risk, data needs, cost.
                     Risk and data needs are extra axes of the idea map.
  UX Critic          plays a first-time user: one plain sentence, jargon,
                     clarity, would-click.
  Synthesizer        crosses the round's winners with the best losing ideas of
                     other agents (genetic_ideation.crossover), so the strong
                     part of a losing branch survives.
  Method Designer    three genuinely different method routes for each top
                     idea: approach, data, main risk, first experiment.

Each agent's skill file (skills/agents/<name>.md) holds its system prompt and
its prior; edit the file to change how the agent thinks. Reused operators
(analogy, TRIZ, crossover) hear the agent's skill prompt in front of their own.

How a round decides (no single judge decides)
  1. Four seats score every idea: Novelty Judge (novelty + surprise),
     Feasibility Judge, UX Critic (clarity + would-click) and Contrarian
     (1 - severity). Each seat's scores are blended half raw, half rank
     within the pool, so no seat's scale dominates.
  2. Seat weights come from the skill files and are capped at 40% each.
  3. Surprise, not consensus: an idea that splits the panel *and* that the
     Novelty Judge rates highly earns a bonus. A plain average would bury it.
  4. A fatal Contrarian attack (severity >= kill_severity, "does not
     survive") demotes an idea unless the Novelty Judge found it New.
  5. Ideas go into the 7x3 MAP-Elites archive (models.archive.QDArchive:
     method family x novelty level from the judge's label). Map elites come
     first, then the rest by panel score.
  6. Everything that did not make the list is kept as a seed with the reason
     it lost. Round 2 (or the next run, via `seeds=`) revives them.

Public API
  load_agents(directory=None)                         -> {name: AgentSkill}
  AgentsConfig, AgentsResult (a SwarmResult with gaps, seeds, map, panel)
  run_novelty_agents(topic, config=None, claude_client=_AUTOLOAD,
                     on_event=None, seeds=None, literature_tool=None)
  panel_scores(raw_by_judge, weights, ...)            -> aggregation, pure
  estimate_calls(config)                              -> int

The result has the same shape as novelty_swarm.SwarmResult (ranked
`candidates`, `skill_stats`, `events`, `llm_calls`, `to_dict()`), so the
pipeline, the UI and benchmarks/novelty_bench can treat it as another arm.
Nothing here raises for one failing agent call; failures are recorded and
the round goes on. SwarmError is raised only when the run cannot start.
"""
from __future__ import annotations

import json
import math
import os
import random
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import novelty_swarm as ns
from novelty_swarm import (
    _AUTOLOAD, SkillStats, SwarmCandidate, SwarmError, SwarmResult,
)
from models.idea import Idea, METHODOLOGY_TYPES, NOVELTY_LEVELS

_HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.join(_HERE, "skills", "agents")

AGENT_ORDER: Tuple[str, ...] = (
    "explorer", "gap_miner", "analogist", "contrarian", "novelty_judge",
    "feasibility_judge", "ux_critic", "method_designer", "synthesizer",
)
JUDGE_SEATS: Tuple[str, ...] = ("novelty_judge", "feasibility_judge", "ux_critic", "contrarian")
DEFAULT_SEAT_WEIGHTS: Dict[str, float] = {
    "novelty_judge": 0.35, "feasibility_judge": 0.25, "ux_critic": 0.20, "contrarian": 0.20,
}
MAX_SEAT_SHARE = 0.40          # no seat may carry more of the panel than this
KILL_PENALTY = 0.85            # a fatal, unanswered Contrarian attack
LABELS = ("New", "Adjacent", "Known")
LABEL_TO_LEVEL = {"Known": "incremental", "Adjacent": "moderate", "New": "substantial"}
CHECKED_VIA = ("live", "cache", "web_search")   # an offline-index paper is not a check
SOURCE_CODES = {"explorer": "X", "gap_miner": "P", "synthesizer": "G"}


# ── Skill files ──────────────────────────────────────────────────────────────

class AgentSkillError(ValueError):
    """A skill file is missing or malformed."""


@dataclass(frozen=True)
class AgentSkill:
    name: str
    title: str
    stage: str
    prompt: str                       # the body: the agent's system prompt
    description: str = ""
    prior: str = ""
    emoji: str = ""
    weight: float = 0.0
    engine: Tuple[str, ...] = ()
    max_tokens: int = 900
    temperature: float = 0.7
    path: str = ""

    @property
    def display(self) -> str:
        return f"{self.emoji} {self.title}".strip()

    def system(self) -> str:
        """System prompt: the body plus the prior the agent holds."""
        if self.prior and self.prior not in self.prompt:
            return f"{self.prompt}\n\nYour prior: {self.prior}"
        return self.prompt


_STAGES = ("scout", "attack", "judge", "design", "synthesize")


def parse_skill_file(text: str, path: str = "") -> AgentSkill:
    """Front matter (key: value lines between --- fences) + body."""
    m = re.match(r"^﻿?---\s*\n(.*?)\n---\s*\n(.*)$", text or "", flags=re.S)
    if not m:
        raise AgentSkillError(f"{path or 'skill'}: missing --- front matter")
    meta: Dict[str, str] = {}
    for line in m.group(1).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        k, sep, v = line.partition(":")
        if not sep:
            raise AgentSkillError(f"{path or 'skill'}: bad front-matter line {line!r}")
        meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    body = m.group(2).strip()
    name = meta.get("name", "").strip()
    stage = meta.get("stage", "").strip()
    if not name or not body:
        raise AgentSkillError(f"{path or 'skill'}: needs a name and a body")
    if stage not in _STAGES:
        raise AgentSkillError(f"{path or name}: stage must be one of {', '.join(_STAGES)}")

    def _num(key: str, default: float, cast: Callable[[str], Any]) -> Any:
        try:
            return cast(meta[key]) if key in meta and meta[key] != "" else default
        except ValueError as e:
            raise AgentSkillError(f"{path or name}: {key} must be a number") from e

    return AgentSkill(
        name=name, title=meta.get("title") or name.replace("_", " ").title(), stage=stage,
        prompt=body, description=meta.get("description", ""), prior=meta.get("prior", ""),
        emoji=meta.get("emoji", ""), weight=max(0.0, float(_num("weight", 0.0, float))),
        engine=tuple(e.strip() for e in meta.get("engine", "").split(",") if e.strip()),
        max_tokens=max(64, int(_num("max_tokens", 900, int))),
        temperature=max(0.0, min(1.5, float(_num("temperature", 0.7, float)))),
        path=path,
    )


def load_agents(directory: Optional[str] = None) -> Dict[str, AgentSkill]:
    """Every *.md skill file in `directory` (default skills/agents), by name.
    README.md and files without front matter are skipped."""
    d = directory or SKILL_DIR
    out: Dict[str, AgentSkill] = {}
    try:
        names = sorted(os.listdir(d))
    except OSError as e:
        raise AgentSkillError(f"no skill folder at {d}") from e
    for fn in names:
        if not fn.endswith(".md") or fn.lower() == "readme.md":
            continue
        p = os.path.join(d, fn)
        with open(p, "r", encoding="utf-8") as fh:
            text = fh.read()
        if not text.lstrip("﻿").startswith("---"):
            continue
        sk = parse_skill_file(text, p)
        out[sk.name] = sk
    return out


# ── Client voice: an agent's skill prompt on every call, counted ─────────────

class _Counter:
    def __init__(self) -> None:
        self.n = 0
        self._lock = threading.Lock()

    def add(self, k: int = 1) -> None:
        with self._lock:
            self.n += k


class _Voice(ns._ErrorRecorder):
    """The client as one agent speaks through it: its skill prompt goes in
    front of whatever system prompt the caller (an existing operator) sends,
    and every call is counted for the run."""

    def __init__(self, inner: Any, skill: AgentSkill, counter: _Counter,
                 cancel: Optional[threading.Event] = None, prefix: bool = True,
                 language: str = "") -> None:
        super().__init__(inner, cancel)
        self.skill = skill
        self.counter = counter
        self.prefix = prefix
        self.language = language

    def call(self, *args: Any, **kwargs: Any) -> Any:
        if args:                                    # call(system, user, ...)
            kwargs.setdefault("system", args[0])
            if len(args) > 1:
                kwargs.setdefault("user", args[1])
            args = ()
        if self.prefix:
            own = self.skill.system()
            sys_in = str(kwargs.get("system") or "")
            kwargs["system"] = own if not sys_in else f"{own}\n\n---\n\n{sys_in}"
        note = ns.language_note(self.language)
        if note:
            # Same request the swarm's scouts get: write the content fields
            # in the chosen language, keep keys and option values in English.
            kwargs["system"] = f"{kwargs.get('system') or ''}\n\nLanguage{note}".strip()
        self.counter.add()
        return super().call(**kwargs)


# ── Config and result ────────────────────────────────────────────────────────

@dataclass
class AgentsConfig:
    n_angles: int = 4                 # Explorer: angles, one idea each
    n_gaps: int = 3                   # Gap Miner: gaps, one idea each
    n_analogy: int = 2                # Analogist: analogy-bridge ideas
    n_triz: int = 2                   # Analogist: TRIZ contradiction ideas
    rounds: int = 1                   # round >= 2 revives the previous round's seeds
    keep: int = 12                    # ideas on the final list
    method_top_k: int = 3             # Method Designer: routes for the top k
    synth_pairs: int = 2              # Synthesizer: winner x losing-seed crosses per round
    seeds_kept: int = 6               # losing ideas carried forward as seeds
    lit_tool: bool = True             # agents see real papers (literature.py)
    lit_live: Optional[bool] = None   # None = IDEAGRAPH_LIT_LIVE; False = offline only
    lit_web_budget: int = 3
    papers_max: int = 10              # topic papers the Explorer / Gap Miner read
    seat_weights: Optional[Dict[str, float]] = None   # None = weights from the skill files
    surprise_weight: float = 0.15     # bonus for ideas that split the panel and look new
    kill_severity: float = 0.85
    dedupe_threshold: float = 0.80
    max_workers: int = 8
    stage_timeout_s: float = 300.0
    seed: Optional[int] = None
    skill_dir: Optional[str] = None
    output_language: str = ""         # "" = the model's choice; the UI sets "Arabic" for Arabic

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AgentsResult(SwarmResult):
    engine: str = "novelty_agents"
    agents: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    papers: List[Dict[str, Any]] = field(default_factory=list)       # topic papers the scouts read
    gaps: List[Dict[str, Any]] = field(default_factory=list)
    seeds: List[Dict[str, Any]] = field(default_factory=list)        # losing branches, for next round/run
    map: Dict[str, Any] = field(default_factory=dict)
    panel_weights: Dict[str, float] = field(default_factory=dict)
    rounds_run: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        d = super().to_dict()
        d.update({
            "engine": self.engine, "agents": dict(self.agents), "papers": list(self.papers),
            "gaps": list(self.gaps), "seeds": list(self.seeds), "map": dict(self.map),
            "panel_weights": dict(self.panel_weights), "rounds_run": list(self.rounds_run),
        })
        return d


def estimate_calls(cfg: AgentsConfig) -> int:
    """Rough LLM calls for one run (judge seats dominate)."""
    per_round_ideas = cfg.n_angles + cfg.n_gaps + cfg.n_analogy + cfg.n_triz
    scout = 1 + cfg.n_angles + 1 + 2 * (cfg.n_analogy + cfg.n_triz)
    judged = per_round_ideas + cfg.synth_pairs
    panel = 4 * judged + (judged if cfg.lit_tool else 0) // 2   # novelty judge may search once
    return max(1, cfg.rounds) * (scout + panel + cfg.synth_pairs) + cfg.method_top_k


def _ensure_headroom(client: Any, cfg: AgentsConfig) -> None:
    budget = getattr(client, "call_budget", None)
    made = getattr(client, "_calls_made", None)
    if not isinstance(budget, int) or not isinstance(made, int):
        return
    need = 2 * estimate_calls(cfg) + 20
    try:
        lk = getattr(client, "_lock", None)
        if lk is not None:
            with lk:
                if client.call_budget - client._calls_made < need:
                    client.call_budget = client._calls_made + need
        elif budget - made < need:
            client.call_budget = made + need
    except Exception:  # noqa: BLE001
        pass


# ── Prompts ──────────────────────────────────────────────────────────────────

_IDEA_FIELDS = (
    '"title": "<short plain title, at most 12 words>", '
    '"motivation": "<why this matters, two sentences>", '
    '"hypothesis": "<a testable hypothesis with a number to hit>", '
    '"method": "<how to test it, three sentences>", '
    '"resources": "<data, compute and people needed>", '
    '"expected_outcome": "<what success looks like>", '
    '"risk_assessment": "<main risk and how to control it>", '
    f'"methodology_type": "<one of: {", ".join(METHODOLOGY_TYPES)}>", '
    f'"novelty_level": "<one of: {", ".join(NOVELTY_LEVELS)}>"'
)
IDEA_SKELETON = "{" + _IDEA_FIELDS + "}"
IDEA_SKELETON_REVIVE = "{" + _IDEA_FIELDS + ', "revived_seed": "<title of the seed you revived>"}'


def _idea_block(idea: Dict[str, Any]) -> str:
    rows = [f"Title: {idea.get('title', '')}"]
    for k, label in (("motivation", "Motivation"), ("hypothesis", "Hypothesis"),
                     ("method", "Method"), ("expected_outcome", "Expected outcome"),
                     ("risk_assessment", "Risks")):
        if idea.get(k):
            rows.append(f"{label}: {idea[k]}")
    return "\n".join(rows)


def _seed_lines(seeds: List[Dict[str, Any]]) -> str:
    out = []
    for s in seeds:
        why = f" (lost: {s['lost_because']})" if s.get("lost_because") else ""
        line = s.get("one_line") or s.get("hypothesis") or ""
        out.append(f"- {s.get('title', '')}{why}" + (f": {line}" if line else ""))
    return "\n".join(out)


def _papers_text(papers: List[Dict[str, Any]], k: int = 10) -> str:
    import literature
    return literature.format_papers(papers[:k]) if papers else ""


# ── Small helpers ────────────────────────────────────────────────────────────

def _unit(x: Any, default: Optional[float] = None) -> Optional[float]:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return default
    if math.isnan(v):
        return default
    return max(0.0, min(1.0, v))


def _choice(x: Any, options: Sequence[str], default: str) -> str:
    s = str(x or "").strip().lower()
    for o in options:
        if s == o.lower() or s.startswith(o.lower()):
            return o
    return default


def _call_json(voice: _Voice, user: str, skill: AgentSkill, system: str = "") -> Optional[Dict[str, Any]]:
    """One JSON call in the agent's own voice (system = its skill prompt)."""
    try:
        resp = voice.call(system=system, user=user, max_tokens=skill.max_tokens,
                          temperature=skill.temperature, json_mode=True)
    except Exception as e:  # noqa: BLE001
        voice.last_error = f"{type(e).__name__}: {str(e)[:120]}"
        return None
    if not getattr(resp, "success", False):
        return None
    return ns._parse_json(getattr(resp, "text", "") or "")


def _make_idea(obj: Any, topic: str, agent: str) -> Optional[Dict[str, Any]]:
    d = ns._as_dict(obj) if not isinstance(obj, dict) else ns._as_dict(dict(obj))
    if not d:
        return None
    if not str(d.get("title") or "").strip():
        return None
    if not (str(d.get("method") or "").strip() or str(d.get("hypothesis") or "").strip()):
        return None
    if d.get("methodology_type") not in METHODOLOGY_TYPES:
        d["methodology_type"] = _choice(d.get("methodology_type"), METHODOLOGY_TYPES, METHODOLOGY_TYPES[0])
    if d.get("novelty_level") not in NOVELTY_LEVELS:
        d["novelty_level"] = _choice(d.get("novelty_level"), NOVELTY_LEVELS, NOVELTY_LEVELS[1])
    d["title"] = str(d["title"]).strip()[:200]
    d.setdefault("topic", topic)
    if not d.get("source_strategy"):
        d["source_strategy"] = SOURCE_CODES.get(agent, "A")
    d["swarm_agent"] = agent
    return d


def _seed_from(x: Any) -> Optional[Dict[str, Any]]:
    """Accept a seed dict, a SwarmCandidate, or a bare idea dict."""
    if isinstance(x, SwarmCandidate):
        idea = dict(x.idea)
        return {"title": x.title, "agent": x.skill, "one_line": idea.get("hypothesis", "")[:240],
                "idea": idea, "lost_because": ""}
    if isinstance(x, str) and x.strip():
        return {"title": x.strip()[:200], "agent": "", "one_line": "", "idea": None, "lost_because": ""}
    if isinstance(x, dict) and str(x.get("title") or "").strip():
        idea = x.get("idea") if isinstance(x.get("idea"), dict) else (x if "method" in x else None)
        return {"title": str(x["title"]).strip()[:200], "agent": str(x.get("agent") or ""),
                "one_line": str(x.get("one_line") or x.get("hypothesis") or "")[:240],
                "idea": dict(idea) if idea else None, "lost_because": str(x.get("lost_because") or ""),
                "panel": x.get("panel")}
    return None


# ── Panel aggregation (pure; unit-tested on its own) ─────────────────────────

def _rank_unit(values: Dict[Any, float]) -> Dict[Any, float]:
    """Each key's average rank in 0..1 (ties share a rank). One value → itself."""
    if len(values) <= 1:
        return dict(values)
    items = sorted(values.items(), key=lambda kv: kv[1])
    out: Dict[Any, float] = {}
    i, n = 0, len(items)
    while i < n:
        j = i
        while j + 1 < n and items[j + 1][1] == items[i][1]:
            j += 1
        r = ((i + j) / 2.0) / (n - 1)
        for k in range(i, j + 1):
            out[items[k][0]] = r
        i = j + 1
    return out


def capped_weights(weights: Dict[str, float], seats: Iterable[str],
                   cap: float = MAX_SEAT_SHARE) -> Dict[str, float]:
    """Normalise `weights` over `seats`, then clip any seat above `cap`
    and spread the excess over the others (repeat until stable). With too
    few seats to stay under the cap, the weights end up equal."""
    seats = [s for s in seats if weights.get(s, 0.0) > 0]
    if not seats:
        return {}
    w = {s: float(weights[s]) for s in seats}
    if cap * len(seats) < 1.0:
        return {s: 1.0 / len(seats) for s in seats}
    tot = sum(w.values())
    w = {s: v / tot for s, v in w.items()}
    for _ in range(len(seats) + 1):
        over = {s for s, v in w.items() if v > cap + 1e-12}
        if not over:
            break
        excess = sum(w[s] - cap for s in over)
        free = [s for s in w if s not in over and w[s] < cap]
        for s in over:
            w[s] = cap
        free_tot = sum(w[s] for s in free)
        for s in free:
            w[s] += excess * (w[s] / free_tot if free_tot > 0 else 1.0 / len(free))
    return w


def panel_scores(raw: Dict[str, Dict[Any, float]], weights: Dict[str, float],
                 surprise_weight: float = 0.15, novelty_seat: str = "novelty_judge",
                 ) -> Dict[Any, Dict[str, Any]]:
    """Aggregate per-seat scores into one panel score per idea.

    raw      {seat: {idea_key: score 0..1}}; a seat that abstained on an
             idea simply has no entry for it.
    Returns  {idea_key: {"panel", "consensus", "disagreement", "surprise_bonus",
             "seats": {seat: blended}, "weights": {seat: w}, "dissent": seat|None}}

    Each seat's score is blended half raw, half its rank within the pool, so
    a seat that scores everything 0.9 does not outvote a stricter one. The
    consensus is the capped-weight mean over the seats that scored the idea.
    The surprise bonus rewards ideas that split the panel while the novelty
    seat rates them highly: surprise_weight x 2·sd(seat opinions) x the
    novelty seat's own score (disagreement is read from the raw scores, so
    ranking within the pool never creates a split that is not there).
    """
    blended: Dict[str, Dict[Any, float]] = {}
    clean: Dict[str, Dict[Any, float]] = {}
    for seat, vals in raw.items():
        vals = {k: float(v) for k, v in vals.items() if v is not None}
        ranks = _rank_unit(vals)
        clean[seat] = vals
        blended[seat] = {k: 0.5 * vals[k] + 0.5 * ranks[k] for k in vals}
    keys = {k for vals in blended.values() for k in vals}
    out: Dict[Any, Dict[str, Any]] = {}
    for k in keys:
        seats = {s: blended[s][k] for s in blended if k in blended[s]}
        opinions = {s: clean[s][k] for s in seats}         # the seats' own scores, before ranking
        w = capped_weights(weights, seats.keys())
        if not w:
            w = {s: 1.0 / len(seats) for s in seats}
        consensus = sum(w[s] * seats[s] for s in w)
        mean = sum(opinions.values()) / len(opinions)
        sd = (math.sqrt(sum((v - mean) ** 2 for v in opinions.values()) / len(opinions))
              if len(opinions) > 1 else 0.0)
        nov = opinions.get(novelty_seat, 0.0)
        bonus = surprise_weight * min(1.0, 2.0 * sd) * nov
        dissent = max(opinions, key=lambda s: abs(opinions[s] - mean)) if len(opinions) > 1 else None
        out[k] = {"panel": round(max(0.0, min(1.0, consensus + bonus)), 4),
                  "consensus": round(consensus, 4), "disagreement": round(sd, 4),
                  "surprise_bonus": round(bonus, 4),
                  "seats": {s: round(v, 4) for s, v in seats.items()},
                  "weights": {s: round(v, 4) for s, v in w.items()}, "dissent": dissent}
    return out


# ── The run ──────────────────────────────────────────────────────────────────

class _Run:
    """State for one run_novelty_agents call."""

    def __init__(self, topic: str, cfg: AgentsConfig, client: Any, agents: Dict[str, AgentSkill],
                 on_event: Optional[Callable[[Dict[str, Any]], None]], lit_tool: Any) -> None:
        self.topic, self.cfg, self.client, self.agents = topic, cfg, client, agents
        self.on_event = on_event
        self.lit = lit_tool
        self.counter = _Counter()
        self.cancel = threading.Event()
        self.t0 = time.time()
        self.rng = random.Random(cfg.seed)
        self.lock = threading.Lock()
        self.result = AgentsResult(topic=topic, config=cfg.to_dict())
        self.voices: Dict[str, _Voice] = {}
        self.raw: Dict[int, Dict[str, Dict[str, Any]]] = {}   # id(cand) → seat → judge output
        self.used_llm_judge = False
        for name in AGENT_ORDER:
            self.result.skill_stats[name] = SkillStats(skill=name)

    # plumbing
    def emit(self, phase: str, msg: str, **extra: Any) -> None:
        ev = {"t": round(time.time() - self.t0, 2), "phase": phase, "msg": msg, **extra}
        with self.lock:
            self.result.events.append(ev)
        if self.on_event:
            try:
                self.on_event(ev)
            except Exception:  # noqa: BLE001
                pass

    def voice(self, name: str, prefix: bool = True) -> _Voice:
        return _Voice(self.client, self.agents[name], self.counter, self.cancel, prefix=prefix,
                      language=self.cfg.output_language)

    def stat(self, name: str) -> SkillStats:
        return self.result.skill_stats[name]

    def note_error(self, name: str, err: Optional[str]) -> None:
        if err:
            with self.lock:
                self.stat(name).error = err[:200]

    def pmap(self, fn: Callable[[Any], Any], items: List[Any]) -> List[Any]:
        return ns._pmap(fn, items, self.cfg.max_workers, timeout_s=self.cfg.stage_timeout_s)

    def search(self, query: str, agent: str, limit: int = 6) -> List[Dict[str, Any]]:
        if self.lit is None or not query:
            return []
        try:
            return self.lit.search(query, limit=limit, agent=agent, purpose="topic")
        except Exception:  # noqa: BLE001
            return []

    # ── scouts ───────────────────────────────────────────────────────────
    def explore_map(self, seeds: List[Dict[str, Any]], empty_cells: List[str]) -> List[Dict[str, str]]:
        sk, v = self.agents["explorer"], self.voice("explorer")
        extra = ""
        if seeds:
            extra += f"\nSeeds that lost an earlier round (raw material, not answers):\n{_seed_lines(seeds)}\n"
        if empty_cells:
            extra += ("\nThe idea map has no idea yet in these cells (method family × novelty); "
                      "aim at least one angle at one of them: " + "; ".join(empty_cells) + "\n")
        user = (f"Topic: {self.topic}\n{extra}\n"
                f"Map this topic into {self.cfg.n_angles} distinct angles of attack. Return JSON: "
                '{"angles": [{"angle": "<one line: the angle of attack>", '
                '"assumption": "<the settled assumption it questions>", '
                '"far_domain": "<a far domain that solved a similar problem>", '
                '"query": "<4-10 keyword search query for existing work on this angle>"}, ...]}')
        t = time.time()
        obj = _call_json(v, user, sk)
        self.stat("explorer").elapsed_s += time.time() - t
        angles: List[Dict[str, str]] = []
        for a in (obj or {}).get("angles") or []:
            if isinstance(a, dict) and str(a.get("angle") or "").strip():
                angles.append({k: str(a.get(k) or "").strip()[:300]
                               for k in ("angle", "assumption", "far_domain", "query")})
        if not angles:
            self.note_error("explorer", "map: " + (v.last_error or "no angles in the answer"))
        return angles[: self.cfg.n_angles]

    def explore_idea(self, job: Tuple[Dict[str, str], Optional[Dict[str, Any]]]) -> List[SwarmCandidate]:
        angle, seed = job
        sk, v = self.agents["explorer"], self.voice("explorer")
        papers = self.result.papers
        lines = [f"Topic: {self.topic}",
                 f"Angle: {angle.get('angle', '')}",
                 f"Assumption to question: {angle.get('assumption', '')}",
                 f"Far domain to borrow from: {angle.get('far_domain', '')}"]
        if papers:
            lines.append("\nPapers on the topic (cite as [P#] only if you use them):\n" + _papers_text(papers, 6))
        skel = IDEA_SKELETON
        if seed:
            lines.append(f"\nSeed to revive: {seed['title']}"
                         + (f" (lost: {seed['lost_because']})" if seed.get("lost_because") else "")
                         + (f"\n{seed['one_line']}" if seed.get("one_line") else ""))
            skel = IDEA_SKELETON_REVIVE
        user = "\n".join(lines) + f"\n\nWrite one idea for this angle. Return JSON: {skel}"
        obj = _call_json(v, user, sk)
        idea = _make_idea(obj, self.topic, "explorer") if obj else None
        if not idea:
            self.note_error("explorer", v.last_error or "an angle returned no idea")
            return []
        if seed:
            idea["revived_seed"] = seed["title"]
        idea["swarm_angle"] = angle.get("angle", "")
        c = SwarmCandidate(idea=idea, skill="explorer", angle=angle.get("angle", ""),
                           parents=[seed["title"]] if seed else [])
        return [c]

    def mine_gaps(self, _: Any = None) -> List[SwarmCandidate]:
        sk, v = self.agents["gap_miner"], self.voice("gap_miner")
        papers = self.result.papers
        found: List[Dict[str, Any]] = []
        try:                                         # sibling module, when present
            import gap_mining  # type: ignore
            fn = getattr(gap_mining, "mine_gaps", None)
            if callable(fn) and papers:
                got = fn(self.topic, papers, client=self.voice("gap_miner", prefix=False))
                found = [g for g in (got or []) if isinstance(g, dict) and g.get("gap")][:self.cfg.n_gaps]
        except Exception:  # noqa: BLE001 — optional
            found = []
        lines = [f"Topic: {self.topic}"]
        if papers:
            lines.append("\nPapers (the only ones you may cite, as [P#]):\n" + _papers_text(papers, self.cfg.papers_max))
        else:
            lines.append("\nNo paper search answered for this topic. Every gap you list must have "
                         'status "hypothesised" and no evidence.')
        if found:
            lines.append("\nGaps a claim-graph analysis already found (write ideas for these first):\n"
                         + "\n".join(f"- [{g.get('kind', 'gap')}] {g['gap']}" for g in found))
        user = ("\n".join(lines) + f"\n\nFind {self.cfg.n_gaps} gaps and write one idea per gap. Return JSON: "
                '{"gaps": [{"kind": "<one of: contradiction, empty_cell, stale_thread>", '
                '"gap": "<one plain sentence>", '
                '"evidence": [{"claim": "<what the paper claims>", "paper": "<[P#] from the list>"}], '
                '"deciding_experiment": "<the experiment that would settle it>", '
                '"status": "<one of: found, hypothesised>", '
                f'"idea": {IDEA_SKELETON}}}, ...]}}')
        t = time.time()
        obj = _call_json(v, user, sk)
        self.stat("gap_miner").elapsed_s += time.time() - t
        out: List[SwarmCandidate] = []
        import literature
        for g in (obj or {}).get("gaps") or []:
            if not isinstance(g, dict) or not str(g.get("gap") or "").strip():
                continue
            ev = []
            for e in g.get("evidence") or []:
                if not isinstance(e, dict):
                    continue
                p = literature.citation(literature.resolve_citation(e.get("paper"), papers))
                if p:                                # a citation we cannot resolve is dropped
                    ev.append({"claim": literature.strip_refs(e.get("claim"))[:300], "paper": p})
            kind = _choice(g.get("kind"), ("contradiction", "empty_cell", "stale_thread"), "empty_cell")
            status = _choice(g.get("status"), ("found", "hypothesised"), "hypothesised")
            # "found" needs evidence; a contradiction needs both sides.
            if not ev or (kind == "contradiction" and len({json.dumps(x["paper"], sort_keys=True) for x in ev}) < 2):
                status = "hypothesised"
            gap = {"kind": kind, "gap": literature.expand_refs(g.get("gap"), papers)[:400], "status": status,
                   "evidence": ev,
                   "deciding_experiment": literature.expand_refs(g.get("deciding_experiment"), papers)[:400]}
            idea = _make_idea(g.get("idea"), self.topic, "gap_miner")
            if idea:
                idea["gap"] = gap
                gap["idea_title"] = idea["title"]
                out.append(SwarmCandidate(idea=idea, skill="gap_miner"))
            with self.lock:
                self.result.gaps.append(gap)
            if len(out) >= self.cfg.n_gaps:
                break
        if not out:
            self.note_error("gap_miner", v.last_error or "no gap with an idea in the answer")
        return out

    def analogize(self, op: str) -> List[SwarmCandidate]:
        n = self.cfg.n_analogy if op == "analogy" else self.cfg.n_triz
        if n <= 0:
            return []
        cands, err, el = ns._run_skill(ns.SKILLS[op], self.topic, n, self.voice("analogist"), 1,
                                       base_topic=self.topic, cancel=self.cancel)
        with self.lock:
            self.stat("analogist").elapsed_s += el
        self.note_error("analogist", f"{op}: {err}" if err else None)
        for c in cands:
            c.idea["swarm_agent"] = "analogist"
            c.idea["operator"] = op
            c.skill = "analogist"
        return cands

    # ── panel ────────────────────────────────────────────────────────────
    def _seat_novelty(self, c: SwarmCandidate) -> Optional[Dict[str, Any]]:
        sk, v = self.agents["novelty_judge"], self.voice("novelty_judge")
        user = (f"Panel seat: Novelty Judge\nTopic: {self.topic}\n\n{_idea_block(c.idea)}\n\n"
                "Return JSON: "
                '{"label": "<one of: New, Adjacent, Known>", '
                '"closest": "<[P#] of the closest paper, or none>", '
                '"novelty": <0..1 how far from existing work>, '
                '"surprise": <0..1 how surprised a senior expert would be>, '
                '"why_new": "<one plain sentence>"}')
        import literature
        try:
            resp, obj, papers, _calls = literature.call_with_literature(
                v, self.lit, system="", user=user, seed_queries=[literature.idea_query(c.idea)],
                agent="Novelty Judge", max_searches=1, cap=6, max_tokens=sk.max_tokens,
                temperature=sk.temperature, json_mode=True)
        except Exception as e:  # noqa: BLE001
            v.last_error = f"{type(e).__name__}: {str(e)[:120]}"
            return None
        if not isinstance(obj, dict):
            return None
        nov, sur = _unit(obj.get("novelty")), _unit(obj.get("surprise"))
        if nov is None and sur is None:
            return None
        label = _choice(obj.get("label"), LABELS, "Adjacent")
        checked = any(p.get("via") in CHECKED_VIA for p in papers)
        closest = literature.citation(literature.resolve_citation(obj.get("closest"), papers))
        if label == "Known" and not closest:
            checked = False                          # "Known" with nothing to point at is unverified
        return {"label": label, "display_label": label if checked else "Unchecked", "checked": checked,
                "novelty": nov if nov is not None else sur, "surprise": sur if sur is not None else nov,
                "closest": closest, "why_new": literature.expand_refs(obj.get("why_new"), papers)[:300],
                "papers": [literature.citation(p) for p in papers][:6]}

    def _seat_feasibility(self, c: SwarmCandidate) -> Optional[Dict[str, Any]]:
        sk, v = self.agents["feasibility_judge"], self.voice("feasibility_judge")
        user = (f"Panel seat: Feasibility Judge\nTopic: {self.topic}\n\n{_idea_block(c.idea)}\n\n"
                "Return JSON: "
                '{"feasibility": <0..1 could a small team run it within a year>, '
                '"risk": "<one of: low, mid, high>", "data_needs": "<one of: none, public, new>", '
                '"cost": "<one of: low, mid, high>", "blocker": "<the biggest blocker, one plain sentence>"}')
        obj = _call_json(v, user, sk)
        f = _unit((obj or {}).get("feasibility"))
        if f is None:
            return None
        return {"feasibility": f, "risk": _choice(obj.get("risk"), ("low", "mid", "high"), "mid"),
                "data_needs": _choice(obj.get("data_needs"), ("none", "public", "new"), "public"),
                "cost": _choice(obj.get("cost"), ("low", "mid", "high"), "mid"),
                "blocker": str(obj.get("blocker") or "")[:300]}

    def _seat_ux(self, c: SwarmCandidate) -> Optional[Dict[str, Any]]:
        sk, v = self.agents["ux_critic"], self.voice("ux_critic")
        user = (f"Panel seat: UX Critic\nTopic: {self.topic}\n\n{_idea_block(c.idea)}\n\n"
                "Return JSON: "
                '{"plain_one_liner": "<what it does and why it is new, at most 25 plain words>", '
                '"jargon": ["<a word or acronym that stopped you>"], '
                '"clarity": <0..1 could you explain it to a friend after one read>, '
                '"would_click": <0..1 would you open it to read more>}')
        obj = _call_json(v, user, sk)
        cl, wc = _unit((obj or {}).get("clarity")), _unit((obj or {}).get("would_click"))
        if cl is None and wc is None:
            return None
        jar = obj.get("jargon") if isinstance(obj.get("jargon"), list) else []
        return {"clarity": cl if cl is not None else wc, "would_click": wc if wc is not None else cl,
                "plain_one_liner": str(obj.get("plain_one_liner") or "")[:240],
                "jargon": [str(j)[:40] for j in jar if str(j).strip()][:8]}

    def _seat_contrarian(self, c: SwarmCandidate) -> Optional[Dict[str, Any]]:
        sk, v = self.agents["contrarian"], self.voice("contrarian")
        papers = self.result.papers[:4]
        pblock = ("\n\nPapers you may cite as [P#]:\n" + _papers_text(papers, 4)) if papers else ""
        user = (f"Panel seat: Contrarian\nTopic: {self.topic}\n\n{_idea_block(c.idea)}{pblock}\n\n"
                "Return JSON: "
                '{"objection": "<the strongest objection>", '
                '"kill_test": "<the fastest experiment that would kill it>", '
                '"closest_work": "<[P#], or from memory, unverified, or none>", '
                '"severity": <0..1 from cosmetic to fatal>, '
                '"survives": "<one of: yes, maybe, no>"}')
        obj = _call_json(v, user, sk)
        sev = _unit((obj or {}).get("severity"))
        if sev is None:
            return None
        import literature
        closest = literature.citation(literature.resolve_citation(obj.get("closest_work"), papers))
        return {"severity": sev, "survives": _choice(obj.get("survives"), ("yes", "maybe", "no"), "maybe"),
                "objection": literature.expand_refs(obj.get("objection"), papers)[:400],
                "kill_test": literature.expand_refs(obj.get("kill_test"), papers)[:300],
                "closest_work": closest}

    def judge(self, cands: List[SwarmCandidate]) -> None:
        """Every seat scores every candidate that has not been judged yet."""
        todo = [c for c in cands if id(c) not in self.raw]
        if not todo:
            return
        seats = {"novelty_judge": self._seat_novelty, "feasibility_judge": self._seat_feasibility,
                 "ux_critic": self._seat_ux, "contrarian": self._seat_contrarian}
        jobs = [(c, s) for c in todo for s in seats]
        t = time.time()

        def _one(job: Tuple[SwarmCandidate, str]) -> Optional[Dict[str, Any]]:
            return seats[job[1]](job[0])

        outs = self.pmap(_one, jobs)
        per_seat_t = (time.time() - t) / max(1, len(seats))
        for (c, s), o in zip(jobs, outs):
            slot = self.raw.setdefault(id(c), {})
            st = self.stat(s)
            st.requested += 1
            if isinstance(o, dict):
                slot[s] = o
                st.produced += 1
                self.used_llm_judge = True
            elif isinstance(o, Exception):
                self.note_error(s, f"{type(o).__name__}: {str(o)[:120]}")
        for s in seats:
            self.stat(s).elapsed_s += per_seat_t
            if self.stat(s).produced == 0 and not self.stat(s).error:
                self.note_error(s, "no usable verdicts")
        # Ideas no seat could score still need a number: the transparent heuristic.
        for c in todo:
            slot = self.raw.setdefault(id(c), {})
            if not slot:
                h = ns.heuristic_judge(c.idea)
                slot["heuristic"] = {"novelty": h["novelty"],
                                     "quality": (h["feasibility"] + h["clarity"] + h["rigor"]) / 3.0}
                c.notes.append("panel unavailable: scored by the heuristic")

    def seat_score(self, seat: str, o: Dict[str, Any]) -> Optional[float]:
        if seat == "novelty_judge":
            s = 0.5 * o["novelty"] + 0.5 * o["surprise"]
            s += {"New": 0.10, "Adjacent": 0.0, "Known": -0.20}[o["label"]] if o.get("checked") else 0.0
            return max(0.0, min(1.0, s))
        if seat == "feasibility_judge":
            return o["feasibility"]
        if seat == "ux_critic":
            return 0.5 * o["clarity"] + 0.5 * o["would_click"]
        if seat == "contrarian":
            return 1.0 - o["severity"]
        return None

    def aggregate(self, pool: List[SwarmCandidate]) -> None:
        weights = self.result.panel_weights
        raw: Dict[str, Dict[int, float]] = {s: {} for s in JUDGE_SEATS}
        for c in pool:
            for s, o in self.raw.get(id(c), {}).items():
                if s in raw:
                    v = self.seat_score(s, o)
                    if v is not None:
                        raw[s][id(c)] = v
        agg = panel_scores(raw, weights, self.cfg.surprise_weight)
        for c in pool:
            slot = self.raw.get(id(c), {})
            a = agg.get(id(c))
            if a is None:                                     # heuristic-only idea
                h = slot.get("heuristic") or {"novelty": 0.5, "quality": 0.5}
                c.composite = round(0.5 * h["novelty"] + 0.5 * h["quality"], 4)
                c.scores = {"originality": h["novelty"], "quality": h["quality"], "panel": c.composite}
                continue
            nj, fj = slot.get("novelty_judge") or {}, slot.get("feasibility_judge") or {}
            ux, co = slot.get("ux_critic") or {}, slot.get("contrarian") or {}
            panel = a["panel"]
            if (co.get("severity", 0.0) >= self.cfg.kill_severity and co.get("survives") == "no"
                    and nj.get("display_label") != "New"):
                panel = round(panel * KILL_PENALTY, 4)
                if "contrarian kill" not in " ".join(c.notes):
                    c.notes.append("contrarian kill: fatal objection the panel could not answer")
            quality_parts = [x for x in (fj.get("feasibility"), ux.get("clarity"),
                                         (1.0 - co["severity"]) if "severity" in co else None) if x is not None]
            scores: Dict[str, float] = {
                "panel": panel, "consensus": a["consensus"], "disagreement": a["disagreement"],
                "surprise_bonus": a["surprise_bonus"],
            }
            for s, v in a["seats"].items():
                scores[f"seat_{s}"] = v
            for k, v in (("novelty", nj.get("novelty")), ("surprise", nj.get("surprise")),
                         ("feasibility", fj.get("feasibility")), ("clarity", ux.get("clarity")),
                         ("would_click", ux.get("would_click")),
                         ("robustness", (1.0 - co["severity"]) if "severity" in co else None)):
                if v is not None:
                    scores[k] = round(float(v), 4)
            if "novelty" in scores:
                scores["originality"] = scores["novelty"]
            if quality_parts:
                scores["quality"] = round(sum(quality_parts) / len(quality_parts), 4)
            c.scores = scores
            c.composite = panel
            c.review = {"panel": a, "contrarian": co}

    # ── ranking, map, seeds ──────────────────────────────────────────────
    def place(self, pool: List[SwarmCandidate]) -> Tuple[List[SwarmCandidate], List[SwarmCandidate], Any]:
        """(kept, losers, archive). Map elites first, then the rest by panel."""
        from models.archive import QDArchive
        arch = QDArchive()
        by_title: Dict[str, SwarmCandidate] = {}
        for c in sorted(pool, key=lambda x: x.composite, reverse=True):
            nj = self.raw.get(id(c), {}).get("novelty_judge") or {}
            level = LABEL_TO_LEVEL.get(nj.get("label", ""), c.idea.get("novelty_level"))
            key = f"{c.title}\x00{id(c)}"
            by_title[key] = c
            arch.update(Idea(title=key, motivation="", method="", hypothesis="", resources="",
                             expected_outcome="", risk_assessment="",
                             methodology_type=c.idea.get("methodology_type"),
                             novelty_level=level, quality_score=c.composite))
        elite_ids = {id(by_title[i.title]) for i in arch.get_all_ideas() if i.title in by_title}
        ordered = sorted(pool, key=lambda x: (id(x) not in elite_ids, -x.composite))
        keep = max(1, int(self.cfg.keep))
        return ordered[:keep], ordered[keep:], arch

    def map_view(self, arch: Any, kept: List[SwarmCandidate]) -> Dict[str, Any]:
        cells = []
        for (mi, ni), cell in sorted(arch._grid.items()):
            if cell.idea is not None:
                cells.append({"method": METHODOLOGY_TYPES[mi], "novelty": NOVELTY_LEVELS[ni],
                              "title": cell.idea.title.split("\x00")[0], "panel": round(cell.quality, 4)})
        risk: Dict[str, int] = {}
        data: Dict[str, int] = {}
        labels: Dict[str, int] = {}
        for c in kept:
            fj = self.raw.get(id(c), {}).get("feasibility_judge") or {}
            nj = self.raw.get(id(c), {}).get("novelty_judge") or {}
            if fj:
                risk[fj["risk"]] = risk.get(fj["risk"], 0) + 1
                data[fj["data_needs"]] = data.get(fj["data_needs"], 0) + 1
            lab = nj.get("display_label", "Unchecked") if nj else "Unchecked"
            labels[lab] = labels.get(lab, 0) + 1
        return {"rows": list(METHODOLOGY_TYPES), "cols": list(NOVELTY_LEVELS), "cells": cells,
                "filled": len(cells), "size": len(METHODOLOGY_TYPES) * len(NOVELTY_LEVELS),
                "coverage": round(arch.coverage(), 4), "risk": risk, "data_needs": data, "labels": labels}

    def empty_cells(self, arch: Any, k: int = 3) -> List[str]:
        """Empty cells next to filled ones (the busiest neighbourhoods first)."""
        filled = {key for key, cell in arch._grid.items() if cell.idea is not None}
        scored = []
        for (mi, ni), cell in arch._grid.items():
            if cell.idea is not None:
                continue
            nb = sum(1 for d in ((-1, 0), (1, 0), (0, -1), (0, 1)) if (mi + d[0], ni + d[1]) in filled)
            scored.append((-nb, -ni, mi, f"{METHODOLOGY_TYPES[mi]} × {NOVELTY_LEVELS[ni]}"))
        return [s[3] for s in sorted(scored)[:k]]

    def to_seed(self, c: SwarmCandidate, rank: int, total: int, why: str = "") -> Dict[str, Any]:
        co = self.raw.get(id(c), {}).get("contrarian") or {}
        if not why:
            if co.get("survives") == "no" and co.get("objection"):
                why = f"Contrarian: {co['objection'][:160]}"
            else:
                why = f"ranked {rank} of {total} on the panel"
        return {"title": c.title, "agent": c.skill, "one_line": str(c.idea.get("hypothesis") or "")[:240],
                "lost_because": why, "panel": c.composite, "idea": dict(c.idea), "round": c.round}

    # ── synthesizer, method designer ─────────────────────────────────────
    def synthesize(self, winners: List[SwarmCandidate], seeds: List[Dict[str, Any]],
                   rnd: int) -> List[SwarmCandidate]:
        if self.cfg.synth_pairs <= 0 or not winners or not seeds:
            return []
        import genetic_ideation
        pairs: List[Tuple[SwarmCandidate, Dict[str, Any]]] = []
        used: set = set()
        for w in winners:
            for s in seeds:
                if not s.get("idea") or s["title"] in used or s.get("agent") == w.skill:
                    continue
                pairs.append((w, s))
                used.add(s["title"])
                break
            if len(pairs) >= self.cfg.synth_pairs:
                break
        if not pairs:
            return []
        sk = self.agents["synthesizer"]
        st = self.stat("synthesizer")

        def _cross(pair: Tuple[SwarmCandidate, Dict[str, Any]]) -> Optional[SwarmCandidate]:
            w, s = pair
            child = genetic_ideation.crossover(w.idea, s["idea"], claude_client=self.voice("synthesizer"),
                                               rng=random.Random(self.rng.random()),
                                               max_tokens=sk.max_tokens, temperature=sk.temperature)
            d = _make_idea(child, self.topic, "synthesizer") if child is not None else None
            if not d:
                return None
            d["synthesized_from"] = [w.title, s["title"]]
            return SwarmCandidate(idea=d, skill="synthesizer", round=rnd, parents=[w.title, s["title"]])

        t = time.time()
        st.requested += len(pairs)
        out = [c for c in self.pmap(_cross, pairs) if isinstance(c, SwarmCandidate)]
        st.produced += len(out)
        st.elapsed_s += time.time() - t
        if not out:
            self.note_error("synthesizer", "no child from the crosses")
        return out

    def design_methods(self, top: List[SwarmCandidate]) -> None:
        if not top:
            return
        sk = self.agents["method_designer"]
        st = self.stat("method_designer")

        def _routes(c: SwarmCandidate) -> List[Dict[str, str]]:
            v = self.voice("method_designer")
            user = (f"Topic: {self.topic}\n\n{_idea_block(c.idea)}\n\n"
                    "Write three different method routes for this idea. Return JSON: "
                    '{"routes": [{"name": "<three to six words>", "approach": "<two plain sentences>", '
                    '"data_needed": "<what data, and whether it exists>", '
                    '"main_risk": "<the most likely reason this route fails>", '
                    '"first_experiment": "<what to run in the first two weeks, with a number that counts as a signal>", '
                    '"trade_off": "<what this route gains and gives up versus the others>"}, ...]}')
            obj = _call_json(v, user, sk)
            routes = []
            for r in (obj or {}).get("routes") or []:
                if isinstance(r, dict) and str(r.get("name") or "").strip():
                    routes.append({k: str(r.get(k) or "").strip()[:400] for k in
                                   ("name", "approach", "data_needed", "main_risk", "first_experiment", "trade_off")})
            if not routes:
                self.note_error("method_designer", v.last_error or "no routes in the answer")
            return routes[:3]

        t = time.time()
        st.requested += len(top)
        outs = self.pmap(_routes, top)
        for c, r in zip(top, outs):
            if isinstance(r, list) and r:
                c.idea["method_routes"] = r
                st.produced += 1
        st.elapsed_s += time.time() - t

    # ── narrative ────────────────────────────────────────────────────────
    def why_novel(self, c: SwarmCandidate) -> str:
        slot = self.raw.get(id(c), {})
        nj, co, ux = slot.get("novelty_judge") or {}, slot.get("contrarian") or {}, slot.get("ux_critic") or {}
        parts = []
        agent = self.agents.get(c.skill)
        who = agent.title if agent else c.skill
        if nj:
            lab = nj["display_label"]
            lab_txt = {"New": "New: no paper the search found does this",
                       "Adjacent": "Adjacent: close work exists, this adds a twist",
                       "Known": "Known: a paper already does this",
                       "Unchecked": "Unchecked: no paper search answered, so the label is the judge's own view"}[lab]
            parts.append(lab_txt + (f" (closest: “{nj['closest'].get('title', '')}”)" if nj.get("closest") else "") + ".")
            if nj.get("why_new"):
                parts.append(nj["why_new"])
        parts.append(f"Proposed by the {who}" + (f" from the gap: {c.idea['gap']['gap']}" if c.idea.get("gap") else "")
                     + (f" by crossing “{c.parents[0]}” with “{c.parents[1]}”" if c.skill == "synthesizer" and len(c.parents) > 1 else "")
                     + ".")
        if co:
            verdict = {"yes": "survived", "maybe": "partly survived", "no": "did not survive"}[co["survives"]]
            parts.append(f"It {verdict} the Contrarian's attack" + (f" ({co['objection'][:140]})" if co.get("objection") else "") + ".")
        dis = (c.review.get("panel") or {}).get("dissent")
        if dis and c.scores.get("disagreement", 0) >= 0.15:
            parts.append(f"The panel split on it; the {self.agents[dis].title} disagreed most.")
        if ux.get("plain_one_liner"):
            parts.insert(0, ux["plain_one_liner"].rstrip(".") + ".")
        return " ".join(p for p in parts if p).strip()

    def stamp(self, kept: List[SwarmCandidate]) -> None:
        for rank, c in enumerate(kept, 1):
            slot = self.raw.get(id(c), {})
            nj, fj = slot.get("novelty_judge") or {}, slot.get("feasibility_judge") or {}
            ux, co = slot.get("ux_critic") or {}, slot.get("contrarian") or {}
            c.why_novel = self.why_novel(c)
            c.prior_work = list(nj.get("papers") or [])
            label = nj.get("display_label", "Unchecked") if nj else "Unchecked"
            c.idea["novelty_label"] = label
            if ux.get("plain_one_liner"):
                c.idea["plain_summary"] = ux["plain_one_liner"]
            meta = c.idea.get("execution_meta")
            if not isinstance(meta, dict):
                meta = {}
            meta["agents"] = {
                "agent": c.skill, "round": c.round, "rank": rank, "parents": list(c.parents),
                "novelty_label": label, "label_from_judge": nj.get("label"), "label_checked": bool(nj.get("checked")),
                "closest_paper": nj.get("closest"), "why_new": nj.get("why_new", ""),
                "plain_one_liner": ux.get("plain_one_liner", ""), "jargon": ux.get("jargon", []),
                "risk": fj.get("risk"), "data_needs": fj.get("data_needs"), "cost": fj.get("cost"),
                "blocker": fj.get("blocker", ""),
                "objection": co.get("objection", ""), "kill_test": co.get("kill_test", ""),
                "survives": co.get("survives"), "severity": co.get("severity"),
                "panel": (c.review.get("panel") or {}), "method_routes": c.idea.get("method_routes", []),
                "gap": c.idea.get("gap"),
            }
            meta["swarm"] = {
                "skill": c.skill, "round": c.round, "rank": rank, "parents": list(c.parents),
                "scores": dict(c.scores), "composite": c.composite, "why_novel": c.why_novel,
                "topic": self.topic, "angle": c.angle, "review": {}, "revised": False,
                "nearest_obvious": "", "tournament": {}, "evolution": [], "evidence": [],
                "prior_work": list(c.prior_work), "baseline_paper": c.idea.get("baseline_paper"),
                "engine": "novelty_agents",
            }
            c.idea["execution_meta"] = meta
            if not c.idea.get("quality_score"):
                c.idea["quality_score"] = c.composite


def _dedupe(pool: List[SwarmCandidate], threshold: float) -> Tuple[List[SwarmCandidate], List[SwarmCandidate]]:
    """Fold lexical near-duplicates into the first (higher-ranked) copy."""
    kept: List[SwarmCandidate] = []
    vecs: List[Dict[str, float]] = []
    dups: List[SwarmCandidate] = []
    for c in pool:
        v = ns._tf(ns._idea_text(c.idea))
        hit = next((k for k, kv in zip(kept, vecs) if ns._cos(v, kv) >= threshold), None)
        if hit is not None:
            c.duplicate_of = hit.title
            dups.append(c)
        else:
            kept.append(c)
            vecs.append(v)
    return kept, dups


def run_novelty_agents(
    topic: str,
    config: Optional[AgentsConfig] = None,
    claude_client: Any = _AUTOLOAD,
    on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    seeds: Optional[Iterable[Any]] = None,
    literature_tool: Any = None,
) -> AgentsResult:
    """Run the named-agent novelty swarm on `topic`.

    seeds            losing ideas from an earlier run (AgentsResult.seeds, idea
                     dicts, SwarmCandidates or titles); the Explorer revives
                     them and the Synthesizer crosses them with winners.
    literature_tool  a literature.LiteratureTool to use (tests inject one with
                     recorded responses); by default one is made when
                     config.lit_tool is on.
    """
    cfg = config or AgentsConfig()
    topic = (topic or "").strip()
    if not topic:
        raise SwarmError("Give the swarm a topic first.")
    try:
        agents = load_agents(cfg.skill_dir)
    except AgentSkillError as e:
        raise SwarmError(f"Agent skill files are broken: {e}") from e
    missing = [a for a in AGENT_ORDER if a not in agents]
    if missing:
        raise SwarmError("Missing agent skill file(s): " + ", ".join(missing))
    client = ns._resolve_client(claude_client)
    if not ns._client_ready(client):
        raise SwarmError("No LLM provider is configured. Set IDEAGRAPH_PROVIDER and the "
                         "matching API key in .env (or Admin → LLM Provider), then rerun.")
    _ensure_headroom(client, cfg)
    calls_before = getattr(client, "_calls_made", None)

    lit = literature_tool
    if lit is None and cfg.lit_tool:
        try:
            import literature
            lit = literature.LiteratureTool(client, web_budget=cfg.lit_web_budget, live=cfg.lit_live)
        except Exception:  # noqa: BLE001
            lit = None

    run = _Run(topic, cfg, client, agents, on_event, lit)
    res = run.result
    res.agents = {n: {"title": a.title, "emoji": a.emoji, "stage": a.stage, "prior": a.prior,
                      "description": a.description, "file": os.path.relpath(a.path, _HERE) if a.path else ""}
                  for n, a in agents.items() if n in AGENT_ORDER}
    base_w = dict(cfg.seat_weights) if cfg.seat_weights else {
        s: (agents[s].weight or DEFAULT_SEAT_WEIGHTS[s]) for s in JUDGE_SEATS}
    res.panel_weights = capped_weights(base_w, JUDGE_SEATS)
    run.emit("start", f"{len(AGENT_ORDER)} novelty agents on “{topic}”",
             agents=list(AGENT_ORDER), rounds=cfg.rounds)

    seed_pool: List[Dict[str, Any]] = [s for s in (_seed_from(x) for x in (seeds or [])) if s]
    pool: List[SwarmCandidate] = []
    duplicates: List[SwarmCandidate] = []
    arch = None
    kept: List[SwarmCandidate] = []
    for rnd in range(1, max(1, int(cfg.rounds)) + 1):
        r0 = time.time()
        empty = run.empty_cells(arch) if arch is not None else []
        # Explorer maps the topic; the paper search follows its queries.
        run.emit("explore", f"Round {rnd}: Explorer mapping angles"
                 + (f" and reviving {len(seed_pool)} seed(s)" if seed_pool else ""))
        angles = run.explore_map(seed_pool[:4], empty)
        if rnd == 1:
            res.angles = [{"angle": a["angle"], "assumption": a["assumption"], "far_domain": a["far_domain"]}
                          for a in angles]
        if lit is not None and rnd == 1:
            import literature
            found = run.search(topic, "Explorer", limit=6)
            for a in angles:
                found = literature.merge(found, run.search(a.get("query", ""), "Explorer", limit=4),
                                         cap=cfg.papers_max)
            res.papers = found[: cfg.papers_max]
            run.emit("literature", f"Found {len(res.papers)} paper(s) for the scouts to read",
                     n=len(res.papers))
        if not angles:
            angles = [{"angle": topic, "assumption": "", "far_domain": "", "query": topic}]
        # Scouts run together: Explorer per angle, Gap Miner, Analogist (analogy + TRIZ).
        revive = list(seed_pool)
        jobs: List[Tuple[str, Any]] = []
        for i, a in enumerate(angles):
            jobs.append(("explore", (a, revive[i] if i < len(revive) else None)))
        if cfg.n_gaps > 0 and rnd == 1:
            jobs.append(("gaps", None))
        jobs += [("analogy", "analogy"), ("triz", "contradiction")]
        run.emit("scout", f"Round {rnd}: {len(jobs)} scout task(s) running")

        def _scout(job: Tuple[str, Any]) -> List[SwarmCandidate]:
            kind, arg = job
            if kind == "explore":
                return run.explore_idea(arg)
            if kind == "gaps":
                return run.mine_gaps()
            return run.analogize(arg)

        new: List[SwarmCandidate] = []
        for job, out in zip(jobs, run.pmap(_scout, jobs)):
            if isinstance(out, Exception):
                who = {"explore": "explorer", "gaps": "gap_miner"}.get(job[0], "analogist")
                run.note_error(who, f"{type(out).__name__}: {str(out)[:120]}")
                continue
            for c in out or []:
                c.round = rnd
                new.append(c)
        for c in new:
            st = run.stat(c.skill)
            st.produced += 1
        run.stat("explorer").requested += len(angles) + 1
        run.stat("gap_miner").requested += cfg.n_gaps if rnd == 1 else 0
        run.stat("analogist").requested += cfg.n_analogy + cfg.n_triz
        if res.gaps and rnd == 1:
            run.emit("gaps", f"Gap Miner found {len(res.gaps)} gap(s), "
                             f"{sum(1 for g in res.gaps if g['status'] == 'found')} backed by papers")
        run.emit("scout", f"Round {rnd}: {len(new)} new idea(s)", n=len(new))

        pool, dups = _dedupe(sorted(pool, key=lambda c: -c.composite) + new, cfg.dedupe_threshold)
        duplicates += [d for d in dups if d in new]
        run.emit("panel", f"Round {rnd}: panel of 4 seats judging {sum(1 for c in pool if id(c) not in run.raw)} idea(s)")
        run.judge(pool)
        run.aggregate(pool)
        kept, losers, arch = run.place(pool)
        # Synthesizer: winners × the best losing ideas of other agents (this round + carried seeds).
        # Partners: ideas that lost, then the lower half of the list, then carried seeds.
        half = max(1, len(kept) // 2)
        partners = ([run.to_seed(c, len(kept) + i + 1, len(pool)) for i, c in enumerate(losers)]
                    + [run.to_seed(c, half + i + 1, len(pool)) for i, c in enumerate(kept[half:])]
                    + [s for s in seed_pool if s.get("idea")])
        kids = run.synthesize(kept[: max(1, cfg.synth_pairs)], partners, rnd)
        if kids:
            pool, dups = _dedupe(pool + kids, cfg.dedupe_threshold)
            duplicates += [d for d in dups if d in kids]
            run.judge(pool)
            run.aggregate(pool)
            kept, losers, arch = run.place(pool)
            run.emit("synthesize", f"Synthesizer crossed {len(kids)} winner(s) with losing ideas")
        # Seeds for the next round: ideas that missed the list, then the bottom
        # third of the list (the panel ranked them low; a rewrite may lift them).
        lost = [run.to_seed(c, len(kept) + i + 1, len(pool)) for i, c in enumerate(losers)]
        if len(lost) < cfg.seeds_kept:
            low = kept[len(kept) - max(1, len(kept) // 3):] if len(kept) > 2 else []
            lost += [run.to_seed(c, len(kept) - len(low) + i + 1, len(pool),
                                 why=f"bottom third of the panel (ranked {len(kept) - len(low) + i + 1} of {len(pool)})")
                     for i, c in enumerate(low)]
        seed_pool = lost[: cfg.seeds_kept]
        res.rounds_run.append({"round": rnd, "new": len(new), "synthesized": len(kids),
                               "pool": len(pool), "coverage": round(arch.coverage(), 4),
                               "seconds": round(time.time() - r0, 1)})
        run.emit("map", f"Round {rnd}: map covers {arch.coverage():.0%} of 21 cells; "
                        f"{len(seed_pool)} losing idea(s) kept as seeds")

    run.emit("methods", f"Method Designer writing routes for the top {min(cfg.method_top_k, len(kept))}")
    run.design_methods(kept[: max(0, int(cfg.method_top_k))])
    run.stamp(kept)

    for name in AGENT_ORDER:
        st = run.stat(name)
        mine = [c for c in pool if c.skill == name]
        st.kept = sum(1 for c in kept if c.skill == name)
        if mine:
            st.mean_composite = round(sum(c.composite for c in mine) / len(mine), 4)
            st.best_composite = round(max(c.composite for c in mine), 4)
        st.elapsed_s = round(st.elapsed_s, 2)
    res.candidates = kept
    res.duplicates = duplicates
    res.seeds = [{k: v for k, v in s.items()} for s in seed_pool]
    res.map = run.map_view(arch, kept) if arch is not None else {}
    res.judge_mode = "llm" if run.used_llm_judge else "heuristic"
    if lit is not None:
        try:
            res.lit_searches = list(lit.log)
            res.lit_summary = lit.summary()
        except Exception:  # noqa: BLE001
            pass
    res.llm_calls = run.counter.n
    calls_after = getattr(client, "_calls_made", None)
    if isinstance(calls_before, int) and isinstance(calls_after, int):
        res.llm_calls = max(res.llm_calls, calls_after - calls_before)
    res.elapsed_s = round(time.time() - run.t0, 2)
    run.emit("done", f"{len(kept)} ranked idea(s) from {len(AGENT_ORDER)} agents in {res.elapsed_s:.0f}s",
             kept=len(kept), llm_calls=res.llm_calls)
    run.cancel.set()                           # abandoned threads stop paying
    return res


def result_to_markdown(result: AgentsResult) -> str:
    """Short report: ranked ideas with label, plain line, routes; map; seeds."""
    lines = [f"# Novelty agents: {result.topic}", "",
             f"{len(result.candidates)} ideas · {result.llm_calls} LLM calls · {result.elapsed_s:.0f}s · "
             f"map coverage {float(result.map.get('coverage', 0)):.0%}", ""]
    for i, c in enumerate(result.candidates, 1):
        meta = (c.idea.get("execution_meta") or {}).get("agents", {})
        lines.append(f"## {i}. {c.title}  ·  {meta.get('novelty_label', 'Unchecked')}  ·  panel {c.composite:.2f}")
        if c.why_novel:
            lines.append(c.why_novel)
        for r in c.idea.get("method_routes") or []:
            lines.append(f"- **{r['name']}**: {r['approach']} First experiment: {r['first_experiment']}")
        lines.append("")
    if result.seeds:
        lines.append("## Seeds for the next round")
        lines += [f"- {s['title']} ({s['lost_because']})" for s in result.seeds]
    return "\n".join(lines)
