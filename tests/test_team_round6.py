"""Round 6 of the specialist-team work: relevance by meaning from a local
model (with the word rules as the fallback), short forms expanded for
matching, plain-language topics, advice and own-limit sentences folded, and
the card's plain reasons, quote link and download. No test touches the
network or loads a model: a fake embedder stands in."""
import math
import time

import pytest

import gap_flow
import gap_flow_ui as ui
import gap_mining
import gap_rank
import relevance

TOPIC = "microplastics in freshwater fish"


@pytest.fixture(autouse=True)
def _clean():
    gap_flow._RESULTS.clear()
    gap_flow._INFLIGHT.clear()
    yield


def _fake(texts):
    """A two-number "embedding": how much of the text is about fish and plastics."""
    out = []
    for t in texts:
        low = t.lower()
        on = sum(low.count(w) for w in ("microplastic", "fish", "freshwater", "plastic"))
        off = sum(low.count(w) for w in ("gamified", "education", "teacher", "wage"))
        a, b = 1.0 + 3 * on, 1.0 + 3 * off
        n = math.hypot(a, b)
        out.append([a / n, b / n])
    return out


def _g(statement, **kw):
    return dict({"kind": "stated", "statement": statement, "status": "open", "caveat": "",
                 "sources": [{"title": "Microplastics in freshwater fish of a lowland river", "year": 2024}]}, **kw)


# ── relevance by meaning ─────────────────────────────────────────────────────

def test_without_a_model_the_word_rules_decide():
    assert relevance.mode() == "words" and relevance.similarities(TOPIC, ["anything"]) is None
    assert relevance.warm() is False                      # tests never load a model by themselves
    out = gap_flow.rank_and_fold([_g("The effect of microplastics on gill function in freshwater fish such as carp "
                                     "remains unclear.")], TOPIC, 5)
    assert "relevance" not in out[0] and out[0]["fold"] is False


def test_with_a_model_an_off_topic_sentence_is_folded_and_the_score_is_kept():
    relevance._set_backend(_fake)
    assert relevance.mode() == "meaning"
    off = _g("Experimental designs are necessary to determine the long-term impact of gamified physical education "
             "and teacher coaching on cognitive function in adolescents.",
             sources=[{"title": "Gamified physical education and cognition", "year": 2026,
                       "abstract_head": "We study gamified education in schools."}])
    on = _g("The effect of microplastics on gill function in freshwater fish such as carp and roach remains unclear.",
            sources=[{"title": "Microplastics in freshwater fish", "year": 2024,
                      "abstract_head": "Microplastics were counted in freshwater fish."}])
    out = gap_flow.rank_and_fold([off, on], TOPIC, 5)
    assert out[0]["statement"].startswith("The effect of microplastics") and out[0]["relevance"] >= gap_flow.REL_FULL
    assert out[1]["fold"] and out[1]["relevance"] < gap_flow.REL_FOLD
    assert "May be off your topic." in ui.plain_reasons(out[1]) and "Close to your topic." in ui.plain_reasons(out[0])


def test_a_result_ranked_by_words_is_not_served_once_the_model_is_ready():
    before = gap_flow._result_key(TOPIC, "template", 5, 2)
    relevance._set_backend(_fake)
    assert gap_flow._result_key(TOPIC, "template", 5, 2) != before


def test_a_failing_or_busy_model_falls_back_to_words():
    def boom(texts):
        raise RuntimeError("model died")
    relevance._set_backend(boom)
    assert relevance.similarities(TOPIC, ["x y z"]) is None
    relevance._set_backend(_fake)
    assert relevance.similarities(TOPIC, ["t"] * (relevance.MAX_TEXTS + 1)) is None
    assert len(relevance.similarities(TOPIC, ["microplastics in fish", "teacher wage"])) == 2


def test_vectors_are_cached_per_text():
    calls = []

    def counting(texts):
        calls.append(len(texts))
        return _fake(texts)
    relevance._set_backend(counting)
    relevance.similarities(TOPIC, ["a b", "c d"])
    relevance.similarities(TOPIC, ["a b", "e f"])
    assert calls == [3, 1]


# ── short forms ──────────────────────────────────────────────────────────────

def test_short_forms_a_paper_defines_are_found_and_expanded_for_matching_only():
    text = ("Intermittent fasting (IF) may improve insulin resistance (IR). Microplastics (MPs) were counted; see "
            "the figure (Fig) and susceptibility-weighted imaging (SWI).")
    ab = gap_mining.abbreviations(text)
    assert ab == {"IF": "intermittent fasting", "IR": "insulin resistance", "MP": "microplastics",
                  "SWI": "susceptibility-weighted imaging"}
    assert gap_mining.expand_abbr("Future studies should test IF and MPs.", ab) == \
        "Future studies should test IF intermittent fasting and MPs microplastics."


def test_a_gap_that_uses_a_short_form_is_mined_and_keeps_its_quote():
    paper = {"title": "Tissue uptake in a lowland river", "year": 2024, "via": "live", "source": "openalex",
             "abstract": "x", "abstract_long": "Microplastics (MPs) were found in freshwater fish of a lowland river. "
             "However, tissue-specific accumulation of MPs in the muscle of carp and roach remains poorly understood."}
    gaps = gap_mining.stated_gaps([paper], TOPIC)
    assert gaps and gaps[0].statement.startswith("However, tissue-specific accumulation of MPs")
    src = gaps[0].sources[0]
    assert src["abbr"] == {"MP": "microplastics"} and src["abstract_head"].startswith("Microplastics (MPs)")
    assert "MP = microplastics" in " ".join(ui.plain_reasons(gaps[0].to_dict()))


# ── plain-language topics ────────────────────────────────────────────────────

@pytest.mark.parametrize("asked,searched", [
    ("does social media make teenagers sleep worse", "social media adolescents sleep"),
    ("cheap ways to remove arsenic from drinking water", "low-cost remove arsenic from drinking water"),
    ("what is known about remote work and employee wellbeing", "remote work and employee wellbeing"),
    ("microplastics in freshwater fish", "microplastics in freshwater fish"),
    ("هل تؤثر وسائل التواصل على النوم؟", "هل تؤثر وسائل التواصل على النوم؟"),
])
def test_a_question_is_searched_by_its_key_words(asked, searched):
    assert gap_flow.clean_topic(asked) == searched


def test_the_result_says_what_was_searched_and_keeps_the_users_words():
    class Tool:
        seen = []

        def search(self, q, limit=6, **kw):
            self.seen.append(q)
            return []
    tool = Tool()
    res = gap_flow.find_gaps_and_titles("does social media make teenagers sleep worse", tool=tool)
    assert tool.seen[0] == "social media adolescents sleep"
    assert res["topic"] == "does social media make teenagers sleep worse"
    assert res["searched_as"] == "social media adolescents sleep" and res["relevance"] == "words"


# ── not a research gap ───────────────────────────────────────────────────────

@pytest.mark.parametrize("sentence,flag", [
    ("Another limitation is the lack of information on the numbers of fish rejected at each sampling site.", "own_limit"),
    ("Practical implications: there is a need to integrate microplastic monitoring into fishery rules.", "advice"),
    ("Financial support and governance arrangements are needed to keep freshwater fish monitoring running.", "advice"),
    ("The presented study fills the gap in research on microplastics in freshwater fish of small rivers.", "filled"),
])
def test_advice_own_limits_and_filled_gaps_are_folded(sentence, flag):
    score, reasons = gap_rank.rank_gap(sentence, TOPIC, 2025)
    assert flag in gap_rank.flags_of(reasons)
    good = _g("No study has compared fibre and fragment microplastics in the gills of freshwater fish such as carp.")
    out = gap_flow.rank_and_fold([_g(sentence), good], TOPIC, 5)
    assert out[0]["statement"].startswith("No study has compared") and out[1]["fold"]
    assert ui.folded_line(out[1]).startswith("- **")


def test_a_call_for_research_is_not_taken_for_advice():
    for s in ("We recommend that further work is needed on new exposure metrics for microplastics in freshwater fish.",
              "Future research should examine whether managers should be trained to sample freshwater fish."):
        assert not {"advice", "own_limit"} & set(gap_rank.flags_of(gap_rank.rank_gap(s, TOPIC, 2025)[1]))


# ── speed ────────────────────────────────────────────────────────────────────

def test_the_full_text_search_starts_with_the_paper_search():
    order = []

    class Tool:
        def search(self, q, limit=6, **kw):
            time.sleep(0.15)
            order.append("search-done")
            return []

        def fulltext_candidates(self, topic, limit=10, since_year=None):
            order.append("candidates-start")
            return []

        def fulltext_sections(self, ids):
            return {}
    gap_flow.find_gaps_and_titles(TOPIC, tool=Tool())
    assert order[0] == "candidates-start"


# ── card ─────────────────────────────────────────────────────────────────────

def test_the_quote_link_opens_the_paper_at_the_sentence():
    q = "Future studies should test whether microplastics of different shapes damage the gills of freshwater fish."
    link = ui.quote_link({"pmcid": "PMC1234567"}, q)
    assert link == ("https://pmc.ncbi.nlm.nih.gov/articles/PMC1234567/#:~:text=Future%20studies%20should%20test,"
                    "of%20freshwater%20fish")
    assert ui.quote_link({"pmcid": ""}, q) == "" and ui.quote_link({"pmcid": "1"}, "too short") == ""
    card = ui.gap_markdown(_g(q, sources=[{"title": "T", "year": 2024, "fulltext": True, "pmcid": "1234567",
                                           "licence_name": "CC BY 4.0",
                                           "licence_url": "https://creativecommons.org/licenses/by/4.0/"}]), 1)
    assert "[find the quote in the paper](https://pmc.ncbi.nlm.nih.gov/articles/PMC1234567/#:~:text=" in card


def test_the_download_keeps_every_quote_with_its_source():
    res = {"topic": "does x", "searched_as": "x", "gaps": [
        _g("No study has compared A and B.", sources=[{"title": "Paper one", "year": 2024, "doi": "10.1/a",
                                                       "section": "Limitations section"}],
           later_work={"title": "A later paper", "year": 2025}),
        _g("More research is needed.", fold=True)]}
    text = ui.result_markdown(res)
    assert "# Research gaps: does x" in text and "Searched as: x" in text
    assert "1. > No study has compared A and B." in text
    assert "Paper one (2024), Limitations section. https://doi.org/10.1/a" in text
    assert "Read first" in text and "## Broader or less certain" in text


def test_the_why_text_has_no_ranking_jargon():
    g = _g("More research on microplastics in freshwater fish is needed.")
    out = gap_flow.rank_and_fold([g, _g("No study has compared fibre and fragment microplastics in the gills of "
                                        "freshwater fish such as carp.")], TOPIC, 5)
    for x in out:
        detail = ui.gap_details(x)
        assert "Order:" not in detail and "things beyond the topic" not in detail
    assert "A general call for more research; it names little." in ui.gap_details(out[1])


# ── a sentence inherits its paper's topic ────────────────────────────────────

def _doc(title, text):
    return {"title": title, "year": 2025, "doi": "10.1/x", "licence": "cc", "licence_name": "CC BY 4.0",
            "abstract": "Microplastics in freshwater fish were sampled.", "pmcid": "1234567",
            "sections": [{"kind": "future", "title": "Future work", "text": text}]}


def test_with_a_model_a_sentence_of_an_on_topic_paper_need_not_name_the_topic():
    text = ("Future research should test whether particle shape changes uptake across the gill epithelium "
            "under chronic exposure in carp and roach. Quick and effective actions are needed by all regulators "
            "to protect rivers from this threat today.")
    doc = _doc("Microplastics in freshwater fish of a lowland river", text)
    assert gap_mining.fulltext_gaps([doc], TOPIC) == []                  # word rules: no topic word, no gap
    relevance._set_backend(_fake)
    got = [g.statement for g in gap_mining.fulltext_gaps([doc], TOPIC)]
    assert got == ["Future research should test whether particle shape changes uptake across the gill epithelium "
                   "under chronic exposure in carp and roach."]          # the call for action names no research
    off = dict(_doc("Teacher wage and gamified education", text), abstract="Teacher wage and gamified education.")
    assert gap_mining.fulltext_gaps([off], TOPIC) == []
