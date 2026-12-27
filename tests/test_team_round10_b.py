"""Round 10, builder B: runs kept apart, and safety on a shared server.
No network, no real model."""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agents.base_agent as base  # noqa: E402
import config  # noqa: E402
import run_context as rc  # noqa: E402
import sandbox  # noqa: E402

PW = "Passw0rdlong12"


def _use(prompt, completion=0):
    base._record_usage(SimpleNamespace(prompt_tokens=prompt, completion_tokens=completion))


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


# ── 1. Runs kept apart ───────────────────────────────────────────────────────

def test_two_runs_at_once_keep_their_own_values():
    seen, barrier = {}, threading.Barrier(2)

    def go(uid, budget, provider, tokens):
        with rc.run_settings(provider, f"model-{uid}", knobs=uid):
            with rc.run_scope(budget_usd=budget, user_id=uid, controller=f"c{uid}"):
                barrier.wait(5)
                base.reset_caches()          # what every run does at its start
                barrier.wait(5)
                _use(tokens)
                barrier.wait(5)
                base.reset_caches()
                with rc.RunThreadPool(2) as pool:
                    seen[uid] = pool.submit(lambda: (
                        config._current_user_id, config._current_budget_usd,
                        config._current_runtime_controller, config.PROVIDER, config.MODEL,
                        config._ideation_knobs, base.get_token_usage()["prompt"],
                        config.cost_rates())).result()
                barrier.wait(5)

    before = (config.PROVIDER, config.MODEL)
    ts = [threading.Thread(target=go, args=a) for a in
          ((1, 0.5, "openai", 100), (2, 2.0, "groq", 7))]
    [t.start() for t in ts]
    [t.join(20) for t in ts]
    assert seen[1] == (1, 0.5, "c1", "openai", "model-1", 1, 100, config.COST_RATES["openai"])
    assert seen[2] == (2, 2.0, "c2", "groq", "model-2", 2, 7, config.COST_RATES["groq"])
    assert (config.PROVIDER, config.MODEL) == before
    assert config._current_user_id is None and config._current_budget_usd is None


def test_nested_run_restores_outer_and_spend_counts_for_both():
    with rc.run_scope(budget_usd=1.0, user_id=7):
        outer = config._current_run_id
        _use(10)
        with rc.run_scope(budget_usd=0.3):
            assert (config._current_budget_usd, config._current_user_id) == (0.3, 7)
            assert base.get_token_usage()["prompt"] == 0
            _use(5)
            assert base.get_token_usage()["prompt"] == 5
        assert (config._current_run_id, config._current_budget_usd) == (outer, 1.0)
        assert base.get_token_usage()["prompt"] == 15


def test_a_run_over_its_cap_makes_no_more_calls(monkeypatch):
    class Client:
        def __getattr__(self, name):
            raise AssertionError("a model was called")
    agent = base.BaseAgent()
    agent.client = Client()
    with rc.run_scope(budget_usd=0.01, user_id=1):
        _use(10_000_000)
        with rc.run_scope(budget_usd=5.0):   # the outer cap holds inside too
            assert agent._call("s", "over the cap " + str(time.time())) == ""


def test_values_set_outside_a_run_still_work(monkeypatch):
    monkeypatch.setattr(config, "PROVIDER", "openai")
    monkeypatch.setattr(config, "MODEL", "m")
    assert (config.PROVIDER, config.MODEL) == ("openai", "m")
    with rc.run_scope(budget_usd=1):
        monkeypatch.setattr(config, "MODEL", "switched-by-admin")
        assert config.MODEL == "m"
    assert config.MODEL == "switched-by-admin"


class _FakeAgents:
    """Stands in for the model: valid JSON for every prompt, and a log."""

    def __init__(self, monkeypatch):
        self.log = []
        fake = self

        def _call(agent, system, user, *a, **k):
            fake.log.append((type(agent).__name__, system, user,
                             config._current_budget_usd, config._current_user_id))
            _use(100, 10)
            return ('{"title": "A stub idea about bees", "motivation": "m", '
                    '"method": "Train a small model on public hive audio data.", '
                    '"hypothesis": "Sound predicts swarming.", "resources": "r", '
                    '"expected_outcome": "e", "risk_assessment": "k", "score": 0.9, '
                    '"sub_problems": ["one"], "confidence": 0.9, '
                    '"improved_summary": "We achieve 97% accuracy."}')
        monkeypatch.setattr(base.BaseAgent, "_call", _call)
        import agents.knowledge_architect as ka
        for name in ("search_papers", "get_citations", "get_references"):
            monkeypatch.setattr(ka, name, lambda *a, **k: [])


def test_scientist_keeps_cap_user_and_counts_after_stage_one(monkeypatch, tmp_db):
    import pipeline_v2
    monkeypatch.delenv("IDEAGRAPH_RUN_CODE", raising=False)
    monkeypatch.delenv("IDEAGRAPH_SINGLE_USER", raising=False)
    fake = _FakeAgents(monkeypatch)
    r = pipeline_v2.AutomatedScientist().run(
        "bees", budget_usd=1.0, max_ideation_iterations=1, max_scientist_iterations=1,
        user_id=7)
    after = [x for x in fake.log if x[0] in ("ExperimentDesigner", "PaperWriter", "AutoReviewer")]
    assert after and all(x[3] == 1.0 for x in after)
    assert all(x[4] == 7 for x in fake.log)
    assert r["token_usage"]["prompt"] == 100 * len(fake.log)   # every stage, once
    assert r["stats"]["estimated_cost_usd"] == round(r["estimated_cost_usd"], 4)

    # 4. The code was not run here, and no text claims a result.
    stages = r["iterations"][0]["stages"]
    assert stages["execution"]["not_run"] and not stages["execution"]["success"]
    assert "97%" not in stages["analysis"]["summary"]
    paper = r["final_paper"]["sections"]
    for name in ("abstract", "results", "discussion", "conclusion"):
        assert "not run on this server" in paper[name]


# ── 3. Knobs ─────────────────────────────────────────────────────────────────

def _idea_prompts(monkeypatch, knobs):
    from pipeline import IdeaGraphPipeline
    fake = _FakeAgents(monkeypatch)
    with rc.run_settings(knobs=knobs):
        out = IdeaGraphPipeline().run("bees", budget_usd=1.0, max_iterations=1)
    return out, [x[2] for x in fake.log if x[0] == "IdeationAgent" and "title" in x[2]]


def test_knobs_reach_the_idea_prompts_and_defaults_change_nothing(monkeypatch, tmp_db):
    from idea_enhancer import IdeationKnobs, knob_prompt_suffix
    out, prompts = _idea_prompts(monkeypatch, IdeationKnobs(creativity_level=0.1,
                                                            time_budget_weeks=2))
    assert prompts and any("safe/incremental" in p and "2 weeks total" in p for p in prompts)
    assert out["ideas"][0]["_knobs"]["time_weeks"] == 2
    _, plain = _idea_prompts(monkeypatch, IdeationKnobs())
    _, none = _idea_prompts(monkeypatch, None)
    assert not any("GENERATION CONSTRAINTS" in p for p in plain + none)
    # a knob that only changes the display adds nothing to the prompt
    assert knob_prompt_suffix(IdeationKnobs(enable_fmea=False), "bees") == ""


# ── 4. Experiment code ───────────────────────────────────────────────────────

def test_code_runs_only_where_allowed(monkeypatch, tmp_path):
    monkeypatch.delenv("IDEAGRAPH_RUN_CODE", raising=False)
    monkeypatch.delenv("IDEAGRAPH_SINGLE_USER", raising=False)
    mark = tmp_path / "ran"
    code = {"experiment.py": f"open({str(mark)!r}, 'w').write('x'); print('hi')"}
    r = sandbox.run_experiment(code, timeout=20)
    assert r.not_run and not r.success and not mark.exists()
    monkeypatch.setenv("IDEAGRAPH_SINGLE_USER", "1")
    r = sandbox.run_experiment(code, timeout=20)
    assert r.success and mark.exists() and not r.not_run
    monkeypatch.setenv("IDEAGRAPH_RUN_CODE", "0")
    assert sandbox.run_experiment(code, timeout=20).not_run


@pytest.mark.parametrize("name", ["../out.txt", "/tmp/ig_b_abs.txt", "a/../../out.txt", "."])
def test_file_names_stay_in_the_work_folder(monkeypatch, tmp_path, name):
    monkeypatch.setenv("IDEAGRAPH_RUN_CODE", "1")
    work = tmp_path / "w"
    work.mkdir()
    r = sandbox.run_experiment({"experiment.py": "print(1)", name: "x"},
                               timeout=20, work_dir=str(work))
    assert not r.success and "work folder" in r.error_summary
    assert not (tmp_path / "out.txt").exists() and not list(work.iterdir())


def test_unrun_code_is_not_sent_back_to_be_fixed(monkeypatch):
    from agents.experiment_executor import ExperimentExecutor
    monkeypatch.setenv("IDEAGRAPH_RUN_CODE", "0")
    ex = ExperimentExecutor()
    ex._fix_runtime_error = lambda *a: pytest.fail("asked a model to fix working code")
    assert ex.execute({"experiment.py": "print(1)"}).not_run


def test_result_claims_are_dropped_and_plans_kept():
    from agents.paper_writer import _drop_result_claims
    text = ("Bees matter. Our method achieves 92% accuracy. We will show how sound helps. "
            "Results show a 5% gain. Our model is designed to improve recall.")
    assert _drop_result_claims(text) == (
        "Bees matter. We will show how sound helps. Our model is designed to improve recall.")


# ── 5. Share links ───────────────────────────────────────────────────────────

def test_only_the_owner_removes_a_share_link(tmp_db):
    a, b = tmp_db.register_user("own_a", PW), tmp_db.register_user("oth_b", PW)
    t1 = tmp_db.create_share_token(a, {"title": "x"})
    t2 = tmp_db.create_share_token(a, {"title": "y"})
    assert not tmp_db.delete_share_token(t1, b)
    assert tmp_db.delete_share_token(t1, a)
    assert tmp_db.get_shared_idea(t1) is None and tmp_db.get_shared_idea(t2)


def _landing():
    from landing import render_landing_page
    render_landing_page()


def test_front_page_lists_shared_ideas_only_when_asked_and_escaped(tmp_db, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.delenv("IDEAGRAPH_PUBLIC_SHOWCASE", raising=False)
    u = tmp_db.register_user("sharer", PW)
    tmp_db.create_share_token(u, {"title": "<b>secret</b> thesis"}, "<img src=x>")
    page = "\n".join(m.value for m in AppTest.from_function(_landing, default_timeout=60).run().markdown)
    assert "secret" not in page and "Leaderboard" not in page
    monkeypatch.setenv("IDEAGRAPH_PUBLIC_SHOWCASE", "1")
    page = "\n".join(m.value for m in AppTest.from_function(_landing, default_timeout=60).run().markdown)
    assert "&lt;b&gt;secret&lt;/b&gt;" in page and "&lt;img src=x&gt;" in page
    assert "<b>secret" not in page and "<img src=x>" not in page


# ── 6, 7, 10. Database ───────────────────────────────────────────────────────

def test_users_in_a_referral_can_be_deleted(tmp_db):
    import growth
    a, b = tmp_db.register_user("ref_a", PW), tmp_db.register_user("ref_b", PW)
    assert growth.apply_referral(b, growth.generate_referral_code(a)).get("success")
    assert tmp_db.delete_user(a, PW)["ok"]
    assert tmp_db.delete_user(b, PW)["ok"]


def test_change_password_has_the_sign_up_rule(tmp_db):
    u = tmp_db.register_user("chg", PW)
    r = tmp_db.change_password(u, PW, "123456")
    assert not r["ok"] and "12 characters" in r["error"]
    assert tmp_db.login_user("chg", PW) == u
    assert tmp_db.change_password(u, PW, "Another1long")["ok"]


def test_reading_a_plan_does_not_write(tmp_db, monkeypatch):
    u = tmp_db.register_user("plan", PW)
    tmp_db.get_user_subscription(u)
    tmp_db.increment_run_count(u)
    conn, sql = tmp_db._get_conn(), []
    conn.set_trace_callback(sql.append)
    assert tmp_db.get_user_subscription(u)["runs_this_month"] == 1
    assert not [s for s in sql if s.lstrip().upper().startswith(("UPDATE", "INSERT", "BEGIN"))]
    monkeypatch.setattr(tmp_db, "_current_period", lambda: "2099-01")
    assert tmp_db.get_user_subscription(u)["runs_this_month"] == 0
    conn.set_trace_callback(None)


@pytest.mark.parametrize("bad", ['{"ideas": [', "[1]", "null"])
def test_a_damaged_saved_row_does_not_raise(tmp_db, bad):
    u = tmp_db.register_user("dam", PW)
    r1 = tmp_db.save_result(u, "t", .1, 1, {"ideas": [{"title": "x"}]})
    tmp_db.save_result(u, "t2", .1, 1, {"ideas": [{"title": "good"}]})
    conn = tmp_db._get_conn()
    conn.execute("UPDATE results SET results_json = ? WHERE id = ?", (bad, r1))
    conn.commit()
    assert tmp_db.load_result(r1, u) is None
    assert [i["title"] for i in tmp_db.get_all_user_ideas(u)] == ["good"]
    assert len(tmp_db.get_user_results_full(u)) == 1


# ── 8. REST API ──────────────────────────────────────────────────────────────

@pytest.fixture()
def client(tmp_db, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    import api
    import pipeline_v2
    seen = {}

    class Fake:
        def run(self, **k):
            seen.update(k, provider=config.PROVIDER, model=config.MODEL)
            return {"ideas": []}
    monkeypatch.setattr(pipeline_v2, "AutomatedScientist", Fake)
    monkeypatch.setattr(api, "_API_BEARER_TOKEN", "op-local-test")
    monkeypatch.setattr(api, "_RUNS", {})
    monkeypatch.delenv("API_TRUST_PROXY", raising=False)
    return TestClient(api.app), seen, api


def _wait(c, rid, h):
    for _ in range(100):
        if c.get(f"/api/status/{rid}", headers=h).json()["status"] == "completed":
            return
        time.sleep(0.02)
    pytest.fail("run did not finish")


def test_api_caps_limits_and_run_only_model(client):
    c, seen, api = client
    api.get_rate_limiter()._ip_hits.clear()
    api.get_rate_limiter()._buckets.clear()
    h = {"Authorization": "Bearer op-local-test"}
    before = (config.PROVIDER, config.MODEL)
    r = c.post("/api/run", headers=h, json={
        "topic": "bees and crops", "max_scientist_iterations": 100000,
        "execution_timeout": 10**9, "provider": "openai", "model": "gpt-x"})
    assert r.status_code == 200, r.text
    rid = r.json()["run_id"]
    _wait(c, rid, h)
    assert (seen["max_scientist_iterations"], seen["execution_timeout"]) == (5, 3600)
    assert (seen["provider"], seen["model"]) == ("openai", "gpt-x")
    assert (config.PROVIDER, config.MODEL) == before
    assert all(c.get(f"/api/status/{rid}", headers=h).status_code == 200 for _ in range(60))


def test_api_provider_alone_gets_its_own_default_model(client, monkeypatch):
    c, seen, api = client
    api.get_rate_limiter()._ip_hits.clear()
    api.get_rate_limiter()._buckets.clear()
    monkeypatch.setattr(config, "PROVIDER", "deepseek")
    monkeypatch.setattr(config, "MODEL", "deepseek-chat")
    h = {"Authorization": "Bearer op-local-test"}
    r = c.post("/api/run", headers=h, json={"topic": "bees and crops", "provider": "openai"})
    assert r.status_code == 200, r.text
    _wait(c, r.json()["run_id"], h)
    assert (seen["provider"], seen["model"]) == ("openai", config._DEFAULT_MODELS["openai"])


def test_api_ignores_forwarded_for_without_a_proxy(client, monkeypatch):
    _, _, api = client
    fn = next(r.endpoint for r in api.app.routes if r.path == "/api/run").__globals__["_client_ip"]
    req = SimpleNamespace(headers={"x-forwarded-for": "6.6.6.6, 9.9.9.9"},
                          client=SimpleNamespace(host="10.0.0.1"))
    assert fn(req) == "10.0.0.1"
    monkeypatch.setenv("API_TRUST_PROXY", "1")
    assert fn(req) == "9.9.9.9"


def test_compose_has_one_api_worker_and_no_unused_services():
    yaml = pytest.importorskip("yaml")
    d = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    assert set(d["services"]) == {"web", "api"}
    assert "--workers 1" in d["services"]["api"]["command"]


# ── 9. Sign-in and sign-up limits ────────────────────────────────────────────

def _auth():
    import streamlit as st
    import auth_ui
    auth_ui._init_auth_state()
    if auth_ui.is_logged_in():
        st.write("IN " + st.session_state.username)
    else:
        auth_ui.show_auth_page()


def _fresh_auth_ui(monkeypatch):
    # test_session_recovery leaves an auth_ui bound to its stand-in streamlit
    monkeypatch.delitem(sys.modules, "auth_ui", raising=False)


def _limiters(monkeypatch, signups=200):
    _fresh_auth_ui(monkeypatch)
    import auth_ui
    import production_optimization as po
    login, sign = po.EventLimiter(10, 900), po.EventLimiter(signups, 3600)
    monkeypatch.setattr(po, "get_login_limiter", lambda: login)
    monkeypatch.setattr(auth_ui, "get_signup_limiter", lambda: sign)
    monkeypatch.setattr(auth_ui, "_save_session_recovery_token", lambda *a: None)
    monkeypatch.setattr(auth_ui, "_save_remember_token", lambda *a: None)
    return login


def _login(pw):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_function(_auth, default_timeout=60).run()
    at.text_input(key="login_username").set_value("Victim")
    at.text_input(key="login_password").set_value(pw)
    [b for b in at.button if b.key != "_lang_flip"][0].click().run()
    return any("IN Victim" in m.value for m in at.markdown), " ".join(e.value for e in at.error)


def test_only_failed_sign_ins_count(tmp_db, monkeypatch):
    monkeypatch.delenv("IDEAGRAPH_SINGLE_USER", raising=False)
    login = _limiters(monkeypatch)
    tmp_db.register_user("Victim", PW)
    for _ in range(9):
        login.record("victim")
    assert _login(PW)[0]                       # a right password clears the count
    assert login.retry_after("victim") == 0
    for _ in range(9):
        login.record("victim")
    assert "Invalid" in _login("wrong")[1]     # the 10th failure
    ok, err = _login(PW)
    assert not ok and "Too many failed sign-ins" in err


def test_event_limiter_window(monkeypatch):
    import production_optimization as po
    now = [1e6]
    monkeypatch.setattr(po.time, "time", lambda: now[0])
    lim, guesses = po.EventLimiter(10, 900), 0
    for _ in range(3600):
        now[0] += 1
        if not lim.retry_after("v"):
            lim.record("v")
            guesses += 1
    assert guesses <= 40


def test_sign_up_cap(tmp_db, monkeypatch):
    from streamlit.testing.v1 import AppTest
    _limiters(monkeypatch, signups=2)
    made = 0
    for i in range(3):
        at = AppTest.from_function(_auth, default_timeout=60).run()
        at.text_input(key="reg_username").set_value(f"new{i}")
        at.text_input(key="reg_password").set_value(PW)
        at.text_input(key="reg_password2").set_value(PW)
        [b for b in at.button if b.key != "_lang_flip"][1].click().run()
        made += any(f"IN new{i}" in m.value for m in at.markdown)
    assert made == 2 and tmp_db.login_user("new2", PW) is None


# ── 1, 10. The app: who picks the model, and unsaved results ─────────────────

class _FakeScientist:
    seen: dict = {}

    def run(self, **k):
        type(self).seen = dict(k, provider=config.PROVIDER, model=config.MODEL,
                               knobs=config._ideation_knobs)
        return {"mode": "v2_scientist", "topic": k["topic"], "coverage": 0.1,
                "ideas": [{"title": "Bee audio", "method": "m", "quality_score": 0.5}],
                "iterations": [], "stats": {}}


@pytest.fixture()
def app(tmp_db, monkeypatch):
    from streamlit.testing.v1 import AppTest
    import pipeline_v2
    for k in ("IDEAGRAPH_SINGLE_USER", "ADMIN_USER_IDS"):
        monkeypatch.delenv(k, raising=False)
    _fresh_auth_ui(monkeypatch)
    monkeypatch.setattr(pipeline_v2, "AutomatedScientist", _FakeScientist)
    # undone after the test even if the app writes them (single-user mode)
    monkeypatch.setattr(config, "PROVIDER", "kimi")
    monkeypatch.setattr(config, "MODEL", "server-model")
    uid = tmp_db.register_user("usera", PW)

    def start(model="some-very-expensive-model"):
        _FakeScientist.seen = {}
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=200)
        at.session_state["logged_in"] = True
        at.session_state["user_id"] = uid
        at.session_state["username"] = "usera"
        at.session_state["_topic_seed"] = "soil salinity"     # an empty topic no longer starts a run
        at.session_state["model_input_kimi"] = model   # as a tampered page would send it
        at.run()
        assert not at.exception, [e.value for e in at.exception]
        assert at.text_input(key="model_input_kimi").disabled == (
            os.environ.get("ADMIN_USER_IDS") != str(uid))
        at.slider(key="knob_creativity").set_value(0.1)
        next(b for b in at.button if "Run Automated Scientist" in b.label).click().run()
        for _ in range(100):
            if _FakeScientist.seen:
                break
            time.sleep(0.05)
        return at
    return start, uid


def test_only_admins_pick_the_model_and_knobs_reach_the_run(app, monkeypatch):
    start, uid = app
    start()
    seen = _FakeScientist.seen
    assert (seen["provider"], seen["model"]) == ("kimi", "server-model")
    assert seen["knobs"].creativity_level == 0.1
    monkeypatch.setenv("ADMIN_USER_IDS", str(uid))
    start("admin-model")
    assert _FakeScientist.seen["model"] == "admin-model"
    assert config.MODEL == "server-model"      # that run only


def test_a_result_that_cannot_be_saved_says_so(app, tmp_db, monkeypatch):
    start, uid = app
    real = tmp_db.save_result

    def full(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(tmp_db, "save_result", full)
    at = start()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any(e.value == "Not saved: download it now." for e in at.error)
    assert not at.session_state["result_saved"]
    assert not any(s.value == "Saved!" for s in at.success)
    monkeypatch.setattr(tmp_db, "save_result", real)
    at.run()                                   # space again: the next view saves it
    assert not any("Not saved" in e.value for e in at.error)
    assert len(tmp_db.get_user_results(uid)) == 1
    at.run()
    assert len(tmp_db.get_user_results(uid)) == 1
