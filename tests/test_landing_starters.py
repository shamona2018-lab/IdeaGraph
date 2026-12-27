"""
Landing-page starter topics: a visitor with no topic in mind starts a run
with one click ("Try one" examples or "Surprise me").
"""
from __future__ import annotations

import threading

import pytest

import landing


@pytest.fixture
def fresh_db(tmp_path):
    import db as _db
    orig = (_db._DB_PATH, _db._DB_DIR)
    _db._DB_PATH, _db._DB_DIR = str(tmp_path / "t.db"), str(tmp_path)
    _db._conn_local = threading.local()
    _db.init_db()
    yield _db
    _db._DB_PATH, _db._DB_DIR = orig
    _db._conn_local = threading.local()


def test_starter_topics_are_distinct_and_short():
    assert len(set(landing.STARTER_TOPICS)) == len(landing.STARTER_TOPICS) >= 15
    assert all(len(t) <= 60 for t in landing.STARTER_TOPICS)
    ex = landing.starter_topics(3, seed=1)
    assert len(ex) == len(set(ex)) == 3 and ex[0] == landing.STARTER_TOPICS[0]
    assert landing.surprise_topic(seed=2) in landing.STARTER_TOPICS


def _app():
    from streamlit.testing.v1 import AppTest
    return AppTest.from_string("import landing\nlanding.render_landing_page()\n", default_timeout=60)


def _button(at, key):
    return next(b for b in at.button if b.key == key)


@pytest.fixture
def no_search(monkeypatch):
    """The gap finder is not run for real here: record the topic it gets."""
    import gap_flow_ui
    seen = []
    monkeypatch.setattr(gap_flow_ui, "render_gap_finder", lambda st, topic, lang="en", **kw: seen.append(topic))
    return seen


def test_one_click_example_shows_gaps_without_sign_up(fresh_db, no_search):
    """Field-best round 1: the first gaps come before any account."""
    at = _app().run()
    assert not at.exception, [e.value for e in at.exception]
    shown = list(at.session_state["_landing_examples"])
    b = _button(at, "_landing_ex_1")
    assert b.label == shown[1]
    b.click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["_landing_run_topic"] == shown[1]
    assert "_show_auth" not in at.session_state
    assert no_search and no_search[-1] == shown[1]
    # saving the result is what asks for an account, with the topic kept
    _button(at, "_landing_save").click().run()
    assert at.session_state["_pending_topic"] == shown[1]
    assert at.session_state["_show_auth"] is True


def test_surprise_me_picks_a_starter_topic(fresh_db, no_search, monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_SHOW_ALL", "1")        # merged into the examples by default
    at = _app().run()
    _button(at, "_landing_surprise").click().run()
    assert at.session_state["_landing_run_topic"] in landing.STARTER_TOPICS
