"""Specialist-team round three (2026-12-23): gap precision on unseen topics,
no draft titles without a model, paraphrase check, claim-matched gap check,
shared results. Nothing here touches the network."""
from __future__ import annotations

import threading
import time

import gap_flow
import gap_mining as gm
import pytest


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv("IDEAGRAPH_GAP_TEMPLATE_TITLES", raising=False)
    gap_flow._RESULTS.clear()


def _p(title, abstract, year=2022, doi="10.1/x", sim=0.5):
    return {"title": title, "abstract": abstract, "abstract_long": abstract, "year": year, "doi": doi,
            "url": "https://doi.org/" + doi, "via": "live", "similarity": sim}


def _keeps(s):
    return bool(gm.gap_cue(s)) and not gm.is_meta(s)


def test_sentences_the_critic_rejected_on_unseen_topics_are_dropped():
    for s in (
        "The key contribution is an end-to-end decision policy that can abstain when evidence is insufficient.",
        "Through comparative analysis and identification of four core research gaps, we propose a modular framework.",
        "Objective: The practice of evidence-based medicine can be challenging when relevant data are lacking.",
        "While LLMs possess broad knowledge, they suffer from static cutoffs, domain knowledge gaps, and hallucinations.",
        "Research aimed to understand the drivers of groundwater accessibility and identify knowledge gaps.",
    ):
        assert not _keeps(s), s


def test_real_gap_sentences_still_pass():
    for s in (
        "Further research on leading remote workers is needed.",
        "The results identified a gap in the literature where a scarce number of studies have addressed remote onboarding.",
        "However, there is a lack of knowledge concerning the impact of situational factors on cyberbullying.",
        "Significant research gaps remain, including the need for standardized methods.",
    ):
        assert _keeps(s), s


class _Tool:
    def __init__(self, papers):
        self.papers, self.calls = papers, 0

    def search(self, q, limit=6, **kw):
        self.calls += 1
        return [dict(p) for p in self.papers][:limit]

    def search_with_status(self, q, limit=6, **kw):
        return self.search(q, limit), {"via": "live", "answered": ["openalex"]}


_ML = [_p("Retrieval augmentation reduces hallucination in medicine",
          "Retrieval augmentation reduces hallucination in clinical question answering for medicine.", doi="10.1/a"),
       _p("Transfer learning improves accuracy in medicine",
          "Transfer learning improves accuracy in clinical question answering for medicine.", doi="10.1/b"),
       _p("Retrieval augmentation improves accuracy in scientific literature",
          "Retrieval augmentation improves accuracy on scientific literature question answering.", doi="10.1/c")]


def test_no_matrix_gaps_and_no_draft_titles_without_a_model():
    res = gap_flow.find_gaps_and_titles("retrieval augmentation for clinical question answering", tool=_Tool(_ML))
    assert all(g["kind"] == "stated" for g in res["gaps"])
    assert res["titles"] == []


def test_title_that_restates_a_paper_title_is_known():
    paper = _p("Assessing the Effects of Microplastics on Freshwater Fish",
               "A long abstract about many other things entirely, sampling, rivers, sediment, policy and methods.",
               sim=0.2)
    r = gap_flow.check_title(_Tool([paper]), "Effects of microplastics on freshwater fish: an assessment")
    assert r["label"] == "known" and r["closest"]["title"] == paper["title"]
    r = gap_flow.check_title(_Tool([paper]), "Gut microbiome shifts in tilapia under polystyrene exposure in the Orontes")
    assert r["label"] != "known"


def test_check_gap_ignores_gap_sentences_that_do_not_match_the_claim():
    claim = "No study has examined oral teacher feedback in rural Syrian secondary schools"
    other = _p("Teacher feedback in secondary schools: a review",
               "We reviewed sixty studies of feedback. Most were urban. Little is known about how peer feedback "
               "affects mathematics anxiety in secondary schools.", doi="10.1/o")
    r = gap_flow.check_gap(_Tool([other]), claim, "teacher feedback secondary schools")
    assert r["stated_by"] == [] and r["verdict"] != "still_stated"


def test_same_topic_is_answered_once_and_shared():
    papers = [_p("Teacher feedback and student motivation in rural schools",
                 "We reviewed studies. Many were small. Little is known about teacher feedback and student "
                 "motivation in rural schools.")]
    tool = _Tool(papers)
    a = gap_flow.find_gaps_and_titles("teacher feedback and student motivation", tool=tool, use_cache=True)
    n = tool.calls
    b = gap_flow.find_gaps_and_titles("Teacher feedback  and student motivation", tool=tool, use_cache=True)
    assert tool.calls == n and b.get("from_cache") and b["gaps"] == a["gaps"]


def test_concurrent_identical_requests_run_once():
    papers = [_p("Teacher feedback and student motivation in rural schools",
                 "We reviewed studies. Many were small. Little is known about teacher feedback and student "
                 "motivation in rural schools.")]

    class Slow(_Tool):
        def search(self, q, limit=6, **kw):
            time.sleep(0.2)
            return super().search(q, limit)

    tool = Slow(papers)
    out = []
    ts = [threading.Thread(target=lambda: out.append(
        gap_flow.find_gaps_and_titles("teacher feedback and student motivation", tool=tool, use_cache=True)))
        for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(out) == 8 and sum(1 for r in out if r.get("from_cache")) == 7


def test_crossref_pacing_follows_the_published_limits(monkeypatch):
    from tools import crossref
    monkeypatch.delenv("CROSSREF_MAILTO", raising=False)
    monkeypatch.delenv("OPENALEX_MAILTO", raising=False)
    assert crossref.min_gap() == 1.0
    monkeypatch.setenv("CROSSREF_MAILTO", "someone@example.org")
    assert crossref.min_gap() < 0.5


def test_arabic_page_keeps_english_quotes_in_order():
    import i18n
    css = i18n.rtl_css()
    assert "unicode-bidi: plaintext" in css and "border-right" in css
