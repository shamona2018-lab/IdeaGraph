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
    """No provider and demo switched off → one plain error, no traceback."""
    import novelty_swarm
    monkeypatch.setattr(novelty_swarm, "_resolve_client", lambda c: None if c is novelty_swarm._AUTOLOAD else c)
    at = _run_app()
    # The panel notices there is no provider and pre-selects demo mode.
    assert at.toggle(key="_swarm_demo").value is True
    assert any("demo mode" in str(i.value) for i in at.info)
    at.toggle(key="_swarm_demo").set_value(False)
    at.button(key="_swarm_run").click()
    at.run()
    assert not at.exception
    errors = " ".join(str(e.value) for e in at.error)
    assert "No LLM provider is configured" in errors
    assert at.session_state.get("_swarm_result") is None


def test_swarm_panel_demo_mode_needs_no_key(monkeypatch):
    """First-time visitor, no key anywhere: Launch works in demo mode and the
    result is labelled as a demo."""
    import novelty_swarm
    monkeypatch.setattr(novelty_swarm, "_resolve_client", lambda c: None if c is novelty_swarm._AUTOLOAD else c)
    at = _run_app()
    assert at.toggle(key="_swarm_demo").value is True
    at.radio(key="_swarm_preset").set_value("quick")
    at.button(key="_swarm_run").click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    d = at.session_state["_swarm_result"]
    assert d["demo"] is True and d["candidates"]
    warnings = " ".join(str(w.value) for w in at.warning)
    assert "Demo run" in warnings
    texts = " ".join(str(m.value) for m in at.markdown)
    assert "ranked idea(s)" in texts and "[stub]" in texts
    metrics = {m.label: m.value for m in at.metric}
    assert int(metrics["Ranked ideas"]) > 0
    assert metrics["Judge"] == "LLM"


def test_demo_client_is_a_real_client():
    import novelty_swarm_ui as ui
    c1 = ui.demo_client(); c2 = ui.demo_client()
    assert c1 is c2                       # started once per process
    assert c1.is_configured and c1.base_url.startswith("http://127.0.0.1:")
    assert ui.demo_port() and c1.base_url.endswith(f":{ui.demo_port()}/v1")
    r = c1.call("s", "Topic: t\nReturn JSON:\n{\"title\": \"<x>\"}", max_tokens=40, temperature=0.1, json_mode=True)
    assert r.success and "[stub]" in r.text


def test_swarm_launch_disabled_without_topic():
    at = _run_app()
    at.text_input(key="_swarm_topic").set_value("")
    at.run()
    assert at.button(key="_swarm_run").disabled is True


def test_preset_change_reseeds_advanced_settings(monkeypatch):
    """Picking Quick after Balanced must actually shrink the swarm."""
    import novelty_swarm
    monkeypatch.setattr(novelty_swarm, "_resolve_client", lambda c: None if c is novelty_swarm._AUTOLOAD else c)
    at = _run_app()
    caps = lambda: " ".join(str(c.value) for c in at.caption)
    assert "12 agents · 2 idea(s) each" in caps()
    at.radio(key="_swarm_preset").set_value("quick")
    at.run()
    assert not at.exception
    assert "6 agents · 1 idea(s) each" in caps()
    assert at.session_state["_swarm_n__quick"] == 1
    # A manual tweak survives reruns while the preset is unchanged…
    at.slider(key="_swarm_n__quick").set_value(3)
    at.run()
    assert "6 agents · 3 idea(s) each" in caps()
    # …and is replaced when the preset changes again.
    at.radio(key="_swarm_preset").set_value("deep")
    at.run()
    assert "12 agents · 2 idea(s) each · 2 round(s)" in caps()


def test_feedback_buttons_record_to_db(monkeypatch, tmp_path):
    """Thumbs and the run rating land in db.idea_feedback for a logged-in user,
    and a logged-out user gets a one-line hint instead of an error."""
    import novelty_swarm, db
    monkeypatch.setattr(novelty_swarm, "_resolve_client", lambda c: None if c is novelty_swarm._AUTOLOAD else c)
    monkeypatch.setattr(db, "_DB_PATH", str(tmp_path / "t.db"), raising=False)
    db.init_db(); db.migrate_db()
    uid = db.register_user("bench_user", "pw12345678")
    at = _run_app()
    at.radio(key="_swarm_preset").set_value("quick")
    at.button(key="_swarm_run").click()
    at.run()
    assert not at.exception
    # logged out → hint
    at.button(key="_swarm_up_1").click(); at.run()
    assert any("Log in to send feedback" in str(i.value) for i in at.info)
    assert db.get_idea_feedback(uid) == {}
    # logged in → recorded, with the demo tag
    at.session_state["user_id"] = uid
    at.button(key="_swarm_up_1").click(); at.run()
    assert not at.exception
    fb = db.get_idea_feedback(uid)
    assert len(fb) == 1 and list(fb.values()) == ["useful"] and list(fb)[0].endswith("(demo)")
    at.radio(key="_swarm_rating").set_value(4)
    at.text_input(key="_swarm_rating_note").set_value("too similar")
    at.button(key="_swarm_rating_send").click(); at.run()
    assert not at.exception
    fb = db.get_idea_feedback(uid)
    assert any(k.startswith("[swarm run]") and v == "rating:4" for k, v in fb.items())
