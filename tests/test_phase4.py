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
    assert "في أي موضوع تبحث عن فجوات وأفكار جديدة" in text and "direction: rtl" in text
    assert at.button(key="_ob_go_btn").label.startswith("🔎 ابحث عن فجوات وأفكار")


def test_language_note():
    import novelty_swarm as ns
    assert ns.language_note("") == "" and ns.language_note("English") == ""
    assert "in Arabic" in ns.language_note("Arabic")


def test_swarm_asks_agents_to_write_in_the_chosen_language():
    import novelty_swarm as ns
    demo = ui.demo_client()
    prompts = []

    class Rec:
        def __getattr__(self, name):
            return getattr(demo, name)

        def call(self, system, user, **kw):
            prompts.append(user)
            return demo.call(system=system, user=user, **kw)

    cfg = ui.config_for("quick")
    cfg.output_language = "Arabic"
    cfg.lit_tool = False
    res = ns.run_swarm("battery recycling", cfg, claude_client=Rec())
    assert res.candidates
    assert sum("in Arabic" in p for p in prompts) >= len(cfg.skills)
    assert all(c.idea.get("topic") == "battery recycling" for c in res.candidates if c.idea.get("topic"))


def test_results_page_in_arabic():
    import novelty_swarm
    from streamlit.testing.v1 import AppTest
    app = str(Path(__file__).resolve().parent / "_swarm_app.py")
    orig = novelty_swarm._resolve_client
    novelty_swarm._resolve_client = lambda c: None if c is novelty_swarm._AUTOLOAD else c
    try:
        at = AppTest.from_file(app, default_timeout=300)
        at.session_state[i18n.LANG_KEY] = "ar"
        at.run()
        at.radio(key="_swarm_preset").set_value("quick")
        at.button(key="_swarm_run").click()
        at.run()
    finally:
        novelty_swarm._resolve_client = orig
    assert not at.exception, [e.value for e in at.exception]
    text = " ".join(str(m.value) for m in at.markdown)
    assert "عدد الأفكار المرتبة" in text and "لماذا هي جديدة" in text and "اختبرها بتجربة" in text
    assert any(str(m.label) == "أفكار مرتبة" for m in at.metric)


def test_agent_panel_voices_carry_the_language():
    import novelty_agents as na
    demo = ui.demo_client()
    seen = []

    class Rec:
        def __getattr__(self, name):
            return getattr(demo, name)

        def call(self, system, user, **kw):
            seen.append(system)
            return demo.call(system=system, user=user, **kw)

    cfg = na.AgentsConfig(lit_tool=False, output_language="Arabic")
    res = na.run_novelty_agents("battery recycling", cfg, Rec())
    assert res.candidates
    assert seen and all("in Arabic" in s for s in seen)
    plain = na.run_novelty_agents("battery recycling", na.AgentsConfig(lit_tool=False), Rec())
    assert plain.candidates and "in Arabic" not in seen[-1]
