"""Tests for the benchmark's arms, new metrics and blind pairwise judge."""
from __future__ import annotations

import json

from benchmarks import novelty_bench as nb


class _Resp:
    def __init__(self, text):
        self.text, self.success = text, True


class _PrefersClient:
    """Always picks whichever set contains the marker word."""

    def __init__(self, marker):
        self.marker = marker
        self.calls = 0

    def call(self, system, user, **kw):
        self.calls += 1
        s1 = user.split("Set 1:")[1].split("Set 2:")[0]
        return _Resp(json.dumps({"winner": "1" if self.marker in s1 else "2", "reason": "x"}))


class _PositionBiased:
    def call(self, system, user, **kw):
        return _Resp('{"winner": "1"}')


def test_falsifiable_and_baseline_metrics():
    ideas = [
        {"title": "a", "falsification_criterion": "below 1 point refutes"},
        {"title": "b", "hypothesis": "improves F1 by at least 3 points"},
        {"title": "c", "hypothesis": "it is better", "baseline_to_beat": "BM25"},
        {"title": "d", "method": "compare against a strong baseline"},
    ]
    out = nb.score_idea_set(ideas)
    assert out["falsifiable"] == 0.5
    assert out["baseline"] == 0.5


def test_pairwise_needs_both_orders_to_agree():
    a = [{"title": "WINNER idea"}]
    b = [{"title": "plain idea"}]
    c = _PrefersClient("WINNER")
    r = nb.pairwise_judge("t", a, b, c)
    assert r["winner"] == "a" and c.calls == 2
    r2 = nb.pairwise_judge("t", b, a, c)
    assert r2["winner"] == "b"
    # A judge that always says "Set 1" is position-biased: it must come out a tie.
    assert nb.pairwise_judge("t", a, b, _PositionBiased())["winner"] == "tie"


def test_pairwise_table_names_arms():
    sets = {"t1": {"v1": [{"title": "x"}], "v2": [{"title": "WINNER"}]},
            "t2": {"v1": [{"title": "y"}]}}
    rows = nb.pairwise_table(sets, "v1", "v2", _PrefersClient("WINNER"))
    assert len(rows) == 1
    r = rows[0]
    assert (r["topic"], r["a"], r["b"], r["winner"], r["votes"]) == ("t1", "v1", "v2", "v2", "v2/v2")
    assert len(r["reasons"]) == 2


def test_pairwise_failed_call_is_error_not_a_vote():
    class _Broken:
        def call(self, **kw):
            raise RuntimeError("down")
    r = nb.pairwise_judge("t", [{"title": "a"}], [{"title": "b"}], _Broken())
    assert r["votes"] == ["error", "error"] and r["winner"] == "tie"


def test_pairwise_passes_judge_model():
    seen = []

    class _Rec:
        def call(self, **kw):
            seen.append(kw.get("model_override"))
            return type("R", (), {"text": '{"winner": "1"}'})()
    nb.pairwise_judge("t", [{"title": "a"}], [{"title": "b"}], _Rec(), model="claude-opus-4-7")
    assert seen == ["claude-opus-4-7", "claude-opus-4-7"]


def test_run_arms_reports_cost_from_client_tally():
    from novelty_swarm_ui import demo_client
    c = demo_client()
    c.usage_totals = {"cost_usd": 0.0, "input_tokens": 0, "output_tokens": 0}
    orig = c.call

    def call(*a, **kw):
        c.usage_totals["cost_usd"] += 0.01
        c.usage_totals["output_tokens"] += 100
        return orig(*a, **kw)
    c.call = call
    rows, _ = nb.run_arms(["t"], ["v2"], c, save_dir=None)
    assert rows[0]["cost_usd"] > 0 and rows[0]["tokens_k"] > 0


def test_arm_config_names():
    assert not nb.arm_config("v1").plan
    assert nb.arm_config("v2").plan
    v2, v3 = nb.arm_config("v2"), nb.arm_config("v3")
    assert not v2.fence and v2.tournament_top_k == 0 and v2.evolve_generations == 0
    assert v3.fence and v3.tournament_top_k == 4 and v3.evolve_generations == 1 and v3.ledger_path is None
    assert nb.arm_config("deep").critic
    try:
        nb.arm_config("nope")
    except ValueError:
        pass
    else:
        raise AssertionError("unknown arm accepted")


def test_run_arms_with_stand_in_model(tmp_path):
    from novelty_swarm_ui import demo_client
    rows, sets = nb.run_arms(["few-shot learning"], ["v1", "v2", "v3", "baseline"], demo_client(),
                             save_dir=tmp_path)
    assert {r["set"] for r in rows} == {"v1", "v2", "v3", "baseline"}
    assert all("error" not in r for r in rows)
    assert set(sets["few-shot learning"]) == {"v1", "v2", "v3", "baseline"}
    assert len(list(tmp_path.glob("*.json"))) == 4
