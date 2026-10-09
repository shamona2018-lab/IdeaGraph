"""
Drives the Novelty Swarm panel with Streamlit's AppTest (no browser): a
user types a topic, picks the Quick preset, launches, sees ranked ideas,
adds them to the session. The LLM is the local stand-in server.
"""
from __future__ import annotations

import os
import socket
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent / "_swarm_app.py"


@pytest.fixture
def stub_client(monkeypatch):
    from tools import stub_llm
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    srv = stub_llm.serve(port)
    import config, claude_provider, novelty_swarm
    monkeypatch.setattr(config, "PROVIDER", "kimi", raising=False)
    monkeypatch.setattr(config, "KIMI_BASE_URL", f"http://127.0.0.1:{port}/v1", raising=False)
    monkeypatch.setenv("KIMI_API_KEY", "sk-local-stub")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    client = claude_provider.get_claude_client(reload=True)
    monkeypatch.setattr(novelty_swarm, "_resolve_client", lambda c: client)
    yield client
    srv.shutdown()


def _run_app():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(APP), default_timeout=300)
    return at.run()


def test_swarm_panel_happy_path(stub_client):
    at = _run_app()
    assert not at.exception
    # Panel renders with the topic pre-filled from the current result.
    assert at.text_input(key="_swarm_topic").value == "few-shot learning for medical NLP"
    at.radio(key="_swarm_preset").set_value("quick")
    at.button(key="_swarm_run").click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    texts = " ".join(str(m.value) for m in at.markdown)
    assert "ranked idea(s)" in texts
    assert "Why this is new." in texts
    # Metrics row: ideas > 0, judge = LLM (the stand-in answered the judge prompt).
    metrics = {m.label: m.value for m in at.metric}
    assert int(metrics["Ranked ideas"]) > 0
    assert metrics["Judge"] == "LLM"
    assert "ok" in metrics["Agents"]
    # Add everything to the session: the caller's list grows and the UI says so.
    at.button(key="_swarm_add_all").click()
    at.run()
    assert not at.exception
    n_ideas = len(at.session_state["ideas"])
    assert n_ideas == int(metrics["Ranked ideas"])
    assert any(f"session ideas: {n_ideas}" in str(c.value) for c in at.caption)
    # Every added idea carries swarm metadata the rest of the app can read.
    assert all("swarm" in (i.get("execution_meta") or {}) for i in at.session_state["ideas"])
    # Downloads are offered.
    assert any("JSON" in str(b.label) for b in at.download_button)
    assert any("Markdown" in str(b.label) for b in at.download_button)


def test_swarm_panel_no_provider_is_friendly(monkeypatch):
    import novelty_swarm
    monkeypatch.setattr(novelty_swarm, "_resolve_client", lambda c: None)
    at = _run_app()
    at.button(key="_swarm_run").click()
    at.run()
    assert not at.exception
    errors = " ".join(str(e.value) for e in at.error)
    assert "No LLM provider is configured" in errors
    assert at.session_state.get("_swarm_result") is None


def test_swarm_launch_disabled_without_topic():
    at = _run_app()
    at.text_input(key="_swarm_topic").set_value("")
    at.run()
    assert at.button(key="_swarm_run").disabled is True
