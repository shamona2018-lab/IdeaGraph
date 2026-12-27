"""Round ten, builder D: Arabic topics find gaps, a language choice before
sign-in, presets that apply, a quieter Guided mode, readable captions."""
from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import gap_flow
import gap_flow_ui as gui
import i18n
import landing
import novelty_swarm_ui as ui
import speed_optimizer

ROOT = Path(__file__).resolve().parent.parent
AR_TOPIC = "النوم والتحصيل الأكاديمي"


def _paper(title, abstract, doi):
    return {"title": title, "abstract": abstract, "abstract_long": abstract, "year": 2024, "doi": doi,
            "url": f"https://doi.org/{doi}", "source": "openalex", "via": "live"}


class _Tool:
    def __init__(self, papers):
        self.papers, self.queries = papers, []

    def search(self, q, **kw):
        self.queries.append(q)
        return list(self.papers)


class _Model:
    is_configured, provider_name, base_url = True, "fake", ""

    def __init__(self, reply, model="m"):
        self.reply, self.model, self.systems = reply, model, []

    def call(self, system, user, **kw):
        self.systems.append(system)
        text = self.reply if system == gap_flow._PHRASE_SYSTEM else "{}"
        return SimpleNamespace(success=True, text=text)


SLEEP = [_paper("Sleep and academic performance in students",
                "We surveyed four hundred students on sleep. The effect of sleep timing on academic performance "
                "in rural students remains unclear.", "10.1/s")]


@pytest.fixture(autouse=True)
def _clean():
    gap_flow._RESULTS.clear()
    gap_flow._INFLIGHT.clear()
    gui._RUNS.clear()
    yield
    gap_flow._RESULTS.clear()


@pytest.fixture
def user(tmp_path):
    import db as _db
    orig = (_db._DB_PATH, _db._DB_DIR)
    _db._DB_PATH, _db._DB_DIR = str(tmp_path / "t.db"), str(tmp_path)
    _db._conn_local = threading.local()
    _db.init_db()
    yield _db.register_user("round10d_user", "correct-horse-9")
    _db._DB_PATH, _db._DB_DIR = orig
    _db._conn_local = threading.local()


# ── 1. Arabic topics ─────────────────────────────────────────────────────────

def test_every_built_in_arabic_starter_has_an_english_search_phrase():
    starters = [t for _, t in ui.EXAMPLE_TOPICS_AR] + list(landing.STARTER_TOPICS_AR)
    for s in starters:
        phrase = i18n.SEARCH_PHRASES[s]
        assert gap_flow.valid_phrase(phrase) == phrase
        assert gap_flow.english_phrase(s) == phrase       # no model needed


def test_a_starter_topic_finds_gaps_without_a_model():
    fire = [_paper("Early wildfire detection from satellite images",
                   "We trained a detector on satellite images. Early wildfire detection from satellite images under "
                   "heavy smoke remains unclear and needs further research.", "10.1/f")]
    tool = _Tool(fire)
    res = gap_flow.find_gaps_and_titles(ui.EXAMPLE_TOPICS_AR[1][1], tool=tool)
    assert res["gaps"] and res["searched_as"] == "early wildfire detection from satellite images"
    assert all(q.isascii() for q in tool.queries)


def test_the_model_gives_the_phrase_once_and_the_result_is_kept_for_the_arabic_topic():
    tool, model = _Tool(SLEEP), _Model("sleep and academic performance")
    res = gap_flow.find_gaps_and_titles(AR_TOPIC, tool=tool, client=model, use_cache=True)
    assert res["searched_as"] == "sleep and academic performance" and res["gaps"] and res["topic"] == AR_TOPIC
    again = gap_flow.find_gaps_and_titles(AR_TOPIC, tool=tool, client=model, use_cache=True)
    assert again["from_cache"] and model.systems.count(gap_flow._PHRASE_SYSTEM) == 1
    # another Arabic topic never gets this answer
    assert not gap_flow.has_cached("تلوث الهواء والربو", model)


@pytest.mark.parametrize("reply", ["", "النوم والتحصيل", "I'm sorry, I cannot help with that.", "line one\nline two",
                                   "Here is the phrase: sleep", "x" * 200, "<b>sleep</b>", "sleep; drop table",
                                   "one two three four five six seven eight nine ten eleven"])
def test_a_reply_that_is_not_a_clean_phrase_is_refused(reply):
    assert gap_flow.valid_phrase(reply) == ""
    tool = _Tool(SLEEP)
    res = gap_flow.find_gaps_and_titles(AR_TOPIC, tool=tool, client=_Model(reply), use_cache=True)
    assert res["reason"] == "other_script" and not tool.queries
    (_, ttl, _), = gap_flow._RESULTS.values()
    assert ttl == gap_flow.DEGRADED_TTL_S            # a failed phrase is asked again soon, not in 6 hours


def test_quotes_and_a_full_stop_around_the_phrase_are_dropped():
    assert gap_flow.valid_phrase('"Sleep and academic performance."') == "Sleep and academic performance"


def test_english_topics_do_not_call_the_model_for_a_phrase():
    model = _Model("something else")
    res = gap_flow.find_gaps_and_titles("sleep and academic performance", tool=_Tool(SLEEP), client=model)
    assert res["searched_as"] == "" and gap_flow._PHRASE_SYSTEM not in model.systems


_FINDER = """
import streamlit as st
import gap_flow_ui, tests.test_team_round10_D as T
st.session_state.setdefault("_ui_lang", "ar")
gap_flow_ui.render_gap_finder(st, T.AR_TOPIC, lang="ar", tool=T._Tool(T.SLEEP), client=None)
gap_flow_ui.render_gap_check(st, lang="ar", tool=T._Tool(T.SLEEP), field=T.AR_TOPIC)
"""


def test_without_a_model_the_screen_offers_a_box_for_the_english_term():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string(_FINDER, default_timeout=60).run()
    assert not at.exception, [e.value for e in at.exception]
    box = at.text_input(key="_gapflow_english_topic")
    assert box.label == "الموضوع بالإنجليزية"
    box.input("sleep and academic performance")
    next(b for b in at.button if b.label == gui.TEXT["ar"]["another_go"]).click().run()
    assert any("sleep timing" in str(m.value) for m in at.markdown)


# ── 7. an empty gap check ────────────────────────────────────────────────────

def test_an_empty_gap_check_says_so_and_stays_open():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string(_FINDER, default_timeout=60).run()

    def panel():
        return next(e for e in at.expander if e.label == gui.TEXT["ar"]["check_head"])
    assert not panel().proto.expanded
    at.button(key="_gapcheck_go").click().run()
    assert panel().proto.expanded and gui.TEXT["ar"]["check_empty"] in [w.value for w in at.warning]
    at.run()
    assert panel().proto.expanded
    at.text_area(key="_gapcheck_claim").input("لم يدرس أحد هذا الموضوع")
    at.button(key="_gapcheck_go").click().run()
    assert gui.TEXT["ar"]["check_english"] in [w.value for w in at.warning]


# ── 2. language before sign-in ───────────────────────────────────────────────

def test_landing_and_sign_up_have_the_language_switch(user):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=240).run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.button(key="_lang_flip").label == "العربية"   # one button names the other language (round 3)
    at.button(key="_lang_flip").click().run()
    text = " ".join(str(m.value) for m in at.markdown)
    assert "اعثر على فجوة حقيقية" in text and "direction: rtl" in text
    assert at.button(key="_landing_ex_0").label in i18n.SEARCH_PHRASES
    # an example now shows gaps with no account (field-best round 1); the
    # sign-up form is reached from the sign-in button
    next(b for b in at.button if b.label == i18n.t("l_signin", "ar")).click().run()
    assert at.session_state[i18n.LANG_KEY] == "ar"
    assert at.text_input(key="reg_username").label == "اسم المستخدم"
    captions = [c.value for c in at.caption]
    assert i18n.t("a_pass_hint", "ar") in captions            # shown before the first try
    at.text_input(key="reg_username").input("newcomer10")
    at.text_input(key="reg_password").input("short")
    next(b for b in at.button if b.label == "إنشاء حساب").click().run()
    assert "كلمة المرور يجب ألا تقل عن 12 خانة." in [w.value for w in at.warning]


def test_every_form_message_has_arabic():
    from production_optimization import validate_password, validate_username
    from stripe_integration import format_tier_comparison
    msgs = [validate_password(p)[1] for p in ("a", "x" * 300, "1" * 13, "x" * 13, "123456789012")]
    msgs += [validate_username(u)[1] for u in ("a", "x" * 40, "a b c d")]
    for tier in format_tier_comparison().values():
        msgs += [tier["name"], tier["cta"], *tier["features"]]
    for m in msgs:
        assert i18n.tr(m, "ar") != m and i18n.tr(m, "en") == m, m


def test_progress_headlines_and_label_notes_have_arabic():
    import idea_cards
    for t in [s[2] for s in ui._STAGES] + [v["note"] for v in idea_cards.LABEL_STYLE.values()]:
        assert i18n.tr(t, "ar") != t, t


@pytest.mark.parametrize("single,shown", [("0", False), ("1", True)])
def test_remember_me_shows_only_where_it_works(monkeypatch, tmp_path, single, shown):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("IDEAGRAPH_SINGLE_USER", single)
    at = AppTest.from_string("import auth_ui\nauth_ui.show_auth_page()\n", default_timeout=60).run()
    assert not at.exception, [e.value for e in at.exception]
    assert any(c.key == "remember_me" for c in at.checkbox) is shown


# ── 3. Arabic numbers ────────────────────────────────────────────────────────

@pytest.mark.parametrize("n,want", [(1, "بحث واحد"), (2, "بحثين"), (3, "3 أبحاث"), (10, "10 أبحاث"),
                                    (11, "11 بحثاً"), (27, "27 بحثاً"), (100, "100 بحث"), (103, "103 أبحاث")])
def test_arabic_noun_after_a_number(n, want):
    assert i18n.ar_count(n, "bahth") == want
    assert gui._count("ar", n) == want


def test_no_arabic_gap_text_puts_a_fixed_plural_after_a_number():
    import re
    for k, v in gui.TEXT["ar"].items():
        assert not re.search(r"\{n\} (?:أبحاث|أوراق|سنوات|فجوات|بحثاً|ورقة)", v), k
        if "{" in v and "{n}" not in v:
            gui._tx("ar", k, **{f: 5 if f == "n" else "x" for f in
                                ("n", "topic", "i", "year", "q", "g", "f", "p", "lic", "link", "words", "title",
                                 "reasons", "pairs", "why", "model", "date")})


# ── 4, 5, 6. presets, Guided mode, home ──────────────────────────────────────

def _app(uid):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=240)
    at.session_state["logged_in"] = True
    at.session_state["user_id"] = uid
    at.session_state["username"] = "round10d_user"
    return at.run()


def test_a_preset_really_sets_the_run_and_survives_a_mode_change(user):
    speed_optimizer.save_preset(user, speed_optimizer.Preset(
        name="mine", topic="graph learning", budget_usd=0.6, iterations=12, debate_enabled=True, creativity=0.3,
        time_weeks=24, risk="high", domain="bio", enable_fmea=False))
    at = _app(user)
    assert not at.exception, [e.value for e in at.exception]
    assert at.slider(key="run_budget").value == 2.0 and at.slider(key="run_iterations").value == 20
    at.selectbox(key="preset_choice").set_value("📊 Quick Empirical Survey").run()
    assert at.slider(key="run_budget").value == pytest.approx(0.3)
    assert at.slider(key="run_iterations").value == 10 and at.select_slider(key="knob_risk").value == "low"
    at.selectbox(key="preset_choice").set_value("mine").run()
    got = {k: at.session_state[k] for k in ui.PIPE_DEFAULTS}
    assert got == {"run_budget": 0.6, "run_iterations": 12, "run_debate": True, "knob_creativity": 0.3,
                   "knob_time": 24, "knob_risk": "high", "knob_domain": "bio", "knob_repro": True,
                   "knob_fmea": False, "knob_adv": False}
    at.slider(key="run_iterations").set_value(15).run()          # the user's own change is not undone
    at.radio(key=i18n.MODE_KEY).set_value("power").run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.slider(key="run_iterations").value == 15 and at.slider(key="run_budget").value == pytest.approx(0.6)
    assert not [w.value for w in at.warning if "default value" in str(w.value)]


def test_preset_values_stay_inside_what_the_widgets_accept():
    p = speed_optimizer.Preset(name="x", topic="t", budget_usd=99, iterations=900, creativity=7, time_weeks=30,
                               risk="wild", domain="law")
    v = ui.preset_widget_values(p)
    assert (v["run_budget"], v["run_iterations"], v["knob_creativity"]) == (10.0, 50, 1.0)
    assert v["knob_time"] == 24 and v["knob_risk"] == "medium" and v["knob_domain"] == "auto"


def test_guided_mode_folds_the_pipeline_and_the_mode_survives_a_language_change(user):
    at = _app(user)
    box = next(e for e in at.sidebar.expander if e.label == "⚙️ Full pipeline settings")
    assert not box.proto.expanded
    assert any(s.key == "run_budget" for s in box.slider)
    run = next(b for b in box.button if b.label == "Run Automated Scientist")
    assert run.proto.type == "secondary"
    at.radio(key=i18n.MODE_KEY).set_value("power").run()
    assert not any(e.label == "⚙️ Full pipeline settings" for e in at.sidebar.expander)
    assert next(b for b in at.button if b.label == "Run Automated Scientist").proto.type == "primary"
    at.selectbox(key=i18n.LANG_KEY).set_value("ar").run()
    assert at.radio(key=i18n.MODE_KEY).value == "power" and at.session_state[i18n.MODE_KEY] == "power"


def test_a_new_user_sees_the_hub_tabs_only_on_request(user, monkeypatch):
    at = _app(user)
    assert not any("Daily Pick" in t.label for t in at.tabs)
    assert not [t for t in at.toggle if t.key == "_hub_extras"]      # trial row 15: hidden by default
    monkeypatch.setenv("IDEAGRAPH_SHOW_ALL", "1")
    at = _app(user)
    assert not any("Daily Pick" in t.label for t in at.tabs)
    at.toggle(key="_hub_extras").set_value(True).run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("Daily Pick" in t.label for t in at.tabs)


# ── 8. captions ──────────────────────────────────────────────────────────────

def test_caption_colour_is_readable():
    css = (ROOT / "app.py").read_text(encoding="utf-8")
    rule = css.split('[data-testid="stCaptionContainer"], .stCaption, small {')[1].split("}")[0]
    assert "#475569" in rule and "opacity: 1 !important" in rule

    def lum(h):
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    for bg in ("#ffffff", "#e0f2fe"):
        assert (lum(bg) + 0.05) / (lum("#475569") + 0.05) >= 4.5
    assert "#7f8c8d; font-size: 13px" not in (ROOT / "landing.py").read_text(encoding="utf-8")
