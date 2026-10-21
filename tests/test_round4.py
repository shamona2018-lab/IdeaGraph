"""Round four: revive operator, per-operator bench arms, plain-language
creative moves in Power mode, and the phone share card."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import creative_ops as co
import novelty_swarm as ns
import novelty_swarm_ui as ui

SHARE_APP = str(Path(__file__).resolve().parent / "_share_app.py")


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


# ── revive ───────────────────────────────────────────────────────────────────

def test_listed_papers_reads_the_swarm_brief():
    t = ns.fenced_topic("battery recycling", [], [{"title": "Lithium recovery at scale"}, {"title": "Urban mining pilots"}])
    assert co.listed_papers(t) == ["Lithium recovery at scale", "Urban mining pilots"]
    assert co.listed_papers("battery recycling") == []


def test_revive_cites_only_listed_papers():
    t = ns.fenced_topic("battery recycling", [], [{"title": "Lithium recovery at scale"}])
    reply = {"ideas": [dict(_idea("Try again with cheaper sensors"), source_title="Lithium recovery at scale",
                            why_it_failed="too costly", what_changed="sensors are 10x cheaper"),
                       dict(_idea("Made-up revival"), source_title="A paper that was never listed")]}
    out = co.revive_batch(t, _Client(reply), n=3)
    assert [o["title"] for o in out] == ["Try again with cheaper sensors"]
    m = out[0]["execution_meta"]
    assert m["revived_from"] == "Lithium recovery at scale" and m["what_changed"] == "sensors are 10x cheaper"
    assert out[0]["source_strategy"] == "V" and out[0]["topic"] == "battery recycling"


def test_revive_refuses_to_run_without_a_real_source():
    with pytest.raises(ValueError):
        co.revive_batch("battery recycling", _Client({"ideas": [_idea("x")]}), n=2)
    assert co.revive_batch("t", None, n=2, papers=["P"]) == []
    assert co.revive_batch("t", _Client("not json"), n=2, papers=["P"]) == []


def test_revive_is_a_registered_opt_in_skill():
    assert "revive" in ns.SKILLS and "revive" in ns.OPT_IN_SKILLS and "revive" not in ns.DEFAULT_SKILLS
    import lineage
    assert lineage.operator_of({"source_strategy": "V", "execution_meta": {"regen_mode": "revive"}}) in ("revive", "v")


def test_swarm_reports_why_revive_made_nothing():
    cfg = ns.SwarmConfig(skills=("revive",), n_per_skill=1, crossover_pairs=0, lit_tool=False)
    res = ns.run_swarm("battery recycling", cfg, claude_client=ui.demo_client())
    assert "no papers in the brief" in (res.skill_stats["revive"].error or "")


# ── bench arms and the picker ────────────────────────────────────────────────

def test_per_operator_arms():
    from benchmarks import novelty_bench as nb
    v2 = nb.arm_config("v2")
    assert set(nb.arm_config("v2+scamper").skills) - set(v2.skills) == {"scamper"}
    assert set(nb.arm_config("v2+revive").skills) - set(v2.skills) == {"revive"}
    assert nb.arm_config("v2+analogy").skills == v2.skills          # already in v2: unchanged
    with pytest.raises(ValueError):
        nb.arm_config("v2+nonsense")


def test_bench_rows_carry_map_coverage_for_every_arm(tmp_path):
    from benchmarks import novelty_bench as nb
    rows, _sets = nb.run_arms(["battery recycling"], ["v2+scamper"], ui.demo_client(), False, tmp_path)
    r = rows[0]
    assert "error" not in r and 0 <= r["map_coverage"] <= 1 and r["operators_kept"] >= 1
    assert "operators_kept" in nb.to_markdown(rows)


def test_creative_moves_are_described_in_plain_words():
    for sid in ns.SKILLS:
        line = ui._skill_plain(sid)
        assert ": " in line and len(line.split(": ", 1)[1].split()) >= 5, line
    assert "stalled" in ui._skill_plain("revive")


# ── share card on a phone ────────────────────────────────────────────────────

def test_share_page_shows_the_plain_card(fresh_db, monkeypatch):
    from streamlit.testing.v1 import AppTest
    uid = fresh_db.register_user("share_user", "a-long-test-password")
    idea = _idea("Battery passports for small towns",
                 motivation="m", why_new="Nobody has tied passports to kerbside pickup.",
                 plain_summary="A passport per battery. Towns scan it at pickup.",
                 novelty_label="Adjacent",
                 novelty_check={"label": "adjacent", "closest": [{"title": "Battery passports in the EU",
                                                                    "url": "https://arxiv.org/abs/1"}]},
                 method_routes=[{"name": "Pilot", "approach": "one town"}, {"name": "Survey", "approach": "ask"},
                                {"name": "Model", "approach": "simulate"}])
    token = fresh_db.create_share_token(uid, idea, "battery recycling in small towns")
    monkeypatch.setenv("SHARE_TOKEN", token)
    at = AppTest.from_file(SHARE_APP, default_timeout=120).run()
    assert not at.exception, [e.value for e in at.exception]
    text = " ".join(str(m.value) for m in at.markdown)
    assert "Why this is new." in text and "Ways to do it" in text and "Closest paper" in text
    assert "Battery passports in the EU" in text
    assert [str(m.label) for m in at.metric] == ["Kind of work", "Size of step"]
    assert any("own topic" in str(b.label) for b in at.button)
