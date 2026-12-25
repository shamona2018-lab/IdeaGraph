"""Round nine: one slow or rate-limited paper source no longer holds up
every search (docs/idea-engine/round9.md). Nothing here touches the network."""
from __future__ import annotations

import threading
import time

import pytest

import literature
import prior_art
from tools import circuit_breaker as cb
from tools import semantic_scholar as s2


def test_a_slow_source_is_cut_off_at_the_deadline():
    release = threading.Event()

    def slow(q, n):
        release.wait(5)
        return ["late"]

    def fast(q, n):
        return ["paper"]

    t0 = time.time()
    out = dict(prior_art._run_sources([("slow", slow), ("fast", fast)], "q", 5, deadline_s=0.3))
    took = time.time() - t0
    release.set()
    assert took < 2.0
    assert out["fast"] == ["paper"]
    assert isinstance(out["slow"], prior_art.SourceTooSlow)


def test_no_deadline_keeps_the_old_behaviour():
    def a(q, n):
        time.sleep(0.05)
        return [1]

    out = prior_art._run_sources([("a", a), ("b", lambda q, n: [2])], "q", 5)
    assert out == [("a", [1]), ("b", [2])]


def test_literature_tool_reads_the_deadline(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_LIT_DEADLINE_S", "3")
    assert literature.LiteratureTool(live=False).deadline_s == 3.0
    monkeypatch.setenv("IDEAGRAPH_LIT_DEADLINE_S", "junk")
    assert literature.LiteratureTool(live=False).deadline_s == literature.DEFAULT_DEADLINE_S
    assert literature.LiteratureTool(live=False, deadline=0).deadline_s == 0.0


def test_literature_tool_uses_sources_that_answered_in_time(monkeypatch, tmp_path):
    monkeypatch.setenv("IDEAGRAPH_LIT_CACHE_DIR", str(tmp_path))
    gate = threading.Event()

    def slow(q, n):
        gate.wait(5)
        return []

    def fast(q, n):
        return [prior_art.PriorArtHit(id="w1", title="Battery recycling in small towns", source="openalex")]

    monkeypatch.setattr(prior_art, "_ADAPTERS", {"arxiv": slow, "openalex": fast})
    tool = literature.LiteratureTool(sources=("arxiv", "openalex"), deadline=0.3, use_disk_cache=False, live=True)
    t0 = time.time()
    papers, status = tool.search_with_status("battery recycling small towns")
    gate.set()
    assert time.time() - t0 < 2.0
    assert [p["title"] for p in papers] == ["Battery recycling in small towns"]
    assert status["answered"] == ["openalex"]
    assert "arxiv" in status["failed"] and "no answer within" in status["failed"]["arxiv"]


class _Resp:
    def __init__(self, status, payload=None):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


@pytest.fixture
def _s2(monkeypatch):
    cb.reset_all()
    s2.clear_cache()
    monkeypatch.setattr(s2, "_MIN_GAP", 0.0)
    monkeypatch.setattr(s2.time, "sleep", lambda s: None)
    yield
    s2.clear_cache()
    cb.reset_all()


def test_semantic_scholar_pauses_after_a_rate_limit(monkeypatch, _s2):
    calls = []

    def get(*a, **k):
        calls.append(1)
        return _Resp(429)

    monkeypatch.setattr(s2._SESSION, "get", get)
    assert s2._get("https://x/search", {"query": "a"}, "") is None
    assert len(calls) == 2                       # the one retry, as before
    assert s2.last_error()["kind"] == "rate_limited"
    # Inside the pause: answered at once, no request, no sleep.
    assert s2._get("https://x/search", {"query": "b"}, "") is None
    assert len(calls) == 2
    assert s2.last_error()["kind"] == "rate_limited"
    # After the pause the source is tried again.
    monkeypatch.setattr(s2, "_RL_UNTIL", 0.0)
    monkeypatch.setattr(s2._SESSION, "get", lambda *a, **k: _Resp(200, {"data": []}))
    assert s2._get("https://x/search", {"query": "c"}, "") == {"data": []}


def test_clear_cache_ends_the_pause(_s2, monkeypatch):
    monkeypatch.setattr(s2, "_RL_UNTIL", time.time() + 100)
    assert s2._rate_limited_now()
    s2.clear_cache()
    assert not s2._rate_limited_now()
