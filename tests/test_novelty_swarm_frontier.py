"""
Tests for the swarm's frontier stages: strategist angles, novelty review,
revision and the diversity-aware final order. No network, no real LLM.
"""
from __future__ import annotations

import json

import pytest

import novelty_swarm as ns
from novelty_swarm import SwarmConfig, SwarmCandidate, SwarmSkill


class _Resp:
    def __init__(self, text, success=True):
        self.text, self.success, self.error, self.cost_usd = text, success, None if success else "fail", 0.0


class _RoleClient:
    """Answers by role (system prompt). Knobs let tests control verdicts and
    whether a revision helps."""

    def __init__(self, verdict="revise", revision_helps=True, angles=3, fail_roles=()):
        self.calls = []
        self.verdict = verdict
        self.revision_helps = revision_helps
        self.angles = angles
        self.fail_roles = set(fail_roles)

    def is_configured(self):
        return True

    def call(self, system, user, **kw):
        role = ("strategist" if "strategist agent" in system else
                "review" if "supervisor panel" in system else
                "revise" if "reviser agent" in system else
                "judge" if "judge agent" in system else "other")
        self.calls.append((role, user))
        if role in self.fail_roles:
            return _Resp("", success=False)
        if role == "strategist":
            return _Resp(json.dumps({"angles": [
                {"angle": f"Angle {k}", "assumption_to_break": f"assumption {k}", "far_domain": f"field {k}"}
                for k in range(self.angles)] + [{"angle": "Angle 0"}]}))       # duplicate dropped
        if role == "review":
            return _Resp(json.dumps({
                "verdict": self.verdict, "problem_novelty": 0.7, "method_novelty": 0.6,
                "artifact_novelty": 0.8, "feasibility_risk": 0.3,
                "nearest_competitor": "Smith 2023 does X on Y",
                "strongest_contribution": "the evaluation benchmark",
                "threats": [{"threat": "retrieval baseline may match it", "fix": "add a BM25 arm"},
                            {"threat": "no falsification margin", "fix": "pre-register a 3-point gap"}],
                "reframed_claim": "first benchmark for X",
            }))
        if role == "revise":
            title = next((l for l in user.splitlines() if l.startswith("Title:")), "Title: x")[7:]
            return _Resp(json.dumps({
                "title": f"REVISED {title}" + (" GOOD" if self.revision_helps else " BAD"),
                "hypothesis": "A BM25-controlled study shows at least a 3-point F1 gain on held-out sites.",
                "falsification_criterion": "Gain below 1 point over BM25 on two of three sites refutes it.",
                "baseline_to_beat": "BM25 retrieval plus a prompted model",
                "changes_made": "Added a retrieval arm and a numeric margin.",
            }))
        if role == "judge":
            title = next((l for l in user.splitlines() if l.startswith("Title:")), "Title: ")[7:]
            good = "GOOD" in title
            bad = "BAD" in title
            nov = 0.9 if "HIGH" in title else 0.5
            q = 0.95 if good else 0.2 if bad else 0.6
            return _Resp(json.dumps({"novelty": nov, "feasibility": q, "impact": q, "clarity": q,
                                     "rigor": q, "one_line_verdict": "ok"}))
        return _Resp("{}")


def _idea(title, **kw):
    d = {
        "title": title,
        "motivation": "Current methods fail on long-tail cases and annotation is expensive.",
        "hypothesis": "A contrastive objective on domain notes improves transfer.",
        "method": "Pretrain on public notes and evaluate on three benchmarks.",
        "expected_outcome": "Higher few-shot F1.", "risk_assessment": "Domain shift.",
        "execution_meta": {},
    }
    d.update(kw)
    return d


@pytest.fixture
def topic_skills(monkeypatch):
    """Fake skills that record the topic they were given and return ideas
    whose text is distinct per skill so dedupe keeps them."""
    seen = {}
    words = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel",
             "india", "juliet", "kilo", "lima"]

    def resolver(skill: SwarmSkill):
        def fn(topic, claude_client=None, n=1, **kw):
            seen[skill.id] = topic
            ix = list(ns.SKILLS).index(skill.id)
            w = words[ix]
            return [_idea(f"{w} {w} idea {i}" + (" HIGH" if skill.id == "analogy" else ""),
                          motivation=f"{w} motivation {i} " * 3, method=f"{w} method {i} " * 4,
                          topic=topic)
                    for i in range(n)]
        return fn

    monkeypatch.setattr(ns, "_resolve_skill_fn", resolver)
    return seen


def _cfg(**kw):
    base = dict(skills=("analogy", "heretic", "inversion", "extremum"), n_per_skill=1, rounds=1,
                judge=True, crossover_pairs=0)
    base.update(kw)
    return SwarmConfig(**base)


# ── Strategist ───────────────────────────────────────────────────────────────

def test_plan_angles_parses_dedupes_and_caps():
    c = _RoleClient(angles=5)
    angles = ns.plan_angles("topic", c, n=3)
    assert [a["angle"] for a in angles] == ["Angle 0", "Angle 1", "Angle 2"]
    assert angles[0]["assumption_to_break"] == "assumption 0"


def test_plan_angles_failure_returns_empty():
    assert ns.plan_angles("t", _RoleClient(fail_roles={"strategist"}), n=3) == []
    assert ns.plan_angles("t", None, n=3) == []
    assert ns.plan_angles("t", _RoleClient(), n=0) == []


def test_angled_topic_mentions_angle_assumption_and_domain():
    s = ns.angled_topic("few-shot NLP", {"angle": "A", "assumption_to_break": "B", "far_domain": "C"})
    assert s.startswith("few-shot NLP (") and "angle: A" in s and "assumption that B" in s and "from C" in s
    assert ns.angled_topic("t", None) == "t"


def test_swarm_spreads_scouts_across_angles(topic_skills):
    c = _RoleClient(angles=2)
    res = ns.run_swarm("medical NLP", _cfg(plan=True), claude_client=c)
    assert len(res.angles) == 2
    # Four skills over two angles: round robin.
    assert "Angle 0" in topic_skills["analogy"] and "Angle 1" in topic_skills["heretic"]
    assert "Angle 0" in topic_skills["inversion"]
    for cand in res.candidates:
        assert cand.angle in ("Angle 0", "Angle 1")
        # The user's topic stays on the idea; the angle lives in its own field.
        assert cand.idea["topic"] == "medical NLP"
        assert cand.idea["swarm_angle"] == cand.angle
        assert "Angle of attack" in cand.why_novel
    assert any(e["phase"] == "plan" for e in res.events)
    assert res.to_dict()["angles"] == res.angles


def test_swarm_without_angles_scouts_bare_topic(topic_skills):
    c = _RoleClient(fail_roles={"strategist"})
    res = ns.run_swarm("medical NLP", _cfg(plan=True), claude_client=c)
    assert res.angles == []
    assert topic_skills["analogy"] == "medical NLP"
    assert res.candidates


def test_plan_off_makes_no_strategist_call(topic_skills):
    c = _RoleClient()
    ns.run_swarm("medical NLP", _cfg(), claude_client=c)
    assert not any(r == "strategist" for r, _ in c.calls)


# ── Review + revision ────────────────────────────────────────────────────────

def test_review_candidate_normalises_output():
    cand = SwarmCandidate(idea=_idea("x"), skill="analogy")
    rv = ns.review_candidate(cand, "t", _RoleClient(verdict="PROCEED"))
    assert rv["verdict"] == "proceed"
    assert rv["threats"][0]["fix"] == "add a BM25 arm"
    assert rv["artifact_novelty"] == 0.8
    weird = ns.review_candidate(cand, "t", _RoleClient(verdict="maybe"))
    assert weird["verdict"] == "revise"


def test_review_and_accepted_revision(topic_skills):
    c = _RoleClient(verdict="revise", revision_helps=True)
    res = ns.run_swarm("medical NLP", _cfg(review_top_k=2), claude_client=c)
    reviewed = [x for x in res.candidates if x.review]
    assert len(reviewed) == 2
    revised = [x for x in reviewed if x.revised]
    assert len(revised) == 2
    r0 = revised[0]
    assert r0.title.startswith("REVISED") and r0.idea["revised_from"]
    assert r0.idea["falsification_criterion"].startswith("Gain below")
    assert r0.idea["baseline_to_beat"]
    # Fields the reviser did not return are kept from the original.
    assert "motivation" in r0.idea["motivation"]
    meta = r0.idea["execution_meta"]["swarm"]
    assert meta["revised"] is True and meta["review"]["verdict"] == "revise"
    assert "Revised to answer the review" in r0.why_novel
    assert "review_artifact_novelty" in r0.scores
    md = ns.result_to_markdown(res)
    assert "Novelty review" in md and "Threat: retrieval baseline may match it" in md
    assert "Falsification Criterion" in md


def test_revision_that_scores_lower_is_rejected(topic_skills):
    c = _RoleClient(verdict="revise", revision_helps=False)
    res = ns.run_swarm("medical NLP", _cfg(review_top_k=1), claude_client=c)
    top = [x for x in res.candidates if x.review][0]
    assert not top.revised
    assert not top.title.startswith("REVISED")
    assert any("original kept" in n for n in top.notes)


def test_stop_verdict_demotes_unrevised_idea(topic_skills):
    c = _RoleClient(verdict="stop")
    base = ns.run_swarm("medical NLP", _cfg(), claude_client=_RoleClient())
    res = ns.run_swarm("medical NLP", _cfg(review_top_k=1, revise=False), claude_client=c)
    top_before = base.candidates[0]
    stopped = next(x for x in res.candidates if x.review)
    assert stopped.title == top_before.title
    assert stopped.composite < top_before.composite
    assert any("demoted" in n for n in stopped.notes)
    assert not any(r == "revise" for r, _ in c.calls)


def test_review_failure_is_recorded_not_fatal(topic_skills):
    c = _RoleClient(fail_roles={"review"})
    res = ns.run_swarm("medical NLP", _cfg(review_top_k=2), claude_client=c)
    assert res.candidates and not any(x.review for x in res.candidates)
    assert any("novelty review unavailable" in n for x in res.candidates for n in x.notes)


def test_converging_revisions_are_folded(monkeypatch, topic_skills):
    class _SameRewrite(_RoleClient):
        def call(self, system, user, **kw):
            if "reviser agent" in system:
                same = "identical rewrite about retrieval controlled transfer study " * 3
                return _Resp(json.dumps({"title": "Same GOOD", "motivation": same, "hypothesis": same,
                                         "method": same, "expected_outcome": same,
                                         "risk_assessment": same}))
            return super().call(system, user, **kw)

    res = ns.run_swarm("medical NLP", _cfg(review_top_k=3), claude_client=_SameRewrite())
    titles = [x.title for x in res.candidates]
    assert titles.count("Same GOOD") == 1
    assert any(d.title == "Same GOOD" for d in res.duplicates)


# ── Diversity order ──────────────────────────────────────────────────────────

def test_mmr_pushes_near_variant_down():
    a = SwarmCandidate(idea=_idea("graph contrastive pretraining", method="graph contrastive pretraining " * 5),
                       skill="analogy", composite=0.90)
    a2 = SwarmCandidate(idea=_idea("graph contrastive pretraining v2", method="graph contrastive pretraining " * 5),
                        skill="heretic", composite=0.88)
    b = SwarmCandidate(idea=_idea("wearable sensor audit", method="wearable sensor audit cohort " * 5,
                                  motivation="different", hypothesis="other", expected_outcome="y",
                                  risk_assessment="z"),
                       skill="inversion", composite=0.80)
    plain = ns.mmr_order([a, a2, b], 1.0)
    assert [c.title for c in plain] == [a.title, a2.title, b.title]
    diverse = ns.mmr_order([a, a2, b], 0.5)
    assert [c.title for c in diverse] == [a.title, b.title, a2.title]


def test_diversity_lambda_changes_final_rank_stamps(topic_skills):
    res = ns.run_swarm("medical NLP", _cfg(diversity_lambda=0.7), claude_client=_RoleClient())
    ranks = [c.idea["execution_meta"]["swarm"]["rank"] for c in res.candidates]
    assert ranks == list(range(1, len(ranks) + 1))
    assert any(e["phase"] == "diversify" for e in res.events)


# ── Presets + estimate ───────────────────────────────────────────────────────

def test_balanced_preset_switches_frontier_stages_on():
    import novelty_swarm_ui as ui
    bal = ui.config_for("balanced")
    assert bal.plan and bal.review_top_k == 3 and bal.diversity_lambda is not None
    quick = ui.config_for("quick")
    assert not quick.plan and quick.review_top_k == 0
    off = ui.config_for("balanced", {"plan": False, "review_top_k": 0})
    assert ui.estimate_calls(off) < ui.estimate_calls(bal)


def test_judge_sees_revision_fields():
    p = ns._judge_prompt(_idea("t", falsification_criterion="F<1", baseline_to_beat="BM25"), "topic")
    assert "Falsification criterion: F<1" in p and "Baseline to beat: BM25" in p
    assert "Falsification" not in ns._judge_prompt(_idea("t"), "topic")


def test_failed_critic_import_does_not_pin_old_originality(monkeypatch, topic_skills):
    import sys
    monkeypatch.setitem(sys.modules, "agents.novelty_critic", None)    # import fails
    c = _RoleClient(verdict="revise", revision_helps=True)
    res = ns.run_swarm("medical NLP", _cfg(review_top_k=1, critic=True), claude_client=c)
    top = next(x for x in res.candidates if x.review)
    assert top.revised
    assert "critic_originality" not in top.scores
