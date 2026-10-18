"""
Tests for swarm v3: the obvious-idea fence, the pairwise novelty tournament
and the cross-run agent ledger. No network, no real LLM.
"""
from __future__ import annotations

import json

import pytest

import novelty_swarm as ns
import swarm_ledger
from novelty_swarm import SwarmConfig, SwarmCandidate, SwarmSkill


class _Resp:
    def __init__(self, text, success=True):
        self.text, self.success, self.error, self.cost_usd = text, success, None if success else "fail", 0.0


OBVIOUS = [
    {"title": "Fine-tune a large language model on clinical notes",
     "summary": "fine-tune a pretrained language model on clinical notes and report F1"},
    {"title": "Data augmentation for clinical text",
     "summary": "augment clinical notes with back-translation to improve few-shot accuracy"},
]


class _Client:
    """Answers by role. `prefer` decides tournament winners by a substring
    of the title; `first_bias` makes the judge always pick idea A."""

    def __init__(self, prefer="", first_bias=False, fence_fail=False):
        self.calls = []
        self.prefer = prefer
        self.first_bias = first_bias
        self.fence_fail = fence_fail

    def is_configured(self):
        return True

    def call(self, system, user, **kw):
        role = ("fence" if "consensus agent" in system else
                "match" if "tournament judge" in system else
                "judge" if "judge agent" in system else "other")
        self.calls.append((role, user))
        if role == "fence":
            if self.fence_fail:
                return _Resp("", success=False)
            return _Resp(json.dumps({"obvious": OBVIOUS + [dict(OBVIOUS[0])]}))   # dup dropped
        if role == "match":
            a = user.split("Idea A\nTitle: ")[1].splitlines()[0]
            b = user.split("Idea B\nTitle: ")[1].splitlines()[0]
            if self.first_bias:
                w = "A"
            else:
                w = "A" if (self.prefer in a and self.prefer not in b) else \
                    "B" if (self.prefer in b and self.prefer not in a) else ("A" if a < b else "B")
            return _Resp(json.dumps({"winner": w, "reason": f"picked {w}"}))
        if role == "judge":
            title = next((l for l in user.splitlines() if l.startswith("Title:")), "Title: ")[7:]
            nov = 0.9 if "HIGH" in title else 0.5
            return _Resp(json.dumps({"novelty": nov, "feasibility": 0.6, "impact": 0.6,
                                     "clarity": 0.6, "rigor": 0.6, "one_line_verdict": "ok"}))
        return _Resp("{}")


def _idea(title, **kw):
    d = {"title": title, "motivation": "m", "hypothesis": "h", "method": "x",
         "expected_outcome": "o", "risk_assessment": "r", "execution_meta": {}}
    d.update(kw)
    return d


WORDS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel",
         "india", "juliet", "kilo", "lima"]


@pytest.fixture
def skills(monkeypatch):
    """Distinct fake ideas per skill. `heretic` restates the first obvious
    idea word for word; everything else is far from the fence."""
    seen = {}

    def resolver(skill: SwarmSkill):
        def fn(topic, claude_client=None, n=1, **kw):
            seen.setdefault(skill.id, []).append((topic, n))
            w = WORDS[list(ns.SKILLS).index(skill.id)]
            out = []
            for i in range(n):
                if skill.id == "heretic":
                    out.append(_idea(f"Fine-tune a large language model on clinical notes {i}",
                                     method="fine-tune a pretrained language model on clinical notes "
                                            "and report F1", topic=topic))
                else:
                    out.append(_idea(f"{w} {w} idea {i}" + (" HIGH" if skill.id == "analogy" else ""),
                                     motivation=f"{w} motivation {i} " * 3,
                                     method=f"{w} method {i} " * 4, topic=topic))
            return out
        return fn

    monkeypatch.setattr(ns, "_resolve_skill_fn", resolver)
    return seen


def _cfg(**kw):
    base = dict(skills=("analogy", "heretic", "inversion", "extremum"), n_per_skill=1, rounds=1,
                judge=True, crossover_pairs=0)
    base.update(kw)
    return SwarmConfig(**base)


# ── Obvious-idea fence ───────────────────────────────────────────────────────

def test_predict_obvious_parses_dedupes_and_caps():
    out = ns.predict_obvious("clinical NLP", _Client(), n=5)
    assert [o["title"] for o in out] == [o["title"] for o in OBVIOUS]
    assert ns.predict_obvious("clinical NLP", _Client(), n=1) == out[:1]
    assert ns.predict_obvious("clinical NLP", _Client(fence_fail=True), n=5) == []


def test_obviousness_names_the_closest_obvious_idea():
    sim, title = ns.obviousness(
        _idea("Fine-tune a language model on clinical notes",
              method="fine-tune a pretrained language model on clinical notes"), OBVIOUS)
    far, _ = ns.obviousness(_idea("Bee waggle dances as a routing protocol",
                                  method="map foraging signals onto packet routing"), OBVIOUS)
    assert title == OBVIOUS[0]["title"]
    assert sim > ns.FENCE_PENALTY_AT > far


def test_fence_steers_scouts_and_demotes_the_restatement(skills):
    res = ns.run_swarm("clinical NLP", _cfg(fence=True), claude_client=_Client())
    # every scout was told what to avoid, and ideas keep the user's topic
    assert all("avoid the obvious: Fine-tune" in t for calls in skills.values() for t, _ in calls)
    assert all(c.idea["topic"] == "clinical NLP" for c in res.candidates)
    assert len(res.obvious) == 2 and res.to_dict()["obvious"] == res.obvious
    by_skill = {c.skill: c for c in res.candidates}
    restated = by_skill["heretic"]
    assert restated.nearest_obvious == OBVIOUS[0]["title"]
    assert restated.scores["beyond_obvious"] < 0.5
    assert any(n.startswith("fence:") for n in restated.notes)
    # same judge scores as inversion/extremum, but it now ranks below them
    assert res.candidates[-1].skill == "heretic"
    assert "closest obvious idea" in restated.why_novel
    assert restated.idea["execution_meta"]["swarm"]["nearest_obvious"] == OBVIOUS[0]["title"]


def test_fence_off_or_failed_changes_nothing(skills):
    off = ns.run_swarm("clinical NLP", _cfg(), claude_client=_Client())
    assert off.obvious == [] and all("beyond_obvious" not in c.scores for c in off.candidates)
    assert not any(r == "fence" for r, _ in _Client().calls)
    failed_client = _Client(fence_fail=True)
    failed = ns.run_swarm("clinical NLP", _cfg(fence=True), claude_client=failed_client)
    assert failed.obvious == [] and failed.candidates
    assert any(e["phase"] == "fence" and e.get("ok") is False for e in failed.events)


# ── Tournament ───────────────────────────────────────────────────────────────

def _players(*titles):
    return [SwarmCandidate(idea=_idea(t), skill="analogy") for t in titles]


def test_tournament_round_robin_with_swapped_replays():
    ps = _players("w STAR", "x", "y")
    client = _Client(prefer="STAR")
    log = ns.run_tournament(ps, "t", client)
    assert len(log) == 3                                       # 3 pairs
    assert sum(1 for r, _ in client.calls if r == "match") == 6  # each played twice
    star = ps[0].tournament
    assert star["wins"] == 2 and star["losses"] == 0 and star["win_rate"] == 1.0
    assert star["elo"] > ns.ELO_START > min(p.tournament["elo"] for p in ps)
    assert "beat" in star["best_win"]


def test_order_biased_judge_only_produces_draws():
    ps = _players("a", "b", "c", "d")
    log = ns.run_tournament(ps, "t", _Client(first_bias=True))
    assert all(m["split"] and m["winner"] is None for m in log)
    assert all(p.tournament["draws"] == 3 and p.tournament["win_rate"] == 0.5 for p in ps)
    assert {p.tournament["elo"] for p in ps} == {ns.ELO_START}


def test_failed_matches_are_not_counted():
    class _Dead(_Client):
        def call(self, system, user, **kw):
            return _Resp("", success=False)
    ps = _players("a", "b")
    assert ns.run_tournament(ps, "t", _Dead()) == []
    assert ps[0].tournament["games"] == 0 and ps[0].tournament["win_rate"] == 0.5


def test_tournament_reorders_the_top(skills):
    # analogy has the best judge score; the tournament prefers "delta" (extremum)
    cfg = _cfg(tournament_top_k=4)
    res = ns.run_swarm("clinical NLP", cfg, claude_client=_Client(prefer="delta"))
    assert res.candidates[0].skill == "extremum"
    top = res.candidates[0]
    assert top.tournament["wins"] == 3 and top.scores["tournament"] == 1.0
    assert top.scores["pre_tournament"] < top.composite        # took the top slot
    assert len(res.matches) == 6
    assert "Head-to-head: 3 win(s)" in top.why_novel
    assert top.idea["execution_meta"]["swarm"]["tournament"]["wins"] == 3
    md = ns.result_to_markdown(res)
    assert "tournament 3-0-0" in md


def test_tournament_off_by_default(skills):
    client = _Client()
    res = ns.run_swarm("clinical NLP", _cfg(), claude_client=client)
    assert res.matches == [] and not any(r == "match" for r, _ in client.calls)
    assert all(not c.tournament for c in res.candidates)


# ── Ledger (self-improving allocation) ───────────────────────────────────────

def _run_dict(skill_means, top_order, games=None):
    stats = {s: {"produced": 2, "mean_composite": m, "error": None} for s, m in skill_means.items()}
    cands = [{"skill": s, "tournament": (games or {}).get(s, {})} for s in top_order]
    return {"skill_stats": stats, "candidates": cands}


def test_ledger_records_and_scores(tmp_path):
    p = str(tmp_path / "l.json")
    for _ in range(3):
        swarm_ledger.record(p, _run_dict({"a": 0.8, "b": 0.4}, ["a", "a", "b"],
                                         games={"a": {"games": 2, "wins": 2, "draws": 0}}))
    led = swarm_ledger.load(p)
    assert led["a"]["runs"] == 3 and led["a"]["top"] == 3 and led["b"]["top"] == 3
    assert led["a"]["t_games"] == 12 and led["a"]["t_points"] == 12   # two "a" ideas per run
    pri = swarm_ledger.prior_scores(led, ["a", "b", "new"])
    assert pri["a"] > pri["b"]
    assert pri["new"] == pytest.approx((pri["a"] + pri["b"]) / 2, abs=1e-3)   # neutral newcomer
    board = swarm_ledger.leaderboard(led)
    assert board[0]["skill"] == "a" and board[0]["learning"] is True
    assert all(0.0 <= r["top_rate"] <= 1.0 for r in board)


def test_ledger_needs_min_runs_and_ignores_empty_runs(tmp_path):
    p = str(tmp_path / "l.json")
    swarm_ledger.record(p, {"skill_stats": {"a": {"produced": 1, "mean_composite": 0.9}},
                            "candidates": []})              # outage: not recorded
    assert swarm_ledger.load(p) == {}
    swarm_ledger.record(p, _run_dict({"a": 0.9}, ["a"]))
    assert swarm_ledger.prior_scores(swarm_ledger.load(p), ["a"]) == {}
    assert swarm_ledger.load(str(tmp_path / "missing.json")) == {}
    (tmp_path / "bad.json").write_text("{not json")
    assert swarm_ledger.load(str(tmp_path / "bad.json")) == {}


def test_swarm_learns_across_runs(skills, tmp_path):
    """After MIN_RUNS runs where analogy keeps winning, round 1 gives it more
    of the same budget and every other agent keeps at least one idea."""
    p = str(tmp_path / "ledger.json")
    cfg = lambda: _cfg(n_per_skill=2, ledger_path=p)       # noqa: E731
    for _ in range(swarm_ledger.MIN_RUNS):
        res = ns.run_swarm("clinical NLP", cfg(), claude_client=_Client())
        assert res.learned_allocation == {}                  # still learning
    assert swarm_ledger.load(p)["analogy"]["runs"] == swarm_ledger.MIN_RUNS
    skills.clear()
    res = ns.run_swarm("clinical NLP", cfg(), claude_client=_Client())
    alloc = res.learned_allocation
    assert sum(alloc.values()) == 8                          # same budget, new split
    assert alloc["analogy"] == max(alloc.values()) and alloc["analogy"] > 2
    assert min(alloc.values()) >= 1
    assert skills["analogy"][0][1] == alloc["analogy"]
    assert any(e["phase"] == "learn" for e in res.events)


def test_learn_off_keeps_even_split_but_still_records(skills, tmp_path):
    p = str(tmp_path / "ledger.json")
    for _ in range(swarm_ledger.MIN_RUNS + 1):
        res = ns.run_swarm("clinical NLP", _cfg(n_per_skill=2, ledger_path=p, learn=False),
                           claude_client=_Client())
    assert res.learned_allocation == {}
    assert swarm_ledger.load(p)["analogy"]["runs"] == swarm_ledger.MIN_RUNS + 1


def test_unwritable_ledger_never_fails_the_run(skills, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    res = ns.run_swarm("clinical NLP", _cfg(ledger_path=str(blocker / "sub" / "l.json")),
                       claude_client=_Client())
    assert res.candidates
    assert any(e["phase"] == "learn" and e.get("ok") is False for e in res.events)


# ── UI helpers ───────────────────────────────────────────────────────────────

def test_presets_and_cost_estimate_include_new_stages():
    import novelty_swarm_ui as ui
    bal = ui.config_for("balanced", {"fence": True, "tournament_top_k": 4})
    assert bal.fence is True and bal.tournament_top_k == 4
    assert ui.config_for("deep").fence is True
    quick = ui.config_for("quick")
    assert quick.fence is False and quick.tournament_top_k == 0
    base = ui.estimate_calls(ui.config_for("balanced", {"fence": False, "tournament_top_k": 0}))
    assert ui.estimate_calls(bal) == base + 1 + 12


def test_stub_tournament_judge_is_order_independent():
    from tools.stub_llm import fill_template
    ab = json.loads(fill_template("tournament judge\n" + ns._match_prompt(_idea("X1"), _idea("Y2"), "t")))
    ba = json.loads(fill_template("tournament judge\n" + ns._match_prompt(_idea("Y2"), _idea("X1"), "t")))
    assert {ab["winner"], ba["winner"]} == {"A", "B"}       # same idea wins both orders
    fence = json.loads(fill_template(ns._fence_prompt("graph learning", 3)))
    assert len(fence["obvious"]) == 3


def test_demo_swarm_end_to_end_with_stub():
    """The real code path against the stand-in LLM: fence, tournament and
    ledger all run with no API key."""
    import novelty_swarm_ui as ui
    cfg = ui.config_for("balanced", {"skills": ("analogy", "heretic", "inversion", "extremum"),
                                     "n_per_skill": 1, "fence": True, "tournament_top_k": 4})
    cfg.ledger_path = swarm_ledger.default_path(demo=True)
    res = ns.run_swarm("graph learning", cfg, claude_client=ui.demo_client())
    assert res.obvious and res.matches
    assert any(c.tournament.get("games") for c in res.candidates)
    assert all("beyond_obvious" in c.scores for c in res.candidates)
    assert swarm_ledger.load(cfg.ledger_path)
