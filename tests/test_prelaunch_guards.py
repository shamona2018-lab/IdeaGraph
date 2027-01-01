"""Pre-launch money guards: a whole-server daily run ceiling, experimental
engines for owners only on a shared server, and preflight's check of where a
Claude key is sent."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import preflight  # noqa: E402
import run_guard  # noqa: E402


def _clean(monkeypatch):
    for name in ("IDEAGRAPH_SERVER_RUNS_PER_DAY", "IDEAGRAPH_SINGLE_USER", "IDEAGRAPH_RUNS_PER_HOUR",
                 "IDEAGRAPH_SWARM_RUNS_PER_HOUR"):
        monkeypatch.delenv(name, raising=False)
    run_guard.reset()


def test_shared_server_has_a_daily_ceiling_by_default(monkeypatch):
    _clean(monkeypatch)
    assert run_guard.server_runs_per_day() == run_guard.DEFAULT_SERVER_RUNS_PER_DAY
    monkeypatch.setenv("IDEAGRAPH_SINGLE_USER", "1")
    assert run_guard.server_runs_per_day() == 0


def test_many_accounts_together_stop_at_the_ceiling(monkeypatch):
    _clean(monkeypatch)
    monkeypatch.setenv("IDEAGRAPH_SERVER_RUNS_PER_DAY", "3")
    t = 1_000_000.0
    assert [run_guard.check_run_allowed("swarm", f"user:{i}", now=t)[0] for i in range(4)] == [True, True, True, False]
    ok, why = run_guard.check_run_allowed("pipeline", "user:99", now=t + 10)
    assert not ok and "everyone" in why
    # a day later there is room again
    assert run_guard.check_run_allowed("swarm", "user:5", now=t + run_guard.DAY_S + 1)[0]
    run_guard.reset()


def test_refused_per_user_run_does_not_use_the_server_ceiling(monkeypatch):
    _clean(monkeypatch)
    monkeypatch.setenv("IDEAGRAPH_SERVER_RUNS_PER_DAY", "2")
    monkeypatch.setenv("IDEAGRAPH_SWARM_RUNS_PER_HOUR", "1")
    t = 2_000_000.0
    assert run_guard.check_run_allowed("swarm", "user:1", now=t)[0]
    assert not run_guard.check_run_allowed("swarm", "user:1", now=t + 1)[0]   # per-user limit
    assert run_guard.check_run_allowed("swarm", "user:2", now=t + 2)[0]       # still room on the server
    run_guard.refund_run("swarm", "user:2")
    assert run_guard.check_run_allowed("swarm", "user:3", now=t + 3)[0]       # refund gave it back
    run_guard.reset()


def test_experimental_engines_only_for_owners_on_a_shared_server():
    import novelty_swarm_ui as ui
    shared = {"ADMIN_USER_IDS": "7"}
    assert ui.experimental_engines_allowed(7, shared)
    assert not ui.experimental_engines_allowed(8, shared)
    assert not ui.experimental_engines_allowed(None, shared)
    assert not ui.experimental_engines_allowed(1, {})
    assert ui.experimental_engines_allowed(8, {"IDEAGRAPH_SINGLE_USER": "1"})
    assert ui.experimental_engines_allowed(8, {"IDEAGRAPH_EXPERIMENTAL_FOR_ALL": "1"})


def test_preflight_fails_when_a_claude_key_would_go_to_a_proxy():
    base = {"IDEAGRAPH_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "sk-ant-realistic-looking-key-123456"}
    prod = {c.id: c.status for c in preflight.check_provider(base, production=True)}
    assert prod["anthropic_url"] == preflight.FAIL
    dev = {c.id: c.status for c in preflight.check_provider(base)}
    assert dev["anthropic_url"] == preflight.WARN
    direct = dict(base, ANTHROPIC_BASE_URL="https://api.anthropic.com/")
    assert {c.id: c.status for c in preflight.check_provider(direct, production=True)}["anthropic_url"] == preflight.PASS
    other = {c.id for c in preflight.check_provider({"IDEAGRAPH_PROVIDER": "openai", "OPENAI_API_KEY": "sk-abc123"})}
    assert "anthropic_url" not in other


def test_visitor_on_a_shared_server_sees_no_arena_switch(monkeypatch):
    from streamlit.testing.v1 import AppTest
    import novelty_swarm
    monkeypatch.delenv("IDEAGRAPH_SINGLE_USER", raising=False)
    monkeypatch.delenv("IDEAGRAPH_EXPERIMENTAL_FOR_ALL", raising=False)
    monkeypatch.setattr(novelty_swarm, "_resolve_client",
                        lambda c: None if c is novelty_swarm._AUTOLOAD else c)
    at = AppTest.from_file(str(ROOT / "tests" / "_swarm_app.py"), default_timeout=300).run()
    assert not at.exception, [e.value for e in at.exception]
    keys = {t.key for t in at.toggle}
    assert "_swarm_engine_arena" not in keys and "_swarm_engine_agents" not in keys
