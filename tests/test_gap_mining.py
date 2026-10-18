"""
gap_mining.py: claims, the claim graph and ranked gaps.

The papers below are test data in the shape LiteratureTool.search returns;
one test runs the real LiteratureTool on its recorded fixtures. Nothing
touches the network.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

import gap_mining as gm

PAPERS = [
    {"title": "Retrieval reduces hallucination in clinical QA", "year": 2023, "url": "https://example.org/p1",
     "similarity": 0.8, "source": "fixture", "via": "cache",
     "abstract": "Clinical question answering models often state false facts. We show that retrieval "
                 "augmentation reduces hallucination in clinical notes by 30 percent."},
    {"title": "When retrieval does not help clinicians", "year": 2024, "url": "https://example.org/p2",
     "similarity": 0.7, "source": "fixture", "via": "cache",
     "abstract": "We revisit retrieval for medical question answering. In our experiments retrieval "
                 "augmentation does not reduce hallucination on patient records when documents are noisy."},
    {"title": "Retrieval for legal drafting", "year": 2022, "url": "https://example.org/p3",
     "similarity": 0.5, "source": "fixture", "via": "cache",
     "abstract": "Legal contract drafting is error prone. Our results show retrieval augmentation "
                 "reduces hallucination in legal contracts."},
    {"title": "Fine-tuning for contract review", "year": 2024, "url": "https://example.org/p4",
     "similarity": 0.4, "source": "fixture", "via": "cache",
     "abstract": "We study contract review with language models. We find that fine-tuning improves "
                 "accuracy on legal clause extraction."},
    {"title": "Fine-tuning code models", "year": 2023, "url": "https://example.org/p5",
     "similarity": 0.4, "source": "fixture", "via": "cache",
     "abstract": "Code generation benchmarks are saturated. Experiments show fine-tuning improves "
                 "accuracy on software repair tasks."},
]


def _urls(papers):
    return {p["url"] for p in papers}


def test_heuristic_claims_have_method_domain_outcome_effect():
    claims, extractor, calls = gm.extract_claims(PAPERS)
    assert extractor == "heuristic" and calls == 0
    by_paper = {c.paper: c for c in claims}
    assert by_paper[0].method == "retrieval augmentation"
    assert by_paper[0].effect == "decreases" and by_paper[0].outcome == "hallucination"
    assert by_paper[0].domain == "medicine"
    assert by_paper[1].effect == "no_effect"
    assert by_paper[2].domain == "law"
    assert by_paper[3].method == "fine-tuning" and by_paper[3].effect == "increases"
    assert [c.id for c in claims] == [f"C{i}" for i in range(1, len(claims) + 1)]
    # every claim sentence is copied from its own abstract
    for c in claims:
        assert c.text in PAPERS[c.paper]["abstract"]


def test_background_sentences_are_not_claims():
    p = {"title": "A survey", "abstract": "Hallucination remains a major challenge for language models. "
                                           "Large models are widely deployed in many settings today."}
    claims, _, _ = gm.extract_claims([p])
    assert claims == []


def test_graph_edges():
    claims, _, _ = gm.extract_claims(PAPERS)
    edges = gm.build_graph(claims, PAPERS)
    kinds = {(e.kind, frozenset((e.src, e.dst))) for e in edges}
    c = {cl.paper: cl.id for cl in claims}
    assert ("contradicts", frozenset((c[0], c[1]))) in kinds
    assert ("contradicts", frozenset((c[1], c[2]))) in kinds
    # same effect in another domain = extends, earlier paper → later paper
    ext = [e for e in edges if e.kind == "extends" and {e.src, e.dst} == {c[0], c[2]}]
    assert ext and ext[0].src == c[2]          # 2022 legal → 2023 clinical
    assert ("extends", frozenset((c[3], c[4]))) in kinds
    # never an edge between claims of the same paper
    by_id = {cl.id: cl for cl in claims}
    assert all(by_id[e.src].paper != by_id[e.dst].paper for e in edges)


def test_gaps_ranked_with_real_sources_only():
    report = gm.mine_gaps("retrieval and hallucination", PAPERS)
    assert report.gaps, report.notes
    assert report.gaps[0].kind == "contradiction"
    assert [g.score for g in report.gaps] == sorted((g.score for g in report.gaps), reverse=True)
    allowed = _urls(PAPERS)
    for g in report.gaps:
        assert g.sources and {s["url"] for s in g.sources} <= allowed
        assert all(0 <= i < len(report.papers) for i in g.paper_refs)
        assert g.statement and g.question
    top = report.gaps[0]
    assert set(top.paper_refs) == {0, 1} and top.domain == "medicine"


def test_empty_cells():
    report = gm.mine_gaps("t", PAPERS)
    cells = {(g.method, g.domain) for g in report.gaps if g.kind == "empty_cell"}
    # fine-tuning works for law and software engineering but was never tried in medicine
    assert ("fine-tuning", "medicine") in cells
    # retrieval is reported for medicine and law, not software engineering
    assert ("retrieval augmentation", "software engineering") in cells
    # a filled cell is never a gap
    assert ("retrieval augmentation", "law") not in cells
    for g in report.gaps:
        if g.kind == "empty_cell":
            assert "check prior art" in g.caveat
    assert report.matrix["law"]["fine-tuning"] == 1


def test_prompt_block_cites_by_paper_number():
    import literature as lit
    report = gm.mine_gaps("t", PAPERS)
    block = report.prompt_block(3)
    assert block.startswith("Research gaps")
    assert "[P1]" in block and "G1." in block
    # [P#] numbering is the papers order, so the literature tool resolves it back
    assert lit.resolve_citation("[P2]", report.papers)["title"] == PAPERS[1]["title"]
    json.dumps(report.to_dict())     # serialisable for result JSON


def test_mine_gaps_handles_empty_and_bad_input():
    assert gm.mine_gaps("x", []).notes == ["no papers to mine"]
    r = gm.mine_gaps("x", [{"title": "only a title"}, "junk", {"abstract": "no title"}])
    assert r.gaps == [] and any("abstract" in n or "no contradictions" in n for n in r.notes)
    assert gm.mine_gaps("x").gaps == []


# ── model extractor ──────────────────────────────────────────────────────────

class _Client:
    def __init__(self, payload, success=True):
        self.payload, self.success, self.calls = payload, success, []

    def call(self, system, user, **kw):
        self.calls.append(user)
        text = self.payload if isinstance(self.payload, str) else json.dumps(self.payload)
        return SimpleNamespace(success=self.success, text=text, error=None if self.success else "boom")


def test_model_claims_are_validated_against_abstracts():
    good = {"paper": "P5", "quote": "Experiments show fine-tuning improves accuracy on software repair tasks.",
            "method": "LoRA fine-tuning", "domain": "program repair", "outcome": "Accuracy", "effect": "increases"}
    invented_paper = dict(good, paper="P9")
    paraphrased = dict(good, paper="P1", quote="Retrieval totally solves hallucination forever in every hospital.")
    bad_effect = dict(good, effect="sometimes")
    client = _Client({"claims": [good, invented_paper, paraphrased, bad_effect]})
    claims, extractor, calls = gm.extract_claims(PAPERS, client, "topic")
    assert calls == 1 and extractor == "model+heuristic"
    model = [c for c in claims if c.extractor == "model"]
    assert len(model) == 1
    m = model[0]
    assert m.paper == 4 and m.method == "fine-tuning" and m.domain == "software engineering"
    assert m.outcome == "accuracy"
    # papers the model gave nothing valid for are still covered by the heuristic
    assert {c.paper for c in claims} >= {0, 1, 2, 3}
    assert "[P1]" in client.calls[0] and "Return JSON" in client.calls[0]


def test_model_failure_falls_back_to_heuristic():
    for client in (_Client("not json"), _Client({"claims": []}, success=False), _Client({"claims": "x"})):
        claims, extractor, _ = gm.extract_claims(PAPERS, client)
        assert extractor == "heuristic" and claims


def test_stand_in_model_runs_end_to_end():
    """The demo stand-in answers the claim prompt with placeholder quotes;
    those fail validation, so the heuristic result is used and nothing
    placeholder leaks into the gaps."""
    from novelty_swarm_ui import demo_client
    report = gm.mine_gaps("retrieval and hallucination", PAPERS, client=demo_client())
    assert report.llm_calls == 1
    assert report.extractor == "heuristic"
    assert report.gaps and all("stub" not in g.statement for g in report.gaps)


# ── with the real literature tool on recorded fixtures ──────────────────────

def test_with_literature_tool_on_recorded_fixtures(monkeypatch, tmp_path):
    import literature as lit
    from tests import test_literature_tool as tl
    from tools import arxiv as ax, crossref as cr, openalex as oa, semantic_scholar as s2
    from tools import circuit_breaker as cb
    cb.reset_all()
    for mod in (ax, oa, s2, cr):
        mod.clear_cache()
        monkeypatch.setattr(mod, "_MIN_GAP", 0.0)
        monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    monkeypatch.setattr(ax, "_disk_cache_get", lambda k: None)
    monkeypatch.setattr(ax, "_disk_cache_put", lambda k, v: None)
    monkeypatch.setattr(ax, "_disk_index_append", lambda *a, **k: None)
    monkeypatch.setattr(ax._SESSION, "get", tl._Counter(tl._fixture("arxiv.xml")))
    monkeypatch.setattr(s2._SESSION, "get", tl._Counter(tl._fixture("s2.json")))
    monkeypatch.setattr(oa._SESSION, "get", tl._Counter(tl._fixture("openalex.json")))
    monkeypatch.setattr(cr._SESSION, "get", tl._Counter(tl._fixture("crossref.json")))
    monkeypatch.setenv("IDEAGRAPH_LIT_CACHE_DIR", str(tmp_path))
    tool = lit.LiteratureTool(live=True, web_budget=0)
    report = gm.mine_gaps(tl.QUERY, tool=tool)
    assert report.papers and all(p.get("title") for p in report.papers)
    assert any(e["agent"] == "gap_miner" for e in tool.log)
    titles = {p["title"] for p in report.papers}
    for g in report.gaps:
        assert {s["title"] for s in g.sources} <= titles
    assert report.claims, "the recorded abstracts contain at least one claim"
    cb.reset_all()
