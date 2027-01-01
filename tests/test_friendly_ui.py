"""Friendly interface (friendly_ui.py, friendly_label.py): the switch, the
label rules and the three screens. The old interface keeps its own tests."""
import os
from pathlib import Path

import pytest

import friendly_label as fl
import friendly_ui

ROOT = Path(__file__).resolve().parent.parent


# ── label rules ──────────────────────────────────────────────────────────────

def _title(**kw):
    t = {"title": "Drone checks of satellite smoke alerts", "label": "near", "live_search": True,
         "why": "Closest paper: “Sensor IoT for wildfire detection”.",
         "closest": {"title": "Sensor IoT for wildfire detection", "year": 2021}, "closest_similarity": 0.734}
    t.update(kw)
    return t


def test_known_is_taken_with_the_checks_words():
    s = fl.stamp(_title(label="known", why="Almost the same title: “Drone checks”."))
    assert s["label"] == fl.TAKEN
    assert s["reason"] == "Almost the same title: “Drone checks”."
    assert s["next"]


@pytest.mark.parametrize("lab", ["near", "adjacent", "new"])
def test_todays_check_never_says_new(lab):
    s = fl.stamp(_title(label=lab))
    assert s["label"] == fl.CANNOT
    assert fl.FULL_CHECK_MISSING in s["reason"]
    assert s["next"], "Cannot tell always gives one thing to do next"


def test_numbers_are_not_rounded_and_missing_ones_say_not_measured():
    s = fl.stamp(_title())
    assert any("0.734" in line for line in s["slip"])
    assert "Planted papers missed: not measured yet" in s["slip"]
    assert "Chance that it is taken anyway: not measured yet" in s["slip"]


def test_failed_search_is_could_not_search_never_nothing_found():
    s = fl.stamp(_title(label="unchecked", live_search=False, why="", closest={}))
    assert s["label"] == fl.CANNOT
    assert "could not search" in s["reason"]
    assert any("could not search" in line for line in s["slip"])
    assert not any("nothing found" in line.lower() for line in s["slip"] + [s["reason"]])


def test_new_from_the_novelty_check_shows_its_numbers_on_the_card():
    f = {"label": "New", "grade": "clearly new", "chance": 0.04, "chance_high": 0.09, "ctrl_missed": 3,
         "ctrl_scored": 64, "papers_read": 212, "sizes": {"openalex": 150, "arxiv": 40, "crossref": 22},
         "parent": {"title": "Image Classification for Wildfire Detection", "year": 2026}, "date": "2027-01-01",
         "text": "New: clearly new. Label date: 2027-01-01.\nNot found in 3 routes and a second database."}
    s = fl.stamp({"title": "x", "novelty_check": f})
    assert s["label"] == fl.NEW
    card = dict(s["card"])
    assert card["How new"] == "clearly new"
    assert card["Chance it is taken anyway"] == "4% (highest 9%)"
    assert card["Test of the check"] == "Missed 3 of 64 planted papers"
    assert s["slip"] == ["New: clearly new. Label date: 2027-01-01.", "Not found in 3 routes and a second database."]
    assert "212 papers" in s["scope"] and "English" in s["scope"] and "2027-01-01" in s["scope"]


def test_new_without_a_number_says_not_measured_yet():
    s = fl.stamp({"title": "x", "novelty_check": {"label": "New", "text": "New: grade not found."}})
    card = dict(s["card"])
    assert card["Test of the check"] == "Missed not measured yet of not measured yet planted papers"
    assert "not measured yet" in card["Chance it is taken anyway"]


def test_scope_line_names_parent_papers_lists_language_and_date():
    gap = {"sources": [{"title": "A survey", "year": 2024}]}
    papers = [{"title": "a", "source": "openalex"}, {"title": "b", "source": "arxiv"}, {"title": "c", "source": "arxiv"}]
    line = fl.scope_line(gap, papers, "2027-01-01")
    assert line == "Parent paper: A survey, 2024 · Read 3 papers in 2 lists · English only · Checked 2027-01-01"


def test_stamp_html_always_prints_the_word():
    for label in (fl.NEW, fl.TAKEN, fl.CANNOT):
        assert label.upper() in friendly_ui.stamp_html(label)
    assert friendly_ui.stamp_html("") == ""


# ── switch ───────────────────────────────────────────────────────────────────

class _St:
    def __init__(self, q=None):
        self.query_params = q or {}
        self.session_state = {}


def test_switch_default_env_and_address(monkeypatch):
    monkeypatch.delenv("IDEAGRAPH_UI", raising=False)
    assert friendly_ui.is_on(_St()) is True
    monkeypatch.setenv("IDEAGRAPH_UI", "classic")
    assert friendly_ui.is_on(_St()) is False
    assert friendly_ui.is_on(_St({"ui": "friendly"})) is True
    monkeypatch.setenv("IDEAGRAPH_UI", "friendly")
    st = _St({"ui": "classic"})
    assert friendly_ui.is_on(st) is False
    st.query_params = {}
    assert friendly_ui.is_on(st) is False, "the choice stays for the tab"


# ── screens (Streamlit's test runner) ────────────────────────────────────────

def _app(monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("IDEAGRAPH_UI", "friendly")
    monkeypatch.chdir(ROOT)
    return AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)


def test_signed_out_ask_screen_has_one_box_and_three_examples(monkeypatch):
    at = _app(monkeypatch)
    at.run()
    assert not at.exception
    assert [t.value for t in at.title] == ["What do you want to research?"]
    assert len(at.text_input) == 1 and at.text_input[0].label == "Your topic"
    labels = [b.label for b in at.button]
    for ex in friendly_ui.EXAMPLES:
        assert ex in labels
    assert not at.selectbox and not at.slider and not at.radio and not at.checkbox, "no setting before the first idea"


def test_signed_in_screens_open_without_error(monkeypatch):
    at = _app(monkeypatch)
    at.session_state["logged_in"] = True
    at.session_state["user_id"] = 987654
    at.session_state["username"] = "tester"
    at.run()
    assert not at.exception
    assert [t.value for t in at.title] == ["What do you want to research?"]
    assert not at.sidebar.button and not at.sidebar.selectbox, "no sidebar on the path"
    for route, head in (("mine", "My ideas"), ("lab", "Lab")):
        at.session_state[friendly_ui.ROUTE] = route
        at.run()
        assert not at.exception
        assert head in [t.value for t in at.title]


def test_classic_stays_reachable(monkeypatch):
    at = _app(monkeypatch)
    at.query_params["ui"] = "classic"
    at.run()
    assert not at.exception
    assert "What do you want to research?" not in [t.value for t in at.title]


# ── REMOVE step: hidden, not deleted ─────────────────────────────────────────

def test_lab_hide_is_on_by_default_and_env_brings_back(monkeypatch):
    import lab_hide
    monkeypatch.delenv("IDEAGRAPH_SHOW_HIDDEN", raising=False)
    assert lab_hide.on()
    monkeypatch.setenv("IDEAGRAPH_SHOW_HIDDEN", "1")
    assert not lab_hide.on()


def test_hidden_tab_never_opens():
    from open_tabs import HIDDEN_TAB, open_tab
    assert list(open_tab(HIDDEN_TAB)) == []


def test_lab_hide_tabs_keeps_positions(monkeypatch):
    import lab_hide
    from open_tabs import HIDDEN_TAB
    made = {}
    mk = lambda labels, key, shown=None, **kw: made.setdefault("l", list(labels)) and [f"T:{x}" for x in labels]
    monkeypatch.delenv("IDEAGRAPH_SHOW_HIDDEN", raising=False)
    out = lab_hide.tabs(mk, ["A", "Trends", "B", "Community"], key="k", hidden=lab_hide.RESULT_TABS_HIDDEN)
    assert made["l"] == ["A", "B"]
    assert out == ["T:A", HIDDEN_TAB, "T:B", HIDDEN_TAB]
    made.clear(); monkeypatch.setenv("IDEAGRAPH_SHOW_HIDDEN", "1")
    assert lab_hide.tabs(mk, ["A", "Trends"], key="k", hidden=lab_hide.RESULT_TABS_HIDDEN) == ["T:A", "T:Trends"]


def test_hub_keeps_three_research_tools():
    import lab_hide
    kept = {"🎯 Blind Review", "🤝 Collaborators", "🧠 Mentor"}
    assert not (kept & lab_hide.HUB_TABS_HIDDEN)
    assert len(lab_hide.HUB_TABS_HIDDEN) == 9
