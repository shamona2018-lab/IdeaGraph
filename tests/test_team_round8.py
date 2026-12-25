"""Round 8 of the specialist-team work: one search that asks for the
abstracts where authors name a gap, and a stricter order and fold. No test
touches the network or loads an embedding model."""
import time

import pytest

import gap_flow
import literature
from tools import openalex

TOPIC = "microplastics in freshwater fish"
SHARP = ("The effect of polyester fibres on gut tissue in juvenile freshwater fish such as carp remains unclear, "
         "and long-term exposure studies are needed.")


@pytest.fixture(autouse=True)
def _clean():
    gap_flow._RESULTS.clear()
    gap_flow._INFLIGHT.clear()
    openalex.clear_cache()
    yield


def _paper(title, abstract, **kw):
    return dict({"title": title, "year": 2024, "abstract": abstract, "abstract_long": abstract, "via": "live",
                 "url": "https://doi.org/10.1/" + str(abs(hash(title)) % 9999), "source": "openalex"}, **kw)


class Tool:
    """A paper search whose ordinary results name no gap."""
    def __init__(self, named=(), delay=0.0, fail=False):
        self.named, self.delay, self.fail, self.asked = list(named), delay, fail, []

    def search(self, q, limit=6, **kw):
        return [_paper("Microplastics in freshwater fish of three rivers",
                       "We measured microplastics in freshwater fish. Fibres were the most common type found.")]

    def gap_abstracts(self, topic, limit=50, since_year=None):
        self.asked.append((topic, limit, since_year))
        time.sleep(self.delay)
        if self.fail:
            raise RuntimeError("down")
        return self.named


NAMED = _paper("Polyester fibres and the gut of freshwater fish",
               "Microplastics in freshwater fish are common. We fed fibres to forty carp for ten days. Growth did not "
               "change in this period. " + SHARP)


def test_a_gap_only_the_new_search_finds_is_shown_with_its_paper():
    tool = Tool([NAMED])
    r = gap_flow.find_gaps_and_titles(TOPIC, tool=tool)
    assert r["gaps"][0]["statement"] == SHARP and not r["gaps"][0]["fold"]
    assert any(p["title"] == NAMED["title"] for p in r["papers"])       # every source is in the papers list
    assert tool.asked and tool.asked[0][1] == gap_flow.NAMED_PAPERS


@pytest.mark.parametrize("tool", [Tool(fail=True), Tool([])])
def test_without_an_answer_from_it_the_flow_goes_on(tool):
    r = gap_flow.find_gaps_and_titles(TOPIC, tool=tool)
    assert r["papers"] and r["gaps"] == []


def test_a_slow_answer_does_not_hold_the_result(monkeypatch):
    monkeypatch.setattr(gap_flow, "NAMED_WAIT_S", 0.1)
    t0 = time.time()
    gap_flow.find_gaps_and_titles(TOPIC, tool=Tool([NAMED], delay=3.0))
    assert time.time() - t0 < 2.5


def test_the_request_asks_for_topic_and_gap_phrases(monkeypatch):
    seen = []

    def fake(params):
        seen.append(params)
        return {"results": []}
    monkeypatch.setattr(openalex, "_http_get", fake)
    assert openalex.gap_works("fish, plastics: (gills)", limit=500, since_year=2014) == []
    flt = seen[0]["filter"]
    assert "title_and_abstract.search:fish plastics gills" in flt and '"remains unclear"|' in flt
    assert "from_publication_date:2014-01-01" in flt and seen[0]["per-page"] == 100
    assert openalex.gap_works("  ") == [] and len(seen) == 1


def test_offline_the_search_asks_nothing(monkeypatch):
    monkeypatch.setattr(openalex, "gap_works", lambda *a, **k: pytest.fail("asked while offline"))
    tool = literature.LiteratureTool(None, web_budget=0)
    tool.live = False
    assert tool.gap_abstracts(TOPIC) == []


def test_a_vague_call_never_leads_a_sharp_gap():
    place = {"kind": "abstract", "pos": 0.1, "next_is_aim": True}
    g = [{"kind": "stated", "statement": s, "status": "open", "caveat": "",
          "sources": [{"title": "Microplastics in freshwater fish", "year": 2024, "place": place}]}
         for s in ("More research on microplastics in freshwater fish is needed.", SHARP)]
    assert gap_flow.rank_and_fold(g, TOPIC, 5)[0]["statement"] == SHARP


def test_such_as_points_at_nothing_earlier():
    import gap_mining
    m = gap_mining.gap_cue(SHARP)
    assert m and not gap_mining.not_a_gap(SHARP, m)
    s = "The effect of such fibres on the gut of freshwater fish remains unclear."
    assert gap_mining.not_a_gap(s, gap_mining.gap_cue(s))


def test_a_structured_abstract_heading_starts_a_new_sentence():
    import gap_mining
    out = gap_mining._sentences("Banks have to follow the required policies and guidelines.Originality/Value - "
                                "Previous studies of bank efficiency remain limited.")
    assert len(out) == 2 and out[1].startswith("Originality/Value")
