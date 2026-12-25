"""Specialist-team round one (2026-12-23): early-return paper search, a
bounded shared search pool, lazy agent clients and the offline embedder.
Nothing here touches the network."""
from __future__ import annotations

import threading
import time

import prior_art
import pytest


@pytest.fixture(autouse=True)
def _drafts_on(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_GAP_TEMPLATE_TITLES", "1")


def _slow(release):
    def fn(q, n):
        release.wait(5)
        return ["late"]
    return fn


def test_search_returns_early_once_two_sources_answered():
    release = threading.Event()
    runnable = [("a", lambda q, n: ["p1"]), ("b", lambda q, n: ["p2"]), ("slow", _slow(release))]
    t0 = time.time()
    out = dict(prior_art._run_sources(runnable, "q", 5, deadline_s=3.0, soft_s=0.2))
    took = time.time() - t0
    release.set()
    assert took < 1.5, took
    assert out["a"] == ["p1"] and out["b"] == ["p2"]
    assert isinstance(out["slow"], prior_art.SourceTooSlow)


def test_search_keeps_waiting_while_only_one_source_answered():
    release = threading.Event()

    def late_ok(q, n):
        time.sleep(0.4)
        return ["p3"]

    runnable = [("a", lambda q, n: ["p1"]), ("late", late_ok), ("slow", _slow(release))]
    out = dict(prior_art._run_sources(runnable, "q", 5, deadline_s=3.0, soft_s=0.1))
    release.set()
    assert out["late"] == ["p3"]   # waited past the soft deadline for a second answer
    assert isinstance(out["slow"], prior_art.SourceTooSlow)


def test_an_empty_answer_counts_but_one_source_must_have_papers():
    release = threading.Event()
    runnable = [("a", lambda q, n: ["p1"]), ("empty", lambda q, n: []), ("slow", _slow(release))]
    t0 = time.time()
    out = dict(prior_art._run_sources(runnable, "q", 5, deadline_s=3.0, soft_s=0.1))
    release.set()
    assert time.time() - t0 < 1.5
    assert out["a"] == ["p1"] and out["empty"] == []


def test_soft_deadline_zero_turns_early_return_off(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_SEARCH_SOFT_S", "0")
    assert prior_art.soft_deadline_s() == 0.0


def test_slow_searches_do_not_pile_up_threads():
    release = threading.Event()
    before = threading.active_count()
    for _ in range(30):
        prior_art._run_sources([("a", lambda q, n: ["p"]), ("slow", _slow(release))], "q", 5,
                               deadline_s=0.05, soft_s=0.01)
    grown = threading.active_count() - before
    release.set()
    # the shared pool caps workers (default 32); a pool per search left one
    # thread per slow source behind (30 here)
    assert grown <= 33


def test_agent_client_is_built_lazily_and_tolerates_a_missing_key(monkeypatch):
    import config
    from agents.base_agent import BaseAgent
    monkeypatch.setattr(config, "PROVIDER", "deepseek")
    monkeypatch.setattr(config, "DEEPSEEK_API_KEY", "")
    a = BaseAgent()
    assert a._client is None
    assert a.client is not None   # no OpenAIError for an empty key


def test_embedder_fails_fast_when_hub_is_unreachable(monkeypatch):
    import semantic_novelty as sn
    monkeypatch.setattr(sn, "_EMBEDDER", None)
    monkeypatch.setattr(sn, "_EMBEDDER_FAILED", None)
    monkeypatch.setattr(sn, "_model_cached", lambda: False)
    monkeypatch.setattr(sn, "_hub_reachable", lambda timeout=3.0: False)
    t0 = time.time()
    assert sn.get_embedder() is None
    assert time.time() - t0 < 1.0
    assert "not reachable" in sn.embedder_status()["error"]


# ── author-stated gaps and the gap → titles flow ─────────────────────────────

import gap_flow  # noqa: E402
import gap_mining  # noqa: E402

_PAPERS = [
    {"title": "Microplastic accumulation in freshwater fish tissues", "year": 2025, "doi": "10.1/a",
     "url": "https://doi.org/10.1/a", "via": "live", "similarity": 0.6,
     "abstract": "Microplastics are found in freshwater fish. However, the understanding of tissue-specific "
                 "MP accumulation in fish remains limited. We sampled 300 fish from six rivers. "
                 "Gills held most particles in every river sampled."},
    {"title": "Microplastics in Neotropical freshwater fish: a review", "year": 2024, "doi": "10.1/b",
     "url": "https://doi.org/10.1/b", "via": "live", "similarity": 0.5,
     "abstract": "We reviewed 80 studies of microplastics in freshwater fish from South America. Most were "
                 "from Brazil and used visual sorting. Significant research gaps remain, including broader "
                 "inclusion of Neotropical fish species and trophic transfer of microplastics."},
    {"title": "Office ergonomics and back pain", "year": 2020, "doi": "10.1/c", "url": "https://doi.org/10.1/c",
     "via": "live", "similarity": 0.1,
     "abstract": "Desk height matters for workers. Little is known about standing desks in call centres."},
]


def test_stated_gaps_quote_real_sentences_from_on_topic_papers():
    gaps = gap_mining.stated_gaps(_PAPERS, "microplastics in freshwater fish")
    assert len(gaps) == 2                       # the off-topic ergonomics sentence is dropped
    for g in gaps:
        src = g.sources[0]
        paper = next(p for p in _PAPERS if p["title"] == src["title"])
        assert g.statement in paper["abstract"]  # quoted word for word, never invented
        assert src["doi"]
    by_phrase = {g.outcome: g for g in gaps}
    assert "tissue-specific MP accumulation in fish" in by_phrase
    assert "background" in by_phrase["tissue-specific MP accumulation in fish"].caveat
    assert any("still open" in g.caveat for g in gaps)   # the review's closing sentence


def test_mine_gaps_falls_back_to_stated_gaps_outside_ml():
    rep = gap_mining.mine_gaps("microplastics in freshwater fish", papers=_PAPERS)
    assert rep.gaps and all(g.kind == "stated" for g in rep.gaps)


def test_stated_gaps_can_be_turned_off():
    rep = gap_mining.mine_gaps("microplastics in freshwater fish", papers=_PAPERS, include_stated=False)
    assert not rep.gaps


class _Tool:
    def __init__(self, papers):
        self.papers = papers

    def search(self, q, limit=6, **kw):
        return [dict(p) for p in self.papers][:limit]

    def search_with_status(self, q, limit=6, **kw):
        return self.search(q, limit), {"via": "live", "answered": ["openalex"]}


def test_flow_streams_papers_then_gaps_then_titles_and_checks_each_title():
    seen = []
    res = gap_flow.find_gaps_and_titles("microplastics in freshwater fish", tool=_Tool(_PAPERS),
                                        on_event=lambda k, p: seen.append(k))
    order = [k for k in seen if k in ("papers", "gaps", "titles")]
    assert order == ["papers", "gaps", "titles"]
    assert seen[-1] == "done" and seen.count("title_checked") == len(res["titles"])
    assert res["title_source"] == "template" and res["titles"]
    for t in res["titles"]:
        assert t["label"] in ("known", "adjacent", "near", "new", "unchecked")
        assert t["closest"].get("title") in {p["title"] for p in _PAPERS}   # only returned papers


def test_flow_uses_model_titles_when_a_model_is_connected():
    class R:
        success = True
        text = '{"titles": ["Trophic transfer of microplastics in Amazonian catfish", "Second title here ok"]}'

    class C:
        is_configured = True

        def call(self, **kw):
            return R()

    res = gap_flow.find_gaps_and_titles("microplastics in freshwater fish", tool=_Tool(_PAPERS), client=C())
    assert res["title_source"] == "model"
    assert "Trophic transfer of microplastics in Amazonian catfish" in [t["title"] for t in res["titles"]]


def test_flow_with_no_papers_returns_cleanly():
    res = gap_flow.find_gaps_and_titles("anything", tool=_Tool([]))
    assert res["papers"] == [] and res["gaps"] == [] and res["titles"] == []


def test_later_work_names_a_newer_close_paper():
    newer = dict(_PAPERS[0], title="Tissue-specific microplastic accumulation in carp", year=2026, similarity=0.7)
    gap = {"kind": "stated", "outcome": "tissue-specific MP accumulation in fish",
           "statement": "However, the understanding of tissue-specific MP accumulation in fish remains limited.",
           "sources": [{"title": _PAPERS[0]["title"], "year": 2025}]}
    lw = gap_flow.later_work(_Tool([newer]), gap, "microplastics")
    assert lw["checked"] and lw["paper"]["title"] == newer["title"]
