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
