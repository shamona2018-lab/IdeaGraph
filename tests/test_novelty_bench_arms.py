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
        good, bad = {"novelty": 8, "testability": 8, "impact": 8}, {"novelty": 5, "testability": 5, "impact": 5}
        first = self.marker in s1
        return _Resp(json.dumps({"set1": good if first else bad, "set2": bad if first else good,
                                 "reason": "x"}))


class _PositionBiased:
    """Scores the two sets equally on content but adds 2 points to whichever
    comes second, like the judge in the 2026-10-17 run."""
    def call(self, system, user, **kw):
        return _Resp('{"set1": {"novelty": 6, "testability": 6, "impact": 6}, '
                     '"set2": {"novelty": 8, "testability": 8, "impact": 8}}')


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
    # A judge that always favours "Set 2" is position-biased: it must come out a
    # tie, with the bias measured instead of deciding the result.
    biased = nb.pairwise_judge("t", a, b, _PositionBiased())
    assert biased["winner"] == "tie" and biased["position_effect"] == 2.0
    assert biased["scores"]["a"]["mean"] == biased["scores"]["b"]["mean"] == 7.0


def test_pairwise_bias_cannot_hide_a_real_gap():
    # Content gap of 3 points plus a +2 bias for whichever set is second:
    # the order average keeps the 3-point gap and names the right winner.
    class _GapPlusBias:
        def call(self, system, user, **kw):
            s1 = user.split("Set 1:")[1].split("Set 2:")[0]
            q1 = 8 if "GOOD" in s1 else 5
            q2 = 5 if "GOOD" in s1 else 8
            return _Resp(json.dumps({"set1": {k: q1 for k in nb.AXES},
                                     "set2": {k: min(10, q2 + 2) for k in nb.AXES}}))
    r = nb.pairwise_judge("t", [{"title": "GOOD"}], [{"title": "meh"}], _GapPlusBias())
    assert r["winner"] == "a"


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
            return type("R", (), {"text": '{"set1": {"novelty": 5, "testability": 5, "impact": 5}}'})()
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
    v4 = nb.arm_config("v4")
    assert v4.literature and v4.ground_top_k == 10 and v4.evolve_generations == 0
    assert v4.weights["beyond_obvious"] < v3.weights["beyond_obvious"]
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


def test_rate_set_parses_scores():
    class _R:
        def call(self, **kw):
            return type("R", (), {"text": '{"novelty": 7, "testability": 8, "impact": 6, "reason": "ok"}'})()
    r = nb.rate_set("t", [{"title": "a"}], _R())
    assert (r["novelty"], r["testability"], r["impact"], r["mean"]) == (7.0, 8.0, 6.0, 7.0)


def test_rate_set_bad_answer_is_none():
    class _R:
        def call(self, **kw):
            return type("R", (), {"text": "no json"})()
    assert nb.rate_set("t", [{"title": "a"}], _R())["mean"] is None


def test_load_arm_sets_newest_wins(tmp_path):
    import json, os, time as _t
    a = tmp_path / "v2_t_1.json"
    a.write_text(json.dumps({"topic": "t", "arm": "v2", "ideas": [{"title": "old"}]}))
    os.utime(a, (_t.time() - 100, _t.time() - 100))
    (tmp_path / "v2_t_2.json").write_text(json.dumps({"topic": "t", "arm": "v2", "ideas": [{"title": "new"}]}))
    (tmp_path / "v3_t_2.json").write_text(json.dumps({"topic": "t", "arm": "v3", "ideas": [{"title": "x"}]}))
    sets = nb.load_arm_sets(tmp_path)
    assert sets["t"]["v2"][0]["title"] == "new" and "v3" in sets["t"]


def test_judge_markdown_reports_position_bias():
    sets = {"t": {"v2": [{"title": "a"}], "v3": [{"title": "b"}]}}

    class _Second:  # adds a point to whatever is shown second; rates everything else 5
        def call(self, system="", **kw):
            if "rate one" in system:
                return type("R", (), {"text": '{"novelty": 5, "testability": 5, "impact": 5}'})()
            return type("R", (), {"text": '{"set1": {"novelty": 5, "testability": 5, "impact": 5}, '
                                          '"set2": {"novelty": 6, "testability": 6, "impact": 6}}'})()
    summary = {}
    md = "\n".join(nb.judge_markdown(sets, "v2", "v3", _Second(), summary=summary))
    assert "shown second scored higher in 2 of 2 calls" in md
    assert "Mean rating: v2 5.0, v3 5.0" in md
    assert summary["pairwise"]["wins"]["tie"] == 1 and summary["pairwise"]["position_effect"] == 1.0
    assert summary["per_idea"]["diff"] == 0.0


def test_rate_ideas_rates_each_idea_alone():
    seen = []

    class _R:
        def call(self, system="", user="", **kw):
            seen.append(user)
            n = 9 if "STAR" in user else 4
            return type("R", (), {"text": json.dumps({"novelty": n, "testability": n, "impact": n})})()
    ideas = [{"title": "STAR one", "baseline_to_beat": "BM25"}, {"title": "plain"}, {"title": "plain 2"},
             {"title": "plain 3"}]
    r = nb.rate_ideas("t", ideas, _R(), k=3)
    assert len(seen) == 3 and r["n"] == 3
    assert all(u.count("Title:") == 1 for u in seen)
    assert any("Baseline to beat: BM25" in u for u in seen)
    assert r["mean"] == round((9 + 4 + 4) / 3, 3) and r["top3"] == r["mean"]


def test_run_arms_reuses_saved_sets(tmp_path):
    (tmp_path / "v2_t_1.json").write_text(json.dumps(
        {"topic": "t", "arm": "v2", "ideas": [{"title": "saved idea", "method": "m"}],
         "cost_usd": 1.25, "llm_calls": 80}))

    class _NoCalls:
        def call(self, **kw):
            raise AssertionError("a reused arm must not call the model")
    rows, sets = nb.run_arms(["t"], ["v2"], _NoCalls(), save_dir=None, reuse=nb.load_arm_files(tmp_path))
    assert sets["t"]["v2"][0]["title"] == "saved idea"
    assert rows[0]["reused"] and rows[0]["cost_usd"] == 1.25
