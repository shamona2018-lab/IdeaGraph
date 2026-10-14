"""
Robustness tests for the swarm: the shared client's call budget, cancelling
timed-out scouts, half-failed tournament matches, the evolved champion's
composite, stage deadlines, and Retry-After handling. No network.
"""
from __future__ import annotations

import json
import sys
import threading
import time
from types import SimpleNamespace

import novelty_swarm as ns
import claude_provider as cp
from novelty_swarm import SwarmCandidate
from tests.test_novelty_swarm_v3 import _Client, _Resp, _cfg, _idea, skills  # noqa: F401
from tests.test_novelty_swarm_evolve import _EvoClient


# ── 1. Budget headroom ───────────────────────────────────────────────────────

class _Budgeted(_Client):
    """Meters calls like claude_provider's clients (lifetime budget)."""

    def __init__(self, budget=100, **kw):
        super().__init__(**kw)
        self.call_budget = budget
        self._calls_made = 0
        self._lock = threading.Lock()

    def call(self, system, user, **kw):
        with self._lock:
            if self._calls_made >= self.call_budget:
                return _Resp("", success=False)
            self._calls_made += 1
        return super().call(system, user, **kw)


def test_spent_budget_does_not_brick_later_runs(skills):
    client = _Budgeted(budget=100)
    client._calls_made = 100                 # an earlier run used it all
    res = ns.run_swarm("clinical NLP", _cfg(), claude_client=client)
    assert res.candidates and res.judge_mode == "llm"
    assert client.call_budget > 100
    assert res.llm_calls == client._calls_made - 100   # still metered per run


def test_repeated_runs_keep_working(skills):
    client = _Budgeted(budget=5)
    for _ in range(3):
        res = ns.run_swarm("clinical NLP", _cfg(), claude_client=client)
        assert res.judge_mode == "llm" and res.llm_calls > 0


def test_shared_singleton_has_no_small_lifetime_cap(monkeypatch):
    monkeypatch.setattr(cp, "_GLOBAL_CLIENT", None)
    monkeypatch.setitem(sys.modules, "config", SimpleNamespace(
        PROVIDER="anthropic", MODEL="claude-sonnet-4-6", ANTHROPIC_API_KEY="sk-ant-test"))
    c = cp.get_claude_client(reload=True)
    assert c is not None and c.call_budget == cp.SHARED_CALL_BUDGET >= 10 ** 6


# ── 2. Timed-out scouts stop calling the LLM ────────────────────────────────

def test_error_recorder_refuses_calls_once_cancelled():
    inner = _Client()
    cancel = threading.Event()
    rec = ns._ErrorRecorder(inner, cancel)
    assert rec.call(system="judge agent", user="Title: x").success
    cancel.set()
    resp = rec.call(system="judge agent", user="Title: x")
    assert not resp.success and "cancelled" in resp.error
    assert len(inner.calls) == 1


def test_scout_that_outlives_the_round_makes_no_more_calls(monkeypatch):
    gate, finished = threading.Event(), threading.Event()
    late = []

    def resolver(skill):
        def fn(topic, claude_client=None, n=1, **kw):
            if skill.id == "inversion":
                gate.wait(5)
                late.append(claude_client.call(system="other", user="late"))
                finished.set()
                return []
            return [_idea(f"{skill.id} idea", method=f"{skill.id} method " * 3)]
        return fn

    monkeypatch.setattr(ns, "_resolve_skill_fn", resolver)
    client = _Client()
    res = ns.run_swarm("t", _cfg(skills=("analogy", "inversion"), skill_timeout_s=0.3),
                       claude_client=client)
    assert "timed out" in (res.skill_stats["inversion"].error or "")
    n_before = len(client.calls)
    gate.set()
    assert finished.wait(5)
    assert late and not late[0].success
    assert len(client.calls) == n_before     # the straggler's call never reached the provider


# ── 3. Tournament: one failed order is a draw; count only answered calls ────

class _HalfDead(_Client):
    """Answers only when "a" is shown first, and then always picks A."""

    def call(self, system, user, **kw):
        if "tournament judge" in system:
            first = user.split("Idea A\nTitle: ")[1].splitlines()[0]
            if first != "a":
                return _Resp("", success=False)
            return _Resp(json.dumps({"winner": "A", "reason": "first"}))
        return super().call(system, user, **kw)


def test_single_vote_is_a_draw_not_a_win():
    ps = [SwarmCandidate(idea=_idea(t), skill="analogy") for t in ("a", "b")]
    log = ns.run_tournament(ps, "t", _HalfDead())
    assert len(log) == 1 and log[0]["split"] and log[0]["winner"] is None
    assert log[0]["votes"] == 1
    assert ps[0].tournament["wins"] == 0 and ps[0].tournament["draws"] == 1
    assert ps[0].tournament["win_rate"] == 0.5


def test_failed_match_calls_are_not_counted(skills):
    class _DeadMatch(_Client):
        def call(self, system, user, **kw):
            if "tournament judge" in system:
                return _Resp("", success=False)
            return super().call(system, user, **kw)

    off = ns.run_swarm("t", _cfg(), claude_client=_Client())
    dead = ns.run_swarm("t", _cfg(tournament_top_k=3), claude_client=_DeadMatch())
    live = ns.run_swarm("t", _cfg(tournament_top_k=3), claude_client=_Client())
    assert dead.llm_calls == off.llm_calls
    assert live.llm_calls == off.llm_calls + 6


# ── 4. Evolved champion gets a fresh composite ──────────────────────────────

def test_accepted_mutation_recomputes_champion_composite(skills):
    cfg = _cfg(evolve_generations=1, seed=1)
    res = ns.run_swarm("clinical NLP", cfg, claude_client=_EvoClient())
    champ = next(c for c in res.candidates if c.evolution)
    assert champ.evolution[0]["accepted"] and champ.title.startswith("EVO ")
    expect = round(min(1.0, ns.composite_score(champ.scores, cfg.weights)
                       + champ.scores.get("coverage_bonus", 0.0)), 4)
    assert champ.composite == expect
    assert champ.idea["execution_meta"]["swarm"]["composite"] == expect


# ── 5. Stage deadlines ───────────────────────────────────────────────────────

def test_pmap_deadline_marks_stragglers_failed():
    gate = threading.Event()

    def fn(x):
        if x == 1:
            gate.wait(5)
        return x * 10

    t0 = time.time()
    out = ns._pmap(fn, [0, 1, 2], workers=3, timeout_s=0.2)
    gate.set()
    assert time.time() - t0 < 2
    assert out[0] == 0 and out[2] == 20 and isinstance(out[1], TimeoutError)
    assert ns._pmap(fn, [0, 2], workers=2) == [0, 20]   # no deadline: unchanged


def test_hung_judge_does_not_block_the_run(skills):
    gate = threading.Event()

    class _HungJudge(_Client):
        def call(self, system, user, **kw):
            if "judge agent" in system:
                gate.wait(5)
            return super().call(system, user, **kw)

    t0 = time.time()
    try:
        res = ns.run_swarm("t", _cfg(stage_timeout_s=0.3), claude_client=_HungJudge())
    finally:
        gate.set()
    assert time.time() - t0 < 4
    assert res.candidates and res.judge_mode == "heuristic"
    assert all(any("TimeoutError" in n for n in c.notes) for c in res.candidates)


# ── 6. Retry-After + jitter ──────────────────────────────────────────────────

def test_retry_delay_honours_capped_retry_after():
    r = SimpleNamespace(status_code=429, headers={"Retry-After": "7"})
    assert 7.0 <= cp._retry_delay(1, r) <= 7.25
    huge = SimpleNamespace(status_code=503, headers={"Retry-After": "600"})
    assert cp._retry_delay(1, huge) <= cp.RETRY_AFTER_CAP_S + 0.25
    junk = SimpleNamespace(status_code=429, headers={"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"})
    assert 2.0 <= cp._retry_delay(2, junk) <= 2.25
    assert 1.0 <= cp._retry_delay(1, None) <= 1.25
