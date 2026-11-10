"""
The literature tool the swarm's agents call (literature.py, tools/crossref.py).

All HTTP is replayed from recorded fixtures in tests/fixtures/literature/;
nothing touches the network.
"""
from __future__ import annotations

import json
import os

import pytest

import literature as lit
import novelty_swarm as ns
import prior_art as pa
from agents.novelty_critic import critique_novelty
from novelty_swarm import SwarmCandidate, SwarmConfig, SwarmSkill
from tools import arxiv as ax
from tools import circuit_breaker as cb
from tools import crossref as cr
from tools import openalex as oa
from tools import pubmed as pm
from tools import semantic_scholar as s2

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "literature")
QUERY = "retrieval augmented generation hallucination"


def _fixture(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as fh:
        return fh.read()


class _HTTP:
    def __init__(self, status, body):
        self.status_code, self.text, self._body = status, body, body

    def json(self):
        return json.loads(self._body)


class _Counter:
    def __init__(self, body, status=200):
        self.calls, self.body, self.status = 0, body, status

    def __call__(self, *a, **k):
        self.calls += 1
        if isinstance(self.body, Exception):
            raise self.body
        return _HTTP(self.status, self.body)


class _PubMedHTTP:
    """esearch answers with the recorded PMIDs, efetch with the recorded records."""

    def __init__(self, status=200):
        self.calls, self.status, self.urls, self.params = 0, status, [], []

    def __call__(self, url, params=None, **k):
        self.calls += 1
        self.urls.append(url)
        self.params.append(dict(params or {}))
        body = _fixture("pubmed_esearch.json") if "esearch" in url else _fixture("pubmed_efetch.xml")
        return _HTTP(self.status, body)


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    cb.reset_all()
    for mod in (ax, oa, s2, cr, pm):
        mod.clear_cache()
        monkeypatch.setattr(mod, "_MIN_GAP", 0.0)
        monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    monkeypatch.setattr(ax, "_disk_cache_get", lambda k: None)
    monkeypatch.setattr(ax, "_disk_cache_put", lambda k, v: None)
    monkeypatch.setattr(ax, "_disk_index_append", lambda *a, **k: None)
    monkeypatch.setattr(pa, "_dense_similarities", lambda t, c: None)
    yield
    cb.reset_all()


@pytest.fixture
def recorded(monkeypatch):
    """Every paper API answers with its recorded fixture."""
    http = {
        "arxiv": _Counter(_fixture("arxiv.xml")),
        "semantic_scholar": _Counter(_fixture("s2.json")),
        "openalex": _Counter(_fixture("openalex.json")),
        "crossref": _Counter(_fixture("crossref.json")),
        "pubmed": _PubMedHTTP(),
    }
    monkeypatch.setattr(ax._SESSION, "get", http["arxiv"])
    monkeypatch.setattr(s2._SESSION, "get", http["semantic_scholar"])
    monkeypatch.setattr(oa._SESSION, "get", http["openalex"])
    monkeypatch.setattr(cr._SESSION, "get", http["crossref"])
    monkeypatch.setattr(pm._SESSION, "get", http["pubmed"])
    return http


@pytest.fixture
def all_down(monkeypatch):
    def boom(*a, **k):
        raise pa.SourceDown("network error: proxy refused")
    for src in lit.DEFAULT_SOURCES:
        monkeypatch.setitem(pa._ADAPTERS, src, boom)


# ── Crossref adapter (recorded live) ─────────────────────────────────────────

def test_crossref_parses_recorded_response():
    works = cr.parse_response(json.loads(_fixture("crossref.json")))
    assert len(works) == 3
    w = works[0]
    assert "Retrieval" in w["title"] and "hallucination" in w["title"].lower()
    assert w["doi"] and w["url"] == f"https://doi.org/{w['doi']}"
    assert w["year"] >= 2024
    assert "<jats" not in w["abstract"] and w["abstract"]          # JATS stripped
    assert w["authors"] and " " in w["authors"][0]                # "Given Family"


def test_crossref_search_sends_polite_request(monkeypatch, recorded):
    monkeypatch.setenv("CROSSREF_MAILTO", "ops@example.org")
    seen = {}

    def get(url, params=None, timeout=None, headers=None):
        seen.update(url=url, params=params, headers=headers)
        return _HTTP(200, _fixture("crossref.json"))
    monkeypatch.setattr(cr._SESSION, "get", get)
    works = cr.search_works(QUERY, limit=3)
    assert len(works) == 3
    assert seen["params"]["query.bibliographic"] == QUERY and seen["params"]["mailto"] == "ops@example.org"
    assert "mailto:ops@example.org" in seen["headers"]["User-Agent"]
    # Second call is served from memory.
    monkeypatch.setattr(cr._SESSION, "get", _Counter(RuntimeError("must not be called")))
    assert cr.search_works(QUERY, limit=3) == works


def test_crossref_failure_reports_reason(monkeypatch):
    monkeypatch.setattr(cr._SESSION, "get", _Counter(cr.requests.ConnectionError("refused")))
    assert cr.search_works(QUERY) == []
    assert cr.last_error()["kind"] == "network"
    with pytest.raises(pa.SourceDown):
        pa._from_crossref(QUERY, 3)


def test_pubmed_parses_recorded_records():
    ids = pm.parse_esearch(_fixture("pubmed_esearch.json"))
    assert ids == ["41477345", "38799167", "39322717"]
    works = pm.parse_efetch(_fixture("pubmed_efetch.xml"))
    assert [w["pmid"] for w in works] == ids
    tx = works[2]
    assert tx["title"] == "A foundation model for clinician-centered drug repurposing"
    assert tx["doi"] == "10.1038/s41591-024-03233-x" and tx["year"] == 2024
    assert tx["venue"] == "Nature medicine" and "TxGNN" in tx["abstract"]
    assert tx["url"] == "https://pubmed.ncbi.nlm.nih.gov/39322717/"
    assert "Marinka Zitnik" in tx["authors"]
    # Structured abstracts keep their section label.
    assert works[1]["abstract"].startswith("Background: ")


def test_pubmed_search_sends_two_polite_requests(monkeypatch):
    http = _PubMedHTTP()
    monkeypatch.setattr(pm._SESSION, "get", http)
    monkeypatch.setenv("NCBI_EMAIL", "dev@example.org")
    works = pm.search_works("graph neural networks drug repurposing", limit=3)
    assert len(works) == 3 and http.calls == 2
    assert http.urls[0].endswith("esearch.fcgi") and http.urls[1].endswith("efetch.fcgi")
    assert http.params[0]["db"] == "pubmed" and http.params[0]["retmax"] == 3
    assert http.params[0]["tool"] == "ideagraph" and http.params[0]["email"] == "dev@example.org"
    assert http.params[1]["id"] == "41477345,38799167,39322717"
    # Second call is served from memory.
    pm.search_works("graph neural networks drug repurposing", limit=3)
    assert http.calls == 2


def test_pubmed_no_match_is_an_answer_not_a_failure(monkeypatch):
    monkeypatch.setattr(pm._SESSION, "get",
                        lambda *a, **k: _HTTP(200, '{"esearchresult": {"idlist": []}}'))
    assert pa._from_pubmed("zzzz nothing", 3) == []
    assert pm.last_error() is None


def test_pubmed_failure_reports_reason(monkeypatch):
    def boom(*a, **k):
        raise ConnectionError("proxy refused")
    monkeypatch.setattr(pm._SESSION, "get", boom)
    with pytest.raises(pa.SourceDown):
        pa._from_pubmed("graph neural networks drug repurposing", 3)


def test_pubmed_is_a_default_source():
    assert "pubmed" in pa.ALL_SOURCES and pa._ADAPTERS["pubmed"] is pa._from_pubmed
    assert "pubmed" in lit.DEFAULT_SOURCES


def test_biomedical_query_reaches_pubmed_papers(recorded):
    papers = lit.LiteratureTool(live=True).search("graph neural networks drug repurposing", limit=8)
    pub = [p for p in papers if p["source"] == "pubmed"]
    assert pub and any("drug repurposing" in p["title"].lower() for p in pub)


def test_crossref_is_a_prior_art_source():
    assert "crossref" in pa.ALL_SOURCES and pa._ADAPTERS["crossref"] is pa._from_crossref


def test_openalex_recorded_response_normalises(recorded):
    works = oa.search_works(QUERY, limit=3)
    assert len(works) == 3 and all(w["title"] for w in works)
    assert any("hallucination" in w["title"].lower() for w in works)


# ── LiteratureTool.search ───────────────────────────────────────────────────

def test_search_merges_four_sources_ranks_and_caches(recorded):
    tool = lit.LiteratureTool(live=True)
    papers = tool.search(QUERY, limit=6, agent="reviewer", purpose="test")
    assert 3 <= len(papers) <= 6
    assert all(p["via"] == "live" and p["title"] and "similarity" in p for p in papers)
    sims = [p["similarity"] for p in papers]
    assert sims == sorted(sims, reverse=True)
    # The same paper from arXiv and Semantic Scholar is listed once.
    titles = [p["title"].lower() for p in papers]
    assert len(titles) == len(set(titles))
    sources = {p["source"] for p in tool._mem[next(iter(tool._mem))]}
    assert {"arxiv", "semantic_scholar", "openalex", "crossref"} <= sources
    e = tool.log[-1]
    assert e["via"] == "live" and set(e["answered"]) == set(lit.DEFAULT_SOURCES) and e["agent"] == "reviewer"
    # A fresh tool (new run) answers from the disk cache without any HTTP.
    before = {k: v.calls for k, v in recorded.items()}
    again = lit.LiteratureTool(live=True).search(QUERY, limit=6)
    assert [p["title"] for p in again] == [p["title"] for p in papers]
    assert all(p["via"] == "cache" for p in again)
    assert {k: v.calls for k, v in recorded.items()} == before


def test_search_remembers_papers_in_offline_index(recorded, tmp_path, monkeypatch):
    idx = tmp_path / "idx.jsonl"
    monkeypatch.setenv("IDEAGRAPH_PAPER_INDEX", str(idx))
    lit.LiteratureTool(live=True).search(QUERY)
    assert "Self-RAG" in idx.read_text()


def test_expired_cache_is_ignored(recorded, monkeypatch):
    lit.LiteratureTool(live=True).search(QUERY)
    monkeypatch.setenv("IDEAGRAPH_LIT_CACHE_TTL_H", "0")
    cr.clear_cache()            # the adapter's own in-memory cache would answer otherwise
    before = recorded["crossref"].calls
    lit.LiteratureTool(live=True).search(QUERY)
    assert recorded["crossref"].calls == before + 1


class _WebClient:
    def __init__(self, papers, extra_url=None):
        self.papers, self.calls, self.extra_url = papers, 0, extra_url

    def web_search(self, prompt, max_uses=1, max_tokens=1500, model_override=None):
        self.calls += 1
        srcs = [{"title": p["title"], "url": p["url"]} for p in self.papers]
        listed = list(self.papers)
        if self.extra_url:
            listed.append({"title": "A paper the model made up", "url": self.extra_url})
        return {"success": True, "cost_usd": 0.02, "sources": srcs,
                "text": json.dumps({"papers": listed})}


WEB_PAPERS = [{"title": "Self-RAG: Learning to Retrieve, Generate, and Critique through Self-Reflection",
               "year": 2023, "url": "https://arxiv.org/abs/2310.11511", "finding": "self-reflective RAG"}]


def test_web_fallback_when_every_api_is_down_keeps_only_seen_urls(all_down):
    client = _WebClient(WEB_PAPERS, extra_url="https://example.org/fake")
    tool = lit.LiteratureTool(client, live=True, web_budget=1)
    papers = tool.search(QUERY)
    assert [p["title"] for p in papers] == [WEB_PAPERS[0]["title"]]
    assert papers[0]["via"] == "web_search" and client.calls == 1
    assert tool.summary()["web_cost_usd"] == 0.02
    # Budget spent: the next new query falls back to the offline index, no web call.
    tool.search("graph neural networks for molecules")
    assert client.calls == 1 and tool.log[-1]["via"] in ("offline_index", "none")


def test_web_fallback_matches_links_loosely_and_keeps_raw_results(all_down):
    class Loose(_WebClient):
        def web_search(self, prompt, **kw):
            self.calls += 1
            return {"success": True, "cost_usd": 0.02,
                    "sources": [{"title": WEB_PAPERS[0]["title"], "url": "https://www.arxiv.org/abs/2310.11511/"}],
                    "text": json.dumps({"papers": WEB_PAPERS})}

    papers = lit.LiteratureTool(Loose([]), live=True, web_budget=1).search(QUERY)
    assert [p["title"] for p in papers] == [WEB_PAPERS[0]["title"]]

    class Prose(_WebClient):
        def web_search(self, prompt, **kw):
            return {"success": True, "cost_usd": 0.02, "text": "Here are some papers I found.",
                    "sources": [{"title": "Self-RAG", "url": "https://arxiv.org/abs/2310.11511"},
                                {"title": "A blog post about RAG", "url": "https://blog.example.com/rag"}]}

    papers = lit.LiteratureTool(Prose([]), live=True, web_budget=1).search(QUERY)
    assert [p["url"] for p in papers] == ["https://arxiv.org/abs/2310.11511"]


def test_offline_neighbours_sharing_only_a_word_are_dropped(all_down, tmp_path, monkeypatch):
    idx = tmp_path / "idx.jsonl"
    idx.write_text(json.dumps({"title": "Generation of graph layouts for molecules", "abstract": ""}) + "\n")
    monkeypatch.setenv("IDEAGRAPH_PAPER_INDEX", str(idx))
    monkeypatch.setattr("paper_index._seed", lambda: [])
    assert lit.LiteratureTool(live=True, web_budget=0).search(QUERY) == []


def test_offline_index_fallback_is_labelled(all_down, tmp_path, monkeypatch):
    idx = tmp_path / "idx.jsonl"
    idx.write_text(json.dumps({"title": "Retrieval augmented generation reduces hallucination",
                               "abstract": "", "url": "https://x.org/1", "year": 2022}) + "\n")
    monkeypatch.setenv("IDEAGRAPH_PAPER_INDEX", str(idx))
    tool = lit.LiteratureTool(live=True, web_budget=0)
    papers = tool.search(QUERY)
    assert papers and papers[0]["via"] == "offline_index"
    assert tool.log[-1]["via"] == "offline_index"
    assert "[offline index]" in lit.format_papers(papers)
    # Offline answers are not cached as if they were live.
    assert not os.listdir(lit.cache_dir()) if os.path.isdir(lit.cache_dir()) else True


def test_live_off_never_touches_the_network(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_LIT_LIVE", "0")
    for src in lit.DEFAULT_SOURCES:
        monkeypatch.setitem(pa._ADAPTERS, src, lambda q, n: pytest.fail("network used"))
    lit.LiteratureTool(web_budget=0).search(QUERY)


def test_empty_query_returns_nothing():
    tool = lit.LiteratureTool(live=False, web_budget=0)
    assert tool.search("   ") == [] and tool.log == []


# ── Citations ────────────────────────────────────────────────────────────────

PAPERS = [
    {"title": "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks", "year": 2020,
     "url": "https://arxiv.org/abs/2005.11401"},
    {"title": "Self-RAG: Learning to Retrieve, Generate, and Critique through Self-Reflection", "year": 2023,
     "url": "https://arxiv.org/abs/2310.11511"},
]


def test_resolve_citation_by_marker_then_title():
    assert lit.resolve_citation("closest is [P2], which critiques its own output", PAPERS) is PAPERS[1]
    assert lit.resolve_citation("Lewis et al.'s Retrieval-Augmented Generation for Knowledge-Intensive "
                                "NLP Tasks (RAG)", PAPERS) is PAPERS[0]
    assert lit.resolve_citation("BM25 over abstracts", PAPERS) is None
    assert lit.resolve_citation("[P9]", PAPERS) is None


def test_expand_refs_names_the_paper():
    out = lit.expand_refs("Beat [P1] by 3 points", PAPERS)
    assert "[P1]" not in out and "Retrieval-Augmented Generation for Knowledge" in out and "(2020)" in out


# ── Agent protocol ───────────────────────────────────────────────────────────

class _Resp:
    def __init__(self, text, success=True):
        self.text, self.success, self.error, self.cost_usd = text, success, None, 0.0


class _ScriptedClient:
    def __init__(self, replies):
        self.replies, self.users = list(replies), []

    def is_configured(self):
        return True

    def call(self, system, user, **kw):
        self.users.append(user)
        return _Resp(self.replies.pop(0))


class _FakeTool:
    def __init__(self):
        self.queries = []

    def search(self, q, limit=6, agent="", purpose=""):
        self.queries.append((q, purpose))
        if purpose == "follow-up":
            return [dict(PAPERS[1], via="live")]
        return [dict(PAPERS[0], via="live")]


def test_agent_answers_from_seeded_papers_in_one_call():
    client = _ScriptedClient([json.dumps({"verdict": "revise", "nearest_competitor": "[P1]"})])
    tool = _FakeTool()
    resp, obj, papers, calls = lit.call_with_literature(client, tool, system="s", user="u",
                                                        seed_queries=["q"], agent="reviewer")
    assert calls == 1 and obj["verdict"] == "revise"
    assert "[P1] Retrieval-Augmented Generation" in client.users[0]
    assert '{"search"' in client.users[0]            # it was offered one more search


def test_agent_can_ask_for_one_more_search():
    client = _ScriptedClient([json.dumps({"search": "self reflective retrieval critique"}),
                              json.dumps({"verdict": "stop", "nearest_competitor": "[P1]"})])
    tool = _FakeTool()
    _, obj, papers, calls = lit.call_with_literature(client, tool, system="s", user="u", seed_queries=["q"])
    assert calls == 2 and obj["verdict"] == "stop"
    assert tool.queries[-1] == ("self reflective retrieval critique", "follow-up")
    assert papers[0]["title"].startswith("Self-RAG")      # what it asked for comes first
    assert "Answer now." in client.users[1]               # no third search on offer


def test_search_request_without_budget_is_not_an_answer():
    client = _ScriptedClient([json.dumps({"search": "x"})])
    _, obj, _, calls = lit.call_with_literature(client, _FakeTool(), system="s", user="u",
                                                seed_queries=["q"], max_searches=0)
    assert obj is None and calls == 1


def test_no_papers_tells_agent_not_to_invent():
    assert "Do not invent citations" in lit.literature_block([], allow_search=False)


# ── Reviewer, critic, grounding ──────────────────────────────────────────────

def _review_json(**kw):
    d = {"verdict": "revise", "problem_novelty": 0.6, "method_novelty": 0.5, "artifact_novelty": 0.4,
         "feasibility_risk": 0.3, "nearest_competitor": "[P2] already critiques its own retrievals",
         "strongest_contribution": "the benchmark", "threats": [{"threat": "[P1] may match it", "fix": "ablate"}],
         "reframed_claim": "c", "baseline_to_beat": "[P1] fine-tuned at 44 EM"}
    d.update(kw)
    return json.dumps(d)


def test_reviewer_cites_a_real_paper():
    class Tool(_FakeTool):
        def search(self, q, limit=6, agent="", purpose=""):
            return [dict(p, via="live") for p in PAPERS]
    cand = SwarmCandidate(idea={"title": "Hallucination-aware retrieval for clinical QA"}, skill="analogy")
    rv = ns.review_candidate(cand, "RAG", _ScriptedClient([_review_json()]), Tool())
    assert rv["nearest_competitor_paper"]["url"] == PAPERS[1]["url"]
    assert "[P2]" not in rv["nearest_competitor"] and "Self-RAG" in rv["nearest_competitor"]
    assert "[P1]" not in rv["threats"][0]["threat"]
    assert len(rv["papers"]) == 2 and rv["calls"] == 1
    assert rv["baseline_paper"]["url"] == PAPERS[0]["url"] and "[P1]" not in rv["baseline_to_beat"]


def test_reviser_links_baseline_paper():
    review = {"verdict": "revise", "threats": [], "papers": PAPERS}
    client = _ScriptedClient([json.dumps({"title": "new", "baseline_to_beat": "Self-RAG [P2] at 0.62 F1"})])
    cand = SwarmCandidate(idea={"title": "old"}, skill="analogy")
    new = ns.revise_candidate(cand, review, "RAG", client)
    assert "[P2] Self-RAG" in client.users[0]
    assert new["baseline_paper"]["url"] == PAPERS[1]["url"]
    assert "[P2]" not in new["baseline_to_beat"]


def test_grounding_links_baseline_paper():
    client = _ScriptedClient([json.dumps({"baseline_to_beat": "[P1] fine-tuned at 44 EM",
                                          "impact_claim": "x", "falsification_criterion": "y",
                                          "baseline_likely_wins": False, "why": "z"})])
    cand = SwarmCandidate(idea={"title": "t"}, skill="analogy")
    g = ns.ground_candidate(cand, "RAG", client, PAPERS)
    assert g["baseline_paper"]["title"] == PAPERS[0]["title"]
    assert "[P1]" in client.users[0] and "[P1]" not in g["baseline_to_beat"]


def test_critic_cites_from_search_results():
    client = _ScriptedClient([json.dumps({
        "originality_score": 0.3, "overall_verdict": "incremental", "critiques": ["a", "b"],
        "similar_prior_work": ["[P2]", "some paper from memory"], "pivots": ["p"], "confidence": 0.7})])
    cr_ = critique_novelty({"title": "t"}, claude_client=client, papers=PAPERS)
    assert "[P1]" in client.users[0]
    assert [p["url"] for p in cr_.prior_work_papers] == [PAPERS[1]["url"]]
    assert "Self-RAG" in cr_.similar_prior_work[0]
    assert cr_.to_dict()["prior_work_papers"]


# ── Whole swarm ──────────────────────────────────────────────────────────────

class _SwarmClient:
    def is_configured(self):
        return True

    def call(self, system, user, **kw):
        if "judge agent" in system:
            return _Resp(json.dumps({"novelty": 0.6, "feasibility": 0.6, "impact": 0.6,
                                     "clarity": 0.6, "rigor": 0.6}))
        if "supervisor panel" in system:
            return _Resp(_review_json())
        if "reviser agent" in system:
            return _Resp(json.dumps({"title": "Revised hallucination audit for retrieval augmented generation",
                                     "method": "m " * 30, "baseline_to_beat": "[P1] at 44 EM"}))
        return _Resp("{}")


def _skills(monkeypatch):
    def resolver(skill: SwarmSkill):
        def fn(topic, claude_client=None, n=1, **kw):
            return [{"title": f"{skill.id} retrieval augmented generation hallucination idea {i}",
                     "motivation": f"{skill.id} motivation", "hypothesis": "h",
                     "method": f"{skill.id} method {i} " * 4, "expected_outcome": "o",
                     "risk_assessment": "r", "topic": topic} for i in range(n)]
        return fn
    monkeypatch.setattr(ns, "_resolve_skill_fn", resolver)


def test_swarm_agents_use_the_literature_tool(monkeypatch, recorded):
    monkeypatch.setenv("IDEAGRAPH_LIT_LIVE", "1")
    _skills(monkeypatch)
    seen_topics = []
    real_run = ns._run_skill

    def spy(skill, topic, *a, **k):
        seen_topics.append(topic)
        return real_run(skill, topic, *a, **k)
    monkeypatch.setattr(ns, "_run_skill", spy)
    cfg = SwarmConfig(skills=("analogy", "extremum", "heretic"), n_per_skill=1, crossover_pairs=0,
                      review_top_k=1, lit_tool=True, lit_prior_work_k=3)
    res = ns.run_swarm(QUERY, cfg, claude_client=_SwarmClient())
    # Scouts were told what already exists.
    assert all("already published, go beyond" in t for t in seen_topics)
    assert res.literature and res.literature_source == "paper_search"
    # Every idea has nearest real papers with links.
    assert res.candidates and all(c.prior_work for c in res.candidates)
    assert all(p.get("url") for c in res.candidates for p in c.prior_work)
    # The reviewed idea names a real paper as its competitor and its baseline.
    reviewed = [c for c in res.candidates if c.review]
    assert reviewed and reviewed[0].review.get("nearest_competitor_paper", {}).get("url")
    assert any(c.idea.get("baseline_paper", {}).get("url") for c in res.candidates)
    # The search log and summary reach the result and its export.
    d = res.to_dict()
    assert d["lit_searches"] and d["lit_summary"]["ideas_with_prior_work"] == len(res.candidates)
    assert {e["agent"] for e in d["lit_searches"]} >= {"scout", "prior-work", "reviewer"}
    assert any(e["via"] == "cache" for e in d["lit_searches"])   # the reviewer reused the prior-work search
    json.dumps(d)
    md = ns.result_to_markdown(res)
    assert "Prior work (search)" in md and "Baseline paper" in md
    meta = res.candidates[0].idea["execution_meta"]["swarm"]
    assert meta["prior_work"]
    assert "literature search found" in res.candidates[0].why_novel


def test_swarm_without_the_tool_is_unchanged(monkeypatch):
    _skills(monkeypatch)
    for src in lit.DEFAULT_SOURCES:
        monkeypatch.setitem(pa._ADAPTERS, src, lambda q, n: pytest.fail("network used"))
    cfg = SwarmConfig(skills=("analogy", "extremum"), n_per_skill=1, crossover_pairs=0, review_top_k=1)
    res = ns.run_swarm(QUERY, cfg, claude_client=_SwarmClient())
    assert res.candidates and not res.lit_searches and all(not c.prior_work for c in res.candidates)


def test_swarm_runs_when_every_source_is_down(monkeypatch, all_down):
    monkeypatch.setenv("IDEAGRAPH_LIT_LIVE", "1")
    _skills(monkeypatch)
    cfg = SwarmConfig(skills=("analogy", "extremum"), n_per_skill=1, crossover_pairs=0,
                      review_top_k=1, lit_tool=True, lit_web_budget=0)
    res = ns.run_swarm(QUERY, cfg, claude_client=_SwarmClient())
    assert res.candidates and res.error is None
    assert all(e["via"] in ("offline_index", "none", "cache") for e in res.lit_searches)


def test_presets_turn_the_tool_on():
    import novelty_swarm_ui as ui
    assert ui.config_for("balanced").lit_tool is True
    assert ui.config_for("deep").lit_tool is True
    # Quick checks its few ideas against papers (for the novelty label) but
    # its scouts don't search first, to stay fast.
    q = ui.config_for("quick")
    assert q.lit_tool is True and q.lit_scouts is False and q.novelty_label_k > 0
    assert "literature search" in ui.lit_searches_summary(
        {"lit_searches": [{"via": "live"}, {"via": "cache"}], "lit_summary": {"baselines_linked": 1}})
