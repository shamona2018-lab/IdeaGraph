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
    assert arena.POOL_MAX == 1200 and arena.DEFAULT_AGENTS == 1000 and len(pool) == 1000
    assert len({a.id for a in pool}) == 1000
    assert len({(a.lens, a.move, a.stance) for a in pool}) == 1000


@pytest.mark.parametrize("n", [12, 40, 100, 250])
def test_small_pools_spread_across_every_move_and_stance(n):
    pool = arena.build_pool(n)
    assert len(pool) == n
    assert len({a.move for a in pool}) == len(arena.MOVES)
    assert len({a.stance for a in pool}) == len(arena.STANCES)
    if n >= len(arena.LENSES):
        assert len({a.lens for a in pool}) == len(arena.LENSES)


def test_pool_is_capped_and_seed_shuffles_without_changing_members():
    assert len(arena.build_pool(5000)) == 1200 and len(arena.build_pool(0)) == 1
    assert len({(a.lens, a.move, a.stance) for a in arena.build_pool(5000)}) == 1200
    a, b = arena.build_pool(100), arena.build_pool(100, seed=7)
    assert {x.id for x in a} == {x.id for x in b} and [x.id for x in a] != [x.id for x in b]


# ── estimate ────────────────────────────────────────────────────────────────

def test_estimate_quotes_calls_and_dollars():
    e = arena.estimate(arena.ArenaConfig())
    # 1000 agents in 125 panels plus 36 clones in 5; 16 Swiss duels x 5 rounds x 2
    # orders plus the jury: 6 pairs x 3 jurors x 2 orders.
    assert e["panels"] == 125 + 5 and e["screens"] == 100 + 4 and e["duels"] == 16 * 5 * 2 + 36
    assert 300 < e["calls"] < 520
    p = arena.estimate(arena.ArenaConfig(**arena.PLAIN))
    assert p["panels"] == 125 and p["screens"] == 100 and p["duels"] == 160 and p["usd"] < e["usd"]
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
    assert len(r.clones) == 36 and r.agents_used == 1036 and r.ideas_generated == 1036
    assert 0 < r.after_dedupe <= 1036 and len(r.niches) == len(arena.LENSES)
    assert r.judge_mode == "llm"


def test_arena_is_order_balanced_swiss(run_1000):
    r = run_1000
    assert len(r.standings) == 32
    assert max(m["round"] for m in r.matches) == 5 and len(r.matches) == 16 * 5
    # Every duel was judged twice with the order swapped: 2 calls per match.
    assert sum(1 for e in r.events if e["phase"] == "tournament") >= 5
    pts = [s["points"] for s in r.standings]
    # The jury may reorder the top 4; below them Swiss points decide.
    assert pts[4:] == sorted(pts[4:], reverse=True) and min(pts[:4]) >= max(pts[4:])
    assert sum(pts) == len(r.matches)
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
    assert line.startswith("1000 agents and 36 clones wrote 1036 ideas") and "for 5 rounds" in line
    assert ui.arena_funnel({"engine": "swarm"}) == ""
    s = ui.summarize(run_1000.to_dict())
    assert s["agents_ok"] == 1036


def test_mcp_generate_ideas_arena(monkeypatch):
    import mcp_server as ms
    monkeypatch.setattr(ui, "provider_ready", lambda: False)
    r = ms.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "generate_ideas",
                              "arguments": {"topic": "carbon-negative concrete", "effort": "arena",
                                            "agents": 100, "max_ideas": 5}}})
    out = r["result"]["structuredContent"]
    assert not r["result"]["isError"] and out["demo"] and len(out["ideas"]) == 5
    assert out["arena"].startswith("100 agents and 36 clones wrote")


def test_benchmark_has_arena_arms():
    from benchmarks import novelty_bench as nb
    assert {"arena", "arena_plain", "arena250"} <= set(nb.ARMS)
    assert nb.arena_config("arena_plain").clone_rounds == 0 and nb.arena_config("arena_plain").jury_top == 0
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
    monkeypatch.setenv("IDEAGRAPH_SINGLE_USER", "1")   # experimental engines: owner install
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
    assert d["engine"] == "arena" and d["agents_used"] == 250 + 36 and d["demo"] is True
    infos = " ".join(str(i.value) for i in at.info)
    assert "250 agents and 36 clones wrote" in infos
    caps = " ".join(str(c.value) for c in at.caption)
    assert "cloned 36 times" in caps and "judges (novelty, rigor, impact)" in caps
    metrics = {m.label: m.value for m in at.metric}
    assert int(metrics["Ranked ideas"]) > 0


# ── round eight: clones, jury, several searches ─────────────────────────────

def test_clones_change_exactly_one_trait_and_skip_used_combos():
    pool = arena.build_pool(1000)
    idx = lambda a: (next(i for i, v in enumerate(arena.LENSES) if v[0] == a.lens),  # noqa: E731
                     next(i for i, v in enumerate(arena.MOVES) if v[0] == a.move),
                     next(i for i, v in enumerate(arena.STANCES) if v[0] == a.stance))
    taken = {idx(a) for a in pool}
    parents = [(pool[0], "winning idea zero"), (pool[1], "winning idea one")]
    trio = arena.clone_agents(parents, 3, taken, {"lens": {}, "move": {}, "stance": {}})
    assert len(trio) == 6
    for child, parent, trait in trio:
        diff = [t for t in ("lens", "move", "stance") if getattr(child, t) != getattr(parent, t)]
        assert diff == [trait]
        assert child.id.startswith(parent.id + "c1") and "clone of a strong agent" in child.brief
        if trait != "stance":                              # only 3 other stances; may all be used
            assert idx(child) not in taken                 # unused combinations are preferred
    assert {t for _c, _p, t in trio} == {"lens", "move", "stance"}
    assert len({idx(c) for c, _p, _t in trio}) == 6


def test_clone_prefers_rare_traits_among_the_top():
    pool = arena.build_pool(10)
    p = pool[0]
    common = {m[0]: 9 for m in arena.MOVES}
    common["revive"] = 0 if p.move != "revive" else 9
    rare = "revive" if p.move != "revive" else None
    trio = arena.clone_agents([(p, "t")], 1, set(), {"lens": {}, "move": common, "stance": {}})
    if rare:
        assert trio[0][0].move == rare


def test_run_records_clones_and_their_gain(run_1000):
    r = run_1000
    assert {row["changed"] for row in r.clones} == {"lens", "move", "stance"}
    assert all(row["parent"] and row["parent_title"] for row in r.clones)
    g = r.clone_gain
    assert g["clones_written"] == 36 and g["parents"] == 12 and 0 < g["clones_kept"] <= 36
    assert g["first_wave_mean"] > 0 and g["clone_mean"] is not None and g["seats"] == 32
    kids = [c for c in r.candidates if c.idea.get("clone_of")]
    assert all(c.parents == [c.idea["clone_of"]["title"]] for c in kids)


def test_jury_replays_the_top_four(run_1000):
    j = run_1000.jury
    assert j["jurors"] == [x[1] for x in arena.JURORS] and j["ideas"] == 4
    assert len(j["pairs"]) == 6
    for p in j["pairs"]:
        assert p["votes_a"] + p["votes_b"] == 6 and 0.5 <= p["agreement"] <= 1.0
        assert set(p["jurors"]) == {"novelty", "rigor", "impact"}
    assert 0.5 <= j["agreement"] <= 1.0 and sum(j["wins"].values()) == 6
    top = [s for s in run_1000.standings[:4]]
    assert [s["jury"] for s in top] == sorted((s["jury"] for s in top), reverse=True)
    assert "jury_points" in run_1000.candidates[0].tournament


def test_jurors_disagree_on_the_stand_in():
    from tools.stub_llm import fill_template
    import novelty_swarm as ns
    picks = set()
    for i in range(20):
        a = {"title": f"idea a{i}"}
        b = {"title": f"idea b{i}"}
        votes = tuple(json.loads(fill_template(j[2] + "\n" + f"Juror: {j[1]}\n" + ns._match_prompt(a, b, "t")))["winner"]
                      for j in arena.JURORS)
        picks.add(len(set(votes)))
    assert picks == {1, 2}                                   # sometimes unanimous, sometimes split


def test_plain_config_turns_round_eight_off(demo, tmp_path, monkeypatch):
    r = arena.run_arena("cheaper water desalination", arena.ArenaConfig(n_agents=40, **arena.PLAIN), demo)
    assert r.clones == [] and r.clone_gain == {} and r.jury == {}
    assert r.agents_used == 40


def test_notes_are_plain_lines(run_1000):
    notes = ui.arena_notes(run_1000.to_dict())
    assert len(notes) == 2
    assert notes[0].startswith("🧬 The 12 best agents were cloned 36 times")
    assert "3 judges (novelty, rigor, impact) replayed the top 4" in notes[1]
    assert ui.arena_notes({}) == []


def test_idea_queries_are_distinct_and_search_idea_merges():
    import idea_cards
    idea = {"title": "Sweat sensor patch warns nurses before septic shock",
            "mechanism": "A lactate electrode in a skin patch streams readings to a ward dashboard",
            "hypothesis": "Alerts arrive 2 hours earlier than qSOFA in 300 emergency patients"}
    qs = idea_cards.idea_queries(idea, 3)
    assert len(qs) == 3 and len({q.lower() for q in qs}) == 3
    assert "lactate" in qs[1].lower() and "qSOFA" in qs[2]

    class _Tool:
        def __init__(self):
            self.calls = []

        def search_with_status(self, q, limit=5, agent="", purpose=""):
            self.calls.append(q)
            if len(self.calls) == 1:
                return ([{"title": "Lactate patch", "similarity": 0.2, "via": "live"}],
                        {"via": "live", "answered": ["pubmed"]})
            if len(self.calls) == 2:
                return ([{"title": "Lactate  patch", "similarity": 0.7, "via": "live"},
                         {"title": "Other", "similarity": 0.1, "via": "live"}],
                        {"via": "live", "answered": ["arxiv", "pubmed"]})
            return [], {"via": "none"}
    t = _Tool()
    papers, st = idea_cards.search_idea(t, idea, 3)
    assert len(t.calls) == 3 and st["queries"] == qs
    assert [p["title"] for p in papers] == ["Lactate  patch", "Other"] and papers[0]["similarity"] == 0.7
    assert st["answered"] == ["pubmed", "arxiv"] and st["via"] == "live"
    # The mechanism search found a close paper the title search missed: Known, not New.
    assert idea_cards.lexical_label(papers, st)["label"] in ("known", "adjacent")
    assert idea_cards.search_idea(None, idea) == ([], {})
