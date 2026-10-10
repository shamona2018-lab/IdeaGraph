"""benchmarks/novelty_bench.py — the comparison harness scores any idea set the
same way and runs the swarm end to end against the stand-in model."""
from __future__ import annotations

import json

import pytest

from benchmarks import novelty_bench as nb

GOOD = {
    "title": "Contrastive probes for rare-disease NER",
    "motivation": "Clinical NER models fail on rare entities because training data is sparse and skewed toward common conditions.",
    "hypothesis": "Contrastive pretraining on synthetic rare-entity contexts improves rare-entity F1 by 10% without hurting common entities.",
    "method": "Generate synthetic contexts for 500 rare entities, pretrain with a contrastive objective, evaluate on the n2c2 benchmark against three baselines with ablations over context count.",
    "expected_outcome": "Higher held-out F1 on rare entities; unchanged on common ones.",
    "risk_assessment": "Synthetic contexts may leak benchmark phrasing; control with a held-out source split.",
    "resources": "1 GPU, public datasets",
}


def _variant(k: int) -> dict:
    d = dict(GOOD)
    d["title"] = f"{GOOD['title']} variant {k}"
    d["method"] = GOOD["method"] + f" Variant {k} swaps the encoder for model family {k}."
    return d


def test_empty_set_scores_zero():
    assert nb.score_idea_set([]) == {"n": 0, "distinct": 0.0, "diversity": 0.0, "completeness": 0.0,
                                     "quality": 0.0, "best": 0.0, "score": 0.0}


def test_duplicates_and_incompleteness_are_penalised():
    full = nb.score_idea_set([GOOD, {**GOOD, "title": "Graph rewiring for drug repurposing",
                                      "method": "Rewire knowledge graph edges with learned priors and evaluate on DrugBank splits.",
                                      "hypothesis": "Rewired graphs beat static ones on link prediction AUC."}])
    dupes = nb.score_idea_set([GOOD, GOOD, GOOD])
    titles_only = nb.score_idea_set(["idea one", "idea two"])
    assert full["distinct"] == 1.0 and dupes["distinct"] < 0.5
    assert full["diversity"] > dupes["diversity"]
    assert full["completeness"] == 1.0 and titles_only["completeness"] == 0.0
    assert full["score"] > dupes["score"] > 0
    assert 0 <= titles_only["quality"] <= 1


def test_compare_ranks_sets_and_accepts_strings():
    rows = nb.compare({"strong": [GOOD, _variant(1), _variant(2)], "weak": ["a", "a", "a"]}, topic="t")
    assert [r["set"] for r in rows] == ["strong", "weak"]
    assert rows[0]["rank"] == 1 and rows[1]["rank"] == 2
    md = nb.to_markdown(rows, "x")
    assert "| rank | set |" in md and "strong" in md


def test_load_idea_set_formats(tmp_path):
    p1 = tmp_path / "a.json"; p1.write_text(json.dumps({"topic": "T", "ideas": [GOOD]}))
    p2 = tmp_path / "b.json"; p2.write_text(json.dumps(["x", "y"]))
    p3 = tmp_path / "c.json"; p3.write_text(json.dumps({"topic": "T", "candidates": [{"idea": GOOD, "skill": "analogy"}]}))
    assert nb.load_idea_set(p1) == ("T", [GOOD])
    assert nb.load_idea_set(p2) == ("", ["x", "y"])
    assert nb.load_idea_set(p3)[1] == [GOOD]
    (tmp_path / "bad.json").write_text("42")
    with pytest.raises(ValueError):
        nb.load_idea_set(tmp_path / "bad.json")


def test_cli_runs_swarm_in_demo_mode_and_writes_markdown(tmp_path):
    out = tmp_path / "bench.md"
    rc = nb.main(["--demo", "--preset", "quick", "--topics", "graph learning for proteins",
                  "--out", str(out)])
    assert rc == 0
    md = out.read_text()
    assert "stand-in model" in md and "| swarm |" in md and "single-agent baseline" in md
    # The swarm row counts every LLM call the stand-in answered, skills included.
    swarm_row = next(l for l in md.splitlines() if l.startswith("| swarm |"))
    cells = [c.strip() for c in swarm_row.strip("|").split("|")]
    header = [c.strip() for c in next(l for l in md.splitlines() if l.startswith("| set")).strip("|").split("|")]
    row = dict(zip(header, cells))
    assert int(row["n"]) > 0 and int(row["llm_calls"]) > int(row["n"])
    assert int(row["agents_ok"]) == 6


def test_cli_compare_two_files(tmp_path):
    a = tmp_path / "swarm.json"; a.write_text(json.dumps({"topic": "T", "ideas": [GOOD, _variant(1)]}))
    b = tmp_path / "other.json"; b.write_text(json.dumps(["one liner", "one liner"]))
    out = tmp_path / "cmp.md"
    assert nb.main(["--compare", f"swarm={a}", f"other={b}", "--out", str(out)]) == 0
    md = out.read_text()
    assert md.startswith("# Head-to-head: swarm vs other")
    assert md.index("| 1 | swarm") < md.index("| 2 | other")
