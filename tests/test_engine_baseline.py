"""Phase 0 baseline tools: benchmarks/engine_baseline.py and persona_run.py."""
from __future__ import annotations

import pytest

from benchmarks import engine_baseline as eb


def _idea(mt="empirical_study", nl="substantial", **kw):
    d = {"title": "t", "methodology_type": mt, "novelty_level": nl, "execution_meta": {}}
    d.update(kw)
    return d


def _pa(verdict, answered=("arxiv",), offline=False):
    return {"execution_meta": {"prior_art": {"verdict": verdict, "sources_answered": list(answered),
                                              "offline": offline}}}


def test_grid_coverage_counts_distinct_cells():
    ideas = [_idea(), _idea(), _idea("system_design"), _idea("system_design", "moderate"),
             _idea("not_a_type")]
    assert eb.grid_coverage(ideas) == pytest.approx(3 / 21)
    assert eb.grid_coverage([]) == 0


def test_verified_new_needs_a_check_that_answered():
    assert eb.is_verified_new(_idea(**_pa("open")))
    assert not eb.is_verified_new(_idea(**_pa("related")))
    assert not eb.is_verified_new(_idea(**_pa("open", answered=())))        # no source answered
    assert not eb.is_verified_new(_idea(**_pa("open", offline=True)))
    assert not eb.is_verified_new(_idea(**_pa("unchecked")))
    assert not eb.is_checked(_idea())
    assert eb.is_checked(_idea(**_pa("published")))


def test_card_label_counts_as_a_check():
    assert eb.is_verified_new(_idea(novelty_label={"label": "new"}))
    assert eb.is_checked(_idea(novelty_label={"label": "known"}))
    assert not eb.is_verified_new(_idea(novelty_label={"label": "adjacent"}))
    assert not eb.is_checked(_idea(novelty_label={"label": "unchecked"}))
    # novelty_agents (PR #23) stamps a display string and says whether it was checked.
    assert eb.is_verified_new(_idea(novelty_label="New"))
    assert not eb.is_checked(_idea(novelty_label="New", execution_meta={"agents": {"label_checked": False}}))


def test_streamed_previews_set_first_shown():
    events = [{"t": 0.0, "phase": "start"}, {"t": 30.0, "phase": "skill", "ok": True, "n": 1,
                                             "elapsed": 30.0, "preview": [{"title": "x"}]},
              {"t": 90.0, "phase": "done"}]
    assert eb.timing(events, 90.0)["first_shown_s"] == 30.0


def test_one_line_why():
    assert eb.is_one_line("Uses bird flocking rules to route delivery drones.")
    assert not eb.is_one_line("")
    assert not eb.is_one_line("First sentence. Second sentence.")
    assert not eb.is_one_line(" ".join(["word"] * (eb.WHY_MAX_WORDS + 1)))
    swarm_idea = {"execution_meta": {"swarm": {"why_novel": "Short claim."}}}
    assert eb.why_text(swarm_idea) == "Short claim."
    assert eb.why_text({"why_new": "Top-level wins.", **swarm_idea}) == "Top-level wins."


def test_evidence_relevance_and_routes():
    ideas = [{"execution_meta": {"swarm": {"evidence": [{"similarity": 0.5}, {"similarity": 0.1}]}}},
             {"method_routes": [1, 2, 3]}]
    assert eb.evidence_relevance(ideas) == pytest.approx(0.5)
    assert eb.evidence_relevance([{}]) is None
    assert eb.routes_3plus(ideas) == pytest.approx(0.5)


def test_timing_reads_strategist_scouts_and_done():
    events = [{"t": 0.0, "phase": "start"}, {"t": 10.0, "phase": "plan"},
              {"t": 90.0, "phase": "skill", "ok": True, "n": 2, "elapsed": 60.0},
              {"t": 90.0, "phase": "skill", "ok": True, "n": 2, "elapsed": 75.0},
              {"t": 300.0, "phase": "done"}]
    t = eb.timing(events, 301.0)
    assert t == {"first_ready_s": 70.0, "first_shown_s": 300.0, "done_s": 300.0}
    # An idea streamed to the screen early moves first_shown_s.
    t = eb.timing(events + [{"t": 72.0, "phase": "idea_shown"}], 301.0)
    assert t["first_shown_s"] == 72.0
    assert eb.timing([], 5.0) == {"first_ready_s": None, "first_shown_s": None, "done_s": 5.0}


def test_saved_real_runs_load_and_summarise():
    runs = eb.load_saved_runs()
    assert runs, "benchmarks/results/real_* should hold the saved real-model runs"
    rows = [eb.run_metrics(r) for r in runs]
    assert all(0 <= r["grid_coverage"] <= 1 for r in rows)
    md = eb.to_markdown(eb.summarise(rows))
    assert md.startswith("| arm | runs |") and "grid_coverage" in md


def test_stub_runs_go_through_the_real_swarm():
    rows = [eb.run_metrics(r) for r in eb.stub_runs(presets=("quick",), topics=("tiny topic",))]
    assert rows[0]["n"] >= 1 and rows[0]["done_s"] is not None


def test_persona_run_founder_end_to_end():
    import db
    import novelty_swarm
    from benchmarks import persona_run as pr
    before = (db._DB_PATH, novelty_swarm._resolve_client)
    founder = next(p for p in pr.PERSONAS if p.key == "founder")
    r = pr.run_persona(founder)
    assert (db._DB_PATH, novelty_swarm._resolve_client) == before      # state restored
    assert r["errors"] == [] and r["actions_to_ideas"] == 2
    assert r["ideas_shown"] >= 3 and r["checks"]["ideas_shown"]
    assert set(r["needs_met"]) <= set(r["needs"])
    assert "| check |" in pr.to_markdown([r])


def test_jargon_ignores_model_prose():
    from benchmarks import persona_run as pr
    ideas = [{"title": "A Pareto ablation study of things"}]
    text = pr._strip_idea_text("Header with prior-art. A Pareto ablation study of things", ideas)
    assert pr.jargon_hits(text) == {"prior-art": 1}


def test_relabel_saved_uses_live_papers_without_a_model(monkeypatch):
    import literature

    def fake(self, query, limit=6, *, agent="", purpose=""):
        return [], {"via": "live", "answered": ["openalex"]}
    monkeypatch.setattr(literature.LiteratureTool, "search_with_status", fake)
    run = {"arm": "v2", "ideas": [_idea(title="a"), _idea(title="b")]}
    out = eb.relabel_saved([run], top_k=1)
    assert out[0]["arm"] == "v2+labels" and "novelty_check" not in run["ideas"][0]   # input untouched
    m = eb.run_metrics(out[0])
    assert m["verified_new"] == 0.5 and m["checked"] == 0.5
