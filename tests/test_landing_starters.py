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


def test_one_click_example_starts_sign_up_with_that_topic(fresh_db):
    at = _app().run()
    assert not at.exception, [e.value for e in at.exception]
    shown = list(at.session_state["_landing_examples"])
    b = _button(at, "_landing_ex_1")
    assert b.label == shown[1]
    b.click().run()
    assert at.session_state["_pending_topic"] == shown[1]
    assert at.session_state["_show_auth"] is True


def test_surprise_me_picks_a_starter_topic(fresh_db):
    at = _app().run()
    _button(at, "_landing_surprise").click().run()
    assert at.session_state["_pending_topic"] in landing.STARTER_TOPICS
