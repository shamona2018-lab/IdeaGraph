"""
First-run experience for non-technical users: the START card, the
"no AI provider" banner, demo mode reachable from the home screen, and
errors shown as one plain sentence with a next step.

Pure helpers are unit-tested directly; the card and banner are driven with
Streamlit's AppTest, first on a small harness (tests/_onboarding_app.py)
and then end to end on app.py itself with a throwaway database.
"""
from __future__ import annotations

from pathlib import Path

import pytest

import novelty_swarm_ui as ui

HERE = Path(__file__).resolve().parent
HARNESS = HERE / "_onboarding_app.py"
APP = HERE.parent / "app.py"


def _no_provider(monkeypatch):
    import novelty_swarm
    monkeypatch.setattr(novelty_swarm, "_resolve_client",
                        lambda c: None if c is novelty_swarm._AUTOLOAD else c)


def _provider(monkeypatch):
    monkeypatch.setattr(ui, "provider_ready", lambda: True)


# ── onboarding_flags ─────────────────────────────────────────────────────────

def test_flags_first_visit_without_provider():
    # The card carries the "no provider" message and the demo button itself,
    # so the banner stays out of the way while it is up.
    f = ui.onboarding_flags(has_results=False, running=False, dismissed=False, provider_ok=False)
    assert f == {"show_card": True, "show_banner": False, "banner_demo_btn": False}


def test_flags_open_swarm_hides_card_and_banner_button():
    f = ui.onboarding_flags(has_results=False, running=False, dismissed=False,
                            provider_ok=False, swarm_open=True)
    assert f == {"show_card": False, "show_banner": False, "banner_demo_btn": False}
    f = ui.onboarding_flags(has_results=False, running=False, dismissed=False,
                            provider_ok=True, swarm_open=True)
    assert f == {"show_card": False, "show_banner": False, "banner_demo_btn": False}


def test_flags_banner_takes_over_demo_button_once_card_is_hidden():
    f = ui.onboarding_flags(has_results=False, running=False, dismissed=True, provider_ok=False)
    assert f == {"show_card": False, "show_banner": True, "banner_demo_btn": True}


@pytest.mark.parametrize("has_results,running", [(True, False), (False, True), (True, True)])
def test_flags_never_show_card_or_demo_button_when_busy(has_results, running):
    f = ui.onboarding_flags(has_results=has_results, running=running, dismissed=False, provider_ok=False)
    assert f["show_card"] is False and f["banner_demo_btn"] is False
    assert f["show_banner"] is True          # the banner itself stays app-wide


@pytest.mark.parametrize("has_results,running,dismissed", [
    (False, False, False), (False, False, True), (True, False, False), (False, True, False),
])
def test_flags_never_show_banner_when_provider_configured(has_results, running, dismissed):
    f = ui.onboarding_flags(has_results=has_results, running=running, dismissed=dismissed, provider_ok=True)
    assert f["show_banner"] is False and f["banner_demo_btn"] is False
    assert f["show_card"] is (not has_results and not running and not dismissed)


# ── friendly_error ───────────────────────────────────────────────────────────

def test_friendly_error_keeps_last_traceback_line_and_drops_class_name():
    raw = ('Traceback (most recent call last):\n  File "x.py", line 3, in <module>\n'
           '    boom()\nRuntimeError: provider returned an empty body')
    msg = ui.friendly_error(raw)
    assert "Traceback" not in msg and "RuntimeError" not in msg and "File" not in msg
    assert "provider returned an empty body" in msg
    assert "\n" not in msg and msg.endswith(".")
    assert "Retry" in msg


@pytest.mark.parametrize("raw,needle,step", [
    ("Claude API 401: invalid x-api-key", "API key rejected", "Retry"),
    ("Claude API 429: slow down", "rate limit", "Wait a minute"),
    ("Claude API 503: overloaded", "provider outage", "Retry"),
    ("HTTPSConnectionPool(host='api.deepseek.com', port=443): Max retries exceeded",
     "cannot reach api.deepseek.com", "internet connection"),
    ("Read timed out. (read timeout=60)", "timed out", "Retry"),
    ("No LLM provider is configured", "No LLM provider", "demo mode"),
])
def test_friendly_error_categories(raw, needle, step):
    msg = ui.friendly_error(raw)
    assert needle.lower() in msg.lower()
    assert step.lower() in msg.lower()


def test_friendly_error_hides_meaningless_messages():
    assert "stopped unexpectedly" in ui.friendly_error(KeyError("ideas"))
    assert "stopped unexpectedly" in ui.friendly_error("")
    assert "stopped unexpectedly" in ui.friendly_error(None)


def test_example_topics_are_short_and_distinct():
    topics = [t for _, t in ui.EXAMPLE_TOPICS]
    assert 3 <= len(topics) <= 4 and len(set(topics)) == len(topics)
    assert all(len(t) <= 60 for t in topics)        # fits a button on a phone


# ── Harness: card + banner ───────────────────────────────────────────────────

def _harness(**state):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(HARNESS), default_timeout=60)
    for k, v in state.items():
        at.session_state[k] = v
    return at.run()


START = "What do you want gaps and new ideas about?"


def _md(at) -> str:
    return " ".join(str(m.value) for m in at.markdown)


def test_card_without_provider_offers_demo(monkeypatch):
    _no_provider(monkeypatch)
    at = _harness()
    assert not at.exception
    text = _md(at)
    assert START in text and "No AI provider is connected yet" in text
    assert "placeholder" in text
    assert "No AI provider connected." not in text      # banner waits while the card is up
    # One button on screen: the card's. It says it runs a demo, and waits for a topic.
    keys = {b.key for b in at.button}
    assert "_ob_go_btn" in keys and "_ob_banner_demo" not in keys
    btn = at.button(key="_ob_go_btn")
    assert "demo" in btn.label
    btn.click().run()                     # no topic yet: a hint, no run
    assert "last_action" not in at.session_state
    assert any("Type a topic first" in str(w.value) for w in at.warning)
    at.text_input(key="_ob_topic").input("protein design with diffusion models")
    at.button(key="_ob_go_btn").click().run()
    assert at.session_state["last_action"] == "demo"
    assert at.session_state["_preset_topic"] == "protein design with diffusion models"


def test_example_topic_starts_in_one_click(monkeypatch):
    _no_provider(monkeypatch)
    at = _harness()
    at.button(key="_ob_ex_2").click().run()
    assert not at.exception
    want = ui.EXAMPLE_TOPICS[2][1]
    assert at.session_state["_preset_topic"] == want
    assert at.session_state["last_action"] == "demo"


def test_card_can_be_dismissed_and_banner_takes_over(monkeypatch):
    _no_provider(monkeypatch)
    at = _harness()
    at.button(key="_ob_hide").click().run()
    assert not at.exception
    assert START not in _md(at)
    assert "No AI provider connected." in _md(at)
    assert at.session_state[ui.ONBOARD_DISMISSED_KEY] is True
    at.button(key="_ob_banner_demo").click().run()
    assert at.session_state["last_action"] == "demo"


def test_configured_provider_never_sees_banner_or_demo(monkeypatch):
    _provider(monkeypatch)
    at = _harness()
    assert not at.exception
    text = _md(at)
    assert START in text
    assert "No AI provider" not in text and "placeholder" not in text
    keys = {b.key for b in at.button}
    assert "_ob_go_btn" in keys and "_ob_banner_demo" not in keys
    assert "demo" not in at.button(key="_ob_go_btn").label
    at.button(key="_ob_ex_0").click().run()
    assert at.session_state["last_action"] == "swarm"
    at.button(key="_ob_hide").click().run()
    assert "No AI provider" not in _md(at)


def test_banner_stays_while_results_exist_but_card_goes(monkeypatch):
    _no_provider(monkeypatch)
    at = _harness(has_results=True)
    text = _md(at)
    assert START not in text and "No AI provider connected" in text
    assert "_ob_banner_demo" not in {b.key for b in at.button}


# ── End to end on app.py ─────────────────────────────────────────────────────

@pytest.fixture
def logged_in_app(tmp_path, monkeypatch):
    import db as _db
    monkeypatch.setattr(_db, "_DB_DIR", str(tmp_path), raising=False)
    monkeypatch.setattr(_db, "_DB_PATH", str(tmp_path / "ui.db"), raising=False)
    if hasattr(_db._conn_local, "wrapped"):
        del _db._conn_local.wrapped
    _db.init_db()
    uid = _db.register_user("first_timer", "a-long-test-password")

    def make():
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(APP), default_timeout=180)
        at.session_state["logged_in"] = True
        at.session_state["user_id"] = uid
        at.session_state["username"] = "first_timer"
        return at
    yield make
    if hasattr(_db._conn_local, "wrapped"):
        del _db._conn_local.wrapped


def test_app_first_run_demo_end_to_end(logged_in_app, monkeypatch):
    _no_provider(monkeypatch)
    at = logged_in_app().run()
    assert not at.exception, [e.value for e in at.exception]
    assert START in _md(at) and "No AI provider is connected yet" in _md(at)
    # The sidebar warns before a run that cannot work.
    assert any("No AI provider is connected" in str(c.value) for c in at.caption)

    # One click on an example: the topic lands in the swarm's box and the
    # swarm runs on it with the stand-in model. Guided mode (the default)
    # keeps one topic box on screen, so the sidebar shows none yet.
    at.button(key="_ob_ex_1").click().run()
    want = ui.EXAMPLE_TOPICS[1][1]
    assert not at.exception, [e.value for e in at.exception]
    assert at.text_input(key="_swarm_topic").value == want
    assert not [w for w in at.text_area if str(w.label) == "Research topic"]
    d = at.session_state["_swarm_result"]
    assert d["demo"] is True and d["candidates"] and d["topic"] == want
    assert any("Demo run" in str(w.value) for w in at.warning)
    # The card and banner step aside so the swarm sits at the top (its own
    # notice explains demo mode); no second demo button anywhere.
    assert START not in _md(at) and "No AI provider connected." not in _md(at)
    assert "_ob_banner_demo" not in {b.key for b in at.button}

    # The ideas open in the full results workspace without errors and are
    # not auto-saved to the user's history (they are placeholders).
    at.button(key="_home_swarm_to_ws").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["results"]["mode"] == "novelty_swarm"
    assert at.session_state["result_saved"] is True
    assert len(at.tabs) > 0
    assert START not in _md(at)


def test_app_configured_provider_sees_no_demo_prompts(logged_in_app, monkeypatch):
    _provider(monkeypatch)
    at = logged_in_app().run()
    assert not at.exception, [e.value for e in at.exception]
    text = _md(at)
    assert "No AI provider" not in text
    assert not any("No AI provider" in str(c.value) for c in at.caption)
    assert "demo" not in at.button(key="_ob_go_btn").label


def test_app_pipeline_error_is_one_plain_sentence(logged_in_app, monkeypatch):
    _provider(monkeypatch)
    at = logged_in_app()
    at.session_state["done"] = True
    at.session_state["error"] = ('Traceback (most recent call last):\n  File "pipeline.py", line 9\n'
                                 'RuntimeError: Claude API 401: invalid x-api-key')
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    errs = [str(e.value) for e in at.error]
    assert len(errs) == 1
    assert "API key rejected" in errs[0] and "Traceback" not in errs[0]
    assert "Retry" in errs[0]
    assert "retry_btn" in {b.key for b in at.button}
