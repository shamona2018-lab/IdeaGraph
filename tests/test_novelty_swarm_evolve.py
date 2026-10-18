"""
Tests for evolving the swarm's champion and for votes training the agent
ledger. No network, no real LLM.
"""
from __future__ import annotations

import json

import pytest

import novelty_swarm as ns
import swarm_ledger
from novelty_swarm import SwarmCandidate, SwarmConfig, SwarmSkill
from tests.test_novelty_swarm_v3 import _Client, _Resp, _cfg, _idea, skills  # noqa: F401


class _EvoClient(_Client):
    """Mutations get a title containing the operator plus `tag`; the match
    judge prefers titles containing `prefer`."""

    def __init__(self, tag="EVO", prefer="EVO", mutate_fail=False, **kw):
        super().__init__(prefer=prefer, **kw)
        self.tag = tag
        self.mutate_fail = mutate_fail

    def call(self, system, user, **kw):
        if "mutation agent" in system:
            self.calls.append(("mutate", user))
            if self.mutate_fail:
                return _Resp("", success=False)
            op = user.split("Mutation operator (")[1].split(")")[0]
            return _Resp(json.dumps({
                "title": f"{self.tag} {op} child",
                "hypothesis": f"{op} hypothesis with a 5 point margin",
                "method": f"{op} method defined step by step with a held-out benchmark",
                "mutation_note": f"applied {op}",
            }))
        return super().call(system, user, **kw)


def test_mutation_prompt_carries_operator_neighbours_and_fence():
    c = SwarmCandidate(idea=_idea("base idea"), skill="analogy")
    obvious = [{"title": "Fine-tune a model", "summary": ""}]
    p = ns._mutate_prompt(c.idea, "combine", "t", ["neighbour one"], obvious)
    assert "Mutation operator (combine)" in p and "neighbour one" in p and "Fine-tune a model" in p
    child = ns.mutate_candidate(c, "invert", "t", _EvoClient())
    assert child["title"].startswith("EVO invert") and child["evolved_from"] == "base idea"
    assert child["mutation_operator"] == "invert" and child["mutation_note"] == "applied invert"
    assert ns.mutate_candidate(c, "invert", "t", _EvoClient(mutate_fail=True)) is None


def test_child_that_wins_both_orders_replaces_the_champion(skills):
    client = _EvoClient()
    res = ns.run_swarm("clinical NLP", _cfg(evolve_generations=2, seed=1), claude_client=client)
    champ = next(c for c in res.candidates if c.evolution)
    assert [e["accepted"] for e in champ.evolution] == [True, True]
    assert champ.title.startswith("EVO ")                      # the latest child
    assert champ.evolution[1]["replaced"].startswith("EVO ")   # gen 2 replaced gen 1's child
    assert sum(1 for r, _ in client.calls if r == "mutate") == 4
    assert "Evolved over 2 accepted generation(s)" in champ.why_novel
    assert champ.idea["execution_meta"]["swarm"]["evolution"][0]["accepted"] is True
    assert "Evolution gen 1" in ns.result_to_markdown(res)


def test_child_that_loses_is_discarded(skills):
    # judge prefers the parent ("HIGH" analogy idea) over any EVO child
    res = ns.run_swarm("clinical NLP", _cfg(evolve_generations=1, seed=1),
                       claude_client=_EvoClient(prefer="HIGH"))
    champ = res.candidates[0]
    assert champ.skill == "analogy" and "HIGH" in champ.title
    assert champ.evolution and champ.evolution[0]["accepted"] is False
    assert champ.evolution[0]["wins"] == 0


def test_order_biased_judge_never_accepts_a_child(skills):
    res = ns.run_swarm("clinical NLP", _cfg(evolve_generations=2, seed=1),
                       claude_client=_EvoClient(first_bias=True))
    champ = next(c for c in res.candidates if c.evolution)
    assert all(not e["accepted"] and e["wins"] == 1 for e in champ.evolution)


def test_failed_mutations_are_recorded_not_fatal(skills):
    res = ns.run_swarm("clinical NLP", _cfg(evolve_generations=1),
                       claude_client=_EvoClient(mutate_fail=True))
    assert res.candidates and res.candidates[0].evolution[0]["accepted"] is False
    assert any(e["phase"] == "evolve" and e.get("ok") is False for e in res.events)


def test_evolution_off_by_default(skills):
    client = _EvoClient()
    res = ns.run_swarm("clinical NLP", _cfg(), claude_client=client)
    assert not any(r == "mutate" for r, _ in client.calls)
    assert all(not c.evolution for c in res.candidates)


# ── Votes train the ledger ───────────────────────────────────────────────────

def test_votes_move_track_record(tmp_path):
    p = str(tmp_path / "l.json")
    run = {"skill_stats": {s: {"produced": 2, "mean_composite": 0.6} for s in ("a", "b")},
           "candidates": [{"skill": "a"}, {"skill": "b"}]}
    for _ in range(swarm_ledger.MIN_RUNS):
        swarm_ledger.record(p, run)
    before = swarm_ledger.prior_scores(swarm_ledger.load(p), ["a", "b"])
    assert before["a"] == before["b"]
    for _ in range(3):
        swarm_ledger.record_vote(p, "a", True)
        swarm_ledger.record_vote(p, "b", False)
    led = swarm_ledger.load(p)
    assert led["a"]["up"] == 3 and led["b"]["down"] == 3
    after = swarm_ledger.prior_scores(led, ["a", "b"])
    assert after["a"] > before["a"] > after["b"]
    row = next(r for r in swarm_ledger.leaderboard(led) if r["skill"] == "a")
    assert row["votes"].startswith("3")


def test_votes_steer_the_next_runs_budget(skills, tmp_path):
    p = str(tmp_path / "ledger.json")
    run = {"skill_stats": {s: {"produced": 2, "mean_composite": 0.6}
                           for s in ("analogy", "heretic", "inversion", "extremum")},
           "candidates": [{"skill": "crossover"}]}       # no agent reached the top: votes decide
    for _ in range(swarm_ledger.MIN_RUNS):
        swarm_ledger.record(p, run)
    for _ in range(10):
        swarm_ledger.record_vote(p, "extremum", True)
    res = ns.run_swarm("clinical NLP", _cfg(n_per_skill=4, ledger_path=p), claude_client=_Client())
    assert res.learned_allocation["extremum"] == max(res.learned_allocation.values())
    assert res.learned_allocation["extremum"] > res.learned_allocation["heretic"]


def test_ui_vote_records_once_per_idea(monkeypatch, tmp_path):
    import novelty_swarm_ui as ui

    class _St:
        def __init__(self):
            self.session_state = {"user_id": 7}

        def toast(self, *a, **k): pass
        def info(self, *a, **k): pass
        def warning(self, *a, **k): pass

    import db
    monkeypatch.setattr(db, "save_idea_feedback", lambda *a, **k: None)
    st = _St()
    d = {"demo": True}
    assert ui._record_feedback(st, d, "Idea X", "useful", skill="analogy")
    assert ui._record_feedback(st, d, "Idea X", "useful", skill="analogy")     # repeat click
    led = swarm_ledger.load(swarm_ledger.default_path(demo=True))
    assert led["analogy"]["up"] == 1
    assert swarm_ledger.load(swarm_ledger.default_path(demo=False)) == {}       # demo kept apart


def test_presets_and_estimate_include_evolution():
    import novelty_swarm_ui as ui
    assert ui.config_for("balanced").evolve_generations == 0     # benchmark: no gain for the cost
    assert ui.config_for("deep").evolve_generations == 3
    assert ui.config_for("quick").evolve_generations == 0
    bal = ui.config_for("balanced", {"evolve_generations": 1})
    off = ui.config_for("balanced", {"evolve_generations": 0})
    assert ui.estimate_calls(bal) == ui.estimate_calls(off) + 6


def test_demo_evolution_end_to_end_with_stub():
    import novelty_swarm_ui as ui
    cfg = ui.config_for("balanced", {"skills": ("analogy", "heretic", "inversion", "extremum"),
                                     "n_per_skill": 1, "evolve_generations": 2})
    res = ns.run_swarm("graph learning", cfg, claude_client=ui.demo_client())
    champ = next(c for c in res.candidates if c.evolution)
    assert len(champ.evolution) == 2 and all(e["operator"] for e in champ.evolution)
