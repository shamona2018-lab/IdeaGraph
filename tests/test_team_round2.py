"""Specialist-team round two (2026-12-23): gap precision, honest titles,
check-a-gap, run limit, safe rendering. Nothing here touches the network."""
from __future__ import annotations

import gap_flow
import gap_flow_ui as ui
import gap_mining as gm
import pytest


@pytest.fixture(autouse=True)
def _drafts_on(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_GAP_TEMPLATE_TITLES", "1")
    gap_flow._RESULTS.clear()


def _p(title, abstract, year=2022, doi="10.1/x", sim=0.5):
    return {"title": title, "abstract": abstract, "abstract_long": abstract, "year": year, "doi": doi,
            "url": "https://doi.org/" + doi, "via": "live", "similarity": sim}


TOPIC = "teacher feedback and student motivation"


def test_finding_with_lack_of_is_not_a_gap():
    s = "Most students consider teacher feedback to be useful, but they reported a lack of oral feedback."
    assert gm.gap_cue(s) is None


def test_lack_of_research_noun_is_a_gap():
    s = "However, previous research has suffered from a lack of standardized reporting of feedback types."
    assert gm.gap_cue(s) is not None


def test_new_cue_phrasings_are_caught():
    for s in ("Knowledge of the impacts on motivation is still very limited.",
              "How feedback shapes motivation remains a mystery.",
              "There is a need for longitudinal work on teacher feedback.",
              "Only few studies provide classroom observations.",
              "Spatial correlations remain underutilized.",
              "Future work could consider more diverse school settings."):
        assert gm.gap_cue(s) is not None, s


def test_meta_sentences_are_dropped():
    assert gm.is_meta("This review aims to fill research gaps in feedback studies.")
    assert gm.is_meta("Key knowledge gaps are identified and discussed.")
    assert not gm.is_meta("Little is known about oral feedback in rural schools.")


def test_implausible_repository_record_is_dropped_and_uploads_rank_last():
    good = _p("Teacher feedback and student motivation in schools",
              "We surveyed 400 students about teacher feedback. Feedback raised motivation. "
              "Little is known about teacher feedback and student motivation in rural schools.", doi="10.1/good")
    fake = _p("Teacher feedback and student motivation study", "Background text here now. More text follows here. "
              "Further studies are needed on teacher feedback and student motivation.", year=2001,
              doi="10.5281/zenodo.18724877")
    upload = _p("Teacher feedback and student motivation notes", "Some opening words here. Another sentence here now. "
                "Evidence on teacher feedback and student motivation in vocational schools is still limited.",
                year=2025, doi="10.5281/zenodo.1999")
    assert gm.source_trust(fake) == "implausible" and gm.source_trust(upload) == "repository"
    gaps = gm.stated_gaps([upload, fake, good], TOPIC)
    titles = [g.sources[0]["title"] for g in gaps]
    assert fake["title"] not in titles
    assert titles[-1] == upload["title"] and gaps[-1].sources[0]["trust"] == "repository"


def test_clean_phrase_rejects_fragments():
    assert gm.clean_phrase("been known regarding") == ""
    assert gm.clean_phrase("our") == ""
    assert gm.clean_phrase("tissue-specific MP accumulation in fish") == "tissue-specific MP accumulation in fish"


def test_a_gap_in_paper_14_survives_the_flow():
    filler = [_p(f"Teacher feedback and student motivation paper {i}", "We measured things. Results were fine.",
                 doi=f"10.1/f{i}") for i in range(13)]
    last = _p("Teacher feedback and student motivation in rural schools",
              "We reviewed studies. Many were small. Little is known about teacher feedback and student "
              "motivation in rural schools.", doi="10.1/last")

    class Tool:
        def search(self, q, limit=6, **kw):
            return [dict(p) for p in filler + [last]][:limit]

        def search_with_status(self, q, limit=6, **kw):
            return self.search(q, limit), {"via": "live", "answered": ["openalex"]}

    res = gap_flow.find_gaps_and_titles(TOPIC, tool=Tool())
    assert any(g["sources"][0]["title"] == last["title"] for g in res["gaps"])


def test_placeholder_titles_are_rejected():
    assert gap_flow._parse_titles('{"titles": ["...", "..."]}') == []
    assert gap_flow._parse_titles('{"titles": ["<title>", "Oral feedback in rural secondary schools of Idlib"]}') == [
        "Oral feedback in rural secondary schools of Idlib"]


def test_no_topic_only_fallback_title_and_no_duplicates():
    gap = {"kind": "stated", "outcome": "", "statement": "x"}
    assert gap_flow.template_titles(gap, TOPIC) == []
    g2 = {"kind": "stated", "outcome": "oral feedback in rural schools", "statement": "y"}
    ts = gap_flow.template_titles(g2, TOPIC)
    assert ts and all("oral feedback in rural schools" in t.lower() for t in ts)


def test_failed_title_check_ends_unchecked_not_checking(monkeypatch):
    papers = [_p("Teacher feedback and student motivation in rural schools",
                 "We reviewed studies. Many were small. Little is known about oral feedback in rural schools "
                 "and student motivation under teacher feedback.")]

    class Tool:
        def search(self, q, limit=6, **kw):
            return [dict(p) for p in papers]

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(gap_flow, "check_title", boom)
    res = gap_flow.find_gaps_and_titles(TOPIC, tool=Tool())
    assert res["titles"] and all(t["label"] == "unchecked" for t in res["titles"])


class _CheckTool:
    def __init__(self, papers, answered=True):
        self.papers, self.answered = papers, answered

    def search_with_status(self, q, limit=6, **kw):
        if not self.answered:
            return [], {"via": "none"}
        return [dict(p) for p in self.papers], {"via": "live", "answered": ["openalex"]}


def test_check_gap_verdicts_use_only_returned_papers():
    claim = "Little is known about oral teacher feedback and student motivation in rural schools"
    close = _p("Oral teacher feedback and student motivation in rural schools", "", doi="10.1/close")
    r = gap_flow.check_gap(_CheckTool([close]), claim)
    assert r["verdict"] == "addressed" and r["closest"][0]["title"] == close["title"]

    stating = _p("Feedback practices in secondary education: a review",
                 "We reviewed 60 studies of feedback. Most were urban. Little is known about oral teacher "
                 "feedback and student motivation in rural schools.", doi="10.1/rev")
    r = gap_flow.check_gap(_CheckTool([stating]), claim)
    assert r["verdict"] == "still_stated" and r["stated_by"][0]["quote"] in stating["abstract"]

    far = _p("Soil salinity and wheat yield", "We grew wheat. Yields fell with salinity.", doi="10.1/far")
    assert gap_flow.check_gap(_CheckTool([far]), claim)["verdict"] == "no_close_work"
    assert gap_flow.check_gap(_CheckTool([], answered=False), claim)["verdict"] == "unchecked"
    assert gap_flow.check_gap(None, claim)["verdict"] == "unchecked"


def test_hostile_paper_text_cannot_make_links_or_html():
    bad = {"title": "x](javascript:alert(1)) <form> [y](http://evil) www.evil.com $a$", "year": 2020,
           "url": "javascript:alert(1)"}
    out = ui.safe_link(bad)
    assert "](javascript" not in out and "](http://evil" not in out
    assert "<form>" not in out and "\\<form\\>" in out
    assert "www.evil.com" not in out and "\\$a\\$" in out
    gap = {"statement": "S [z](http://evil) remains unclear.", "sources": [bad], "status": "open"}
    assert "](http://evil" not in ui.gap_markdown(gap, 1)
    ok = ui.safe_link({"title": "T", "url": "https://doi.org/10.1/x"})
    assert ok.startswith("[T](https://doi.org/10.1/x)")


def test_run_limit_blocks_after_the_hourly_cap(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_GAP_RUNS_PER_HOUR", "3")
    ui._RUNS.clear()
    assert [ui.allow_run("u1", now=1000.0 + i) for i in range(4)] == [True, True, True, False]
    assert ui.allow_run("u2", now=1004.0)                 # another user is not affected
    assert ui.allow_run("u1", now=1000.0 + 3601)          # the window slides


def test_result_text_keeps_quote_and_source():
    res = {"topic": "t", "gaps": [{"statement": "S remains unclear.",
                                   "sources": [{"title": "P", "year": 2020, "doi": "10.1/x"}]}],
           "titles": [{"title": "A title here", "gap_index": 0, "label": "adjacent"}]}
    txt = ui.result_text(res)
    assert "S remains unclear." in txt and "https://doi.org/10.1/x" in txt and "A title here [adjacent]" in txt


def test_ensemble_makes_no_request_without_a_key(monkeypatch):
    import config
    from agents.base_agent import BaseAgent
    from multi_llm_ensemble import _ProviderClient
    monkeypatch.setattr(config, "DEEPSEEK_API_KEY", "")
    called = []
    monkeypatch.setattr(BaseAgent, "_build_client_for_provider", staticmethod(lambda p: called.append(p)))
    r = _ProviderClient("deepseek", "deepseek-chat").call("s", "u", max_tokens=5)
    assert r.success is False and "no API key" in (r.error or "") and not called


def test_title_is_not_called_new_when_its_own_search_got_no_answer():
    pool = [_p("Soil salinity and wheat yield", "We grew wheat.")]

    class Dead:
        def search_with_status(self, q, limit=6, **kw):
            return [{"title": "Unrelated offline neighbour", "via": "offline_index", "similarity": 0.4}], {"via": "offline_index"}

    r = gap_flow.check_title(Dead(), "Oral feedback and motivation in rural secondary schools", pool=pool)
    assert r["label"] == "unchecked" and r["live_search"] is False
    assert r["closest"].get("title") != "Unrelated offline neighbour"
