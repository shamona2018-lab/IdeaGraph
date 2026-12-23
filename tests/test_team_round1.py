"""Specialist-team round one (2026-12-23): early-return paper search, a
bounded shared search pool, lazy agent clients and the offline embedder.
Nothing here touches the network."""
from __future__ import annotations

import threading
import time

import prior_art


def _slow(release):
    def fn(q, n):
        release.wait(5)
        return ["late"]
    return fn


def test_search_returns_early_once_two_sources_answered():
    release = threading.Event()
    runnable = [("a", lambda q, n: ["p1"]), ("b", lambda q, n: ["p2"]), ("slow", _slow(release))]
    t0 = time.time()
    out = dict(prior_art._run_sources(runnable, "q", 5, deadline_s=3.0, soft_s=0.2))
    took = time.time() - t0
    release.set()
    assert took < 1.5, took
    assert out["a"] == ["p1"] and out["b"] == ["p2"]
    assert isinstance(out["slow"], prior_art.SourceTooSlow)


def test_search_keeps_waiting_when_only_one_source_has_papers():
    release = threading.Event()

    def late_ok(q, n):
        time.sleep(0.4)
        return ["p3"]

    runnable = [("a", lambda q, n: ["p1"]), ("empty", lambda q, n: []), ("late", late_ok)]
    out = dict(prior_art._run_sources(runnable, "q", 5, deadline_s=3.0, soft_s=0.1))
    release.set()
    assert out["late"] == ["p3"]   # waited past the soft deadline for a second source


def test_soft_deadline_zero_turns_early_return_off(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_SEARCH_SOFT_S", "0")
    assert prior_art.soft_deadline_s() == 0.0


def test_slow_searches_do_not_pile_up_threads():
    release = threading.Event()
    before = threading.active_count()
    for _ in range(30):
        prior_art._run_sources([("a", lambda q, n: ["p"]), ("slow", _slow(release))], "q", 5,
                               deadline_s=0.05, soft_s=0.01)
    grown = threading.active_count() - before
    release.set()
    # the shared pool caps workers (default 32); a pool per search left one
    # thread per slow source behind (30 here)
    assert grown <= 33


def test_agent_client_is_built_lazily_and_tolerates_a_missing_key(monkeypatch):
    import config
    from agents.base_agent import BaseAgent
    monkeypatch.setattr(config, "PROVIDER", "deepseek")
    monkeypatch.setattr(config, "DEEPSEEK_API_KEY", "")
    a = BaseAgent()
    assert a._client is None
    assert a.client is not None   # no OpenAIError for an empty key


def test_embedder_fails_fast_when_hub_is_unreachable(monkeypatch):
    import semantic_novelty as sn
    monkeypatch.setattr(sn, "_EMBEDDER", None)
    monkeypatch.setattr(sn, "_EMBEDDER_FAILED", None)
    monkeypatch.setattr(sn, "_model_cached", lambda: False)
    monkeypatch.setattr(sn, "_hub_reachable", lambda timeout=3.0: False)
    t0 = time.time()
    assert sn.get_embedder() is None
    assert time.time() - t0 < 1.0
    assert "not reachable" in sn.embedder_status()["error"]
