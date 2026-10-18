"""Tests for mock_review.py: heuristic panel, LLM path with a fake
client, fallbacks, and the rebuttal coach."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import billing  # noqa: E402
import mock_review as mr  # noqa: E402
from acceptance_predictor import VENUE_PROFILES  # noqa: E402


def _idea(level=0.5, **probes):
    p = {k: level for k in ("novelty", "significance", "specificity", "clarity",
                            "testability", "scalability", "risk_balance", "code",
                            "dataset", "constraint")}
    p.update(probes)
    return {"title": "Sparse attention for proteins",
            "method": "We prune attention heads using contact maps. Then fine-tune.",
            "hypothesis": "Pruned models match full accuracy at 30% of the compute.",
            "methodology_type": "empirical_study", "novelty_level": "moderate",
            "quality_score": level, "probe_scores": p}


class FakeClient:
    def __init__(self, payloads):
        self.payloads, self.calls = list(payloads), []

    def call(self, system, user, **kw):
        self.calls.append((system, user, kw))
        nxt = self.payloads.pop(0) if self.payloads else None
        if isinstance(nxt, Exception):
            raise nxt
        if nxt is None:
            return SimpleNamespace(success=False, text="", error="down")
        return SimpleNamespace(success=True, text=nxt if isinstance(nxt, str) else json.dumps(nxt))


def test_every_venue_has_a_form_and_runs():
    for v in VENUE_PROFILES:
        r = mr.mock_review(_idea(), v)
        form = mr.form_for(v)
        assert len(r.reviews) == 3 and r.rating_max == form["rating_max"]
        for rv in r.reviews:
            assert 1 <= rv.rating <= form["rating_max"]
            assert set(rv.scores) == set(form["subscores"])
            assert all(1 <= rv.scores[k] <= form["subscores"][k][0] for k in rv.scores)
            assert rv.summary.startswith("The submission proposes")
    with pytest.raises(ValueError):
        mr.mock_review(_idea(), "Nowhere")


def test_strong_idea_beats_weak_idea():
    strong = mr.mock_review(_idea(0.9, novelty=0.95), "NeurIPS")
    weak = mr.mock_review(_idea(0.15), "NeurIPS")
    assert strong.rating_mean > weak.rating_mean
    assert strong.decision == "lean accept" and weak.decision == "lean reject"
    assert weak.top_concerns and all(rv.weaknesses for rv in weak.reviews)


def test_reviewers_disagree_on_mixed_idea():
    r = mr.mock_review(_idea(0.5, novelty=0.95, significance=0.9, testability=0.1,
                             specificity=0.1, risk_balance=0.2, constraint=0.2), "ICLR")
    by = {rv.reviewer: rv.rating for rv in r.reviews}
    assert by["Domain expert"] > by["Methodologist"]


def test_deterministic_and_markdown():
    a = mr.mock_review(_idea(0.3), "ACL", n_reviewers=4)
    b = mr.mock_review(_idea(0.3), "ACL", n_reviewers=4)
    assert a.to_dict() == b.to_dict() and len(a.reviews) == 4
    md = a.to_markdown("T")
    assert "# Mock review: T @ ACL" in md and mr.CAVEAT in md and "Skeptic" in md


def test_llm_reviews_used_and_clamped():
    good = {"summary": "S", "strengths": ["s1"], "weaknesses": ["w1", "w2"],
            "questions": ["q1"], "scores": {"soundness": 9, "presentation": "3"},
            "rating": 42, "confidence": 0}
    client = FakeClient([good, "```json\n" + json.dumps(good) + "\n```", None])
    r = mr.mock_review(_idea(), "NeurIPS", client=client)
    assert len(client.calls) == 3 and "NeurIPS" in client.calls[0][0]
    r1, r2, r3 = r.reviews
    assert r1.used_llm and r2.used_llm and not r3.used_llm and r3.error
    assert r1.scores["soundness"] == 4 and r1.scores["presentation"] == 3
    assert r1.rating == 10 and r1.confidence == 1
    assert "contribution" in r1.scores  # missing key filled from heuristic
    assert r.used_llm


def test_llm_exception_falls_back():
    r = mr.mock_review(_idea(), "CVPR", n_reviewers=1, client=FakeClient([RuntimeError("x")]))
    assert not r.reviews[0].used_llm and "raised" in r.reviews[0].error


def test_extract_concerns():
    text = """Reviewer 2
Summary:
- The baselines are weak and there is no ablation of the threshold.
2) It is unclear how contact maps are obtained at test time.
The paper is well written. However, the novelty over Smith et al. is limited.
Rating: 4"""
    got = mr.extract_concerns(text)
    assert got == [
        "The baselines are weak and there is no ablation of the threshold.",
        "It is unclear how contact maps are obtained at test time.",
        "However, the novelty over Smith et al. is limited.",
    ]


def test_coach_from_pasted_text_classifies_and_orders():
    rb = mr.coach_rebuttal(_idea(), """- There is no ablation of the pruning threshold against a dense baseline.
- It is unclear how contact maps are obtained at test time.
- The novelty over prior work on sparse attention is limited.
- What result would falsify the hypothesis here?""")
    kinds = {p.concern[:12]: p.kind for p in rb.points}
    assert kinds["There is no "] == "new_experiment"
    assert kinds["It is unclea"] == "clarify"
    assert kinds["The novelty "] == "positioning"
    assert [p.priority for p in rb.points][:2] == ["high", "high"]
    hyp = next(p for p in rb.points if "falsify" in p.concern)
    assert "Pruned models match" in hyp.response
    assert "[NUMBERS" in next(p for p in rb.points if p.kind == "new_experiment").response
    md = rb.to_markdown()
    assert md.startswith("We thank the reviewers") and rb.char_count == len(md)


def test_coach_from_mock_review_skips_paired_questions():
    review = mr.mock_review(_idea(0.2), "NeurIPS")
    rb = mr.coach_rebuttal(_idea(0.2), review)
    concerns = [p.concern for p in rb.points]
    assert len(concerns) == len(set(concerns))
    assert "What result would show your hypothesis is wrong?" not in concerns
    assert any(len(p.reviewers) > 1 for p in rb.points) or rb.points


def test_coach_llm_overrides_and_falls_back():
    concerns = ["There is no ablation of the threshold at all here.",
                "It is unclear how the maps are computed in practice."]
    client = FakeClient([{"points": [{"concern": "a", "kind": "scope", "response": "R1"}]}])
    rb = mr.coach_rebuttal(_idea(), concerns, client=client)
    assert rb.used_llm and rb.points[0].response == "R1" and rb.points[0].kind == "scope"
    assert rb.points[1].response.startswith("Thank you")
    rb2 = mr.coach_rebuttal(_idea(), concerns, client=FakeClient([None]))
    assert not rb2.used_llm and rb2.error


def test_feature_is_pro_and_up():
    assert billing.required_tier("mock_review") == "pro"
    assert "mock_review" not in billing.PLANS["free"].unlocks
