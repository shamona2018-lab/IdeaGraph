"""Round 10, builder G: fixes to findings of the fresh reviewers. No network,
no real model."""
from __future__ import annotations

import pytest

PW = "Passw0rdlong12"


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
