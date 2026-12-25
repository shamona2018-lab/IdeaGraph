"""Round 11: the check that tells whether a title is already taken."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

import gap_flow
import gap_flow_ui as ui
import gap_report
import relevance
import title_check as tc


def _p(title, abstract="", **k):
    return {"title": title, "abstract": abstract, "year": 2023, "via": "live", "url": "https://doi.org/10.1/x",
            "similarity": 0.5, **k}


class Tool:
    """Subject search and whole-title search, each with its own answer."""
    def __init__(self, subject=(), whole=(), answered=("openalex",)):
        self.subject, self.whole, self.answered, self.asked = list(subject), list(whole), list(answered), []

    def subject_papers(self, q, limit=40):
        self.asked.append(("subject", q))
        return [dict(p) for p in self.subject]

    def search_with_status(self, q, limit=6, **k):
        self.asked.append(("whole", q))
        return [dict(p) for p in self.whole], {"answered": self.answered}


TITLE = "Peer mentors and bullying in rural primary schools: a randomised controlled trial"
NEAR = _p("Older pupils as mentors against bullying in village schools", "Mentors reduced bullying in village schools.")
WORDY = _p("Randomised controlled trial designs in rural primary schools", "How to run a trial.")


@pytest.fixture
def meaning():
    """A stand-in for the meaning model: texts about mentors and bullying are close."""
    def embed(texts):
        return [[1.0, 0.0] if "mentor" in t.lower() else [0.0, 1.0] for t in texts]
    relevance._set_backend(embed)
    yield
    relevance._set_backend(None)


def test_the_subject_search_leaves_out_study_designs():
    assert tc.subject_query(TITLE) == "Peer mentors bullying rural primary schools"
    assert tc.subject_query("Effects of feedback: a randomised trial of oral teacher feedback in pupils") == \
        "feedback oral teacher pupils"
    assert tc.subject_query("A comparative study") == ""


def test_one_request_per_title_and_the_paper_sites_only_when_it_brings_nothing():
    t = Tool(subject=[NEAR])
    gap_flow.check_title(t, TITLE)
    assert [k for k, _ in t.asked] == ["subject"]
    t = Tool(whole=[NEAR])
    r = gap_flow.check_title(t, TITLE)
    assert [k for k, _ in t.asked] == ["subject", "whole"] and r["label"] == "near"


def test_the_closest_paper_is_the_one_closest_in_meaning(meaning):
    r = gap_flow.check_title(Tool(subject=[WORDY, NEAR]), TITLE)
    assert r["closest"]["title"] == NEAR["title"] and r["label"] == "near"
    assert tc.rank(TITLE, [WORDY, NEAR])[0]["by"] == "meaning"


def test_without_the_meaning_model_words_decide():
    assert tc.rank(TITLE, [WORDY, NEAR])[0]["by"] == "words"


def test_unread_titles_are_never_called_free_of_close_work(meaning):
    far = _p("Corrosion of steel in sea water")
    assert gap_flow.check_title(Tool(subject=[NEAR]), TITLE)["label"] == "near"
    assert gap_flow.check_title(Tool(subject=[far]), TITLE)["label"] == "new"
    assert gap_flow.check_title(Tool(answered=()), TITLE, pool=[NEAR])["label"] == "unchecked"


class Model:
    is_configured = True

    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def call(self, system, user, **k):
        self.asked.append((system, user, k))
        return SimpleNamespace(success=True, text=self.answer if isinstance(self.answer, str) else json.dumps(self.answer))


def _checked(**k):
    return dict({"title": TITLE, "label": "near", "near": [dict(NEAR), dict(WORDY)], "closest": dict(NEAR)}, **k)


def test_the_reader_is_off_unless_asked_for(monkeypatch):
    monkeypatch.delenv("IDEAGRAPH_TITLE_CHECK", raising=False)
    for name in ("local", "claude"):
        m = Model({})
        m.provider_name = name
        assert tc.ask(m, [_checked()]) == {} and not m.asked and tc.tag(m) == ""


@pytest.mark.parametrize("grade,label", [(3, "known"), (2, "adjacent"), (1, "new"), (0, "new")])
def test_the_reader_sets_the_label_and_names_the_paper(monkeypatch, grade, label):
    monkeypatch.setenv("IDEAGRAPH_TITLE_CHECK", "on")
    m = Model({"titles": [{"id": 1, "closest": "b", "grade": grade, "differs": "The paper covers trial designs only."}]})
    t = [_checked()]
    assert gap_flow._read_titles(m, t) and len(m.asked) == 1
    assert t[0]["label"] == label and t[0]["closest"]["title"] == WORDY["title"]
    assert bool(t[0]["differs"]) is (grade >= 2)


def test_the_reader_cannot_clear_a_repeated_title(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_TITLE_CHECK", "on")
    t = [_checked(label="known")]
    gap_flow._read_titles(Model({"titles": [{"id": 1, "closest": "a", "grade": 1}]}), t)
    assert t[0]["label"] == "known"


@pytest.mark.parametrize("answer", [
    "no json", {"titles": "x"}, {"titles": [{"id": 9, "closest": "a", "grade": 1}]},
    {"titles": [{"id": 1, "closest": "c", "grade": 1}]}, {"titles": [{"id": 1, "closest": "a", "grade": 7}]},
    {"titles": [{"id": True, "closest": "a", "grade": 1}]}, {"titles": [{"id": 1, "closest": "", "grade": 1}]}])
def test_an_unusable_answer_leaves_the_label_as_it_was(monkeypatch, answer):
    monkeypatch.setenv("IDEAGRAPH_TITLE_CHECK", "on")
    t = [_checked()]
    assert not gap_flow._read_titles(Model(answer), t) and t[0]["label"] == "near"


def test_a_reason_with_a_link_or_an_invented_number_is_dropped(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_TITLE_CHECK", "on")
    for bad in ("See https://evil.example now", "It enrolled 4312 pupils"):
        t = [_checked()]
        gap_flow._read_titles(Model({"titles": [{"id": 1, "closest": "a", "grade": 2, "differs": bad}]}), t)
        assert t[0]["label"] == "adjacent" and t[0]["differs"] == ""


@pytest.mark.parametrize("lang", ["en", "ar"])
def test_an_unread_title_is_shown_with_its_paper_and_an_honest_line(lang):
    t = {"title": TITLE, "label": "near", "closest": NEAR}
    line = ui.title_markdown(t, lang)
    assert ui.LABEL_TEXT[lang]["near"] in line and NEAR["title"][:40] in line
    assert gap_report.shown_closest(t) == NEAR
    text = [x for x, _ in gap_report.novelty_lines("near", [NEAR], lang=lang)]
    assert gap_report.tx(lang, "n_near_unread") in text and gap_report.tx(lang, "n_unchecked") not in text


def test_the_reader_sentence_is_shown_as_the_readers():
    line = ui.title_markdown({"title": TITLE, "label": "adjacent", "closest": NEAR, "differs": "It covers villages."})
    assert "AI reader" in line and "It covers villages." in line


def test_a_long_rate_limit_is_not_waited_for(monkeypatch):
    from tools import openalex as oa
    calls = []
    monkeypatch.setattr(oa._SESSION, "get", lambda *a, **k: calls.append(1) or SimpleNamespace(
        status_code=429, headers={"Retry-After": "30"}))
    monkeypatch.setattr(oa.time, "sleep", lambda s: pytest.fail("slept") if s >= 5 else None)
    oa.clear_cache()
    assert oa.search_works("a rate limited query") == [] and len(calls) == 1


def test_a_similar_title_is_close_work_and_only_a_repeated_one_is_known():
    ours = "Mentoring by older pupils against bullying in village schools"
    assert gap_flow.check_title(Tool(subject=[NEAR]), "Older pupils as mentors against bullying in village schools: a study")["label"] == "known"
    assert gap_flow.check_title(Tool(subject=[NEAR]), ours + ", playground fights, exam grades, family income and parents")["label"] == "adjacent"


def test_the_next_closest_papers_are_offered_too_and_the_result_stays_small():
    papers = [NEAR, _p("School climate and pupils"), _p("Bullying among girls", "x " * 300)]

    gap = "Little is known about how peer mentors change bullying in rural primary schools. We review studies."

    class Flow(Tool):
        def search(self, q, limit=6, **k):
            return [_p("Bullying in rural schools", gap, abstract_long=gap, doi="10.1/g")]
    m = Model({"titles": [TITLE, "Playground supervision and bullying in small village schools"]})
    res = gap_flow.find_gaps_and_titles("bullying in rural primary schools", tool=Flow(subject=papers), client=m)
    t = res["titles"][0]
    assert t["label"] == "near" and len(t["also"]) == 2 and "near" not in t and "abstract" not in t["also"][0]
    for lang in ("en", "ar"):
        assert ui._tx(lang, "also_close") in ui.title_markdown(t, lang)
