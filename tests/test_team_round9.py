"""Round 9 of the specialist-team work: the connected AI model may read the
best gaps of a topic, pick the first card and say why. A stand-in model is
used throughout; no test calls a real one or touches the network."""
import json
import time
from types import SimpleNamespace

import pytest

import gap_flow
import gap_flow_ui as ui
import gap_judge

TOPIC = "microplastics in freshwater fish"
SENTENCES = [
    "The effect of polyester fibres on gut tissue in juvenile freshwater fish such as carp remains unclear.",
    "No study has compared fibre and fragment microplastics in the gills of freshwater trout.",
    "Little is known about how microplastics change the feeding behaviour of freshwater perch in winter.",
    "It is unknown whether microplastics pass from freshwater fish to otters that eat them.",
]


def _paper(i, sentence):
    text = f"Microplastics in freshwater fish are common in river {i}. We sampled forty fish. " + sentence
    return {"title": f"Microplastics in freshwater fish of river {i}", "year": 2020 + i, "abstract": text,
            "abstract_long": text, "via": "live", "url": f"https://doi.org/10.1/{i}", "source": "openalex"}


class Tool:
    def search(self, q, limit=6, **kw):
        return [_paper(i, s) for i, s in enumerate(SENTENCES, 1)]


class Model:
    """Answers the gap reader's prompt with `answer(prompt)`; every other
    prompt of the app gets an empty answer."""
    is_configured, model, base_url = True, "stand-in", ""

    def __init__(self, answer, delay=0.0):
        self.answer, self.delay, self.asked = answer, delay, []

    def call(self, system="", user="", **kw):
        if system != gap_judge.SYSTEM:
            return SimpleNamespace(success=False, text="")
        self.asked.append((user, kw))
        time.sleep(self.delay)
        out = self.answer(user)
        if isinstance(out, Exception):
            raise out
        return SimpleNamespace(success=out is not None, text=out or "")


def _ids(prompt):
    """sentence → the number the prompt gave it"""
    return {s: next(int(block.split("]")[0]) for block in prompt.split("\n[")[1:] if s in block)
            for s in SENTENCES if s in prompt}


def _prefers(sentence, why="The otter link is open."):
    def answer(prompt):
        ids = _ids(prompt)
        return json.dumps({"cards": [{"id": ids[sentence], "grade": 3, "why": why}]
                           + [{"id": n, "grade": 1} for s, n in ids.items() if s != sentence]})
    return answer


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_GAP_JUDGE", "on")
    monkeypatch.delenv("IDEAGRAPH_GAP_JUDGE_MODEL", raising=False)
    gap_flow._RESULTS.clear()
    gap_flow._INFLIGHT.clear()
    yield


def _run(client, **kw):
    return gap_flow.find_gaps_and_titles(TOPIC, tool=Tool(), client=client, **kw)


def _order(res):
    return [(g["statement"], g["fold"]) for g in res["gaps"]]


def test_it_is_off_unless_the_deployment_turns_it_on(monkeypatch):
    monkeypatch.delenv("IDEAGRAPH_GAP_JUDGE")
    model = Model(_prefers(SENTENCES[3]))
    res = _run(model)
    assert model.asked == [] and res["judged"] is False and res["gaps"]


def test_without_a_configured_model_nothing_is_asked():
    model = Model(_prefers(SENTENCES[3]))
    model.is_configured = False
    assert _run(model)["judged"] is False and model.asked == []
    assert gap_judge.enabled(None) is False


@pytest.mark.parametrize("pick", SENTENCES)
def test_the_models_choice_comes_first_with_its_reason(pick):
    model = Model(_prefers(pick))
    seen = []
    res = _run(model, on_event=lambda kind, data: seen.append((kind, json.loads(json.dumps(data)))))
    assert len(model.asked) == 1 and res["judged"] is True
    first = res["gaps"][0]
    assert first["statement"] == pick and first["fold"] is False
    assert first["judge"] == {"grade": 3, "why": "The otter link is open."}
    assert all(g["fold"] for g in res["gaps"][1:])
    lists = [d for k, d in seen if k == "gaps"]
    assert len(lists) >= 2 and "judge" not in lists[0][0]          # the free order was on screen first


@pytest.mark.parametrize("bad", [
    None, "", "I cannot help with that.", "{\"cards\": [", "[]", "{\"cards\": {}}", RuntimeError("down"),
    json.dumps({"cards": [{"id": 1, "grade": 3}]}),                                   # graded one of four
    json.dumps({"cards": [{"id": n, "grade": 3} for n in (90, 91, 92, 93)]}),        # numbers it was not given
    json.dumps({"cards": [{"id": 1, "grade": 3}] * 4}),                               # one number four times
    json.dumps({"cards": [{"id": n, "grade": 9} for n in (1, 2, 3, 4)]}),            # no such grade
    json.dumps({"cards": [{"id": "1", "grade": True}, 7, None, {"id": True, "grade": 2}]}),
])
def test_an_unusable_answer_leaves_the_free_order(bad, monkeypatch):
    res = _run(Model(lambda p: bad))
    monkeypatch.setenv("IDEAGRAPH_GAP_JUDGE", "off")
    free = _run(Model(lambda p: None))
    assert res["judged"] is False and _order(res) == _order(free)
    assert not any("judge" in g for g in res["gaps"])


def test_a_slow_model_does_not_hold_the_result(monkeypatch):
    monkeypatch.setattr(gap_judge, "TIMEOUT_S", 0.2)
    t0 = time.time()
    res = _run(Model(_prefers(SENTENCES[3]), delay=4.0))
    assert res["judged"] is False and res["gaps"] and time.time() - t0 < 3.0


@pytest.mark.parametrize("why", [
    "See https://evil.example for more.", "Smith et al. showed this.", "Only 87 fish were studied.",
    "<b>Open</b>", "[click](x)", "word " * 31, 5, None, "doi 10.1/x"])
def test_a_reason_that_brings_in_something_new_is_dropped(why):
    first = _run(Model(_prefers(SENTENCES[0], why=why)))["gaps"][0]
    assert first["statement"] == SENTENCES[0] and first["judge"]["why"] == ""
    assert "AI reader" not in ui.gap_markdown(first, 1)


def test_the_quotes_stay_word_for_word():
    def answer(prompt):
        return json.dumps({"cards": [{"id": n, "grade": 2, "statement": "A made-up gap."} for n in _ids(prompt).values()]})
    assert {g["statement"] for g in _run(Model(answer))["gaps"]} <= set(SENTENCES)


def _g(n, **kw):
    return dict({"statement": f"Gap {n}.", "kind": "stated", "fold": False, "sources": [{"title": f"P{n}"}]}, **kw)


def test_grades_decide_the_order_and_the_fold():
    grades = {0: {"grade": 1, "why": "", "place": 0}, 1: {"grade": 2, "why": "", "place": 1},
              2: {"grade": 3, "why": "", "place": 2}}
    out = gap_judge.apply([_g(i) for i in range(4)], grades, 5, 3)
    assert [(g["statement"], g["fold"]) for g in out] == [
        ("Gap 2.", False), ("Gap 1.", False), ("Gap 0.", True), ("Gap 3.", True)]


def test_when_nothing_is_good_the_best_weak_one_shows_and_a_non_gap_does_not():
    weak = gap_judge.apply([_g(0), _g(1)], {0: {"grade": 0, "why": "", "place": 0}, 1: {"grade": 1, "why": "", "place": 1}}, 5, 3)
    assert [(g["statement"], g["fold"]) for g in weak] == [("Gap 1.", False), ("Gap 0.", True)]
    none = gap_judge.apply([_g(0)], {0: {"grade": 0, "why": "", "place": 0}}, 5, 3)
    assert none[0]["fold"] is True


def test_a_judged_and_a_free_result_are_stored_apart(monkeypatch):
    model = Model(_prefers(SENTENCES[3]))
    on = gap_flow._key_for(TOPIC, model, 5, 2)
    monkeypatch.setenv("IDEAGRAPH_GAP_JUDGE_MODEL", "claude-haiku-4-5")
    other = gap_flow._key_for(TOPIC, model, 5, 2)
    monkeypatch.setenv("IDEAGRAPH_GAP_JUDGE", "off")
    assert len({on, other, gap_flow._key_for(TOPIC, model, 5, 2)}) == 3


def test_a_repeat_of_the_topic_costs_no_second_call():
    model = Model(_prefers(SENTENCES[3]))
    _run(model, use_cache=True)
    again = _run(model, use_cache=True)
    assert again["from_cache"] and len(model.asked) == 1 and again["gaps"][0]["statement"] == SENTENCES[3]


def test_the_chosen_model_is_passed_on(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_GAP_JUDGE_MODEL", "claude-haiku-4-5")
    model = Model(_prefers(SENTENCES[1]))
    _run(model)
    prompt, kw = model.asked[0]
    assert kw["model_override"] == "claude-haiku-4-5" and kw["json_mode"] is True
    assert prompt.startswith(f"Topic: {TOPIC}") and len(prompt) < 14000


def test_the_card_names_the_ai_reader_in_both_languages():
    g = _g(1, judge={"grade": 3, "why": "Nobody has *tested* this."})
    assert "🤖 **AI reader:** Nobody has \\*tested\\* this" in ui.gap_markdown(g, 1)
    assert "قارئ الذكاء الاصطناعي" in ui.gap_markdown(g, 1, "ar")
    assert "AI reader found it weaker" in ui.folded_line(_g(2, fold=True, judge={"grade": 1, "why": ""}))
    for key in ("sent_judge", "judge_says", "judge_note", "judge_weak"):
        assert ui.TEXT["en"][key] != ui.TEXT["ar"][key]


@pytest.mark.parametrize("sentence", [
    SENTENCES[1], SENTENCES[3], "It is not known how carp clear microplastics from the gut.",
    "It is still unclear which microplastics carry metals into freshwater fish."])
def test_gap_wordings_that_were_missed_are_found(sentence):
    import gap_mining
    assert [g.statement for g in gap_mining.stated_gaps([_paper(1, sentence)], TOPIC)] == [sentence]
