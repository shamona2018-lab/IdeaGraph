"""
Tests for novelty_agents.py (the named-agent novelty swarm). No network and
no real model: a fake client answers each agent by its prompt, operator
modules are faked, and the literature tool is a stub returning fixed papers.
"""
from __future__ import annotations

import json
import re

import pytest

import novelty_agents as na
import novelty_swarm as ns
from novelty_agents import AgentsConfig, run_novelty_agents
from novelty_swarm import SwarmError


# ── Fakes ────────────────────────────────────────────────────────────────────

class _Resp:
    def __init__(self, text, success=True):
        self.text, self.success = text, success
        self.error = None if success else "fail"
        self.cost_usd = 0.0


PAPERS = [
    {"title": "Contrastive pretraining for clinical notes", "year": 2023, "url": "https://ex.org/1",
     "abstract": "Augmentation improves F1.", "via": "live", "source": "arxiv"},
    {"title": "Augmentation hurts rare clinical entities", "year": 2024, "url": "https://ex.org/2",
     "abstract": "Augmentation lowers F1 on rare classes.", "via": "live", "source": "openalex"},
    {"title": "Federated learning for hospital records", "year": 2022, "url": "https://ex.org/3",
     "abstract": "Federated training across sites.", "via": "live", "source": "crossref"},
]


class _Lit:
    """Stands in for literature.LiteratureTool."""

    def __init__(self, papers=PAPERS, via="live"):
        self.papers = [dict(p, via=via) for p in papers]
        self.log = []

    def search(self, query, limit=6, agent="", purpose=""):
        self.log.append({"agent": agent, "query": query, "purpose": purpose, "via": self.papers[0]["via"] if self.papers else "none"})
        return [dict(p) for p in self.papers[:limit]]

    def summary(self):
        return {"searches": len(self.log), "by_via": {}, "web_cost_usd": 0.0}


def _idea_json(title, **kw):
    d = {"title": title, "motivation": f"Motivation for {title} because current methods fail.",
         "hypothesis": f"{title} improves F1 by at least 5 points.",
         "method": f"Train and compare {title} against three baselines with ablations.",
         "resources": "1 GPU", "expected_outcome": "Higher F1.", "risk_assessment": "Domain shift.",
         "methodology_type": "empirical_study", "novelty_level": "moderate"}
    d.update(kw)
    return d


METHODS = ["empirical_study", "theoretical_analysis", "system_design", "dataset_creation"]


class _Client:
    """Answers each agent by what its prompt asks for. Title words steer the
    judges: HIGH → novel and surprising, KILL → fatal objection, OLD → Known."""

    def __init__(self, fail_seats=(), bad_citation=False):
        self.calls = []
        self.fail_seats = set(fail_seats)
        self.bad_citation = bad_citation

    def is_configured(self):
        return True

    def call(self, system="", user="", **kw):
        self.calls.append({"system": system, "user": user, **kw})
        title = (re.search(r"Title:\s*(.+)", user) or [None, ""])[1] if "Title:" in user else ""
        seat = re.search(r"Panel seat:\s*(.+)", user)
        if seat:
            s = seat.group(1).strip()
            if s in self.fail_seats:
                return _Resp("", success=False)
            hi, kill, old = "HIGH" in title, "KILL" in title, "OLD" in title
            if s == "Novelty Judge":
                return _Resp(json.dumps({"label": "Known" if old else ("New" if hi else "Adjacent"),
                                         "closest": "[P1]", "novelty": 0.95 if hi else 0.4,
                                         "surprise": 0.9 if hi else 0.3, "why_new": f"Unlike [P1], {title}."}))
            if s == "Feasibility Judge":
                return _Resp(json.dumps({"feasibility": 0.3 if hi else 0.8, "risk": "high" if hi else "low",
                                         "data_needs": "public", "cost": "mid", "blocker": "labels"}))
            if s == "UX Critic":
                return _Resp(json.dumps({"plain_one_liner": f"Plain: {title}", "jargon": ["F1"],
                                         "clarity": 0.7, "would_click": 0.8 if hi else 0.5}))
            if s == "Contrarian":
                return _Resp(json.dumps({"objection": "A cheap baseline would match it", "kill_test": "Run BM25",
                                         "closest_work": "none", "severity": 0.95 if kill else 0.3,
                                         "survives": "no" if kill else "yes"}))
        if "Map this topic into" in user:
            n = int(re.search(r"into (\d+) distinct", user).group(1))
            return _Resp(json.dumps({"angles": [
                {"angle": f"angle {i}", "assumption": f"assumption {i}", "far_domain": f"domain {i}",
                 "query": f"query {i}"} for i in range(n)]}))
        if "Write one idea for this angle" in user:
            i = int(re.search(r"Angle: angle (\d+)", user).group(1))
            t = ["HIGH explorer leap", "Explorer steady idea", "KILL explorer gamble", "OLD explorer rerun"][i % 4]
            return _Resp(json.dumps(_idea_json(f"{t} {i}", methodology_type=METHODS[i % 4],
                                               revived_seed="whatever")))
        if "Find " in user and "gaps" in user:
            cite2 = "[P9]" if self.bad_citation else "[P2]"
            return _Resp(json.dumps({"gaps": [
                {"kind": "contradiction", "gap": "[P1] and [P2] disagree on augmentation",
                 "evidence": [{"claim": "aug helps", "paper": "[P1]"}, {"claim": "aug hurts", "paper": cite2}],
                 "deciding_experiment": "vary class rarity", "status": "found",
                 "idea": _idea_json("Gap idea on rare entities", methodology_type="dataset_creation")},
                {"kind": "stale_thread", "gap": "nobody retried X", "evidence": [], "status": "found",
                 "deciding_experiment": "retry X", "idea": _idea_json("Gap idea stale thread")},
            ]}))
        if "Write three different method routes" in user:
            return _Resp(json.dumps({"routes": [
                {"name": f"route {k}", "approach": "do it", "data_needed": "public", "main_risk": "r",
                 "first_experiment": "run 2 weeks, 3 points", "trade_off": "t"} for k in range(4)]}))
        if "splice plan" in system or "offspring" in system:
            return _Resp(json.dumps(_idea_json("Synth child idea", methodology_type="system_design")))
        return _Resp(json.dumps(_idea_json("Generic idea")))


@pytest.fixture
def fake_ops(monkeypatch):
    """Analogy and TRIZ operators: return n ideas and record the system
    prompt they were called with (to check the Analogist's voice)."""
    seen = []

    def resolver(skill):
        def fn(topic, claude_client=None, n=1, **kw):
            r = claude_client.call(system=f"OPERATOR {skill.id}", user="probe", max_tokens=10)
            seen.append(claude_client.calls[-1]["system"] if hasattr(claude_client, "calls") else
                        getattr(claude_client, "_inner").calls[-1]["system"])
            return [_idea_json(f"{skill.label} idea {i}", methodology_type="interdisciplinary_bridge")
                    for i in range(n)]
        return fn

    monkeypatch.setattr(ns, "_resolve_skill_fn", resolver)
    return seen


def _cfg(**kw):
    base = dict(n_angles=4, n_gaps=2, n_analogy=1, n_triz=1, keep=6, method_top_k=2,
                synth_pairs=1, seeds_kept=4, max_workers=4)
    base.update(kw)
    return AgentsConfig(**base)


# ── Skill files ──────────────────────────────────────────────────────────────

def test_all_nine_agents_load_from_skill_files():
    agents = na.load_agents()
    assert set(na.AGENT_ORDER) <= set(agents)
    assert agents["contrarian"].stage == "attack"
    assert agents["novelty_judge"].stage == "judge" and agents["novelty_judge"].weight > 0
    assert agents["analogist"].engine == ("analogy", "contradiction")
    assert agents["synthesizer"].engine == ("crossover",)
    for a in agents.values():
        assert a.prompt and a.prior and a.path.endswith(".md")
        assert a.prior in a.system()


def test_skill_file_errors_are_clear(tmp_path):
    with pytest.raises(na.AgentSkillError, match="front matter"):
        na.parse_skill_file("no front matter")
    with pytest.raises(na.AgentSkillError, match="stage"):
        na.parse_skill_file("---\nname: x\nstage: dance\n---\nbody")
    with pytest.raises(na.AgentSkillError, match="number"):
        na.parse_skill_file("---\nname: x\nstage: judge\nweight: lots\n---\nbody")
    (tmp_path / "README.md").write_text("# not a skill")
    (tmp_path / "x.md").write_text("---\nname: x\nstage: judge\nweight: 0.3\n---\nYou judge.")
    got = na.load_agents(str(tmp_path))
    assert list(got) == ["x"] and got["x"].weight == 0.3


def test_missing_skill_file_stops_the_run(tmp_path):
    (tmp_path / "x.md").write_text("---\nname: explorer\nstage: scout\n---\nYou explore.")
    with pytest.raises(SwarmError, match="Missing agent skill"):
        run_novelty_agents("t", AgentsConfig(skill_dir=str(tmp_path)), claude_client=_Client())


# ── Panel aggregation ────────────────────────────────────────────────────────

def test_no_seat_carries_more_than_the_cap():
    w = na.capped_weights({"a": 10.0, "b": 1.0, "c": 1.0, "d": 1.0}, ["a", "b", "c", "d"])
    assert abs(sum(w.values()) - 1.0) < 1e-9
    assert max(w.values()) <= na.MAX_SEAT_SHARE + 1e-9
    two = na.capped_weights({"a": 10.0, "b": 1.0}, ["a", "b"])
    assert two == {"a": 0.5, "b": 0.5}          # cannot stay under 40% with two seats: equal


def test_panel_rewards_a_split_over_a_bland_consensus():
    raw = {"novelty_judge": {"bland": 0.55, "split": 0.95, "c": 0.5},
           "feasibility_judge": {"bland": 0.55, "split": 0.2, "c": 0.5},
           "ux_critic": {"bland": 0.55, "split": 0.5, "c": 0.5},
           "contrarian": {"bland": 0.55, "split": 0.4, "c": 0.5}}
    out = na.panel_scores(raw, dict(na.DEFAULT_SEAT_WEIGHTS), surprise_weight=0.3)
    assert out["split"]["surprise_bonus"] > 0.05
    assert out["bland"]["surprise_bonus"] == 0.0          # everyone agrees: no bonus
    assert out["split"]["panel"] == pytest.approx(out["split"]["consensus"] + out["split"]["surprise_bonus"], abs=1e-3)
    assert out["split"]["dissent"] in ("novelty_judge", "feasibility_judge")
    zero = na.panel_scores(raw, dict(na.DEFAULT_SEAT_WEIGHTS), surprise_weight=0.0)
    assert zero["split"]["surprise_bonus"] == 0.0


def test_abstaining_seat_drops_out_for_that_idea():
    raw = {"novelty_judge": {"a": 0.9, "b": 0.1}, "feasibility_judge": {"a": 0.5}}
    out = na.panel_scores(raw, dict(na.DEFAULT_SEAT_WEIGHTS))
    assert set(out["b"]["seats"]) == {"novelty_judge"}
    assert set(out["a"]["seats"]) == {"novelty_judge", "feasibility_judge"}


# ── A full run ───────────────────────────────────────────────────────────────

def test_full_round_ranks_labels_maps_and_keeps_seeds(fake_ops):
    client = _Client()
    events = []
    res = run_novelty_agents("clinical NER", _cfg(), claude_client=client,
                             on_event=events.append, literature_tool=_Lit())
    titles = [c.title for c in res.candidates]
    assert 1 <= len(titles) <= 6
    # The surprising idea wins despite the Feasibility Judge disliking it.
    assert "HIGH" in titles[0]
    top = res.candidates[0]
    assert top.idea["novelty_label"] == "New"
    assert top.scores["surprise_bonus"] > 0
    assert top.idea["execution_meta"]["agents"]["closest_paper"]["title"] == PAPERS[0]["title"]
    assert "Plain:" in top.why_novel and "Contrarian" in top.why_novel
    # Method routes: exactly three per top idea, only for the top k.
    assert [len(c.idea.get("method_routes") or []) for c in res.candidates[:2]] == [3, 3]
    assert all(not c.idea.get("method_routes") for c in res.candidates[2:])
    # Map, seeds, gaps.
    assert res.map["filled"] >= 2 and 0 < res.map["coverage"] <= 1
    assert res.seeds and all(s["lost_because"] for s in res.seeds)
    found = [g for g in res.gaps if g["kind"] == "contradiction"]
    assert found and found[0]["status"] == "found" and len(found[0]["evidence"]) == 2
    stale = [g for g in res.gaps if g["kind"] == "stale_thread"]
    assert stale and stale[0]["status"] == "hypothesised"      # "found" with no evidence is downgraded
    # The Analogist's operators heard its skill prompt first.
    analogist = na.load_agents()["analogist"]
    assert fake_ops and all(s.startswith(analogist.prompt[:40]) and "OPERATOR" in s for s in fake_ops)
    # Every agent appears on the scoreboard; calls are counted.
    assert set(res.skill_stats) == set(na.AGENT_ORDER)
    assert res.llm_calls == len(client.calls)
    assert res.judge_mode == "llm"
    phases = {e["phase"] for e in events}
    assert {"start", "explore", "literature", "scout", "panel", "map", "methods", "done"} <= phases
    json.dumps(res.to_dict(), default=str)


def test_synthesizer_crosses_a_winner_with_a_losing_seed(fake_ops):
    client = _Client()
    res = run_novelty_agents("clinical NER", _cfg(keep=3, synth_pairs=1), claude_client=client,
                             literature_tool=_Lit())
    assert res.skill_stats["synthesizer"].produced == 1
    kids = [c for c in res.candidates if c.skill == "synthesizer"] + \
           [s for s in res.seeds if s["agent"] == "synthesizer"]
    assert kids, "the child is on the list or kept as a seed"
    cross = [c for c in client.calls if "offspring" in c["system"]]
    synth = na.load_agents()["synthesizer"]
    assert cross and cross[0]["system"].startswith(synth.prompt[:40])
    # The two parents come from different agents.
    child = kids[0]
    parents = child.parents if hasattr(child, "parents") else child["idea"]["synthesized_from"]
    assert len(parents) == 2 and parents[0] != parents[1]


def test_contrarian_kill_demotes_unless_the_idea_is_new(fake_ops):
    res = run_novelty_agents("clinical NER", _cfg(keep=12), claude_client=_Client(),
                             literature_tool=_Lit())
    killed = next(c for c in res.candidates if "KILL" in c.title)
    assert any("contrarian kill" in n for n in killed.notes)
    assert killed.idea["execution_meta"]["agents"]["survives"] == "no"


def test_without_a_paper_search_labels_are_unchecked(fake_ops):
    res = run_novelty_agents("clinical NER", _cfg(lit_tool=False), claude_client=_Client())
    labels = {c.idea["novelty_label"] for c in res.candidates}
    assert labels == {"Unchecked"}
    assert res.papers == [] and all(g["status"] == "hypothesised" for g in res.gaps)


def test_offline_index_papers_do_not_count_as_a_check(fake_ops):
    res = run_novelty_agents("clinical NER", _cfg(), claude_client=_Client(),
                             literature_tool=_Lit(via="offline_index"))
    assert {c.idea["novelty_label"] for c in res.candidates} == {"Unchecked"}


def test_unresolvable_citation_is_dropped_and_gap_downgraded(fake_ops):
    res = run_novelty_agents("clinical NER", _cfg(), claude_client=_Client(bad_citation=True),
                             literature_tool=_Lit())
    g = next(g for g in res.gaps if g["kind"] == "contradiction")
    assert len(g["evidence"]) == 1 and g["status"] == "hypothesised"


def test_second_round_revives_seeds_and_aims_at_empty_cells(fake_ops):
    client = _Client()
    res = run_novelty_agents("clinical NER", _cfg(rounds=2, keep=4), claude_client=client,
                             literature_tool=_Lit())
    maps = [c["user"] for c in client.calls if "Map this topic into" in c["user"]]
    assert len(maps) == 2
    assert "Seeds that lost" in maps[1] and "no idea yet in these cells" in maps[1]
    revived = [c for c in client.calls if "Seed to revive:" in c["user"]]
    assert revived
    assert len(res.rounds_run) == 2


def test_seeds_from_an_earlier_run_reach_the_explorer(fake_ops):
    client = _Client()
    seeds = [{"title": "Old losing idea", "lost_because": "too vague", "idea": _idea_json("Old losing idea")}]
    run_novelty_agents("clinical NER", _cfg(), claude_client=client, seeds=seeds, literature_tool=_Lit())
    assert any("Old losing idea" in c["user"] and "too vague" in c["user"] for c in client.calls)


def test_a_failing_seat_abstains_and_all_failing_falls_back(fake_ops):
    res = run_novelty_agents("clinical NER", _cfg(), claude_client=_Client(fail_seats={"Contrarian"}),
                             literature_tool=_Lit())
    assert res.candidates and "robustness" not in res.candidates[0].scores
    assert res.skill_stats["contrarian"].error
    seats = {"Novelty Judge", "Feasibility Judge", "UX Critic", "Contrarian"}
    res2 = run_novelty_agents("clinical NER", _cfg(), claude_client=_Client(fail_seats=seats),
                              literature_tool=_Lit())
    assert res2.candidates and res2.judge_mode == "heuristic"


def test_run_refuses_without_topic_or_client():
    with pytest.raises(SwarmError):
        run_novelty_agents("  ", claude_client=_Client())
    with pytest.raises(SwarmError, match="No LLM provider"):
        run_novelty_agents("t", claude_client=None)


def test_markdown_report(fake_ops):
    res = run_novelty_agents("clinical NER", _cfg(), claude_client=_Client(), literature_tool=_Lit())
    md = na.result_to_markdown(res)
    assert md.startswith("# Novelty agents: clinical NER") and "First experiment" in md


# ── Stand-in model and the benchmark arm ─────────────────────────────────────

def test_runs_end_to_end_on_the_stand_in_model():
    from novelty_swarm_ui import demo_client
    res = run_novelty_agents("few-shot learning for rare diseases", AgentsConfig(keep=8),
                             claude_client=demo_client())
    assert res.candidates and res.judge_mode == "llm"
    assert len({c.composite for c in res.candidates}) > 1      # seats score ideas differently
    assert res.candidates[0].idea.get("method_routes")


def test_benchmark_has_agent_arms(tmp_path):
    from benchmarks import novelty_bench as nb
    from novelty_swarm_ui import demo_client
    assert {"agents", "agents2"} <= set(nb.ARMS)
    rows, sets = nb.run_arms(["few-shot learning"], ["agents"], demo_client(), save_dir=tmp_path)
    r = rows[0]
    assert r["set"] == "agents" and r["n"] > 0 and "error" not in r
    assert 0 < r["map_coverage"] <= 1 and r["with_routes"] >= 1
    assert r["agents_ok"] >= 5
    saved = list(tmp_path.glob("agents_*.json"))
    assert saved
    # Saved sets reload as an arm like any other.
    again, _ = nb.run_arms(["few-shot learning"], ["agents"], None, save_dir=None,
                           reuse=nb.load_arm_files(tmp_path))
    assert again[0].get("reused") and again[0]["agents_ok"] >= 5
