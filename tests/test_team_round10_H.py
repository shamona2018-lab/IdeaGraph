"""Round 10, team H: what a newcomer ran into (topic, saving, sign-in, Arabic workspace, honest wording)."""
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
APP = (ROOT / "app.py").read_text(encoding="utf-8")


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    import db

    def drop():
        w = getattr(db._conn_local, "wrapped", None)
        if w is not None:
            object.__getattribute__(w, "_conn").close()
            del db._conn_local.wrapped
    monkeypatch.setattr(db, "_DB_DIR", str(tmp_path))
    monkeypatch.setattr(db, "_DB_PATH", str(tmp_path / "t.db"))
    drop()
    db.init_db()
    db.migrate_db()
    yield db
    drop()


def test_no_topic_the_user_did_not_choose():
    assert '_DEFAULT_TOPIC = ""' in APP
    assert "large language model reasoning and planning" not in APP
    import i18n
    assert i18n.tr("Please enter a research topic.", "ar") != "Please enter a research topic."


def test_topic_of_a_loaded_run_has_no_swarm_mark():
    import novelty_swarm_ui as ui
    assert ui.run_topic({"topic": "[swarm] soil salinity"}) == "soil salinity"
    assert ui.run_topic({"topic": "soil salinity"}) == "soil salinity"
    src = (ROOT / "auth_ui.py").read_text(encoding="utf-8")
    assert 'st.session_state["_preset_topic"] = _run_topic' in src


def _swarm(demo=False):
    return {"topic": "soil", "demo": demo, "elapsed_s": 3, "candidates": [{"idea": {"title": "A"}}, {"idea": {"title": "B"}}]}


def test_real_ideas_are_saved_once_and_demo_ideas_are_not(tmp_db):
    import novelty_swarm_ui as ui
    uid = tmp_db.register_user("alice_h", "Passw0rd!x")
    d = _swarm()
    assert ui.keep_ideas({"user_id": uid}, d) == "saved"
    assert ui.keep_ideas({"user_id": uid}, d) == "saved"
    rows = tmp_db.get_user_results(uid)
    assert len(rows) == 1 and rows[0]["ideas_count"] == 2
    kept = tmp_db.load_result(rows[0]["id"], uid)
    assert kept["ideas"][0]["title"] == "A" and ui.plain_run(kept)
    assert ui.keep_ideas({"user_id": uid}, _swarm(demo=True)) == ""
    assert ui.keep_ideas({}, _swarm()) == ""
    assert len(tmp_db.get_user_results(uid)) == 1


def test_a_full_disk_is_said_and_tried_again(tmp_db, monkeypatch):
    import novelty_swarm_ui as ui
    uid = tmp_db.register_user("bob_h", "Passw0rd!x")
    real, d = tmp_db.save_result, _swarm()

    def full(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(tmp_db, "save_result", full)
    assert ui.keep_ideas({"user_id": uid}, d) == "failed"
    monkeypatch.setattr(tmp_db, "save_result", real)
    assert ui.keep_ideas({"user_id": uid}, d) == "saved"


class _State(dict):
    __getattr__ = dict.__getitem__
    __setattr__ = dict.__setitem__


@pytest.fixture()
def auth(tmp_db, tmp_path, monkeypatch):
    import auth_ui
    monkeypatch.setattr(auth_ui, "_REMEMBER_FILE", tmp_path / "remember.json")
    monkeypatch.setattr(auth_ui, "_SESSION_RECOVERY_FILE", tmp_path / "recovery.json")
    state = _State()
    monkeypatch.setattr(auth_ui, "st", SimpleNamespace(session_state=state))
    uid = tmp_db.register_user("carol_h", "Passw0rd!x")
    auth_ui._save_remember_token(uid, "carol_h")
    return auth_ui, state, uid


def test_reload_keeps_the_single_user_signed_in(auth, monkeypatch):
    auth_ui, state, uid = auth
    monkeypatch.setenv("IDEAGRAPH_SINGLE_USER", "1")
    auth_ui.start_session()
    assert state["logged_in"] and state["user_id"] == uid
    state["logged_in"] = False                       # signed out in this session
    auth_ui.start_session()
    assert not state["logged_in"]
    assert "auth_ui.start_session()" in APP


def test_shared_server_never_signs_a_visitor_in(auth, monkeypatch):
    auth_ui, state, _ = auth
    monkeypatch.setenv("IDEAGRAPH_SINGLE_USER", "0")
    auth_ui.start_session()
    assert not state["logged_in"] and state["user_id"] is None


def test_saved_sign_in_of_a_deleted_account_is_dropped(auth, monkeypatch):
    auth_ui, state, uid = auth
    monkeypatch.setenv("IDEAGRAPH_SINGLE_USER", "1")
    auth_ui._save_remember_token(uid + 99, "nobody")
    auth_ui.start_session()
    assert not state["logged_in"] and not auth_ui._REMEMBER_FILE.exists()


def test_language_stays_in_the_address():
    import i18n
    st = SimpleNamespace(session_state={}, query_params={"lang": "ar"})
    i18n.lang_in_address(st)
    assert st.session_state[i18n.LANG_KEY] == "ar"
    st.session_state[i18n.LANG_KEY] = "en"
    i18n.lang_in_address(st)
    assert "lang" not in st.query_params
    st.session_state[i18n.LANG_KEY] = "ar"
    i18n.lang_in_address(st)
    assert st.query_params["lang"] == "ar"
    bad = SimpleNamespace(session_state={}, query_params={"lang": "<script>"})
    i18n.lang_in_address(bad)
    assert bad.session_state == {}


def test_no_dead_links_on_the_landing_page():
    assert 'href="#"' not in (ROOT / "landing.py").read_text(encoding="utf-8")


@pytest.mark.parametrize("lang", ["en", "ar"])
def test_no_citing_paper_is_not_read_as_an_open_field(lang):
    import gap_flow_ui as ui
    import gap_report
    g = {"statement": "x", "status": "open", "later_checked": True, "citing_count": 0, "sources": []}
    line = ui.gap_status(g, lang)
    assert line.startswith("⚪")
    assert "nobody has built" not in line and "فلم يَبنِ" not in line
    assert ("too early" in line) if lang == "en" else ("من المبكر" in line)
    word = " ".join(r[0] if isinstance(r, tuple) else str(r) for _, runs in gap_report._gap_blocks(g, {}, lang) for r in runs)
    assert ("too early" in word) if lang == "en" else ("من المبكر" in word)
    some = ui.gap_status(dict(g, citing_count=7), lang)
    assert some.startswith("⚪") and "7" in some


def test_caveat_is_arabic_on_an_arabic_card():
    import gap_flow_ui as ui
    g = {"statement": "x", "caveat": "Stated by the authors as still open (2023). Later work may have filled it."}
    text = ui.gap_details(g, "ar")
    assert "2023" in text and not re.search(r"[A-Za-z]{3}", text)


def test_workspace_tabs_have_arabic_names():
    import workspace_ar as w
    names = set(re.findall(r'"([^"]+)"', "".join(re.findall(r"tab_names = \[(.*?)\]", APP))))
    assert len(names) == 25 and names <= set(w.TABS)
    assert len(set(w.TABS.values())) == len(w.TABS)     # the open tab is found by its label


def test_every_workspace_text_fills_the_same_values():
    import workspace_ar as w
    for en, ar in w.AR.items():
        n = len(re.findall(r"\{[^}]*\}", en))
        if n:
            args = [1.0] * n
            assert w.ws(en, "ar", *args) and w.ws(en, "en", *args)
        assert w.ws(en, "en", *([1.0] * n)) != "" and ar.strip()
    assert w.ws("not listed {}", "ar", 3) == "not listed 3"


def test_labels_wrapped_in_the_app_are_listed():
    import ast
    import workspace_ar as w
    used = {n.args[0].value for n in ast.walk(ast.parse(APP)) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_ws"
            and n.args and isinstance(n.args[0], ast.Constant)}
    assert len(used) > 400 and not used - set(w.AR)


def test_open_tab_survives_a_change_of_language(tmp_path):
    from streamlit.testing.v1 import AppTest

    def page():
        import streamlit as st
        from open_tabs import make_tabs, open_tab
        ar = st.session_state.get("ar")
        tabs = make_tabs(["Ideas", "Log"], key="t", shown=["الأفكار", "السجل"] if ar else None)
        for _ in open_tab(tabs[0]):
            st.write("first")
        for _ in open_tab(tabs[1]):
            st.write("second")
    at = AppTest.from_function(page)
    at.session_state["t"] = "Log"
    at.run()
    assert "second" in [m.value for m in at.markdown]
    at.session_state["ar"] = True
    at.run()
    assert at.session_state["t"] == "السجل" and "second" in [m.value for m in at.markdown]


def test_quick_filters_do_not_set_a_drawn_widget():
    i = APP.index('_chip_sets: Dict[str, Any] = {}')
    chips = APP[i:APP.index("# Fallback when idea_sorting", i)]
    assert not re.search(r'st\.session_state\["idea_(quality_filter|filter_novelty|sort_mode|search|filter_method)"\]\s*=', chips)


def test_radar_is_light_and_shows_scores_only():
    pytest.importorskip("plotly")
    import analytics
    assert analytics.build_idea_radar({"title": "x"}) is None        # it drew 0.5 for every missing score
    fig = analytics.build_idea_radar({"probe_scores": {"code": .8, "novelty": .4, "clarity": .6}}, "t", {"Code": "ش"}.get)
    assert len(fig.data[0].r) == 4
    assert fig.layout.template.layout.polar.bgcolor in (None, "white")
    assert "plotly_dark" not in APP + (ROOT / "analytics.py").read_text(encoding="utf-8")


def test_quality_note_claims_no_novelty():
    from intelligence import explain_quality
    assert "hasn't been explored" not in explain_quality({"novelty": .9, "code": .8})
