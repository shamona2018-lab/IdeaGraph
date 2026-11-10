"""
Tests for prior_art.py + tools/openalex.py + semantic_scholar.search_papers_rich.

All network is mocked — the suite never hits arXiv / S2 / OpenAlex.
"""
from __future__ import annotations

import json

import pytest

import prior_art as pa
from prior_art import PriorArtHit, PriorArtReport
from tools import openalex as oa
from tools import semantic_scholar as s2


# ── Fixtures ─────────────────────────────────────────────────────────────────

IDEA = {
    "title": "Few-shot learning for medical NLP via contrastive pretraining",
    "hypothesis": "Contrastive objectives on clinical notes improve few-shot transfer.",
    "method": "Pretrain with SimCSE-style objectives on MIMIC notes, evaluate on i2b2.",
}


def _hit(source, id_, title, abstract="", **kw):
    return PriorArtHit(source=source, id=id_, title=title, abstract=abstract, **kw)


@pytest.fixture
def no_dense(monkeypatch):
    """Force the lexical path so tests never load a transformer."""
    monkeypatch.setattr(pa, "_dense_similarities", lambda t, c: None)


@pytest.fixture
def mocked_sources(monkeypatch):
    calls = {}

    def arxiv(q, n):
        calls["arxiv"] = (q, n)
        return [
            _hit("arxiv", "2401.00001",
                 "Contrastive pretraining for few-shot medical NLP",
                 "We study contrastive pretraining on clinical notes for few-shot transfer.",
                 year=2024, authors=["A. One", "B. Two"], venue="arXiv cs.CL",
                 url="https://arxiv.org/abs/2401.00001"),
            _hit("arxiv", "2301.99999", "Graph neural networks for molecules",
                 "Unrelated chemistry paper.", year=2023,
                 url="https://arxiv.org/abs/2301.99999"),
        ]

    def s2_src(q, n):
        calls["semantic_scholar"] = (q, n)
        return [
            # Same paper as the arXiv hit, different casing + DOI.
            _hit("semantic_scholar", "s2abc",
                 "Contrastive Pretraining for Few-Shot Medical NLP",
                 "", year=2024, venue="ACL", citation_count=17,
                 doi="10.1000/xyz", url="https://doi.org/10.1000/xyz"),
        ]

    def openalex(q, n):
        calls["openalex"] = (q, n)
        raise RuntimeError("simulated outage")

    monkeypatch.setitem(pa._ADAPTERS, "arxiv", arxiv)
    monkeypatch.setitem(pa._ADAPTERS, "semantic_scholar", s2_src)
    monkeypatch.setitem(pa._ADAPTERS, "openalex", openalex)

    def crossref(q, n):
        calls["crossref"] = (q, n)
        return []

    monkeypatch.setitem(pa._ADAPTERS, "crossref", crossref)

    def pubmed(q, n):
        calls["pubmed"] = (q, n)
        return []

    monkeypatch.setitem(pa._ADAPTERS, "pubmed", pubmed)
    return calls


# ── build_query ──────────────────────────────────────────────────────────────

def test_build_query_uses_title_when_rich():
    q = pa.build_query(IDEA)
    assert q.startswith("Few-shot learning for medical NLP")
    assert len(q.split()) <= 14


def test_build_query_falls_back_to_body_when_title_short():
    q = pa.build_query({"title": "A study", "hypothesis": "Transformers compress protein folding trajectories"})
    assert "study" in q.lower()
    assert "protein" in q.lower() or "folding" in q.lower()


def test_build_query_empty_idea():
    assert pa.build_query({}) == ""


# ── dedupe ───────────────────────────────────────────────────────────────────

def test_dedupe_merges_same_paper_from_two_sources():
    a = _hit("arxiv", "2401.00001", "Contrastive pretraining for few-shot medical NLP",
             "abs", url="https://arxiv.org/abs/2401.00001")
    b = _hit("semantic_scholar", "s2", "Contrastive Pretraining for Few-Shot Medical NLP",
             "", doi="10.1/x", citation_count=9, venue="ACL")
    c = _hit("openalex", "W1", "Something else entirely")
    out = pa.dedupe_hits([a, b, c])
    assert len(out) == 2
    kept = out[0]
    assert kept.source == "arxiv"                # first occurrence wins
    assert kept.doi == "10.1/x"                  # richer metadata merged in
    assert kept.citation_count == 9
    assert kept.venue == "ACL"
    assert kept.abstract == "abs"                # existing non-empty kept


def test_dedupe_by_doi_ignores_title_differences():
    a = _hit("semantic_scholar", "1", "Title variant one", doi="10.5/ABC")
    b = _hit("openalex", "2", "Totally different title", doi="10.5/abc")
    assert len(pa.dedupe_hits([a, b])) == 1


def test_dedupe_drops_untitled():
    assert pa.dedupe_hits([_hit("arxiv", "x", "")]) == []


# ── verdict bands ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("sim,expected", [
    (0.95, "published"), (0.85, "published"), (0.80, "close"),
    (0.70, "close"), (0.60, "related"), (0.50, "related"),
    (0.20, "open"), (0.0, "open"),
])
def test_verdict_bands(sim, expected):
    assert pa.verdict_for(sim)[0] == expected


# ── generate_prior_art_report ────────────────────────────────────────────────

def test_report_end_to_end_lexical(no_dense, mocked_sources):
    idea = dict(IDEA)
    r = pa.generate_prior_art_report(idea, top_k=5)
    assert isinstance(r, PriorArtReport)
    assert r.error is None
    assert r.embedding_mode == "lexical"
    assert set(r.sources_queried) == {"arxiv", "semantic_scholar", "openalex", "crossref", "pubmed"}
    assert "openalex" in r.sources_failed and "simulated outage" in r.sources_failed["openalex"]
    # Duplicate across arXiv + S2 collapsed → 2 unique candidates.
    assert r.candidates_seen == 2
    assert len(r.hits) == 2
    # The matching paper ranks first and is clearly above the chemistry paper.
    assert "Contrastive" in r.hits[0].title
    assert r.hits[0].similarity > r.hits[1].similarity
    assert r.hits[0].url.startswith("https://")
    assert r.hits[0].citation_count == 17        # merged from S2
    assert r.max_similarity == r.hits[0].similarity
    assert r.novelty_score == pytest.approx(1 - r.max_similarity, abs=1e-4)
    assert r.verdict in {"published", "close", "related"}
    # Stamped on the idea for sort modes / exports.
    assert idea["execution_meta"]["prior_art"]["verdict"] == r.verdict
    assert pa.prior_art_key(idea) == pytest.approx(r.novelty_score)
    # Every adapter got the same query and limit.
    q, n = mocked_sources["arxiv"]
    assert mocked_sources["semantic_scholar"] == (q, n)
    assert n == 15


def test_report_respects_top_k_and_source_subset(no_dense, mocked_sources):
    r = pa.generate_prior_art_report(dict(IDEA), sources=("arxiv",), top_k=1)
    assert r.sources_queried == ["arxiv"]
    assert "semantic_scholar" not in mocked_sources
    assert len(r.hits) == 1
    assert r.hits[0].citation_count == 0         # no S2 merge this time


def test_report_all_sources_fail(no_dense, monkeypatch):
    for s in pa.ALL_SOURCES:
        monkeypatch.setitem(pa._ADAPTERS, s, lambda q, n: [])
    idea = dict(IDEA)
    r = pa.generate_prior_art_report(idea)
    assert r.hits == []
    assert r.error and "no candidates" in r.error
    assert all(v == "no results" for v in r.sources_failed.values())
    # A failed search must not read as evidence of novelty.
    assert r.verdict == "unchecked"
    assert r.novelty_score == 0.0
    assert "not checked" in r.verdict_label.lower()
    assert idea["execution_meta"]["prior_art"]["error"] == r.error


def test_report_no_title_no_topic():
    r = pa.generate_prior_art_report({}, sources=())
    assert r.error and "no title" in r.error


def test_report_unknown_source_recorded(no_dense, mocked_sources):
    r = pa.generate_prior_art_report(dict(IDEA), sources=("arxiv", "uspto"))
    assert r.sources_failed["uspto"] == "unknown source"
    assert r.sources_queried == ["arxiv"]


def test_report_dense_path_used_when_available(mocked_sources, monkeypatch):
    monkeypatch.setattr(pa, "_dense_similarities", lambda t, c: [0.9] + [0.1] * (len(c) - 1))
    monkeypatch.setattr("semantic_novelty._model_name", lambda: "test-model", raising=False)
    r = pa.generate_prior_art_report(dict(IDEA))
    assert r.embedding_mode == "dense"
    assert r.model == "test-model"
    assert r.verdict == "published"
    assert r.hits[0].similarity == 0.9


def test_report_scoring_failure_is_captured(mocked_sources, monkeypatch):
    def boom(*a, **k):
        raise ValueError("bad scorer")
    monkeypatch.setattr(pa, "score_hits", boom)
    r = pa.generate_prior_art_report(dict(IDEA))
    assert r.error and "bad scorer" in r.error
    assert r.hits == []
    assert r.verdict == "unchecked"


def test_stamp_false_leaves_idea_untouched(no_dense, mocked_sources):
    idea = dict(IDEA)
    pa.generate_prior_art_report(idea, stamp=False)
    assert "execution_meta" not in idea
    assert pa.prior_art_key(idea) == 0.0
    assert pa.prior_art_key("not a dict") == 0.0


# ── Rendering ────────────────────────────────────────────────────────────────

def test_html_and_markdown_render(no_dense, mocked_sources):
    r = pa.generate_prior_art_report(dict(IDEA))
    h = pa.render_prior_art_html(r)
    assert r.verdict_label in h
    assert 'href="https://arxiv.org/abs/2401.00001"' in h
    assert "17 citations" in h
    assert "simulated outage" in h               # failed source surfaced
    assert pa.DISCLAIMER[:40] in h
    md = pa.report_to_markdown(r)
    assert md.startswith("# Prior-art report:")
    assert "[Contrastive pretraining for few-shot medical NLP](https://arxiv.org/abs/2401.00001)" in md
    assert "## Source notes" in md


def test_html_escapes_untrusted_text():
    r = PriorArtReport(idea_title="x", query="q")
    r.hits = [_hit("openalex", "W", "<script>alert(1)</script>", "<b>bold</b>",
                   url="javascript:alert(1)", similarity=0.3)]
    h = pa.render_prior_art_html(r)
    assert "<script>" not in h
    assert "&lt;script&gt;" in h
    assert "&lt;b&gt;bold" in h


def test_markdown_handles_empty_report():
    md = pa.report_to_markdown(PriorArtReport(idea_title="t", query="q", error="nope"))
    assert "_No candidates returned._" in md
    assert "**Error:** nope" in md


# ── tools/openalex ───────────────────────────────────────────────────────────

def test_openalex_reconstruct_abstract():
    inv = {"world": [1], "Hello": [0], "again": [2, 4], "and": [3]}
    assert oa.reconstruct_abstract(inv) == "Hello world again and again"
    assert oa.reconstruct_abstract(None) == ""
    assert oa.reconstruct_abstract({}) == ""
    assert oa.reconstruct_abstract({"x": "notalist"}) == ""


def test_openalex_normalise_prefers_doi_url():
    raw = {
        "id": "https://openalex.org/W123",
        "doi": "https://doi.org/10.1234/abcd",
        "display_name": "A Work",
        "publication_year": 2022,
        "type": "article",
        "cited_by_count": 42,
        "authorships": [{"author": {"display_name": "Ada L"}}, {"author": {}}],
        "primary_location": {"source": {"display_name": "Nature"},
                             "landing_page_url": "https://pub.example/x"},
        "abstract_inverted_index": {"B": [1], "A": [0]},
    }
    p = oa._normalise(raw)
    assert p["doi"] == "10.1234/abcd"
    assert p["url"] == "https://doi.org/10.1234/abcd"
    assert p["authors"] == ["Ada L"]
    assert p["venue"] == "Nature"
    assert p["abstract"] == "A B"
    assert p["cited_by_count"] == 42


def test_openalex_normalise_falls_back_to_landing_then_id():
    p = oa._normalise({"id": "https://openalex.org/W9", "display_name": "T",
                       "primary_location": {"landing_page_url": "https://lp"}})
    assert p["url"] == "https://lp"
    p = oa._normalise({"id": "https://openalex.org/W9", "display_name": "T"})
    assert p["url"] == "https://openalex.org/W9"


class _Resp:
    def __init__(self, status, payload=None):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


def test_openalex_search_works_parses_and_caches(monkeypatch):
    oa.clear_cache()
    calls = []

    def fake_get(url, params=None, timeout=None):
        calls.append(params)
        return _Resp(200, {"results": [
            {"id": "https://openalex.org/W1", "display_name": "First",
             "publication_year": 2020, "cited_by_count": 3},
            {"id": "https://openalex.org/W2", "display_name": ""},   # dropped
        ]})

    monkeypatch.setattr(oa._SESSION, "get", fake_get)
    monkeypatch.setattr(oa, "_MIN_GAP", 0.0)
    monkeypatch.setenv("OPENALEX_MAILTO", "dev@example.org")
    out = oa.search_works("first query", limit=5, since_year=2019)
    assert [w["title"] for w in out] == ["First"]
    assert calls[0]["mailto"] == "dev@example.org"
    assert calls[0]["filter"] == "from_publication_date:2019-01-01"
    assert calls[0]["per-page"] == 5
    # Second call served from cache — no new HTTP.
    out2 = oa.search_works("first query", limit=5, since_year=2019)
    assert out2 == out and len(calls) == 1
    # Cache hands back copies, not shared dicts.
    out2[0]["title"] = "mutated"
    assert oa.search_works("first query", limit=5, since_year=2019)[0]["title"] == "First"


def test_openalex_rate_limit_records_error(monkeypatch):
    oa.clear_cache()
    monkeypatch.setattr(oa._SESSION, "get", lambda *a, **k: _Resp(429))
    monkeypatch.setattr(oa, "_MIN_GAP", 0.0)
    monkeypatch.setattr(oa.time, "sleep", lambda s: None)
    assert oa.search_works("throttled") == []
    err = oa.last_error()
    assert err and err["kind"] == "rate_limited"


def test_openalex_empty_query():
    assert oa.search_works("   ") == []


# ── semantic_scholar.search_papers_rich ──────────────────────────────────────

def test_s2_rich_normalise_builds_links():
    raw = {"paperId": "p1", "title": "T", "abstract": "A", "year": 2021,
           "citationCount": 5, "authors": [{"name": "X"}, {"bad": 1}],
           "venue": "NeurIPS", "externalIds": {"DOI": "10.9/z", "ArXiv": "2101.1"}}
    p = s2._normalise_rich(raw)
    assert p["url"] == "https://doi.org/10.9/z"
    assert p["arxiv_id"] == "2101.1"
    assert p["authors"] == ["X"]
    assert p["venue"] == "NeurIPS"
    p2 = s2._normalise_rich({"paperId": "p2", "title": "T", "externalIds": {"ArXiv": "2101.2"}})
    assert p2["url"] == "https://arxiv.org/abs/2101.2"
    p3 = s2._normalise_rich({"paperId": "p3", "title": "T"})
    assert p3["url"] == "https://www.semanticscholar.org/paper/p3"


def test_s2_rich_search_uses_wide_fields(monkeypatch):
    seen = {}

    def fake_get(url, params, api_key):
        seen.update(params)
        return {"data": [{"paperId": "p", "title": "T"}, {"paperId": "", "title": "drop"}]}

    monkeypatch.setattr(s2, "_get", fake_get)
    out = s2.search_papers_rich("q", limit=3, api_key="k")
    assert [p["paperId"] for p in out] == ["p"]
    assert "authors" in seen["fields"] and "externalIds" in seen["fields"]
    assert seen["limit"] == 3


# ── Billing gate ─────────────────────────────────────────────────────────────

def test_billing_exposes_prior_art_features():
    import billing
    assert "prior_art_report" in billing.FEATURE_IDS
    assert "prior_art_all_sources" in billing.FEATURE_IDS
    assert "prior_art_report" in billing.PLANS["free"].unlocks
    assert "prior_art_all_sources" not in billing.PLANS["free"].unlocks
    for tier in ("pro", "team", "enterprise"):
        assert "prior_art_all_sources" in billing.PLANS[tier].unlocks


# ── report_from_dict ─────────────────────────────────────────────────────────

def test_report_round_trips_through_dict(no_dense, mocked_sources):
    r = pa.generate_prior_art_report(dict(IDEA))
    d = r.to_dict()
    d["unknown_future_field"] = 1          # tolerated
    d["hits"][0]["extra"] = "ignored"
    back = pa.report_from_dict(d)
    assert back is not None
    assert back.verdict == r.verdict
    assert [h.title for h in back.hits] == [h.title for h in r.hits]
    assert back.hits[0].url == r.hits[0].url
    assert pa.report_from_dict(None) is None
    assert pa.report_from_dict({"hits": []}) is None
    assert pa.report_from_dict({"idea_title": "t", "hits": "garbage"}) is None


# ── tools/stub_llm (local stand-in provider used for offline demos) ──────────

def test_stub_llm_fills_repo_style_templates():
    from tools import stub_llm
    prompt = (
        "Topic: graph learning\n\nReturn JSON:\n{\n"
        '  "beliefs": [\n    {\n      "statement": "<one-sentence canonical belief>",\n'
        '      "confidence": <number 0..1 — how confident>\n    },\n    ...\n  ]\n}'
    )
    out = json.loads(stub_llm.fill_template(prompt))
    assert len(out["beliefs"]) == 3
    assert all("[stub]" in b["statement"] for b in out["beliefs"])
    assert all(0.0 <= b["confidence"] <= 1.0 for b in out["beliefs"])
    idea_prompt = (
        'Topic: t\nReturn JSON:\n{\n  "title": "<concise>",\n  "source_strategy": "H",\n'
        '  "methodology_type": "<one of: empirical_study, theoretical>",\n  "score": <0..1>\n}'
    )
    idea = json.loads(stub_llm.fill_template(idea_prompt))
    assert idea["methodology_type"] == "empirical_study"
    assert idea["source_strategy"] == "H" and idea["title"].startswith("[stub]")
    judge = json.loads(stub_llm.fill_template("You are the judge agent of a swarm.\nTitle: X\n"))
    assert set(judge) >= {"novelty", "feasibility", "impact", "clarity", "rigor", "one_line_verdict"}
    generic = json.loads(stub_llm.fill_template("no template here"))
    assert "title" in generic and "hypothesis" in generic


def test_stub_llm_http_round_trip():
    import socket
    from tools import stub_llm
    import requests as rq
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    srv = stub_llm.serve(port)
    try:
        r = rq.post(f"http://127.0.0.1:{port}/v1/chat/completions",
                    json={"model": "m", "messages": [{"role": "system", "content": "Topic: q\nReturn JSON:\n{\n \"title\": \"<t>\"\n}"}]},
                    timeout=10, proxies={"http": None, "https": None})
        body = r.json()
        content = json.loads(body["choices"][0]["message"]["content"])
        assert content["title"].startswith("[stub]")
        assert body["usage"]["total_tokens"] > 0
        assert rq.get(f"http://127.0.0.1:{port}/v1/models", timeout=5, proxies={"http": None, "https": None}).json()["data"]
    finally:
        srv.shutdown()


def test_stub_llm_honours_option_lists_in_prompt():
    from tools import stub_llm
    prompt = (
        "Topic: t\nRoles to instantiate: clinician, patient, hospital_admin\n\n"
        'Return JSON:\n{\n  "stakeholders": [\n    {\n      "role": "<one of the roles above>",\n'
        '      "name": "<concrete party>",\n      "metric": "<measurable>"\n    },\n    ...\n  ]\n}'
    )
    out = json.loads(stub_llm.fill_template(prompt))
    roles = [s["role"] for s in out["stakeholders"]]
    assert roles == ["clinician", "patient", "hospital_admin"]
    single = json.loads(stub_llm.fill_template(
        'Topic: t\nReturn JSON:\n{\n  "kind": "<one of: alpha, beta>"\n}'))
    assert single["kind"] == "alpha"
