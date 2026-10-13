"""
Tests for the offline paper index (cited nearest papers without network)
and for real swarm runs counting against the monthly plan.
"""
from __future__ import annotations

import json

import pytest

import novelty_swarm as ns
import paper_index
from tests.test_novelty_swarm_v3 import _Client, _cfg, _idea, skills  # noqa: F401


# ── Paper index ──────────────────────────────────────────────────────────────

def test_seed_index_ships_real_papers_with_links():
    papers = paper_index.load()
    assert len(papers) >= 50
    assert all(p["title"] for p in papers)
    assert sum(1 for p in papers if p["url"].startswith("https://arxiv.org/abs/")) >= 40
    assert not any(p["venue"].startswith("per arXiv comment") for p in papers)


def test_nearest_ranks_by_similarity_and_drops_noise():
    near = paper_index.nearest("rubric reward models for interpretable multi-agent alignment of LLM agents", k=3)
    assert near and near[0]["title"].startswith("ARCANE")
    assert near == sorted(near, key=lambda p: -p["similarity"])
    assert paper_index.nearest("zzzz qqqq", k=3) == []
    assert paper_index.nearest("", k=3) == []


def test_remember_grows_the_index_without_duplicates(tmp_path):
    p = str(tmp_path / "idx.jsonl")
    hits = [{"title": "Bee waggle routing for packet networks", "abstract": "foraging signals as routing",
             "url": "https://example.org/bee", "year": 2024, "source": "openalex"},
            {"title": "bee waggle routing for packet networks!"},            # same title, other case
            {"title": ""}]
    assert paper_index.remember(hits, p) == 1
    assert paper_index.remember(hits, p) == 0
    papers = paper_index.load(p)
    assert any(x["title"].startswith("Bee waggle") for x in papers)
    assert paper_index.nearest("waggle dance routing of packets", k=1, papers=papers)[0]["url"] == "https://example.org/bee"


def test_live_prior_art_hits_are_cached(monkeypatch, tmp_path):
    import prior_art
    monkeypatch.setenv("IDEAGRAPH_PAPER_INDEX", str(tmp_path / "idx.jsonl"))
    fake = [prior_art.PriorArtHit(source="openalex", id="W1", title="Graph sparsifiers for streaming joins",
                                  abstract="streaming joins with sparsifiers", url="https://example.org/w1")]
    monkeypatch.setitem(prior_art._ADAPTERS, "openalex", lambda q, n: list(fake))
    prior_art.generate_prior_art_report(_idea("streaming joins via sparsifiers"), sources=("openalex",),
                                        prefer_dense=False)
    assert any(p["title"] == "Graph sparsifiers for streaming joins" for p in paper_index.load())


# ── Swarm evidence stage ─────────────────────────────────────────────────────

def test_swarm_cites_nearest_papers_without_scoring_them(skills, monkeypatch):
    papers = [{"title": "Alpha method for clinical notes", "abstract": "alpha method alpha motivation",
               "url": "https://example.org/a", "year": 2023, "venue": "ACL", "source": "seed"}]
    monkeypatch.setattr(paper_index, "load", lambda path=None: list(papers))
    off = ns.run_swarm("clinical NLP", _cfg(), claude_client=_Client())
    res = ns.run_swarm("clinical NLP", _cfg(evidence=True), claude_client=_Client())
    by = {c.skill: c for c in res.candidates}
    assert by["analogy"].evidence[0]["url"] == "https://example.org/a"      # "alpha" ideas match
    assert "Nearest paper in the offline index" in by["analogy"].why_novel
    assert "prior_art" not in by["analogy"].scores                          # evidence, not a score
    assert [c.composite for c in res.candidates] == [c.composite for c in off.candidates]
    assert res.evidence_index_size == 1
    assert by["analogy"].idea["execution_meta"]["swarm"]["evidence"][0]["title"].startswith("Alpha")
    assert "Nearby paper." in ns.result_to_markdown(res)
    assert all(not c.evidence for c in off.candidates)


def test_presets_turn_evidence_on():
    import novelty_swarm_ui as ui
    assert all(ui.config_for(p).evidence for p in ("quick", "balanced", "deep"))


# ── Swarm runs count against the plan ────────────────────────────────────────

class _Quota:
    def __init__(self, allow=True):
        self.allow, self.acquired, self.released = allow, 0, []

    def try_acquire_run(self, uid):
        self.acquired += 1
        return (True, "") if self.allow else (False, "Quota exceeded: 5/5 runs used.")

    def release_run(self, uid, success):
        self.released.append(success)


@pytest.fixture
def quota(monkeypatch):
    import production_optimization as po
    monkeypatch.setenv("IDEAGRAPH_SWARM_COUNTS_AS_RUN", "1")
    q = _Quota()
    monkeypatch.setattr(po, "get_quota_enforcer", lambda: q)
    return q


def test_reserve_plan_run(quota, monkeypatch):
    import novelty_swarm_ui as ui
    assert ui.reserve_plan_run(None) == (True, "", False)                   # signed out: not counted
    assert ui.reserve_plan_run(3) == (True, "", True)
    ui.release_plan_run(3, produced=True)
    assert quota.released == [True]
    quota.allow = False
    ok, msg, reserved = ui.reserve_plan_run(3)
    assert not ok and not reserved and "Demo mode" in msg
    monkeypatch.setenv("IDEAGRAPH_SWARM_COUNTS_AS_RUN", "0")
    assert ui.reserve_plan_run(3) == (True, "", False)


def _launch(at):
    at.button(key="_swarm_run").click().run(timeout=60)
    return at


def _app(monkeypatch, client):
    from streamlit.testing.v1 import AppTest
    import novelty_swarm_ui as ui
    monkeypatch.setattr(ui, "provider_ready", lambda: True)
    monkeypatch.setattr(ns, "_resolve_client", lambda c: client)
    at = AppTest.from_file("_swarm_app.py", default_timeout=60)
    at.session_state["user_id"] = 9
    at.run()
    at.toggle(key="_swarm_demo").set_value(False)
    at.radio(key="_swarm_preset").set_value("quick")
    at.run()
    return at


def test_real_swarm_run_uses_a_plan_run(quota, monkeypatch):
    import novelty_swarm_ui as ui
    monkeypatch.setattr(ns, "_resolve_skill_fn",
                        lambda skill: (lambda topic, claude_client=None, n=1, **kw:
                                       [_idea(f"{skill.id} idea {i}", method=f"{skill.id} " * 9)
                                        for i in range(n)]))
    at = _launch(_app(monkeypatch, ui.demo_client()))
    assert quota.acquired == 1 and quota.released == [True]
    assert at.session_state["_swarm_result"]["candidates"]


def test_refused_quota_blocks_the_run(quota, monkeypatch):
    import novelty_swarm_ui as ui
    quota.allow = False
    at = _launch(_app(monkeypatch, ui.demo_client()))
    assert any("Quota exceeded" in str(w.value) for w in at.warning)
    assert "_swarm_result" not in at.session_state
    assert quota.released == []


def test_on_by_default_and_env_turns_it_off(monkeypatch):
    import novelty_swarm_ui as ui
    monkeypatch.delenv("IDEAGRAPH_SWARM_COUNTS_AS_RUN", raising=False)
    assert ui.swarm_counts_as_run() is True
    monkeypatch.setenv("IDEAGRAPH_SWARM_COUNTS_AS_RUN", "0")
    assert ui.swarm_counts_as_run() is False
    assert ui.reserve_plan_run(3) == (True, "", False)


def test_demo_run_never_touches_the_plan(quota):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file("_swarm_app.py", default_timeout=60)
    at.session_state["user_id"] = 9
    at.run()
    at.toggle(key="_swarm_demo").set_value(True)
    at.radio(key="_swarm_preset").set_value("quick")
    at.run()
    _launch(at)
    assert quota.acquired == 0
