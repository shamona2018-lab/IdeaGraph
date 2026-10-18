"""Phase 4 of docs/idea-engine/plan.md: English + Arabic, guided and power
modes, one topic box on the first screen, plain words."""
from __future__ import annotations

import threading
from pathlib import Path

import pytest

import i18n
import novelty_swarm_ui as ui

APP = str(Path(__file__).resolve().parent.parent / "app.py")


def test_every_string_has_english_and_arabic():
    for key, row in i18n.STRINGS.items():
        assert row.get("en") and row.get("ar"), key
    assert i18n.t("missing_key") == "missing_key"
    assert i18n.t("why_new", "fr") == i18n.t("why_new", "en")
    assert "rtl" in i18n.rtl_css()


def test_badge_and_routes_follow_the_language():
    c = {"novelty": {"label": "new", "closest": [{"title": "P", "url": "https://arxiv.org/abs/1"}]}}
    assert "جديدة" in ui.novelty_badge_html(c, "ar") and "أقرب بحث" in ui.novelty_badge_html(c, "ar")
    assert "Closest paper" in ui.novelty_badge_html(c)
    assert "طرق التنفيذ" in ui.routes_html([{"name": "r", "approach": "a"}], "ar")


def test_score_chips_use_plain_words():
    assert ui.AXIS_LABELS["rigor"] == "how solid"
    import novelty_swarm as ns
    assert "TRIZ" not in ns.SKILLS["contradiction"].label and "Pareto" not in ns.SKILLS["stakeholder_pareto"].label


@pytest.fixture
def user(tmp_path, monkeypatch):
    import db as _db
    import novelty_swarm
    monkeypatch.setattr(novelty_swarm, "_resolve_client", lambda c: None if c is novelty_swarm._AUTOLOAD else c)
    orig = (_db._DB_PATH, _db._DB_DIR)
    _db._DB_PATH, _db._DB_DIR = str(tmp_path / "t.db"), str(tmp_path)
    _db._conn_local = threading.local()
    try:
        _db.init_db()
        _db.migrate_db()
        yield _db.register_user("phase4_user", "a-long-test-password")
    finally:
        _db._DB_PATH, _db._DB_DIR = orig
        _db._conn_local = threading.local()


def _app(uid):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(APP, default_timeout=240)
    at.session_state["logged_in"] = True
    at.session_state["user_id"] = uid
    at.session_state["username"] = "phase4_user"
    return at


def _topic_boxes(at):
    return [w for w in list(at.text_input) + list(at.text_area) if "topic" in str(w.label).lower()]


def test_guided_mode_has_one_topic_box_and_power_mode_adds_the_pipeline(user):
    at = _app(user).run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.radio(key=i18n.MODE_KEY).value == "guided"
    assert len(_topic_boxes(at)) == 1
    at.radio(key=i18n.MODE_KEY).set_value("power").run()
    assert not at.exception
    assert any(str(w.label) == "Research topic" for w in at.text_area)


def test_arabic_switch_translates_the_first_card(user):
    at = _app(user).run()
    at.selectbox(key=i18n.LANG_KEY).set_value("ar").run()
    assert not at.exception, [e.value for e in at.exception]
    text = " ".join(str(m.value) for m in at.markdown)
    assert "عن أي موضوع تريد أفكارًا جديدة" in text and "direction: rtl" in text
    assert at.button(key="_ob_go_btn").label.startswith("✨ ولّد أفكارًا")
