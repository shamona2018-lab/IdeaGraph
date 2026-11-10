"""
arena.py — the 1000-agent novelty arena.

Earlier rounds found that adding stages to a 12-agent swarm (tournaments,
evolution, a nine-agent panel) did not beat v2. This module tests a
different hypothesis: *breadth*. Many cheap, deliberately different agents
explore far more of the idea space than 12 can, and a staged arena keeps
the judging cost bounded while the best of that breadth rises to the top.

Agents
  Each agent is a combination of three traits, so 1000 agents are 1000
  different briefs, not 1000 copies:
    lens      a far field it borrows from (25: ecology, game design, law, …)
    move      a named creative operator (12: inversion, TRIZ, revive, scale shift, …)
    stance    what it optimises for (4: contrarian, frugal, moonshot, people-first)
  25 × 12 × 4 = 1200 possible agents; build_pool(n) takes an even spread
  (1000 by default).

Arena (four stages, each cheaper per idea than the last is expensive)
  1. Generate  agents write in panels of `panel_size` (one call per panel)
  2. Dedupe    word-overlap clustering drops near-copies (free)
  3. Screen    a cheap judge rates ideas in batches (novelty, testability,
               impact); missing ratings fall back to the heuristic judge
  4. Swiss     the top `arena_size`, picked with lens/move quotas so one
               niche can't take every seat, play `swiss_rounds` rounds of
               head-to-head duels. Each duel is judged twice with the order
               swapped; a split verdict is a draw (position-balanced).
  3b. Clones  the best `clone_parents` agents get `clones_per_parent` clones,
               each changing exactly one trait to one that is rare among
               the top ideas; clone ideas are deduped, screened and compete
               for seats (round eight)
  5. Jury     the top `jury_top` replay every pair before three jurors
               (novelty, rigor, impact), both orders; reports agreement
  Finals      the top `final_k` are searched `novelty_queries` ways, get
               Known/Adjacent/New labels against real papers and three ways
               to carry them out (idea_cards).

Cost control
  estimate(cfg, model) quotes calls and dollars before a run. During a run
  `cost_cap_usd` stops launching new generation panels once the client's
  spend passes 70% of the cap (the rest is kept for judging), and the arena
  shrinks if needed. The stand-in model costs nothing.

Public API
  build_pool(n, seed=None) → List[ArenaAgent]
  ArenaConfig, estimate(cfg, model) → dict
  run_arena(topic, cfg, claude_client, on_event) → ArenaResult (a SwarmResult)
"""
from __future__ import annotations

import math
import random
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import novelty_swarm as ns
from novelty_swarm import SwarmCandidate, SwarmResult

# ── The agent pool ───────────────────────────────────────────────────────────

LENSES: Tuple[Tuple[str, str], ...] = (
    ("ecology", "Ecologist"), ("game design", "Game designer"), ("economics", "Economist"),
    ("epidemiology", "Epidemiologist"), ("materials science", "Materials scientist"),
    ("urban planning", "Urban planner"), ("cognitive psychology", "Psychologist"),
    ("linguistics", "Linguist"), ("music", "Composer"), ("logistics", "Logistics planner"),
    ("insurance and finance", "Actuary"), ("law and regulation", "Lawyer"),
    ("anthropology", "Anthropologist"), ("robotics", "Roboticist"), ("astronomy", "Astronomer"),
    ("cooking", "Chef"), ("sports science", "Coach"), ("architecture", "Architect"),
    ("education", "Teacher"), ("journalism", "Journalist"), ("agriculture", "Farmer"),
    ("immunology", "Immunologist"), ("cryptography", "Cryptographer"),
    ("theatre and improv", "Improv actor"), ("statistical physics", "Physicist"),
)

MOVES: Tuple[Tuple[str, str, str], ...] = (
    ("analogy", "Bridger", "Borrow one working mechanism from your field and transplant it."),
    ("inversion", "Inverter", "Take the assumption everyone in the topic shares and flip it."),
    ("extreme", "Extremist", "Push one axis (scale, speed, cost, population, time) to an extreme."),
    ("triz", "Resolver", "Name two things the topic trades off and find a way to get both."),
    ("combine", "Fuser", "Fuse two approaches the topic treats as rivals into one design."),
    ("eliminate", "Subtractor", "Remove the part everyone thinks is essential and make it work."),
    ("revive", "Reviver", "Revive an approach the field dropped and say what has changed since."),
    ("failure", "Failure hunter", "Start from how current methods fail and design for that failure."),
    ("future_back", "Futurist", "Imagine the problem solved in 2040 and work back to a first step."),
    ("null_test", "Skeptic", "Test a belief everyone assumes but nobody has checked properly."),
    ("cross_scale", "Scale-shifter", "Move the problem one scale up or down (cell, person, city, planet) "
                                     "and solve it at that scale."),
    ("adjacent", "Recombiner", "Pair a tool that became possible in the last two years with a problem "
                               "the field gave up on."),
)

STANCES: Tuple[Tuple[str, str, str], ...] = (
    ("contrarian", "contrarian", "Prefer the idea most experts would doubt at first."),
    ("frugal", "frugal", "A small team with little money must be able to test it within months."),
    ("moonshot", "moonshot", "Aim for a result that would change the field if it worked."),
    ("people", "people-first", "Start from the people affected and what they would do differently."),
)

# Round-seven behaviour: no clones, no jury, one search per finalist.
PLAIN: Dict[str, int] = {"clone_rounds": 0, "jury_top": 0, "novelty_queries": 1}

POOL_MAX = len(LENSES) * len(MOVES) * len(STANCES)      # 1200 (25 x 12 x 4)
DEFAULT_AGENTS = 1000


@dataclass(frozen=True)
class ArenaAgent:
    id: str
    lens: str
    move: str
    stance: str
    name: str
    brief: str

    def to_dict(self) -> Dict[str, str]:
        return asdict(self)


def _agent(li: int, mi: int, si: int) -> ArenaAgent:
    lens, role = LENSES[li]
    move, mname, mhow = MOVES[mi]
    stance, sname, show = STANCES[si]
    return ArenaAgent(
        id=f"a{li:02d}{mi:02d}{si}", lens=lens, move=move, stance=stance,
        name=f"{role} · {mname} · {sname}",
        brief=f"You think like a {role.lower()} ({lens}). {mhow} {show}",
    )


def build_pool(n: int = DEFAULT_AGENTS, seed: Optional[int] = None) -> List[ArenaAgent]:
    """`n` distinct agents (1 … POOL_MAX). Below the maximum the pool is an even spread
    across lenses, moves and stances: walking the grid along a diagonal
    order covers every move and stance before any combination repeats a lens."""
    n = max(1, min(POOL_MAX, int(n)))
    L, M, S = len(LENSES), len(MOVES), len(STANCES)
    order: List[Tuple[int, int, int]] = []
    seen = set()
    for k in range(POOL_MAX):
        # Mixed-radix diagonal: consecutive agents change all three traits.
        li, mi, si = k % L, (k // L + k) % M, (k // (L * M) + k) % S
        while (li, mi, si) in seen:      # fall back to the next free slot
            si = (si + 1) % S
            if si == (k // (L * M) + k) % S:
                mi = (mi + 1) % M
        seen.add((li, mi, si))
        order.append((li, mi, si))
    if seed is not None:
        head = order[:n]
        random.Random(seed).shuffle(head)
        order = head
    return [_agent(*t) for t in order[:n]]


# ── Config / result ──────────────────────────────────────────────────────────

@dataclass
class ArenaConfig:
    n_agents: int = DEFAULT_AGENTS
    panel_size: int = 8               # agents per generation call
    screen_batch: int = 10            # ideas rated per screening call
    arena_size: int = 32              # ideas that enter the Swiss rounds
    swiss_rounds: int = 5             # log2(32): one unbeaten idea at most, usually
    per_lens_cap: int = 3             # arena seats one lens may take
    per_move_cap: int = 6             # arena seats one move may take
    dedupe_threshold: float = 0.78
    final_k: int = 8                  # labelled, routed and shown first
    keep: int = 20                    # ideas on the final list
    cost_cap_usd: float = 5.0         # stop generating at 70% of this
    workers: int = 8
    seed: Optional[int] = None
    lit_tool: bool = True
    output_language: str = ""
    # Round eight
    clone_rounds: int = 1             # waves of clones of the best agents (0 = off)
    clone_parents: int = 12           # best agents cloned per wave
    clones_per_parent: int = 3        # each clone changes exactly one trait
    jury_top: int = 4                 # top ideas replayed before a 3-judge jury (0 = off)
    novelty_queries: int = 3          # searches per finalist before it may be called New

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ArenaResult(SwarmResult):
    engine: str = "arena"
    agents_used: int = 0
    ideas_generated: int = 0
    after_dedupe: int = 0
    standings: List[Dict[str, Any]] = field(default_factory=list)
    niches: Dict[str, int] = field(default_factory=dict)          # lens → ideas generated
    stopped_for_cost: bool = False
    cost_usd: float = 0.0
    clones: List[Dict[str, Any]] = field(default_factory=list)    # one row per clone agent
    clone_gain: Dict[str, Any] = field(default_factory=dict)      # clones vs first wave
    jury: Dict[str, Any] = field(default_factory=dict)            # final replay by 3 judges

    def to_dict(self) -> Dict[str, Any]:
        d = super().to_dict()
        d.update({"engine": self.engine, "agents_used": self.agents_used,
                  "ideas_generated": self.ideas_generated, "after_dedupe": self.after_dedupe,
                  "standings": list(self.standings), "niches": dict(self.niches),
                  "stopped_for_cost": self.stopped_for_cost, "cost_usd": round(self.cost_usd, 4),
                  "clones": list(self.clones), "clone_gain": dict(self.clone_gain), "jury": dict(self.jury)})
        return d


# Rough token sizes per call, measured from the prompts below.
_TOK = {
    "gen_in": 650, "gen_in_per_agent": 60, "gen_out_per_agent": 260,
    "screen_in_per_idea": 170, "screen_in": 250, "screen_out_per_idea": 40,
    "duel_in": 650, "duel_out": 70,
    "card_in": 900, "card_out": 650,
}


def estimate(cfg: ArenaConfig, model: str = "claude-haiku-4-5") -> Dict[str, Any]:
    """Calls and dollars for one run, before it starts (an upper bound: dedupe
    usually removes some ideas before screening)."""
    try:
        from claude_provider import CLAUDE_PRICING
        rate = CLAUDE_PRICING.get(model) or CLAUDE_PRICING["claude-haiku-4-5"]
    except Exception:  # noqa: BLE001
        rate = {"input": 1.0, "output": 5.0}
    n = max(1, min(POOL_MAX, int(cfg.n_agents)))
    panels = math.ceil(n / max(1, cfg.panel_size))
    screens = math.ceil(n / max(1, cfg.screen_batch))
    seats = min(cfg.arena_size, n)
    duels = (seats // 2) * max(0, cfg.swiss_rounds) * 2
    cards = min(cfg.final_k, seats) * 2 + min(cfg.keep, n)
    n_clones = max(0, cfg.clone_rounds) * cfg.clone_parents * cfg.clones_per_parent
    clone_panels = max(0, cfg.clone_rounds) * math.ceil(cfg.clone_parents * cfg.clones_per_parent
                                                         / max(1, cfg.panel_size))
    clone_screens = math.ceil(n_clones / max(1, cfg.screen_batch)) if n_clones else 0
    jt = min(cfg.jury_top, seats)
    jury_calls = (jt * (jt - 1) // 2) * len(JURORS) * 2
    panels += clone_panels
    screens += clone_screens
    duels += jury_calls
    n += n_clones
    tin = (panels * (_TOK["gen_in"] + cfg.panel_size * _TOK["gen_in_per_agent"])
           + screens * (_TOK["screen_in"] + cfg.screen_batch * _TOK["screen_in_per_idea"])
           + duels * _TOK["duel_in"] + cards * _TOK["card_in"])
    tout = (n * _TOK["gen_out_per_agent"] + n * _TOK["screen_out_per_idea"]
            + duels * _TOK["duel_out"] + cards * _TOK["card_out"])
    usd = (tin * rate["input"] + tout * rate["output"]) / 1e6
    return {"calls": panels + screens + duels + cards, "panels": panels, "screens": screens,
            "duels": duels, "cards": cards, "input_tokens": tin, "output_tokens": tout,
            "usd": round(usd, 2), "model": model}


# ── Prompts ──────────────────────────────────────────────────────────────────

_GEN_SYSTEM = (
    "You speak for a panel of independent idea agents. Each agent has its own brief and writes "
    "exactly one idea that follows that brief, on the topic given. Ideas must differ from each "
    "other in mechanism, not just wording. Each idea is concrete and testable: a mechanism in one "
    "sentence, a hypothesis with a number to hit, and a first experiment. Never invent a paper or "
    "a citation. Plain language. Answer with JSON only."
)

_EXPAND_SYSTEM = (
    "You turn a short, bold idea into a complete research or product plan without making it "
    "tamer. Plain language, specific numbers, a real baseline. Never invent a paper or a "
    "citation. Answer with JSON only."
)

_SCREEN_SYSTEM = (
    "You are a fast, strict screening judge for research and product ideas. Rate each idea "
    "1-10 on novelty (a non-obvious mechanism, not a re-labelled known method), testability "
    "(a clear experiment and metric within a year) and impact (who would act differently). "
    "Most ideas are average: use the whole scale. Answer with JSON only."
)


def _gen_prompt(topic: str, panel: Sequence[ArenaAgent], avoid: Sequence[str]) -> str:
    rows = "\n".join(f"- {a.id}: {a.brief}" for a in panel)
    av = ""
    if avoid:
        av = "\nAlready taken by other panels (do not repeat these mechanisms):\n" + \
             "\n".join(f"- {t}" for t in avoid[:12]) + "\n"
    return (
        f"Topic: {topic}\n\nAgents on this panel:\n{rows}\n{av}\n"
        f"Write one idea per agent, {len(panel)} in total, in the same order.\n"
        "Return JSON:\n"
        '{"ideas": [{"agent": "<agent id>", "title": "<short plain title, at most 12 words>", '
        '"mechanism": "<how it works, one sentence>", '
        '"hypothesis": "<a testable claim with a number to hit>", '
        '"method": "<first experiment: data, metric, the cheapest strong baseline>", '
        '"why_novel": "<one plain sentence, at most 25 words>"}, ...]}'
    )


def _screen_prompt(topic: str, batch: Sequence[SwarmCandidate]) -> str:
    rows = "\n\n".join(
        f"[{i + 1}] {c.title}\nMechanism: {c.idea.get('mechanism', '')}\n"
        f"Hypothesis: {c.idea.get('hypothesis', '')}" for i, c in enumerate(batch))
    return (
        f"Topic: {topic}\n\nIdeas:\n{rows}\n\nRate every idea.\n"
        "Return JSON:\n"
        '{"ratings": [{"n": "<idea number>", "novelty": "<number 1-10>", '
        '"testability": "<number 1-10>", "impact": "<number 1-10>"}, ...]}'
    )


# Three jurors replay the top ideas. Each reads the same pair with its own
# priority, so a winner has to convince judges who want different things.
JURORS: Tuple[Tuple[str, str, str], ...] = (
    ("novelty", "Novelty juror",
     "You are a tournament judge on a three-person jury for research and product ideas. "
     "Your priority is novelty: pick the idea whose mechanism an expert in the field would "
     "least expect, as long as it can still be tested within a year. Ignore length and polish."),
    ("rigor", "Rigor juror",
     "You are a tournament judge on a three-person jury for research and product ideas. "
     "Your priority is rigor: pick the idea with the clearer falsifiable claim, the stronger "
     "baseline and the cheaper decisive first experiment, as long as it is not an old idea "
     "renamed. Ignore length and polish."),
    ("impact", "Impact juror",
     "You are a tournament judge on a three-person jury for research and product ideas. "
     "Your priority is impact: pick the idea that would change what real people or the field "
     "do if it worked, as long as it is new and testable. Ignore length and polish."),
)


def _jury_match(a: SwarmCandidate, b: SwarmCandidate, topic: str, client: Any,
                juror: Tuple[str, str, str]) -> Optional[str]:
    """One juror, one order: 'A', 'B' or None when the call failed."""
    try:
        resp = client.call(system=juror[2], user=f"Juror: {juror[1]}\n" + ns._match_prompt(a.idea, b.idea, topic),
                           max_tokens=200, temperature=0.2, json_mode=True)
    except Exception:  # noqa: BLE001
        return None
    if not getattr(resp, "success", False):
        return None
    w = str((ns._parse_json(getattr(resp, "text", "") or "") or {}).get("winner") or "").strip().upper()[:1]
    return w if w in ("A", "B") else None


def clone_agents(parents: Sequence[Tuple[ArenaAgent, str]], per_parent: int,
                 taken: set, top_traits: Dict[str, Dict[str, int]], wave: int = 1,
                 seed: Optional[int] = None) -> List[Tuple[ArenaAgent, ArenaAgent, str]]:
    """Clones of strong agents. Each clone keeps two of its parent's traits
    and changes exactly one (lens, move or stance), so the arena can tell
    which trait made the parent strong. The changed trait goes to a value
    that is rare among the top ideas, and a combination no agent has used
    yet is preferred. Returns (clone, parent, changed trait) triples."""
    rng = random.Random(seed if seed is not None else 0)
    idx = {"lens": {v[0]: i for i, v in enumerate(LENSES)},
           "move": {v[0]: i for i, v in enumerate(MOVES)},
           "stance": {v[0]: i for i, v in enumerate(STANCES)}}
    size = {"lens": len(LENSES), "move": len(MOVES), "stance": len(STANCES)}
    out: List[Tuple[ArenaAgent, ArenaAgent, str]] = []
    used = set(taken)
    for parent, title in parents:
        base = {"lens": idx["lens"].get(parent.lens), "move": idx["move"].get(parent.move),
                "stance": idx["stance"].get(parent.stance)}
        if None in base.values():
            continue
        made = 0
        for k in range(max(0, per_parent)):
            trait = ("move", "lens", "stance")[k % 3]
            options = []
            for v in range(size[trait]):
                if v == base[trait]:
                    continue
                t = dict(base, **{trait: v})
                combo = (t["lens"], t["move"], t["stance"])
                name = (LENSES, MOVES, STANCES)[("lens", "move", "stance").index(trait)][v][0]
                rare = top_traits.get(trait, {}).get(name, 0)
                options.append(((combo in used), rare, rng.random(), combo))
            if not options:
                continue
            options.sort()
            combo = options[0][3]
            used.add(combo)
            made += 1
            child = _agent(*combo)
            move_how = MOVES[combo[1]][2]
            stance_how = STANCES[combo[2]][2]
            role, lens = LENSES[combo[0]][1], LENSES[combo[0]][0]
            brief = (f"You think like a {role.lower()} ({lens}). {move_how} {stance_how} "
                     f"You are a clone of a strong agent whose idea was “{title[:90]}”: keep what made "
                     f"it strong, but your {trait} is different, so reach a different mechanism.")
            child = ArenaAgent(id=f"{parent.id}c{wave}{made}", lens=child.lens, move=child.move,
                               stance=child.stance, name=child.name + " · clone", brief=brief)
            out.append((child, parent, trait))
    return out


# ── Helpers ──────────────────────────────────────────────────────────────────

def _num(x: Any) -> Optional[float]:
    try:
        v = float(str(x).strip().split()[0])
    except (TypeError, ValueError, IndexError):
        return None
    if math.isnan(v):
        return None
    return max(1.0, min(10.0, v))


def _spent(client: Any) -> float:
    t = getattr(client, "usage_totals", None)
    try:
        return float((t or {}).get("cost_usd") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _ensure_headroom(client: Any, need: int) -> None:
    budget, made = getattr(client, "call_budget", None), getattr(client, "_calls_made", None)
    if isinstance(budget, int) and isinstance(made, int) and budget - made < need:
        try:
            client.call_budget = made + need
        except Exception:  # noqa: BLE001
            pass


def _text(c: SwarmCandidate) -> str:
    d = c.idea
    return f"{d.get('title', '')} {d.get('mechanism', '')} {d.get('hypothesis', '')}"


def dedupe(cands: List[SwarmCandidate], threshold: float) -> Tuple[List[SwarmCandidate], List[SwarmCandidate]]:
    """Greedy near-copy removal on word overlap. An inverted index keeps it
    fast at 1000 ideas: only ideas sharing a rare-ish word are compared."""
    vecs = [ns._tf(_text(c)) for c in cands]
    index: Dict[str, List[int]] = {}
    kept: List[int] = []
    dups: List[SwarmCandidate] = []
    for i, v in enumerate(vecs):
        if not v:
            dups.append(cands[i])
            continue
        top = sorted(v, key=v.get, reverse=True)[:6]
        near = {j for w in top for j in index.get(w, ())}
        hit = next((j for j in near if ns._cos(v, vecs[j]) >= threshold), None)
        if hit is not None:
            cands[i].duplicate_of = cands[hit].title
            dups.append(cands[i])
            continue
        kept.append(i)
        for w in top:
            index.setdefault(w, []).append(i)
    return [cands[i] for i in kept], dups


def pick_seats(ranked: List[SwarmCandidate], size: int, per_lens: int, per_move: int) -> List[SwarmCandidate]:
    """Best-first with niche quotas, so the arena is not one lens's echo
    chamber. Quotas relax only if the pool can't fill the seats otherwise."""
    seats: List[SwarmCandidate] = []
    by_lens: Dict[str, int] = {}
    by_move: Dict[str, int] = {}
    for c in ranked:
        if len(seats) >= size:
            break
        a = c.idea.get("arena_agent") or {}
        lens, move = a.get("lens", "?"), a.get("move", "?")
        if by_lens.get(lens, 0) >= per_lens or by_move.get(move, 0) >= per_move:
            continue
        seats.append(c)
        by_lens[lens] = by_lens.get(lens, 0) + 1
        by_move[move] = by_move.get(move, 0) + 1
    for c in ranked:                       # relax: fill any empty seats
        if len(seats) >= size:
            break
        if c not in seats:
            seats.append(c)
    return seats


def swiss_pairs(players: List[SwarmCandidate], points: Dict[int, float],
                played: Dict[int, set]) -> List[Tuple[SwarmCandidate, SwarmCandidate]]:
    """Pair players with equal or close points who have not met yet."""
    order = sorted(players, key=lambda c: (-points[id(c)], -c.composite))
    free = list(order)
    pairs: List[Tuple[SwarmCandidate, SwarmCandidate]] = []
    while len(free) >= 2:
        a = free.pop(0)
        j = next((k for k, b in enumerate(free) if id(b) not in played[id(a)]), 0)
        b = free.pop(j)
        pairs.append((a, b))
    return pairs


# ── The run ──────────────────────────────────────────────────────────────────

def run_arena(topic: str, config: Optional[ArenaConfig] = None, claude_client: Any = ns._AUTOLOAD,
              on_event: Optional[Callable[[Dict[str, Any]], None]] = None) -> ArenaResult:
    cfg = config or ArenaConfig()
    topic = (topic or "").strip()
    t0 = time.time()
    res = ArenaResult(topic=topic, config=cfg.to_dict())
    lock = threading.Lock()

    def emit(phase: str, msg: str, **kw: Any) -> None:
        ev = {"phase": phase, "msg": msg, "t": round(time.time() - t0, 2), **kw}
        with lock:
            res.events.append(ev)
        if on_event:
            try:
                on_event(ev)
            except Exception:  # noqa: BLE001
                pass

    if not topic:
        raise ns.SwarmError("Please enter a topic.")
    client = ns._resolve_client(claude_client)
    if not ns._client_ready(client):
        raise ns.SwarmError("No LLM provider is configured. Set IDEAGRAPH_PROVIDER and its API key, "
                            "or run in demo mode.")
    est = estimate(cfg, str(getattr(client, "model", "") or "claude-haiku-4-5"))
    _ensure_headroom(client, 2 * est["calls"] + 50)
    spent0 = _spent(client)
    calls0 = int(getattr(client, "_calls_made", 0) or 0)
    lang = ns.language_note(cfg.output_language)
    pool = build_pool(cfg.n_agents, cfg.seed)
    panels = [pool[i:i + cfg.panel_size] for i in range(0, len(pool), max(1, cfg.panel_size))]
    emit("start", f"{len(pool)} agents in {len(panels)} panels; arena of {cfg.arena_size}, "
                  f"{cfg.swiss_rounds} Swiss rounds", estimate=est)

    # 1. Generate ─────────────────────────────────────────────────────────
    cands: List[SwarmCandidate] = []
    taken: List[str] = []
    stop = threading.Event()
    done_panels = [0]

    def run_panel(panel: List[ArenaAgent]) -> List[SwarmCandidate]:
        if stop.is_set():
            return []
        if cfg.cost_cap_usd and _spent(client) - spent0 >= 0.7 * cfg.cost_cap_usd:
            stop.set()
            return []
        with lock:
            avoid = list(taken[-12:])
        try:
            resp = client.call(system=_GEN_SYSTEM + (f"\n\nLanguage{lang}" if lang else ""),
                               user=_gen_prompt(topic, panel, avoid),
                               max_tokens=min(8000, 400 + 330 * len(panel)), temperature=1.0, json_mode=True)
        except Exception:  # noqa: BLE001
            return []
        obj = ns._parse_json(getattr(resp, "text", "") or "") if getattr(resp, "success", False) else None
        raw = (obj or {}).get("ideas") or []
        by_id = {a.id: a for a in panel}
        out: List[SwarmCandidate] = []
        used = set()
        for k, it in enumerate(raw[:len(panel)]):
            if not isinstance(it, dict) or not str(it.get("title") or "").strip():
                continue
            a = by_id.get(str(it.get("agent") or "").strip())
            if a is None or a.id in used:
                a = next((x for x in panel if x.id not in used), None)   # answered out of order
            if a is None:
                break
            used.add(a.id)
            idea = {k2: str(it.get(k2) or "").strip()[:600] for k2 in
                    ("title", "mechanism", "hypothesis", "method", "why_novel")}
            idea.update(topic=topic, description=idea["mechanism"], swarm_agent=a.name,
                        arena_agent=a.to_dict(), source_strategy="A")
            out.append(SwarmCandidate(idea=idea, skill=f"arena:{a.move}", why_novel=idea["why_novel"],
                                      angle=a.name))
        with lock:
            taken.extend(c.title for c in out)
            done_panels[0] += 1
            n_done = done_panels[0]
        if n_done % max(1, len(panels) // 10) == 0 or n_done == len(panels):
            emit("skill", f"{n_done} of {len(panels)} panels wrote ideas",
                 preview=[{"title": c.title, "skill": c.angle} for c in out[:2]])
        return out

    for r in ns._pmap(run_panel, panels, cfg.workers):
        if isinstance(r, list):
            cands.extend(r)
    res.agents_used = len({c.idea["arena_agent"]["id"] for c in cands})
    res.ideas_generated = len(cands)
    res.stopped_for_cost = stop.is_set()
    for c in cands:
        lens = c.idea["arena_agent"]["lens"]
        res.niches[lens] = res.niches.get(lens, 0) + 1
    emit("skill", f"{len(cands)} ideas from {res.agents_used} agents"
                  + (" (stopped early at the cost cap)" if res.stopped_for_cost else ""), ok=bool(cands))
    if not cands:
        res.error = "No agent produced an idea. Check the AI provider and try again."
        res.elapsed_s = round(time.time() - t0, 2)
        return res

    # 2. Dedupe ───────────────────────────────────────────────────────────
    uniq, dups = dedupe(cands, cfg.dedupe_threshold)
    res.duplicates = dups
    res.after_dedupe = len(uniq)
    emit("dedupe", f"Removed {len(dups)} near-copies; {len(uniq)} distinct ideas remain")

    # 3. Screen ───────────────────────────────────────────────────────────
    batches = [uniq[i:i + cfg.screen_batch] for i in range(0, len(uniq), max(1, cfg.screen_batch))]
    llm_rated = [0]

    def screen(batch: List[SwarmCandidate]) -> None:
        got: Dict[int, Dict[str, float]] = {}
        try:
            resp = client.call(system=_SCREEN_SYSTEM, user=_screen_prompt(topic, batch),
                               max_tokens=80 + 60 * len(batch), temperature=0.1, json_mode=True)
            obj = ns._parse_json(getattr(resp, "text", "") or "") if getattr(resp, "success", False) else None
            for k, r in enumerate((obj or {}).get("ratings") or []):
                if not isinstance(r, dict):
                    continue
                try:
                    ix = int(str(r.get("n") or "").strip().strip("[]")) - 1
                except ValueError:
                    ix = k
                vals = {ax: _num(r.get(ax)) for ax in ("novelty", "testability", "impact")}
                if 0 <= ix < len(batch) and all(v is not None for v in vals.values()):
                    got[ix] = {ax: v / 10.0 for ax, v in vals.items()}
        except Exception:  # noqa: BLE001
            pass
        for ix, c in enumerate(batch):
            s = got.get(ix)
            if s is None:
                h = ns.heuristic_judge(c.idea)
                s = {"novelty": h.get("novelty", 0.5), "testability": h.get("feasibility", 0.5),
                     "impact": h.get("impact", 0.5)}
            else:
                with lock:
                    llm_rated[0] += 1
            c.scores = dict(s)
            c.composite = round(0.5 * s["novelty"] + 0.25 * s["testability"] + 0.25 * s["impact"], 4)

    if cfg.cost_cap_usd and _spent(client) - spent0 >= 0.9 * cfg.cost_cap_usd:
        for b in batches:                    # out of money: free heuristic screen only
            for c in b:
                h = ns.heuristic_judge(c.idea)
                c.scores = {"novelty": h.get("novelty", 0.5), "testability": h.get("feasibility", 0.5),
                            "impact": h.get("impact", 0.5)}
                c.composite = round(0.5 * c.scores["novelty"] + 0.25 * c.scores["testability"]
                                    + 0.25 * c.scores["impact"], 4)
    else:
        ns._pmap(screen, batches, cfg.workers)
    res.judge_mode = "llm" if llm_rated[0] else "heuristic"
    ranked = sorted(uniq, key=lambda c: c.composite, reverse=True)
    emit("judge", f"Screened {len(uniq)} ideas ({llm_rated[0]} rated by the judge)")
    first_wave_mean = (sum(c.composite for c in uniq) / len(uniq)) if uniq else 0.0

    # 3b. Clones of the best agents ──────────────────────────────────────
    all_clones: List[SwarmCandidate] = []
    combos = {(a.lens, a.move, a.stance) for a in pool}
    lidx = {v[0]: i for i, v in enumerate(LENSES)}
    midx = {v[0]: i for i, v in enumerate(MOVES)}
    sidx = {v[0]: i for i, v in enumerate(STANCES)}
    taken_combos = {(lidx[l], midx[m], sidx[st_]) for l, m, st_ in combos}
    for wave in range(1, max(0, cfg.clone_rounds) + 1):
        if stop.is_set() or cfg.clone_parents <= 0 or cfg.clones_per_parent <= 0:
            break
        if cfg.cost_cap_usd and _spent(client) - spent0 >= 0.7 * cfg.cost_cap_usd:
            res.stopped_for_cost = True
            emit("evolve", "Skipped the clones: the spending limit is close", ok=False)
            break
        head = ranked[:max(cfg.arena_size, cfg.clone_parents)]
        top_traits: Dict[str, Dict[str, int]] = {"lens": {}, "move": {}, "stance": {}}
        for c in head:
            ag = c.idea.get("arena_agent") or {}
            for t in top_traits:
                top_traits[t][ag.get(t, "?")] = top_traits[t].get(ag.get(t, "?"), 0) + 1
        parents: List[Tuple[ArenaAgent, str]] = []
        seen_p = set()
        for c in ranked:
            ag = c.idea.get("arena_agent") or {}
            if not ag or ag.get("id") in seen_p:
                continue
            seen_p.add(ag.get("id"))
            parents.append((ArenaAgent(**{k: ag[k] for k in ("id", "lens", "move", "stance", "name", "brief")}),
                            c.title))
            if len(parents) >= cfg.clone_parents:
                break
        parent_score = {pa.id: c.composite for c in ranked
                        for pa, _t in parents if (c.idea.get("arena_agent") or {}).get("id") == pa.id}
        trio = clone_agents(parents, cfg.clones_per_parent, taken_combos, top_traits, wave,
                            None if cfg.seed is None else cfg.seed + wave)
        if not trio:
            break
        for child, _p, _t in trio:
            taken_combos.add((lidx[child.lens], midx[child.move], sidx[child.stance]))
        meta = {child.id: (parent, trait) for child, parent, trait in trio}
        agents = [child for child, _p, _t in trio]
        cpanels = [agents[i:i + cfg.panel_size] for i in range(0, len(agents), max(1, cfg.panel_size))]
        emit("evolve", f"Wave {wave}: {len(agents)} clones of the {len(parents)} best agents, "
                       f"each changing one trait")
        born: List[SwarmCandidate] = []
        for r in ns._pmap(run_panel, cpanels, cfg.workers):
            if isinstance(r, list):
                born.extend(r)
        for c in born:
            parent, trait = meta.get(c.idea["arena_agent"]["id"], (None, ""))
            if parent is not None:
                ptitle = next((t for pa, t in parents if pa.id == parent.id), "")
                c.idea["clone_of"] = {"id": parent.id, "title": ptitle, "changed": trait, "wave": wave}
                c.parents = [ptitle]
        born_ids = {id(c) for c in born}
        merged, cdups = dedupe(list(uniq) + born, cfg.dedupe_threshold)
        fresh = [c for c in merged if id(c) in born_ids]
        fresh_ids = {id(c) for c in fresh}
        res.duplicates.extend(d for d in cdups if id(d) in born_ids)
        cb = [fresh[i:i + cfg.screen_batch] for i in range(0, len(fresh), max(1, cfg.screen_batch))]
        if cb:
            ns._pmap(screen, cb, cfg.workers)
        for c in born:
            lens = c.idea["arena_agent"]["lens"]
            res.niches[lens] = res.niches.get(lens, 0) + 1
            co = c.idea.get("clone_of") or {}
            res.clones.append({"id": c.idea["arena_agent"]["id"], "agent": c.angle, "parent": co.get("id", ""),
                               "parent_title": co.get("title", ""), "changed": co.get("changed", ""),
                               "wave": wave, "title": c.title, "kept": id(c) in fresh_ids,
                               "score": round(c.composite, 4) if id(c) in fresh_ids else None,
                               "parent_score": round(parent_score.get(co.get("id", ""), 0.0), 4),
                               "beat_parent": bool(id(c) in fresh_ids and c.composite > parent_score.get(co.get("id", ""), 1e9))})
        res.ideas_generated += len(born)
        res.agents_used += len({c.idea["arena_agent"]["id"] for c in born})
        all_clones.extend(fresh)
        uniq = list(uniq) + fresh
        res.after_dedupe = len(uniq)
        ranked = sorted(uniq, key=lambda c: c.composite, reverse=True)
        res.judge_mode = "llm" if llm_rated[0] else "heuristic"
        emit("evolve", f"Wave {wave}: {len(fresh)} new clone ideas kept, "
                       f"{sum(1 for r in res.clones if r['wave'] == wave and r['beat_parent'])} beat their parent")

    # 4. Swiss arena ──────────────────────────────────────────────────────
    seats = pick_seats(ranked, cfg.arena_size, cfg.per_lens_cap, cfg.per_move_cap)
    if len(seats) % 2:
        seats = seats[:-1]
    if res.clones:
        kept = [r for r in res.clones if r["kept"]]
        res.clone_gain = {
            "clones_written": len(res.clones), "clones_kept": len(kept),
            "parents": len({r["parent"] for r in res.clones}),
            "clone_mean": round(sum(r["score"] for r in kept) / len(kept), 4) if kept else None,
            "first_wave_mean": round(first_wave_mean, 4),
            "parent_mean": round(sum(r["parent_score"] for r in kept) / len(kept), 4) if kept else None,
            "beat_parent": sum(1 for r in kept if r["beat_parent"]),
            "clones_in_arena": sum(1 for c in seats if id(c) in {id(x) for x in all_clones}),
            "seats": len(seats),
        }
    points: Dict[int, float] = {id(c): 0.0 for c in seats}
    played: Dict[int, set] = {id(c): set() for c in seats}
    opponents: Dict[int, List[int]] = {id(c): [] for c in seats}
    wld: Dict[int, List[int]] = {id(c): [0, 0, 0] for c in seats}      # wins, losses, draws
    emit("tournament", f"{len(seats)} ideas from {len({c.idea['arena_agent']['lens'] for c in seats})} "
                       f"lenses enter the arena")
    for rnd in range(1, max(0, cfg.swiss_rounds) + 1):
        if len(seats) < 2:
            break
        if cfg.cost_cap_usd and _spent(client) - spent0 >= cfg.cost_cap_usd:
            emit("tournament", "Arena stopped early at the cost cap", ok=False)
            res.stopped_for_cost = True
            break
        pairs = swiss_pairs(seats, points, played)

        def duel(p: Tuple[SwarmCandidate, SwarmCandidate]) -> Dict[str, Any]:
            a, b = p
            v1 = ns.judge_match(a, b, topic, client)          # a shown first
            v2 = ns.judge_match(b, a, topic, client)          # order swapped
            wa = (1 if v1 and v1[0] == "A" else 0) + (1 if v2 and v2[0] == "B" else 0)
            votes = (1 if v1 else 0) + (1 if v2 else 0)
            if votes == 0:
                return {"a": a, "b": b, "score_a": None, "reason": ""}
            score_a = 1.0 if wa == votes else 0.0 if wa == 0 else 0.5
            reason = (v1 or v2 or ("", ""))[1]
            return {"a": a, "b": b, "score_a": score_a, "reason": reason}

        for m in ns._pmap(duel, pairs, cfg.workers):
            if not isinstance(m, dict) or m.get("score_a") is None:
                continue
            a, b, s = m["a"], m["b"], m["score_a"]
            points[id(a)] += s
            points[id(b)] += 1.0 - s
            played[id(a)].add(id(b))
            played[id(b)].add(id(a))
            opponents[id(a)].append(id(b))
            opponents[id(b)].append(id(a))
            if s == 0.5:
                wld[id(a)][2] += 1
                wld[id(b)][2] += 1
            else:
                wld[id(a)][0 if s == 1 else 1] += 1
                wld[id(b)][1 if s == 1 else 0] += 1
            res.matches.append({"round": rnd, "a": a.title, "b": b.title, "score_a": s,
                                "winner": a.title if s == 1 else b.title if s == 0 else "draw",
                                "reason": m["reason"]})
        lead = max(seats, key=lambda c: points[id(c)])
        emit("tournament", f"Round {rnd}: {len(pairs)} duels; leader “{lead.title[:60]}” "
                           f"with {points[id(lead)]:g} point(s)")

    def buchholz(c: SwarmCandidate) -> float:
        return sum(points[o] for o in opponents[id(c)])
    seats.sort(key=lambda c: (-points[id(c)], -buchholz(c), -c.composite))

    # 5. Jury: the top few replayed before three judges ───────────────────
    jt = min(max(0, cfg.jury_top), len(seats))
    jury_pts: Dict[int, float] = {}
    if jt >= 2 and not (cfg.cost_cap_usd and _spent(client) - spent0 >= cfg.cost_cap_usd):
        top = seats[:jt]
        jobs = [(i, j, jr, sw) for i in range(jt) for j in range(i + 1, jt)
                for jr in range(len(JURORS)) for sw in (False, True)]

        def play(job: Tuple[int, int, int, bool]) -> Optional[int]:
            i, j, jr, sw = job
            a, b = (top[j], top[i]) if sw else (top[i], top[j])
            w = _jury_match(a, b, topic, client, JURORS[jr])
            if w is None:
                return None
            first, second = (j, i) if sw else (i, j)
            return first if w == "A" else second
        outs = ns._pmap(play, jobs, cfg.workers)
        by_pair: Dict[Tuple[int, int], List[Tuple[int, bool, Optional[int]]]] = {}
        for (i, j, jr, sw), w in zip(jobs, outs):
            by_pair.setdefault((i, j), []).append((jr, sw, w if isinstance(w, int) else None))
        jury_pts = {id(c): 0.0 for c in top}
        pairs_out: List[Dict[str, Any]] = []
        consistent = [0, 0]                                    # juror kept its verdict when the order flipped
        for (i, j), votes in by_pair.items():
            va = sum(1 for _jr, _sw, w in votes if w == i)
            vb = sum(1 for _jr, _sw, w in votes if w == j)
            n_v = va + vb
            if not n_v:
                continue
            per_juror: Dict[str, str] = {}
            for jr in range(len(JURORS)):
                ws = [w for r, _sw, w in votes if r == jr and w is not None]
                if len(ws) == 2:
                    consistent[1] += 1
                    consistent[0] += int(ws[0] == ws[1])
                per_juror[JURORS[jr][0]] = ("A" if all(w == i for w in ws) else "B" if all(w == j for w in ws)
                                            else "split") if ws else "none"
            sa = 1.0 if va > vb else 0.0 if vb > va else 0.5
            jury_pts[id(top[i])] += sa
            jury_pts[id(top[j])] += 1.0 - sa
            pairs_out.append({"a": top[i].title, "b": top[j].title, "votes_a": va, "votes_b": vb,
                              "winner": top[i].title if sa == 1 else top[j].title if sa == 0 else "draw",
                              "agreement": round(max(va, vb) / n_v, 3), "jurors": per_juror})
        if pairs_out:
            before = [c.title for c in top]
            pos0 = {id(c): k for k, c in enumerate(top)}
            top.sort(key=lambda c: (-jury_pts[id(c)], pos0[id(c)]))
            seats[:jt] = top
            res.jury = {
                "jurors": [j[1] for j in JURORS], "ideas": jt, "pairs": pairs_out,
                "agreement": round(sum(p["agreement"] for p in pairs_out) / len(pairs_out), 3),
                "unanimous": sum(1 for p in pairs_out if p["agreement"] == 1.0),
                "order_consistency": round(consistent[0] / consistent[1], 3) if consistent[1] else None,
                "wins": {c.title: jury_pts[id(c)] for c in top},
                "order_changed": before != [c.title for c in top],
            }
            emit("tournament", f"Jury: {len(JURORS)} judges replayed the top {jt}; "
                               f"they agreed on {round(100 * res.jury['agreement'])}% of votes")
    for pos, c in enumerate(seats, 1):
        games = len(opponents[id(c)])
        w, l_, dr = wld[id(c)]
        # Same keys as the swarm's tournament (the UI table reads them); "elo"
        # here is a Swiss rating: 1500 plus 100 per point above an even score.
        c.tournament = {"rank": pos, "points": points[id(c)], "games": games, "wins": w, "losses": l_,
                        "draws": dr, "buchholz": buchholz(c),
                        "win_rate": round(points[id(c)] / games, 3) if games else 0.0,
                        "elo": round(1500 + 100 * (points[id(c)] - games / 2), 1)}
        if id(c) in jury_pts:
            c.tournament["jury_points"] = jury_pts[id(c)]
        res.standings.append({"rank": pos, "title": c.title, "agent": c.angle,
                              "points": points[id(c)], "games": games,
                              "clone": bool(c.idea.get("clone_of")),
                              "jury": jury_pts.get(id(c))})

    rest = [c for c in ranked if c not in seats]
    final = (seats + rest)[:max(cfg.keep, cfg.final_k)]

    # Finals: labels against real papers and ways to do it ────────────────
    k = min(cfg.final_k, len(final))
    if k:
        import idea_cards
        import literature
        tool = literature.LiteratureTool(client if cfg.lit_tool else None, web_budget=0) if cfg.lit_tool else None
        emit("novelty", f"Checking the top {k} against real papers")

        def expand(c: SwarmCandidate) -> None:
            """Write a short arena idea out in the app's full idea shape
            (motivation, resources, outcome, risk, method type) so its card,
            map cell and export match every other engine's."""
            from novelty_agents import IDEA_SKELETON, _make_idea
            user = (f"Topic: {topic}\n\nIdea that won its arena round:\nTitle: {c.title}\n"
                    f"Mechanism: {c.idea.get('mechanism', '')}\nHypothesis: {c.idea.get('hypothesis', '')}\n"
                    f"First experiment: {c.idea.get('method', '')}\n\n"
                    "Write it out in full. Keep the mechanism; do not soften it.\nReturn JSON:\n" + IDEA_SKELETON)
            try:
                resp = client.call(system=_EXPAND_SYSTEM + (f"\n\nLanguage{lang}" if lang else ""), user=user,
                                   max_tokens=900, temperature=0.4, json_mode=True)
                obj = ns._parse_json(getattr(resp, "text", "") or "") if getattr(resp, "success", False) else None
            except Exception:  # noqa: BLE001
                obj = None
            full = _make_idea(obj, topic, "arena") if obj else None
            if full:
                # Fill only what the arena idea lacks: the words that won the
                # duels (title, mechanism, hypothesis, experiment) stay as they were.
                for k2, v in full.items():
                    if v and not str(c.idea.get(k2) or "").strip():
                        c.idea[k2] = v
        ns._pmap(expand, final[:min(len(final), cfg.keep)], cfg.workers)

        def card(c: SwarmCandidate) -> None:
            papers, status = idea_cards.search_idea(tool, c.idea, max(1, cfg.novelty_queries),
                                                    limit=5, agent="arena")
            c.prior_work = [literature.citation(p) for p in papers if p.get("via") != "offline_index"][:3]
            c.novelty = idea_cards.check_novelty(c.idea, papers, status, client, topic + lang)
            o = idea_cards.design_routes(c.idea, topic + lang, client)
            if isinstance(o, dict) and o.get("routes"):
                c.routes = list(o["routes"])
                c.plain_summary = str(o.get("plain_summary") or "")
            c.why_new = idea_cards.first_sentence(c.why_novel or c.idea.get("mechanism", ""))
        ns._pmap(card, final[:k], min(cfg.workers, 6))
        if tool is not None:
            res.lit_searches = list(tool.log)
            res.lit_summary = tool.summary()
    for c in final[k:]:
        c.novelty = c.novelty or {"label": "unchecked", "why": "", "closest": [], "method": "not_searched",
                                  "sources": []}
        if not c.why_new:
            from idea_cards import first_sentence
            c.why_new = first_sentence(c.why_novel or c.idea.get("mechanism", ""))
    res.candidates = final
    res.cost_usd = max(0.0, _spent(client) - spent0)
    res.llm_calls = max(0, int(getattr(client, "_calls_made", 0) or 0) - calls0)
    res.elapsed_s = round(time.time() - t0, 2)
    emit("done", f"Arena done: {res.ideas_generated} ideas from {res.agents_used} agents, "
                 f"{len(res.matches)} duels, top {len(final)} kept"
                 + (f", ${res.cost_usd:.2f} spent" if res.cost_usd else ""))
    return res


def coverage(result: ArenaResult) -> Dict[str, Any]:
    """Free diversity numbers for a run (used by the benchmark and tests)."""
    seen_lens = {c.idea.get("arena_agent", {}).get("lens") for c in result.candidates}
    seen_move = {c.idea.get("arena_agent", {}).get("move") for c in result.candidates}
    return {"lenses_in_final": len(seen_lens - {None}), "moves_in_final": len(seen_move - {None}),
            "lenses_generated": len(result.niches), "ideas_generated": result.ideas_generated,
            "after_dedupe": result.after_dedupe,
            "duplicate_share": round(1 - result.after_dedupe / result.ideas_generated, 3)
            if result.ideas_generated else 0.0}
