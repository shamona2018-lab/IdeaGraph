"""Round 10, builder F: where the page lands, one topic for the whole page,
the workspace of a swarm run, saved results, Arabic sidebar, presets."""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import i18n  # noqa: E402

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
APP = (ROOT / "app.py").read_text(encoding="utf-8")
HEAD = f"import sys\nsys.path.insert(0, {str(ROOT)!r})\nimport streamlit as st\n"

GAP = {"statement": "Little is known about X in Y.", "sources": [{"title": "Paper", "year": 2024,
                                                                  "url": "https://doi.org/10.1/x"}]}


def _res(topic, **kw):
    return dict({"topic": topic, "searched_as": "", "gaps": [GAP], "titles": [], "papers": [{"title": "Paper"}],
                 "title_source": "", "reason": ""}, **kw)


def _jumps(at):
    return [b for b in (getattr(e.proto, "body", "") for e in at.get("html")) if "ig-jump-" in b]


@pytest.fixture
def real_st(monkeypatch):
    """Another test file may have left a stand-in for streamlit in these modules."""
    import auth_ui
    import streamlit
    monkeypatch.setattr(auth_ui, "st", streamlit)
    return auth_ui


# ── 1. the page moves to the gaps, once per event ────────────────────────────

FINDER = HEAD + '''
import gap_flow, gap_flow_ui as ui
topic = st.text_input("t", key="topic", value="first topic")
st.button("redraw", key="redraw")
if st.button("load", key="load"):
    ui.open_saved(st.session_state, st.session_state["saved"])
    st.rerun()
ui.render_gap_finder(st, topic, tool=object(), client=None)
'''


def test_the_page_moves_once_per_search_and_per_opened_result(monkeypatch):
    import gap_flow
    monkeypatch.setattr(gap_flow, "find_gaps_and_titles", lambda topic, **k: _res(topic))
    monkeypatch.setattr(gap_flow, "has_cached", lambda *a, **k: True)
    at = AppTest.from_string(FINDER, default_timeout=30)
    at.session_state["saved"] = dict(_res("first topic"), saved_on="2026-01-01")
    at.run()
    assert not at.exception
    assert len(_jumps(at)) == 1 and "close=false" in _jumps(at)[0]
    at.button(key="redraw").click().run()
    assert not _jumps(at)                                   # a redraw leaves the page alone
    at.text_input(key="topic").set_value("second topic").run()
    assert len(_jumps(at)) == 1 and '"second topic"' in _jumps(at)[0]
    at.text_input(key="topic").set_value("first topic").run()
    at.button(key="load").click().run()
    assert len(_jumps(at)) == 1 and "close=true" in _jumps(at)[0]   # Load also closes a phone's sidebar


def test_a_search_that_is_cut_short_does_not_move_the_page_again(monkeypatch):
    import gap_flow

    def boom(*a, **k):
        raise RuntimeError("cut")
    monkeypatch.setattr(gap_flow, "find_gaps_and_titles", boom)
    monkeypatch.setattr(gap_flow, "has_cached", lambda *a, **k: True)
    at = AppTest.from_string(FINDER, default_timeout=30).run()
    assert len(_jumps(at)) == 1
    at.button(key="redraw").click().run()
    assert not _jumps(at)


def test_jump_script_holds_no_markup_from_the_topic():
    import page_jump
    s = page_jump.script(3, '</script><img src=x onerror="alert(1)">')
    assert s.count("</script>") == 1 and "<img" not in s


# ── 2. one topic for everything under the gaps ───────────────────────────────

def test_topic_shown_is_the_one_of_the_result():
    import gap_flow_ui as ui
    assert ui.shown_topic({}, "first", _res("second")) == "second"
    assert ui.shown_topic({ui._OVERRIDE: ("first", "second")}, "first", None) == "second"
    assert ui.shown_topic({ui._OVERRIDE: ("other", "second")}, "first", None) == "first"
    # The English term of an Arabic topic is the same topic, not a second one.
    ss = {ui._ENGLISH_OF: ("أمراض النخيل", "date palm diseases")}
    assert ui.ideas_topic(ss, "date palm diseases") == "أمراض النخيل"
    assert ui.ideas_topic(ss, "bees") == "bees"
    a = APP.index("_gap_res = _gfui.render_gap_finder")
    assert "_gfui.shown_topic(" in APP[a:a + 700] and 'st, {"topic": _home_topic}' in APP


CHECK = HEAD + '''
import gap_flow_ui as ui
ui.render_gap_check(st, field=st.session_state["field"])
'''


def test_gap_check_field_follows_the_topic_until_edited():
    at = AppTest.from_string(CHECK, default_timeout=30)
    at.session_state["field"] = "first"
    at.run()
    assert at.text_input(key="_gapcheck_field").value == "first"
    at.session_state["field"] = "second"
    at.run()
    assert at.text_input(key="_gapcheck_field").value == "second"
    at.text_input(key="_gapcheck_field").set_value("my field").run()
    at.session_state["field"] = "third"
    at.run()
    assert at.text_input(key="_gapcheck_field").value == "my field"


def test_ideas_of_another_topic_are_not_shown():
    import novelty_swarm_ui as ui
    ss = {"_swarm_result": {"topic": "First  Topic"}, ui._RESULT_SEED: "first topic"}
    assert ui.result_is_for(ss, "first topic") and not ui.result_is_for(ss, "second")
    # The user wrote another topic in the swarm's own box: still this page's ideas.
    ss = {"_swarm_result": {"topic": "bees"}, ui._RESULT_SEED: "first topic"}
    assert ui.result_is_for(ss, "first topic")
    assert not ui.result_is_for({}, "x")


# ── 3. the workspace and report of a swarm run ───────────────────────────────

def test_swarm_mark_leaves_the_topic_and_comes_back_in_the_saved_name():
    import novelty_swarm_ui as ui
    run = {"topic": "[swarm demo] bees", "mode": "novelty_swarm"}
    assert ui.plain_run(run) and run["topic"] == "bees" and run["demo"] is True
    assert ui.plain_run(run) and run["demo"] is True        # a second look changes nothing
    assert ui.saved_name(run) == "[swarm demo] bees"
    assert ui.saved_name({"topic": "bees", "mode": "novelty_swarm"}) == "[swarm] bees"
    other = {"topic": "bees", "mode": "v2_scientist"}
    assert not ui.plain_run(other) and ui.saved_name(other) == "bees"


def _report(results):
    docx = pytest.importorskip("docx")
    import report_exporter
    return "\n".join(p.text for p in docx.Document(io.BytesIO(report_exporter.generate_report(results))).paragraphs)


def test_report_leaves_out_numbers_the_run_never_had():
    text = _report({"topic": "[swarm demo] bees", "mode": "novelty_swarm", "coverage": 0.0,
                    "ideas": [{"title": "One"}, {"title": "Two", "quality_score": .5}],
                    "stats": {"elapsed_seconds": 6.2, "estimated_cost_usd": 0}})
    assert "Topic: bees" in text and "[swarm" not in text and "demo run" in text
    assert "?" not in text.split("Research Ideas")[0] and "0.000" not in text and "coverage" not in text
    assert "took 6 seconds" in text and "(q=0.500)" in text


def test_report_of_a_full_run_keeps_its_numbers():
    text = _report({"topic": "bees", "coverage": .5, "ideas": [{"title": "One", "quality_score": .5}],
                    "stats": {"iterations": 4, "ideas_attempted": 9, "elapsed_seconds": 60, "quality_mean": .4,
                              "quality_max": .5}})
    for bit in ("50.0% coverage", "ran 4 iterations", "attempted 9 ideas", "took 60 seconds",
                "Mean quality: 0.400", "Max quality: 0.500"):
        assert bit in text


def test_tabs_of_a_swarm_run_start_with_ideas_and_keep_their_bodies():
    a = APP.index("    _drawn = [")
    block = APP[a:APP.index("    tab_offset = 1 if is_v2", a)]
    names = ["Analytics", "Archive", "Ideas", "Log"]
    for swarm, first, key in ((True, "Ideas", "_result_tabs_swarm"), (False, "Analytics", "_result_tabs")):
        seen = {}

        def make_tabs(labels, key, data, size, shown, hide=None):
            seen.update(labels=labels, key=key, hide=hide)
            return [f"tab:{x}" for x in labels]
        import ui_flags
        ns = dict(tab_names=names, is_swarm=swarm, make_tabs=make_tabs, results={}, ideas=[],
                  _ui_lang="en", _tab_label=lambda n, lang: n, ui_flags=ui_flags)
        exec("if True:\n" + block, ns)
        assert seen["labels"][0] == first and seen["key"] == key
        assert ns["tabs"] == [f"tab:{x}" for x in names]
        assert seen["hide"] == {"Analytics", "Archive", "Log"}      # trial: only Ideas of these stays


# ── 4. a run saved after the sidebar was drawn ───────────────────────────────

SIDE = HEAD + '''
import auth_ui, db
st.session_state["user_id"] = 1
st.session_state["_ui_lang"] = st.session_state.get("L", "en")
places = auth_ui.show_saved_results_sidebar()
if st.button("save", key="save"):
    st.session_state["rows"].insert(0, dict(id=7, topic="[gaps] bees <b>", coverage=0, ideas_count=0,
                                            created_at="2026-01-01 10:00:00"))
    auth_ui.refresh_saved_results(places)
    auth_ui.refresh_saved_results(places)
'''


def test_a_new_run_shows_in_the_list_at_once(real_st, monkeypatch):
    import streamlit
    monkeypatch.setattr(real_st.db, "get_user_results", lambda uid: list(streamlit.session_state["rows"]))
    monkeypatch.setattr(real_st.db, "load_result", lambda rid, uid: dict(_res("bees"), mode="gap_finder"))
    at = AppTest.from_string(SIDE, default_timeout=30)
    at.session_state["rows"] = []
    at.run()
    text = " ".join(m.value for m in at.markdown)
    assert "No saved results yet" in text and ">0</span>" in text
    at.button(key="save").click().run()
    assert not at.exception
    text = " ".join(m.value for m in at.markdown)
    assert ">1</span>" in text and "No saved results yet" not in text and "bees &lt;b&gt;" in text
    at.button(key="load_7").click().run()                   # the card works although it was drawn late
    assert at.session_state["_gapflow_result"]["loaded"] is True


# ── 5. Arabic ────────────────────────────────────────────────────────────────

def test_arabic_sidebar_and_home_tabs(real_st, monkeypatch):
    rows = [dict(id=i, topic=t, coverage=.0, ideas_count=3, created_at="2026-01-01 10:00:00")
            for i, t in enumerate(["[gaps] bees", "[swarm demo] bees"] + ["x"] * 12)]
    monkeypatch.setattr(real_st.db, "get_user_results", lambda uid: rows)
    at = AppTest.from_string(SIDE, default_timeout=30)
    at.session_state["L"] = "ar"
    at.session_state["rows"] = rows
    at.run()
    assert not at.exception
    text = " ".join(m.value for m in at.markdown) + " ".join(b.label for b in at.button)
    for word in ("نتائجي", "بحث عن فجوات", "3 أفكار", "تجريبي", "افتح", "عرض المزيد"):
        assert word in text
    assert "[swarm" not in text and "My results" not in text and "Load" not in text
    a = APP.index("_hub_names = (")
    names = [x.split('"')[0] for x in APP[a:APP.index(")", a)].split('"')[1::2]]
    assert len(names) == 12 and all(i18n.tr(n, "ar") != n for n in names)


def test_new_strings_have_both_languages():
    import re
    used = set(re.findall(r'_i18n\.t\("([a-z_0-9]+)"', APP))
    missing = [k for k in used if k not in i18n.STRINGS or not all(i18n.STRINGS[k].get(L) for L in ("en", "ar"))]
    assert not missing
    import gap_flow_ui as ui
    assert "My Results" not in json.dumps(ui.TEXT["ar"], ensure_ascii=False)
    assert set(re.findall(r"{(\w+)}", i18n.STRINGS["res_match"]["en"])) == \
        set(re.findall(r"{(\w+)}", i18n.STRINGS["res_match"]["ar"]))


# ── 6. the stand-in model does not echo the prompt ───────────────────────────

def test_stub_topic_leaves_out_the_language_and_quality_notes():
    from novelty_swarm import language_note, quality_note
    from tools.stub_llm import _topic_of
    line = "Topic: نخيل" + quality_note(True) + language_note("Arabic")
    assert _topic_of(line) == "نخيل"
    assert _topic_of("Topic: bees" + language_note("Arabic") + "\nmore") == "bees"


# ── 7. cards and presets ─────────────────────────────────────────────────────

def test_effort_is_in_the_page_language_and_the_cards_leave_room():
    import novelty_swarm_ui as ui
    assert ui.effort_text("low", "ar") == "جهد منخفض" and ui.effort_text("High") == "high effort"
    html = ui.routes_html([{"name": "a", "approach": "b", "effort": "low"}], "ar")
    assert "low" not in html and "margin-bottom:16px" in html


def test_a_preset_never_replaces_a_typed_topic():
    import novelty_swarm_ui as ui
    d = "default topic"
    assert ui.preset_may_fill_topic({}, d) and ui.preset_may_fill_topic({"_topic_now": d}, d)
    assert not ui.preset_may_fill_topic({"_topic_now": "bees"}, d)
    assert not ui.preset_may_fill_topic({"_topic_now": d, "_ob_topic": "bees"}, d)
    assert ui.preset_may_fill_topic({"_topic_now": "p1", "_topic_of_preset": "p1"}, d)   # the last preset's own
    assert "preset_may_fill_topic(st.session_state" in APP


# ── 8. what the AI model is given ────────────────────────────────────────────

def test_notice_says_a_topic_in_another_script_goes_to_the_model_too():
    import gap_flow_ui as ui
    ar = "أمراض نخيل التمر النادرة"
    both = ui._sent_model(_res(ar, searched_as="date palm diseases", title_source="model"), "en")
    assert "into English" in both and "titles" in both
    only = ui._sent_model(_res(ar, searched_as="date palm diseases"), "en")
    assert "into English" in only and "titles" not in only
    assert "بالإنجليزية" in ui._sent_model(_res(ar, searched_as="date palm diseases"), "ar")
    assert "English" not in ui._sent_model(_res("bees", title_source="model"), "en")
    assert ui._sent_model(_res("bees"), "en") == ""
    # A built-in example has a stored phrase: no model saw it.
    stored = next(iter(i18n.SEARCH_PHRASES))
    assert ui._sent_model(_res(stored, searched_as=i18n.SEARCH_PHRASES[stored]), "en") == ""
