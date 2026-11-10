"""
arena.py: the 1000-agent pool, the staged arena, the cost cap, and its place
in the UI, the MCP server and the benchmark. Stand-in model only, no network.
"""
from __future__ import annotations

import json

import pytest

import arena
import novelty_swarm_ui as ui
from novelty_swarm import SwarmCandidate


@pytest.fixture(scope="module")
def demo():
    return ui.demo_client()


@pytest.fixture(scope="module")
def run_1000(demo, tmp_path_factory):
    # Module-scoped, so conftest's per-test "no network" settings are not in
    # place yet: set them here, or a CI runner with internet searches live.
    tmp = tmp_path_factory.mktemp("arena")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("IDEAGRAPH_LIT_LIVE", "0")
        mp.setenv("IDEAGRAPH_LIT_CACHE_DIR", str(tmp / "lit_cache"))
        mp.setenv("IDEAGRAPH_PAPER_INDEX", str(tmp / "paper_index.jsonl"))
        return arena.run_arena("faster diagnosis of sepsis in emergency rooms", arena.ArenaConfig(), demo)


# ── pool ────────────────────────────────────────────────────────────────────

def test_pool_has_1000_distinct_agents():
    pool = arena.build_pool(1000)
    assert arena.POOL_MAX == 1000 and len(pool) == 1000
    assert len({a.id for a in pool}) == 1000
    assert len({(a.lens, a.move, a.stance) for a in pool}) == 1000


@pytest.mark.parametrize("n", [10, 40, 100, 250])
def test_small_pools_spread_across_every_move_and_stance(n):
    pool = arena.build_pool(n)
    assert len(pool) == n
    assert len({a.move for a in pool}) == len(arena.MOVES)
    assert len({a.stance for a in pool}) == len(arena.STANCES)
    if n >= len(arena.LENSES):
        assert len({a.lens for a in pool}) == len(arena.LENSES)


def test_pool_is_capped_and_seed_shuffles_without_changing_members():
    assert len(arena.build_pool(5000)) == 1000 and len(arena.build_pool(0)) == 1
    a, b = arena.build_pool(100), arena.build_pool(100, seed=7)
    assert {x.id for x in a} == {x.id for x in b} and [x.id for x in a] != [x.id for x in b]


# ── estimate ────────────────────────────────────────────────────────────────

def test_estimate_quotes_calls_and_dollars():
    e = arena.estimate(arena.ArenaConfig())
    assert e["panels"] == 125 and e["screens"] == 100 and e["duels"] == 16 * 5 * 2
    assert 300 < e["calls"] < 500
    assert 1.0 < e["usd"] < 4.0                            # Haiku 4.5
    s = arena.estimate(arena.ArenaConfig(), "claude-sonnet-4-6")
    assert s["usd"] == pytest.approx(3 * e["usd"], rel=0.05)
    assert arena.estimate(arena.ArenaConfig(n_agents=250))["usd"] < e["usd"] / 2


# ── stages ──────────────────────────────────────────────────────────────────

def _cand(title, lens="ecology", move="analogy", score=0.5):
    c = SwarmCandidate(idea={"title": title, "mechanism": title, "hypothesis": "",
                             "arena_agent": {"lens": lens, "move": move}}, skill="arena")
    c.composite = score
    return c


def test_dedupe_folds_near_copies_only():
    a = _cand("graph neural network ranks drugs for rare disease repurposing")
    b = _cand("graph neural network ranks drugs for rare disease repurposing quickly")
    c = _cand("wearable sweat sensor warns nurses before sepsis shock")
    kept, dups = arena.dedupe([a, b, c], 0.78)
    assert kept == [a, c] and dups == [b] and b.duplicate_of == a.title


def test_seats_respect_niche_quotas_then_relax():
    ranked = [_cand(f"idea {i}", lens="ecology", score=1 - i / 100) for i in range(6)] + \
             [_cand(f"law idea {i}", lens="law", score=0.5 - i / 100) for i in range(2)]
    seats = arena.pick_seats(ranked, 5, per_lens=3, per_move=99)
    lenses = [c.idea["arena_agent"]["lens"] for c in seats]
    assert lenses.count("ecology") == 3
    assert lenses.count("law") == 2
    # With too few lenses the quota relaxes so every seat is filled.
    assert len(arena.pick_seats(ranked[:6], 5, per_lens=1, per_move=99)) == 5


def test_swiss_pairs_avoid_rematches():
    ps = [_cand(f"p{i}", score=i) for i in range(4)]
    pts = {id(c): 0.0 for c in ps}
    played = {id(c): set() for c in ps}
    first = arena.swiss_pairs(ps, pts, played)
    for a, b in first:
        played[id(a)].add(id(b))
        played[id(b)].add(id(a))
    second = arena.swiss_pairs(ps, pts, played)
    assert {frozenset((id(a), id(b))) for a, b in first}.isdisjoint(
        {frozenset((id(a), id(b))) for a, b in second})


# ── a full run on the stand-in model ─────────────────────────────────────────

def test_full_run_uses_all_1000_agents(run_1000):
    r = run_1000
    assert r.error is None and r.engine == "arena"
    assert r.agents_used == 1000 and r.ideas_generated == 1000
    assert 0 < r.after_dedupe <= 1000 and len(r.niches) == len(arena.LENSES)
    assert r.judge_mode == "llm"


def test_arena_is_order_balanced_swiss(run_1000):
    r = run_1000
    assert len(r.standings) == 32
    assert max(m["round"] for m in r.matches) == 5 and len(r.matches) == 16 * 5
    # Every duel was judged twice with the order swapped: 2 calls per match.
    assert sum(1 for e in r.events if e["phase"] == "tournament") >= 5
    pts = [s["points"] for s in r.standings]
    assert pts == sorted(pts, reverse=True) and sum(pts) == len(r.matches)
    lenses = {s["agent"].split(" · ")[0] for s in r.standings}
    assert len(lenses) >= 10                                  # niche quotas at work


def test_finalists_have_full_cards(run_1000):
    r = run_1000
    assert len(r.candidates) == 20
    top = r.candidates[:8]
    assert all(c.novelty.get("label") == "unchecked" for c in top)   # offline: never "new"
    assert all(len(c.routes) >= 3 and c.why_new for c in top)
    for k in ("motivation", "resources", "expected_outcome", "risk_assessment", "methodology_type"):
        assert all(c.idea.get(k) for c in r.candidates[:12]), k
    assert r.candidates[0].tournament["rank"] == 1
    json.dumps(r.to_dict())                                  # session-state safe


def test_coverage_reports_breadth(run_1000):
    cov = arena.coverage(run_1000)
    assert cov["lenses_generated"] == 25 and cov["lenses_in_final"] >= 8
    assert 0.0 <= cov["duplicate_share"] < 0.5


class _Billed:
    """Wraps the stand-in client and bills $0.10 a call."""

    def __init__(self, inner):
        self.inner = inner
        self.usage_totals = {"cost_usd": 0.0}

    def call(self, *a, **k):
        self.usage_totals["cost_usd"] += 0.10
        return self.inner.call(*a, **k)

    def __getattr__(self, n):
        return getattr(self.inner, n)


def test_cost_cap_stops_generation_and_arena(demo):
    c = _Billed(demo)
    r = arena.run_arena("reducing food waste in restaurants",
                        arena.ArenaConfig(n_agents=1000, cost_cap_usd=2.0, workers=1), c)
    assert r.stopped_for_cost
    assert r.ideas_generated < 1000
    assert r.cost_usd < 2.0 + 0.10 * 60          # generation stops at 70%; judging stays bounded
    assert r.candidates                          # still a result


def test_empty_topic_and_no_client_raise():
    import novelty_swarm as ns
    with pytest.raises(ns.SwarmError):
        arena.run_arena("  ", arena.ArenaConfig(n_agents=10), ui.demo_client())
    with pytest.raises(ns.SwarmError):
        arena.run_arena("x", arena.ArenaConfig(n_agents=10), None)


# ── UI, MCP, benchmark ──────────────────────────────────────────────────────

def test_funnel_line_is_plain(run_1000):
    line = ui.arena_funnel(run_1000.to_dict())
    assert line.startswith("1000 agents wrote 1000 ideas") and "for 5 rounds" in line
    assert ui.arena_funnel({"engine": "swarm"}) == ""
    s = ui.summarize(run_1000.to_dict())
    assert s["agents_ok"] == 1000


def test_mcp_generate_ideas_arena(monkeypatch):
    import mcp_server as ms
    monkeypatch.setattr(ui, "provider_ready", lambda: False)
    r = ms.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "generate_ideas",
                              "arguments": {"topic": "carbon-negative concrete", "effort": "arena",
                                            "agents": 100, "max_ideas": 5}}})
    out = r["result"]["structuredContent"]
    assert not r["result"]["isError"] and out["demo"] and len(out["ideas"]) == 5
    assert out["arena"].startswith("100 agents wrote")


def test_benchmark_has_arena_arms():
    from benchmarks import novelty_bench as nb
    assert {"arena", "arena250"} <= set(nb.ARMS)
    assert nb.arena_config("arena").n_agents == 1000 and nb.arena_config("arena").keep == 12
    with pytest.raises(ValueError):
        nb.arena_config("nope")


def test_arena_toggle_runs_in_the_app_demo(monkeypatch):
    """A visitor switches the arena on, sees the cost before launching, runs
    it in demo mode and gets the plain funnel line and the standings."""
    from pathlib import Path

    import novelty_swarm
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(novelty_swarm, "_resolve_client",
                        lambda c: None if c is novelty_swarm._AUTOLOAD else c)
    at = AppTest.from_file(str(Path(__file__).resolve().parent / "_swarm_app.py"), default_timeout=300).run()
    at.toggle(key="_swarm_engine_arena").set_value(True)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    caps = " ".join(str(c.value) for c in at.caption)
    assert "1000 agents" in caps and "on Haiku 4.5" in caps and "free in demo mode" in caps
    at.select_slider(key="_swarm_arena_n").set_value(250)
    at.button(key="_swarm_run").click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    d = at.session_state["_swarm_result"]
    assert d["engine"] == "arena" and d["agents_used"] == 250 and d["demo"] is True
    infos = " ".join(str(i.value) for i in at.info)
    assert "250 agents wrote" in infos
    metrics = {m.label: m.value for m in at.metric}
    assert int(metrics["Ranked ideas"]) > 0
