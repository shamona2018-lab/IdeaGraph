"""Round 10, builder G: fixes to findings of the fresh reviewers. No network,
no real model."""
from __future__ import annotations

import pytest

PW = "Passw0rdlong12"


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


# ── 1. No invented results in a paper whose experiment never ran ─────────────

@pytest.mark.parametrize("s", [
    "The framework achieves 94.2% accuracy on ImageNet, beating ViT by 3 points.",
    "Our method achieves 94%.",
    "AdaGap attains a 12% lower error than BERT.",
    "Accuracy rose from 71% to 89% across five seeds.",
    "Accuracy rose from 71\\% to 89\\% across five seeds.",
    "We should note that our method achieved 94% accuracy.",
    "We may conclude that our model outperforms BERT by 5 points.",
    "Our 2.5B model achieves state-of-the-art recall.",
    "Our method outperforms BERT [3] by 5 points.",
    "Our method, which builds on [3], achieves 94% accuracy.",
    "The model reached an F1 of 0.91.",
    "Latency was reduced by 40 percent.",
    "The resulting accuracy was 91.3%.",
    "Recall increased by three points.",
    "We were able to reduce the error to 4%.",
    "Our approach\nachieves 94% accuracy.",
    "We will show that our method achieves 94% accuracy.",
    "The system is 3x faster than the baseline.",
    "Results show that the framework works.",
])
def test_invented_results_go(s):
    from agents.paper_writer import _drop_result_claims
    assert _drop_result_claims(s) == ""
    assert _drop_result_claims(f"Bees matter. {s} They fly.") == "Bees matter. They fly."


@pytest.mark.parametrize("s", [
    "Experiments by Smith et al. [3] demonstrated that dropout reduces overfitting.",
    "Previous results show that transformers need large data.",
    "BERT achieves 88% on this task [4].",
    "Smith et al. (2020) reported that accuracy rose from 71% to 89%.",
    "Accuracy rose from 71% to 89% \\cite{smith2020}.",
    "We follow Smith et al. [3], who achieved 91% accuracy.",
    "We will show how sound helps.",
    "We will show that our method improves recall.",
    "Our model is designed to improve recall.",
    "The method should reduce the error by 10%.",
    "We hypothesize that our method improves recall by 5%.",
    "We test whether our method improves recall by 5%.",
    "The learning rate is reduced from 0.1 to 0.001.",
    "Participants are aged from 18 to 65.",
    "Scores range from 0 to 1.",
    "The dataset holds 10,000 images from 5 hospitals.",
    "We will need a minimum accuracy of 80%.",
    "The encoder has 12 layers and a hidden size of 768.",
    "1. Train on 80% of the data and test on 20%.",
])
def test_plans_settings_and_cited_work_stay(s):
    from agents.paper_writer import _drop_result_claims
    assert _drop_result_claims(s) == s


def test_dropping_keeps_lists_and_paragraphs_and_related_work():
    from agents.paper_writer import _drop_result_claims
    text = "## Plan\nWe study bees.\n\n- We propose a sensor.\n- It achieves 94% accuracy.\n- We release code.\n\nEnd."
    assert _drop_result_claims(text) == text.replace("- It achieves 94% accuracy.\n", "")
    rel = "Prior systems achieve 88% accuracy. Our method achieves 94%. We find few field studies."
    assert _drop_result_claims(rel, own_only=True) == "Prior systems achieve 88% accuracy. We find few field studies."


# ── 2. Author lists: whole up to eight, and marked only when names are missing ─

def _names(n):
    return [f"Ann Name{chr(65 + i)}" for i in range(n)]


@pytest.mark.parametrize("n, kept, cut", [(2, 2, False), (3, 3, False), (5, 5, False), (8, 8, False), (9, 8, True)])
def test_author_lists_are_kept_and_the_flag_says_when_they_were_cut(n, kept, cut):
    import gap_flow, gap_mining, gap_report as gr, idea_cards, literature
    p = literature._paper({"title": "Bees and sound", "authors": _names(n), "source": "openalex"}, "live")
    assert p["authors"] == _names(kept)
    for q in (p, literature.citation(p), idea_cards._cite(p), gap_flow._cite(p), gap_mining._citation(p)):
        bib, ris = gr.bibtex([q]), gr.ris([q])
        assert " and ".join(_names(kept)) in bib and ("and others" in bib.split("@", 1)[1]) is cut
        assert ris.count("AU  - ") == kept and ("author list stops" in ris) is cut
    assert gr.authors_text(p).count("Ann") <= 3                # screens and reference lines stay short
    assert gr.authors_text(p).endswith("et al.") is (n > 3)


def test_results_saved_before_the_flag_still_say_the_list_may_be_cut():
    import gap_report as gr
    assert gr.authors_cut({"authors": _names(3)}) and not gr.authors_cut({"authors": _names(8)})
    old, new = {"title": "T one", "authors": _names(3)}, {"title": "T one", "authors": _names(3), "authors_cut": False}
    assert gr.authors_cut(gr.unique_papers([old, new])[0]) and not gr.authors_cut(gr.unique_papers([new, old])[0])


def test_search_tools_send_one_name_more_than_is_kept():
    import literature, prior_art
    from tools import openalex
    w = openalex._normalise({"title": "T", "authorships": [{"author": {"display_name": x}} for x in _names(12)]})
    assert len(w["authors"]) == 9
    src = {"title": "T", "authors": w["authors"], "id": "W1"}
    real = openalex.search_works
    openalex.search_works = lambda *a, **k: [src]
    try:
        hit = prior_art._from_openalex("bees", 3)[0]
    finally:
        openalex.search_works = real
    assert literature._paper(hit, "live")["authors_cut"] is True


def test_closest_papers_bib_has_authors():
    import idea_cards, literature
    from export import export_ideas_bibtex
    p = literature._paper({"title": "Bees and sound", "authors": _names(4), "source": "openalex", "doi": "10.1/a"}, "live")
    idea = {"title": "x", "novelty_check": {"label": "adjacent", "closest": [idea_cards._cite(p)]}}
    bib = export_ideas_bibtex([idea], "bees")
    assert "author = {" + " and ".join(_names(4)) + "}" in bib and "doi = {10.1/a}" in bib


# ── 3. Starting by hand ──────────────────────────────────────────────────────

def test_manual_steps_set_the_one_person_mode_on_this_computer_only():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for name in ("README.md", "SELF_HOSTING.md"):
        text = (root / name).read_text(encoding="utf-8")
        assert "IDEAGRAPH_SINGLE_USER=1 streamlit run app.py --server.address 127.0.0.1" in text
        assert "means only you use this copy" in text


# ── 4. Work started in a tab: Stop stops it, a tab change does not, and two
#      jobs never run side by side ────────────────────────────────────────────

TAB, GO, TWO, BOX = "$$ID-aa-kk", "$$ID-bb-go", "$$ID-cc-two", "$$ID-dd-box"


class _Visit:
    """One visitor's session: which run is current, and what the browser sent."""

    def __init__(self, monkeypatch):
        import types
        import streamlit.runtime as rt
        import open_tabs as ot
        self.ot, self.session, self.state = ot, types.SimpleNamespace(_scriptrunner=None), {}
        info = types.SimpleNamespace(session=self.session)
        mgr = types.SimpleNamespace(get_session_info=lambda sid: info)
        monkeypatch.setattr(rt, "get_instance", lambda: types.SimpleNamespace(_session_mgr=mgr))
        monkeypatch.setattr(ot, "_ctx", lambda: self.ctx)
        monkeypatch.setattr(ot, "_CAUSE_WAIT_S", 0.1)
        monkeypatch.setattr(ot.st, "session_state", self.state)
        ot._TAB_KEYS.add("kk")

    def run(self, **sent):
        """The browser asks for a run, as AppSession does it: stop the old one, start a new one."""
        import types
        from streamlit.proto.WidgetStates_pb2 import WidgetStates
        from streamlit.runtime.scriptrunner_utils.script_requests import RerunData, ScriptRequests
        ws = WidgetStates()
        for wid, v in {TAB: "A", BOX: "x", **{globals()[k]: v for k, v in sent.items()}}.items():
            w = ws.widgets.add()
            w.id = wid
            if v is True:
                w.trigger_value = True
            else:
                w.string_value = v
        if self.session._scriptrunner:
            self.session._scriptrunner._requests.request_stop()
        req = ScriptRequests()
        req.request_rerun(RerunData(widget_states=ws))
        req.on_scriptrunner_ready()
        self.session._scriptrunner = types.SimpleNamespace(_requests=req)
        self.ctx = types.SimpleNamespace(script_requests=req, session_id="s")
        return req


def _stops(req):
    r = req.on_scriptrunner_yield()
    return r is not None and r.type.name == "STOP"


def test_stop_button_ends_started_work_at_once(monkeypatch):
    v = _Visit(monkeypatch)
    req = v.run(GO=True)
    with v.ot._finish_started_work({"busy": 0}):
        assert not _stops(req)
        req.request_stop()
        assert _stops(req)


@pytest.mark.parametrize("then, ends", [
    ({"TAB": "B"}, False), ({}, False), ({"GO": True}, False),
    ({"TWO": True}, True), ({"BOX": "y"}, True), ({"BOX": "y", "GO": True}, True)])
def test_only_a_tab_change_or_the_same_press_lets_work_go_on(monkeypatch, then, ends):
    v = _Visit(monkeypatch)
    req = v.run(GO=True)
    with v.ot._finish_started_work({"busy": 0}):
        v.run(**then)
        assert _stops(req) is ends


def test_work_goes_on_after_the_new_run_has_ended_and_a_way_back(monkeypatch):
    import types
    v = _Visit(monkeypatch)
    monkeypatch.setattr(v.ot.st, "tabs", lambda labels, **k: [types.SimpleNamespace() for _ in labels])
    monkeypatch.setattr(v.ot.threading, "get_ident", lambda: ident[0])
    ident = [1]
    req = v.run(GO=True)
    with v.ot._finish_started_work({"busy": 0}):
        for tab in ("B", "A"):
            ident[0] += 1
            v.run(TAB=tab)
            v.ot.make_tabs(["A", "B"], key="kk")         # the new run draws the page and ends
            v.session._scriptrunner = None
            assert not _stops(req)
        ident[0] = 1


@pytest.mark.parametrize("press", ["GO", "TWO"])
def test_a_second_click_never_runs_beside_the_first(monkeypatch, press):
    import threading, time, types
    v = _Visit(monkeypatch)
    said, log = [], []
    monkeypatch.setattr(v.ot.st, "rerun", lambda: log.append("rerun"))
    first = v.run(GO=True)
    started, stopped = threading.Event(), []

    def work():
        with v.ot._finish_started_work({"busy": 0}):
            started.set()
            for _ in range(8):
                time.sleep(0.05)
                if _stops(first):
                    stopped.append(1)
                    break
            log.append("first ended")
    t = threading.Thread(target=work)
    t.start()
    started.wait(5)
    v.run(TAB="B")
    v.run(**{press: True})
    mem = {"away": False, "keys": set(), "values": {}, "data": None}
    tab = types.SimpleNamespace(info=said.append, _open_tabs_data=(0, 0))
    blocked = v.ot._blocked_by_earlier_work(mem, tab)
    log.append("second goes on")
    t.join()
    assert log[0] == "first ended"
    if press == "GO":                       # the same button: one job, its result is drawn
        assert blocked and not stopped and said == [v.ot._NOTE] and log[1] == "rerun"
    else:                                   # another button: the first is stopped, then the second runs
        assert not blocked and stopped and not said


# ── 5. Many small calls stay on the cheap model of a hosted provider ─────────

@pytest.mark.parametrize("provider, model, probe", [
    ("openai", "gpt-5-pro", "gpt-4o"), ("azure", "dear", "DeepSeek-V3.2-Speciale"),
    ("openai", "gpt-5-mini", "gpt-5-mini"), ("local", "qwen3.5:9b", "qwen3.5:9b"),
    ("anthropic", "claude-fable-5-1", "claude-haiku-4-5")])
def test_probes_do_not_use_a_dear_model(monkeypatch, provider, model, probe):
    import config, speed_optimizer as so
    monkeypatch.setattr(config, "PROVIDER", provider)
    monkeypatch.setattr(config, "MODEL", model)
    monkeypatch.setattr(so, "_has_key", lambda p: p != "local")
    for stage in ("probe", "dedup_check", "novelty_check"):
        assert so.route_for_stage(stage, prefer_provider=provider) == (provider, probe)
    if provider in ("azure", "local"):
        assert so.route_for_stage("ideation", prefer_provider=provider) == (provider, model)


# ── 6. Shared ideas stay with the people their owner sent the link to ────────

EVIL = '<img src="https://t.example/p.gif">UNPUBLISHED'


def _user(db, name):
    return db.register_user(name, PW)


def test_a_strangers_shared_idea_is_no_daily_pick_unless_the_showcase_is_on(tmp_db, monkeypatch):
    import json
    from datetime import datetime
    import engagement
    monkeypatch.delenv("IDEAGRAPH_PUBLIC_SHOWCASE", raising=False)
    victim, other = _user(tmp_db, "victim_g"), _user(tmp_db, "other_g")
    tmp_db.create_share_token(victim, {"title": EVIL, "quality_score": 0.9}, "t")
    assert engagement.generate_daily_pick(other) is None
    conn = tmp_db._get_conn()                    # a pick an earlier version stored
    conn.execute("INSERT INTO daily_picks (user_id, idea_json, date) VALUES (?, ?, ?)",
                 (other, json.dumps({"title": EVIL}), datetime.now().strftime("%Y-%m-%d")))
    conn.commit()
    assert engagement.generate_daily_pick(other) is None
    assert conn.execute("SELECT COUNT(*) FROM daily_picks").fetchone()[0] == 1      # not deleted
    monkeypatch.setenv("IDEAGRAPH_PUBLIC_SHOWCASE", "1")
    assert engagement.generate_daily_pick(other)["title"] == EVIL
    monkeypatch.delenv("IDEAGRAPH_PUBLIC_SHOWCASE")
    tmp_db.save_result(other, "mine", 0.5, 1, {"ideas": [{"title": "Mine", "quality_score": 0.8}]})
    assert engagement.generate_daily_pick(other)["title"] == "Mine"
    assert engagement.generate_daily_pick(other)["title"] == "Mine"


def test_newsletter_sends_no_shared_ideas_with_the_showcase_off_and_escapes_them(tmp_db, monkeypatch):
    import newsletter
    sent = []
    monkeypatch.setattr(newsletter, "send_email_sendgrid", lambda e, s, h: sent.append(h) or True)
    monkeypatch.delenv("IDEAGRAPH_PUBLIC_SHOWCASE", raising=False)
    tmp_db.create_share_token(_user(tmp_db, "victim_n"), {"title": EVIL, "motivation": "<b>m"}, "<b>topic")
    tmp_db.add_email_subscriber("x@example.com")
    assert newsletter.send_weekly_digest()["sent"] == 0 and not sent
    monkeypatch.setenv("IDEAGRAPH_PUBLIC_SHOWCASE", "1")
    assert newsletter.send_weekly_digest()["sent"] == 1
    assert "UNPUBLISHED" in sent[0] and "<img" not in sent[0] and "<b>" not in sent[0]


def test_app_gates_trends_and_escapes_the_daily_pick():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
    assert "get_top_shared_ideas(limit=30) if _sharing.showcase_enabled() else []" in src
    assert src.count("get_top_shared_ideas(") == 1
    assert '_html_hub.escape(" ".join(str(pick.get("title")' in src and '{pick.get("title"' not in src


# ── 7. Text from papers, the topic and strangers' ideas stays text ───────────

BAD = ("<img src=x onerror=alert(1)> [Click](javascript:alert(2)) ![p](https://t.example/p.gif)\n# Head "
       "https://evil.example \u202eevil")


def _harmless(text):
    from markdown_it import MarkdownIt
    page = MarkdownIt("commonmark", {"html": True}).render(text)
    return "<img" not in page and "javascript:alert(2)\"" not in page and "evil.example\"" not in page \
        and "<script" not in page and "\u202e" not in text


def test_the_markdown_files_hold_no_live_markup_from_papers_or_the_topic():
    import gap_flow_ui as ui, gap_report as gr
    pytest.importorskip("markdown_it")
    bad = {"title": BAD, "year": 2020, "doi": "10.1/x"}
    res = {"topic": "t</h1><script>x</script>" + BAD, "searched_as": BAD, "papers": [bad],
           "gaps": [{"statement": BAD, "sources": [dict(bad, section=BAD)], "judge": {"why": BAD}, "later_work": bad}],
           "titles": [{"title": BAD, "gap_index": 0, "label": "known", "closest": bad}]}
    text = ui.result_markdown(res)
    assert _harmless(text) and "https://doi.org/10.1/x" in text
    assert text.splitlines()[0].startswith("# Research gaps: t") and not any(ln.startswith("# Head") for ln in text.splitlines())
    assert _harmless(gr.blocks_markdown(gr.draft_blocks(res, res["titles"][0]), ui.md_file))


@pytest.mark.parametrize("t", [
    "COVID-19 in low- and middle-income countries: a review (2020-2024)", "Is p > 0.05 enough? R&D + AI, 50% more!",
    "أثر السهر على الممرضات: دراسة 2024"])
def test_a_normal_title_is_left_as_it_is_in_a_file(t):
    import gap_flow_ui as ui
    assert ui.md_file(t) == t


def _share_page():
    import streamlit as st
    from sharing import render_shared_idea_page
    render_shared_idea_page(st.session_state["tok"])


def test_the_shared_page_shows_no_images_or_links_from_the_idea(tmp_db):
    from streamlit.testing.v1 import AppTest
    pytest.importorskip("markdown_it")
    fields = ("plain_summary", "motivation", "method", "hypothesis", "resources", "expected_outcome", "risk_assessment")
    split = "x\n\n![p](https://t.example/p.gif) [Sign in](https://evil.example)"      # ends an HTML block
    idea = {"title": split, "why_new": split, "novelty_label": "adjacent",
            "novelty_check": {"label": "adjacent", "closest": [{"title": split, "via": "live"}], "sources": [split]},
            "method_routes": [{"name": split, "approach": split}],
            **{k: "**Step one**\n- point\n" + BAD for k in fields}}
    at = AppTest.from_function(_share_page, default_timeout=60)
    at.session_state["tok"] = tmp_db.create_share_token(_user(tmp_db, "sharer_g"), idea, split)
    at.run()
    assert not at.exception
    shown = [m.value for m in at.markdown if "Step one" in m.value]
    assert len(shown) == len(fields)
    for text in shown:
        assert _harmless(text) and "**Step one**" in text and "\n- point" in text
    page = [m.value for m in at.markdown]
    assert sum("t.example" in t for t in page) >= len(fields) + 4 and all(_harmless(t) for t in page)


# ── 8. Keys stay out of error texts; a run gets its own provider and model ───

@pytest.mark.parametrize("base, secret", [
    ("http://user:urlSECRET1@127.0.0.1:1/v1", "urlSECRET1"), ("http://127.0.0.1:1/v1?key=urlSECRET2", "urlSECRET2"),
    ("http://127.0.0.1:1/v1", "sk-local-SECRET3")])
def test_no_secret_in_an_error(monkeypatch, base, secret):
    import requests
    import claude_provider as cp
    monkeypatch.setattr(cp, "_retry_delay", lambda *a: 0)
    c = cp.OpenAICompatClient("sk-local-SECRET3\n", "m", base, provider_name="local")
    assert c.api_key == "sk-local-SECRET3" and cp.ClaudeClient(" k-1 \n").api_key == "k-1"

    class Echo:
        status_code, headers = 401, {}
        def __init__(self, url, headers): self.text = f"{'x' * 290} bad key {headers['Authorization']} at {url}"

    def down(url, headers=None, **k):
        raise requests.ConnectionError(f"Max retries exceeded with url: {url} {headers}")
    for post in (lambda url, headers=None, **k: Echo(url, headers), down):
        monkeypatch.setattr(c._session, "post", post)
        err = c.call("s", "u").error
        assert err and secret not in err and "SECRET3" not in err and "sk-local" not in err


def test_ordinary_error_words_are_kept():
    from claude_provider import redact
    t = "model 'qwen' not found on the local server, see https://x.org/help"
    assert redact(t, "local", "http://localhost:11434/v1") == t


def test_each_run_gets_a_client_for_its_own_provider_and_model(monkeypatch):
    import claude_provider as cp, config, run_context as rc
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-fake-deep")
    monkeypatch.setenv("KIMI_API_KEY", "sk-fake-kimi")
    monkeypatch.setattr(config, "PROVIDER", "deepseek")
    monkeypatch.setattr(config, "MODEL", "deepseek-chat")
    monkeypatch.setattr(cp, "_GLOBAL_CLIENT", None)
    monkeypatch.setattr(cp, "_CLIENTS", {})
    with rc.run_settings("kimi", "kimi-dear"):
        a = cp.get_claude_client()
        assert (a.provider_name, a.model) == ("kimi", "kimi-dear") and cp.get_claude_client() is a
    b = cp.get_claude_client()
    assert (b.provider_name, b.model) == ("deepseek", "deepseek-chat")
    assert cp.get_claude_client() is b and cp.get_claude_client(reload=True) is not b


# ── 9. API limits ────────────────────────────────────────────────────────────

@pytest.fixture
def api_client(tmp_db, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    import api, production_optimization as po
    for k in ("API_TRUST_PROXY", "ADMIN_USER_IDS", "IDEAGRAPH_SINGLE_USER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(api, "get_rate_limiter", lambda lim=po.RateLimiter(): lim)
    bad = po.EventLimiter(5, 60)
    g = next(r.endpoint for r in api.app.routes if r.path == "/api/run").__globals__
    monkeypatch.setitem(g, "get_rate_limiter", api.get_rate_limiter)
    monkeypatch.setitem(g, "get_bad_token_limiter", lambda: bad)

    def key(name):
        u = tmp_db.register_user(name, PW)
        tmp_db.get_user_subscription(u)
        tmp_db.update_subscription(u, tier="team")
        return {"Authorization": "Bearer " + tmp_db.create_api_key(u)}
    return TestClient(api.app), key


def _starts(c, h, n):
    return [c.post("/api/run", json={"topic": ""}, headers=h(i) if callable(h) else h).status_code for i in range(n)]


def test_runs_are_limited_per_key_owner_not_per_shared_address(api_client, monkeypatch):
    c, key = api_client
    one, two = key("api_one"), key("api_two")
    assert 429 in _starts(c, one, 14)
    assert _starts(c, two, 1) == [400]                    # same address, another owner: only the empty topic is refused
    monkeypatch.setenv("API_TRUST_PROXY", "1")
    three = key("api_three")
    codes = _starts(c, lambda i: {**three, "X-Forwarded-For": f"9.9.9.{i}"}, 14)
    assert 429 in codes                                   # one key from many addresses


def test_the_run_list_and_wrong_tokens_are_limited(api_client):
    c, key = api_client
    mine, late = key("api_mine"), key("api_late")
    assert c.get("/api/runs", headers=mine).status_code == 200
    codes = [c.get("/api/runs", headers={"Authorization": f"Bearer ig_wrong{i}"}).status_code for i in range(8)]
    assert codes == [401] * 5 + [429] * 3
    assert c.get("/api/runs", headers=mine).status_code == 200       # a key that worked before still works
    assert 429 in [c.get("/api/runs", headers=mine).status_code for _ in range(300)]


# ── 10. A stranger cannot lock a named user out ──────────────────────────────

def _auth_page():
    import streamlit as st
    import auth_ui
    auth_ui._init_auth_state()
    if auth_ui.is_logged_in():
        st.write("IN " + st.session_state.username)
    else:
        auth_ui.show_auth_page()


@pytest.fixture
def limits(tmp_db, monkeypatch):
    import sys
    monkeypatch.delenv("IDEAGRAPH_SINGLE_USER", raising=False)
    monkeypatch.delitem(sys.modules, "auth_ui", raising=False)
    import auth_ui, production_optimization as po
    lim = {"login": po.EventLimiter(10, 900), "total": po.EventLimiter(100, 900),
           "sign": po.EventLimiter(1000, 3600), "sign_addr": po.EventLimiter(2, 3600)}
    monkeypatch.setattr(po, "get_login_limiter", lambda: lim["login"])
    monkeypatch.setattr(po, "get_login_total_limiter", lambda: lim["total"])
    monkeypatch.setattr(auth_ui, "get_signup_limiter", lambda: lim["sign"])
    monkeypatch.setattr(auth_ui, "get_signup_address_limiter", lambda: lim["sign_addr"])
    monkeypatch.setattr(auth_ui, "_save_session_recovery_token", lambda *a: None)
    monkeypatch.setattr(auth_ui, "_visitor_address", lambda: auth_ui.st.session_state["addr"])
    return tmp_db, lim


def _page(addr):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_function(_auth_page, default_timeout=60)
    at.session_state["addr"] = addr
    return at.run()


def _sign_in(addr, pw):
    at = _page(addr)
    at.text_input(key="login_username").set_value("Victim")
    at.text_input(key="login_password").set_value(pw)
    [b for b in at.button if b.key != "_lang_flip"][0].click().run()
    return any("IN Victim" in m.value for m in at.markdown), " ".join(e.value for e in at.error)


def test_wrong_passwords_from_one_address_do_not_lock_the_user_elsewhere(limits):
    db, lim = limits
    db.register_user("Victim", PW)
    for _ in range(10):
        _sign_in("6.6.6.6", "wrong")
    assert "Too many failed sign-ins" in _sign_in("6.6.6.6", PW)[1]
    assert _sign_in("7.7.7.7", PW)[0]
    for _ in range(100):
        lim["total"].record("victim")
    assert "Too many failed sign-ins" in _sign_in("8.8.8.8", PW)[1]


def test_sign_ups_are_capped_per_address(limits):
    def sign_up(addr, name):
        at = _page(addr)
        at.text_input(key="reg_username").set_value(name)
        at.text_input(key="reg_password").set_value(PW)
        at.text_input(key="reg_password2").set_value(PW)
        [b for b in at.button if b.key != "_lang_flip"][1].click().run()
        return any(f"IN {name}" in m.value for m in at.markdown)
    assert [sign_up("6.6.6.6", f"spam{i}") for i in range(3)] == [True, True, False]
    assert sign_up("7.7.7.7", "someone")


def test_the_address_is_known_only_where_it_means_one_visitor(monkeypatch):
    import types
    import auth_ui, production_optimization as po

    def at(ip, **h):
        monkeypatch.setattr(auth_ui.st, "context", types.SimpleNamespace(headers=h, ip_address=ip), raising=False)
        return auth_ui._visitor_address()
    monkeypatch.delenv("API_TRUST_PROXY", raising=False)
    fwd = {"X-Forwarded-For": "6.6.6.6, 9.9.9.9"}
    assert at("5.5.5.5") == "5.5.5.5" and at(None) == "" and at("10.0.0.1", **fwd) == ""
    monkeypatch.setenv("API_TRUST_PROXY", "1")
    assert at("10.0.0.1", **fwd) == "9.9.9.9"
    assert po.address_key("2001:db8:1:2:3::4") == po.address_key("2001:db8:1:2:ffff::9") == "2001:db8:1:2::/64"
    assert po.address_key("5.5.5.5:443") == "5.5.5.5" and po.address_key("[2001:db8::1]:443") == "2001:db8::/64"


# ── 11. The AI reader's reason holds no address ──────────────────────────────

@pytest.mark.parametrize("why", [
    "Log in at evil.example now", "Write to a@evil.example", "Open ftp://x now", "visit hxxp://evil.co/x",
    "Go to Evil.COM today", "see sub.evil-site.co.uk", "Read more on evil.io.", "contact evil dot com", "evil(dot)com has it",
    "x.com explains it"])
def test_a_reason_with_an_address_is_dropped(why):
    import gap_judge
    assert gap_judge._safe_why(why, {"sources": [{}]}) == ""


@pytest.mark.parametrize("why", [
    "It names a group, e.g. rural nurses, that nobody studied.", "No trial tested it (i.e. it is open).",
    "The effect was below 0.05 in one trial.", "Nobody studied this.It is open.", "Fish vs. shellfish is open, etc.",
    "Uses Node.js tools but not on phones.", "The U.S. sample leaves other countries open...", "لم يدرس أحد هذه الفئة."])
def test_an_ordinary_reason_is_kept(why):
    import gap_judge
    assert gap_judge._safe_why(why, {"statement": "below 0.05", "sources": [{}]}) == why


def test_the_running_note_is_arabic_in_arabic(monkeypatch):
    import open_tabs as ot
    monkeypatch.setattr(ot.st, "session_state", {"_ui_lang": "ar"})
    assert ot._say(ot._NOTE, ot._NOTE_AR) == ot._NOTE_AR and ot._say(ot._ENDING, ot._ENDING_AR) == ot._ENDING_AR
