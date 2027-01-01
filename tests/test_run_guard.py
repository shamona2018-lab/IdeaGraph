"""Tests for run_guard.py — limiter, error boundary, friendly messages."""
from __future__ import annotations

import logging
import threading

import pytest

import run_guard as rg


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for name in ("IDEAGRAPH_RUNS_PER_HOUR", "IDEAGRAPH_SWARM_RUNS_PER_HOUR",
                 "IDEAGRAPH_PIPELINE_RUNS_PER_HOUR", "IDEAGRAPH_DEBUG"):
        monkeypatch.delenv(name, raising=False)
    rg.reset()
    yield
    rg.reset()


class FakeSt:
    def __init__(self):
        self.errors, self.exceptions = [], []

    def error(self, msg):
        self.errors.append(msg)

    def exception(self, exc):
        self.exceptions.append(exc)


# ── Limiter ─────────────────────────────────────────────────────────────────

def test_default_limit_is_30():
    assert rg.runs_per_hour("swarm") == 30
    for i in range(30):
        assert rg.check_run_allowed("swarm", "u1", now=1000.0 + i) == (True, "")
    ok, msg = rg.check_run_allowed("swarm", "u1", now=1100.0)
    assert not ok and "30 swarm runs per hour" in msg and "minutes" in msg


def test_general_env_limit_and_keys_are_independent(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_RUNS_PER_HOUR", "2")
    assert rg.check_run_allowed("swarm", "a", now=0)[0]
    assert rg.check_run_allowed("swarm", "a", now=1)[0]
    assert not rg.check_run_allowed("swarm", "a", now=2)[0]
    assert rg.check_run_allowed("swarm", "b", now=2)[0]          # other user
    assert rg.check_run_allowed("pipeline", "a", now=2)[0]       # other kind


def test_per_kind_override(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_RUNS_PER_HOUR", "5")
    monkeypatch.setenv("IDEAGRAPH_SWARM_RUNS_PER_HOUR", "1")
    assert rg.runs_per_hour("swarm") == 1 and rg.runs_per_hour("pipeline") == 5
    assert rg.check_run_allowed("swarm", "a", now=0)[0]
    assert not rg.check_run_allowed("swarm", "a", now=1)[0]


@pytest.mark.parametrize("value", ["0", "-1"])
def test_zero_or_negative_disables(monkeypatch, value):
    monkeypatch.setenv("IDEAGRAPH_PIPELINE_RUNS_PER_HOUR", value)
    monkeypatch.setenv("IDEAGRAPH_SERVER_RUNS_PER_DAY", "0")   # the whole-server ceiling is tested in test_prelaunch_guards
    for i in range(500):
        assert rg.check_run_allowed("pipeline", "a", now=float(i))[0]


def test_garbage_env_falls_back_to_default(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_RUNS_PER_HOUR", "lots")
    assert rg.runs_per_hour("swarm") == 30


def test_window_expiry_and_wait_minutes(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_RUNS_PER_HOUR", "1")
    assert rg.check_run_allowed("swarm", "a", now=0)[0]
    ok, msg = rg.check_run_allowed("swarm", "a", now=600)        # 50 minutes left
    assert not ok and "about 50 minutes" in msg
    ok, msg = rg.check_run_allowed("swarm", "a", now=3590)       # 10 s left -> 1 minute
    assert not ok and "about 1 minute." in msg
    assert rg.check_run_allowed("swarm", "a", now=3600)[0]       # window passed
    assert not rg.check_run_allowed("swarm", "a", now=3601)[0]


def test_blocked_attempts_are_not_counted(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_RUNS_PER_HOUR", "1")
    assert rg.check_run_allowed("swarm", "a", now=0)[0]
    for t in range(1, 50):
        assert not rg.check_run_allowed("swarm", "a", now=float(t))[0]
    assert rg.check_run_allowed("swarm", "a", now=3600)[0]


def test_reset_clears_counts(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_RUNS_PER_HOUR", "1")
    assert rg.check_run_allowed("swarm", "a", now=0)[0]
    rg.reset()
    assert rg.check_run_allowed("swarm", "a", now=1)[0]


def test_thread_safe_exact_count(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_RUNS_PER_HOUR", "50")
    allowed = []

    def worker():
        for _ in range(20):
            allowed.append(rg.check_run_allowed("swarm", "shared", now=10.0)[0])

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(allowed) == 50 and len(allowed) == 160


# ── Error boundary ──────────────────────────────────────────────────────────

def test_boundary_swallows_and_reports(caplog):
    st = FakeSt()
    with caplog.at_level(logging.ERROR, logger="ideagraph.run_guard"):
        with rg.error_boundary(st, "novelty swarm"):
            raise ValueError("boom")
    assert len(st.errors) == 1 and not st.exceptions
    msg = st.errors[0]
    assert "incident" in msg and "novelty swarm" in msg and "try again" in msg.lower()
    assert "Traceback" not in msg and "boom" not in msg
    incident = msg.split("incident ")[1][:8]
    assert incident in caplog.text and "Traceback" in caplog.text and "boom" in caplog.text


def test_boundary_no_error_does_nothing():
    st = FakeSt()
    with rg.error_boundary(st, "x"):
        pass
    assert st.errors == []


@pytest.mark.parametrize("value,shown", [("1", True), ("true", True), ("0", False), ("", False)])
def test_debug_toggle(monkeypatch, value, shown):
    monkeypatch.setenv("IDEAGRAPH_DEBUG", value)
    st = FakeSt()
    with rg.error_boundary(st, "x"):
        raise RuntimeError("detail")
    assert bool(st.exceptions) is shown


def test_control_flow_by_name_passes_through():
    class RerunException(Exception):
        pass

    class StopException(Exception):
        pass

    st = FakeSt()
    for cls in (RerunException, StopException):
        with pytest.raises(cls):
            with rg.error_boundary(st, "x"):
                raise cls()
    assert st.errors == []


def test_real_streamlit_control_flow_passes_through():
    sr = pytest.importorskip("streamlit.runtime.scriptrunner")
    st = FakeSt()
    with pytest.raises(sr.StopException):
        with rg.error_boundary(st, "x"):
            raise sr.StopException()
    assert st.errors == []


def test_base_exceptions_pass_through():
    st = FakeSt()
    with pytest.raises(KeyboardInterrupt):
        with rg.error_boundary(st, "x"):
            raise KeyboardInterrupt()


def test_broken_st_does_not_raise():
    class BrokenSt:
        def error(self, msg):
            raise RuntimeError("no script context")

    with rg.error_boundary(BrokenSt(), "x"):
        raise ValueError("boom")


# ── friendly_message ────────────────────────────────────────────────────────

class _Resp:
    def __init__(self, code):
        self.status_code = code


class _HTTPError(Exception):
    def __init__(self, code):
        super().__init__(f"HTTP {code}")
        self.response = _Resp(code)


@pytest.mark.parametrize("exc,needle", [
    (_HTTPError(401), "API key"),
    (_HTTPError(403), "API key"),
    (RuntimeError("API 401: unauthorized"), "API key"),
    (_HTTPError(429), "quota"),
    (RuntimeError("Rate limit exceeded"), "quota"),
    (TimeoutError("read"), "too long"),
    (RuntimeError("Read timed out"), "too long"),
    (ConnectionError("refused"), "could not reach"),
    (RuntimeError("ProxyError('Unable to connect to proxy')"), "could not reach"),
    (_HTTPError(503), "outage"),
    (ValueError("something odd"), "went wrong"),
])
def test_friendly_message(exc, needle):
    line = rg.friendly_message(exc)
    assert needle in line and "\n" not in line and len(line) < 200


def test_session_key_prefers_user_then_stable_session_id():
    import run_guard as rg
    assert rg.session_key({"user_id": 7}) == "user:7"
    state = {}
    k1 = rg.session_key(state)
    assert k1.startswith("session:") and rg.session_key(state) == k1
    assert rg.session_key(None) == "session:unknown"


def test_refund_gives_back_last_run_and_drops_empty_bucket(monkeypatch):
    import run_guard as rg
    rg.reset()
    monkeypatch.setenv("IDEAGRAPH_SWARM_RUNS_PER_HOUR", "1")
    assert rg.check_run_allowed("swarm", "u", now=100.0)[0]
    assert not rg.check_run_allowed("swarm", "u", now=101.0)[0]
    rg.refund_run("swarm", "u")
    assert ("swarm", "u") not in rg._runs
    assert rg.check_run_allowed("swarm", "u", now=102.0)[0]
    rg.refund_run("swarm", "nobody")        # no-op
    rg.reset()


def test_expired_buckets_are_pruned(monkeypatch):
    import run_guard as rg
    rg.reset()
    monkeypatch.delenv("IDEAGRAPH_RUNS_PER_HOUR", raising=False)
    rg.check_run_allowed("swarm", "old", now=0.0)
    rg.check_run_allowed("swarm", "new", now=rg.WINDOW_S + 10)
    assert ("swarm", "old") not in rg._runs and ("swarm", "new") in rg._runs
    rg.reset()


def test_runs_per_hour_accepts_an_env_mapping():
    import run_guard as rg
    env = {"IDEAGRAPH_RUNS_PER_HOUR": "5", "IDEAGRAPH_PIPELINE_RUNS_PER_HOUR": "0"}
    assert rg.runs_per_hour("swarm", env) == 5
    assert rg.runs_per_hour("pipeline", env) == 0
    assert rg.runs_per_hour("swarm", {}) == rg.DEFAULT_RUNS_PER_HOUR


def test_show_error_logs_and_shows_one_plain_line(caplog, monkeypatch):
    import run_guard as rg
    monkeypatch.delenv("IDEAGRAPH_DEBUG", raising=False)

    class _St:
        def __init__(self):
            self.errors, self.exceptions = [], []
        def error(self, m): self.errors.append(m)
        def exception(self, e): self.exceptions.append(e)

    st = _St()
    try:
        raise ZeroDivisionError("division by zero")
    except ZeroDivisionError as e:
        inc = rg.show_error(st, "Analytics error:", e)
    assert st.errors == [f"Analytics error. Something went wrong on our side while doing this. (incident {inc})"]
    assert "division by zero" in caplog.text and not st.exceptions
    rg.show_error(st, "Plain string error", "boom from a dict")     # strings are accepted
    assert len(st.errors) == 2
