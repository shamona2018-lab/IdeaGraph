"""Phase 2 of docs/idea-engine/plan.md: new creativity operators, lineage
learning wired into the swarm and the cards, the idea map, and the agent
panel engine behind an experimental switch."""
from __future__ import annotations

import json
import socket
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import creative_ops as co
import novelty_swarm as ns
import novelty_swarm_ui as ui

APP = Path(__file__).resolve().parent / "_swarm_app.py"


class _Client:
    is_configured = True

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def call(self, system, user, **kw):
        self.prompts.append(user)
        r = self.replies.pop(0) if self.replies else ""
        return SimpleNamespace(success=True, text=r if isinstance(r, str) else json.dumps(r))


def _idea(title, **kw):
    d = {"title": title, "method": "do it", "hypothesis": "it works", "methodology_type": "system_design",
         "novelty_level": "moderate", "why_novel": "short"}
    d.update(kw)
    return d


@pytest.fixture
def fresh_db(tmp_path):
    import db as _db
    orig = (_db._DB_PATH, _db._DB_DIR)
    _db._DB_PATH, _db._DB_DIR = str(tmp_path / "t.db"), str(tmp_path)
    _db._conn_local = threading.local()
    try:
        _db.init_db()
        _db.migrate_db()
        yield _db
    finally:
        _db._DB_PATH, _db._DB_DIR = orig
        _db._conn_local = threading.local()


# ── creative operators ───────────────────────────────────────────────────────

def test_scamper_one_move_per_idea():
    c = _Client(dict(_idea("Swap the sensor"), what_changed="sensor swapped"), _idea("Drop the step"))
    out = co.scamper_batch("battery recycling", c, n=2, moves=["S", "E"])
    assert [o["execution_meta"]["scamper_move"] for o in out] == ["Substitute", "Eliminate"]
    assert out[0]["source_strategy"] == "J" and out[0]["execution_meta"]["what_changed"] == "sensor swapped"
    assert "SCAMPER move: Eliminate" in c.prompts[1]
    with pytest.raises(ValueError):
        co.scamper_batch("t", c, n=1, moves=["Z"])


def test_scamper_drops_bad_answers_and_handles_no_client():
    assert co.scamper_batch("t", _Client("not json", {"title": "x"}), n=2, moves=["S", "C"]) == []
    assert co.scamper_batch("t", None, n=2) == []
    assert co.scamper_batch("t", _Client(), n=0) == []


def test_option_matrix_keeps_distinct_combinations():
    reply = {"dimensions": [{"name": "who", "options": ["kids", "farmers"]}, {"name": "bad", "options": ["one"]}],
             "ideas": [dict(_idea("A"), combination={"who": "kids"}),
                       dict(_idea("B"), combination={"who": "Kids"}),          # same cell, dropped
                       dict(_idea("C", methodology_type="nonsense"), combination={"who": "farmers"})]}
    out = co.option_matrix_batch("t", _Client(reply), n=3)
    assert [o["title"] for o in out] == ["A", "C"]
    assert out[0]["source_strategy"] == "O"
    assert out[0]["execution_meta"]["dimensions"] == [{"name": "who", "options": ["kids", "farmers"]}]
    assert out[1]["methodology_type"] is None


def test_new_operators_are_registered_but_not_default():
    assert {"scamper", "option_matrix"} <= set(ns.SKILLS)
    assert not {"scamper", "option_matrix"} & set(ns.DEFAULT_SKILLS)
    assert len(ns.DEFAULT_SKILLS) == 12                      # the benchmarked v2 line-up
    assert ui.PRESETS["balanced"]["skills"] == ns.DEFAULT_SKILLS
    import lineage
    assert lineage.operator_of({"source_strategy": "J"}) == "scamper"


def test_swarm_runs_the_new_operators():
    cfg = ns.SwarmConfig(skills=("scamper", "option_matrix"), n_per_skill=2, crossover_pairs=0)
    res = ns.run_swarm("battery recycling", cfg, claude_client=ui.demo_client())
    assert res.skill_stats["scamper"].produced >= 1 and res.skill_stats["option_matrix"].produced >= 1


# ── lineage nudge in the swarm ───────────────────────────────────────────────

def test_lineage_weights_nudge_ranking():
    cfg = ns.SwarmConfig(skills=("analogy", "heretic"), n_per_skill=1, crossover_pairs=0,
                         operator_weights={"analogy": 2.0, "heretic": 0.5})
    res = ns.run_swarm("battery recycling", cfg, claude_client=ui.demo_client())
    by = {c.skill: c.scores.get("lineage_bonus") for c in res.candidates}
    assert by.get("analogy") == pytest.approx(0.1) and by.get("heretic") == pytest.approx(-0.05)
    assert any(e["phase"] == "learn" and "nudged" in e["msg"] for e in res.events)


def test_no_weights_no_nudge():
    cfg = ns.SwarmConfig(skills=("analogy",), n_per_skill=1, crossover_pairs=0)
    res = ns.run_swarm("battery recycling", cfg, claude_client=ui.demo_client())
    assert all("lineage_bonus" not in c.scores for c in res.candidates)


def test_lineage_track_records_real_runs_only(fresh_db):
    import lineage
    uid = fresh_db.register_user("lineage_user", "a-long-test-password")
    st = SimpleNamespace(session_state={"user_id": uid})
    cands = [ns.SwarmCandidate(idea=_idea("Kept idea"), skill="analogy"),
             ns.SwarmCandidate(idea=_idea("Other idea"), skill="heretic")]
    result = ns.SwarmResult(topic="t", candidates=cands)
    demo = {"demo": True}
    ui.record_lineage_run(result, demo, uid)
    assert "lineage_run_id" not in demo
    assert not ui.lineage_track(st, demo, {"idea": {"title": "Kept idea"}}, "share")
    assert ui.lineage_weights_for(uid) is None                 # no history yet
    d = {"demo": False}
    ui.record_lineage_run(result, d, uid)
    assert d["lineage_run_id"].startswith("swarm-")
    assert ui.lineage_track(st, d, {"idea": {"title": "Kept idea"}}, "share")
    assert ui.lineage_track(st, d, {"idea": {"title": "Other idea"}}, "dismiss")
    w = ui.lineage_weights_for(uid)
    assert w and w["analogy"] > 1.0 > w["heretic"]
    assert lineage.operator_weights(uid) == w


# ── idea map, gaps, agent panel ──────────────────────────────────────────────

def test_idea_map_counts_cells():
    cands = [{"idea": _idea("a")}, {"idea": _idea("b")},
             {"idea": _idea("c", methodology_type="empirical_study", novelty_level="substantial")},
             {"idea": {"title": "no cell"}}]
    m = ui.idea_map(cands)
    assert m["filled"] == 2 and m["size"] == 21 and m["unplaced"] == 1
    assert [n for n, _t, _k in m["cells"][("system_design", "moderate")]] == [1, 2]
    html_ = ui.idea_map_html([{"idea": _idea("<b>x</b>")}])
    assert "&lt;b&gt;x" in html_ and "<b>x</b>" not in html_ and "1 of 21" in html_


def test_normalize_agents_result_fills_card_fields():
    d = {"candidates": [{"idea": {"title": "t", "method_routes": [{"name": "r"}] * 3,
                                  "plain_summary": "Plain. More."}, "why_novel": "x"}]}
    c = ui.normalize_agents_result(d)["candidates"][0]
    assert c["why_new"] == "Plain." and len(c["routes"]) == 3 and c["plain_summary"] == "Plain. More."


def test_agent_presets_build_configs():
    import novelty_agents as na
    assert ui.agents_config_for("quick").keep == 8
    assert ui.agents_config_for("balanced") == na.AgentsConfig()
    assert ui.agents_config_for("deep").rounds == 2


# ── the panel ────────────────────────────────────────────────────────────────

@pytest.fixture
def stub_client(monkeypatch):
    from tools import stub_llm
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    srv = stub_llm.serve(port)
    import config, claude_provider
    monkeypatch.setattr(config, "PROVIDER", "kimi", raising=False)
    monkeypatch.setattr(config, "KIMI_BASE_URL", f"http://127.0.0.1:{port}/v1", raising=False)
    monkeypatch.setenv("KIMI_API_KEY", "sk-local-stub")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    client = claude_provider.get_claude_client(reload=True)
    monkeypatch.setattr(ns, "_resolve_client", lambda c: client)
    yield client
    srv.shutdown()


def test_panel_real_run_records_lineage_and_shows_map(stub_client, fresh_db):
    from streamlit.testing.v1 import AppTest
    import lineage
    uid = fresh_db.register_user("panel_user", "a-long-test-password")
    at = AppTest.from_file(str(APP), default_timeout=300)
    at.session_state["user_id"] = uid
    at.run()
    at.radio(key="_swarm_preset").set_value("quick")
    at.toggle(key="_swarm_demo").set_value(False)
    at.button(key="_swarm_run").click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    d = at.session_state["_swarm_result"]
    assert d["lineage_run_id"].startswith("swarm-")
    text = " ".join(str(m.value) for m in at.markdown)
    assert "kinds of idea covered" in text
    at.button(key="_swarm_down_1").click()
    at.run()
    assert not at.exception
    title = d["candidates"][0]["idea"]["title"]
    key = lineage.idea_key(title, d["lineage_run_id"])
    conn = fresh_db._get_conn()
    rows = conn.execute("SELECT action FROM idea_lineage_events WHERE idea_key = ?", (key,)).fetchall()
    assert [r[0] for r in rows] == ["dismiss"]


def test_panel_agent_engine_switch(monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("IDEAGRAPH_SINGLE_USER", "1")   # experimental engines: owner install
    monkeypatch.setattr(ns, "_resolve_client", lambda c: None if c is ns._AUTOLOAD else c)
    at = AppTest.from_file(str(APP), default_timeout=300).run()
    at.radio(key="_swarm_preset").set_value("quick")
    at.toggle(key="_swarm_engine_agents").set_value(True)
    at.run()
    assert any("9 named agents" in str(c.value) for c in at.caption)
    at.button(key="_swarm_run").click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    d = at.session_state["_swarm_result"]
    assert d.get("engine") == "novelty_agents" and d["candidates"]
    assert "lineage_run_id" not in d                         # demo runs are not learned from
    labels = [str(e.label) for e in at.expander]
    assert any("Idea map" in lab for lab in labels)


def test_v2ops_arm_adds_only_the_new_operators():
    from benchmarks import novelty_bench as nb
    v2, ops = nb.arm_config("v2"), nb.arm_config("v2ops")
    assert set(ops.skills) - set(v2.skills) == set(ns.OPT_IN_SKILLS)
    assert (ops.plan, ops.review_top_k, ops.diversity_lambda) == (v2.plan, v2.review_top_k, v2.diversity_lambda)
