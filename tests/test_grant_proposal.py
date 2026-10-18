"""Tests for grant_proposal.py: funder templates, budget skeleton,
LLM polish with a fake client, and .docx export."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import billing  # noqa: E402
import grant_proposal as gp  # noqa: E402

IDEA = {
    "title": "Sparse attention for proteins",
    "motivation": "Protein language models are expensive. Small labs cannot run them.",
    "method": "We prune attention heads using predicted contact maps, then fine-tune on a GPU cluster.",
    "hypothesis": "Pruned models match full accuracy at 30% of the compute.",
    "expected_outcome": "Protein models that run on a single GPU.",
    "resources": "4 A100 GPUs and the PDB dataset.",
}


def _money(s):
    return float(s.replace("$", "").replace(",", ""))


def test_every_funder_builds_with_its_own_sections():
    for key, f in gp.FUNDERS.items():
        p = gp.build_proposal(IDEA, key)
        assert [s["heading"] for s in p.sections] == [h for h, _, _ in f["sections"]]
        md = p.to_markdown()
        assert md.startswith("# Sparse attention for proteins")
        assert "Check the current call" in md and "## Budget Skeleton" in md
        assert p.placeholders > 0
    with pytest.raises(ValueError):
        gp.build_proposal(IDEA, "nasa")


def test_funder_vocabulary():
    nsf = gp.build_proposal(IDEA, "nsf").to_markdown()
    assert "Intellectual Merit" in nsf and "Broader Impacts" in nsf
    nih = gp.build_proposal(IDEA, "nih").to_markdown()
    assert "Specific Aims" in nih and "**Aim 1.**" in nih and "Innovation" in nih
    assert "pruned models match" in nih  # hypothesis continues the sentence


def test_idea_fields_fill_sections_and_nothing_is_invented():
    p = gp.build_proposal(IDEA, "nsf")
    md = p.to_markdown()
    assert IDEA["hypothesis"] in md and IDEA["method"] in md
    assert "[CITE]" in md and "[BASELINES]" in md
    empty = gp.build_proposal({"title": "X"}, "foundation").to_markdown()
    assert "[METHOD]" in empty and "[HYPOTHESIS]" in empty


def test_budget_lines_follow_the_idea():
    rows = gp.budget_skeleton(IDEA, "nsf")
    items = [r["item"] for r in rows]
    assert "GPU / cloud compute" in items and "Dataset licences or acquisition" in items
    assert "Lab equipment or sensors" not in items
    assert all(r["total"] == "[AMOUNT]" for r in rows)
    wet = gp.budget_skeleton({"method": "We build a robot with new sensors and run a user study"}, "nih")
    assert {"Lab equipment or sensors", "Annotation / participant payments"} <= {r["item"] for r in wet}


def test_budget_split_adds_up_with_flat_and_institution_rates():
    erc = gp.budget_skeleton(IDEA, "erc", years=5, total_budget=1_500_000)
    direct = sum(_money(r["total"]) for r in erc[:-2])
    overhead = _money(erc[-2]["total"])
    assert erc[-2]["item"] == "25% flat rate"
    assert abs(overhead - 0.25 * direct) < 5
    assert abs(direct + overhead - 1_500_000) < 10
    assert erc[-1]["total"] == "$1,500,000" and erc[-1]["year_amount"] == "$300,000"
    nsf = gp.build_proposal(IDEA, "nsf", years=3, total_budget=600_000, overhead_rate=0.5)
    assert nsf.budget[-2]["item"] == "50% your institution's rate"
    assert "rate: 50%" in nsf.budget_note
    no_rate = gp.budget_skeleton(IDEA, "nsf", total_budget=600_000)
    assert no_rate[-1]["category"] == "**Total direct**"
    assert abs(sum(_money(r["total"]) for r in no_rate[:-2]) - 600_000) < 10


def test_timeline_spans_the_duration():
    md = gp.build_proposal(IDEA, "ukri", years=2).to_markdown()
    assert "Months 1-6" in md and "Months 19-24" in md
    assert gp.build_proposal(IDEA, "nsf", years=99).years == 10


class FakeClient:
    def __init__(self, reply):
        self.reply, self.calls = reply, 0

    def call(self, system, user, **kw):
        self.calls += 1
        if isinstance(self.reply, Exception):
            raise self.reply
        if self.reply is None:
            return SimpleNamespace(success=False, text="")
        return SimpleNamespace(success=True, text=json.dumps(self.reply))


def test_llm_polish_keeps_placeholders_or_template():
    base = gp.build_proposal(IDEA, "nih")
    aims = next(s for s in base.sections if s["heading"] == "Specific Aims")
    keeps = "Polished. " + " ".join(re.findall(r"\[[^\]]+\]", aims["text"]))
    drops = "Polished with no placeholders."
    p = gp.build_proposal(IDEA, "nih", client=FakeClient(
        {"sections": {"Specific Aims": keeps, "Research Strategy: Innovation": drops}}))
    by = {s["heading"]: s["text"] for s in p.sections}
    assert p.used_llm and by["Specific Aims"] == keeps
    assert by["Research Strategy: Innovation"] != drops  # dropped [CITE] → template kept
    for reply in (None, RuntimeError("boom")):
        q = gp.build_proposal(IDEA, "nih", client=FakeClient(reply))
        assert not q.used_llm and q.error


def test_references_and_docx():
    refs = gp.references_from_papers([
        {"title": "Paper A", "year": 2024, "authors": [{"name": "Ada L"}, {"name": "Bo R"}]},
        {"title": "Paper B", "authors": ["Cy Y"]}, {"no": "title"}])
    assert refs == ['Ada L, Bo R. "Paper A" (2024).', 'Cy Y. "Paper B".']
    p = gp.build_proposal(IDEA, "erc", total_budget=1_000_000, references=refs)
    assert '[1] Ada L, Bo R. "Paper A" (2024).' in p.to_markdown()
    data = gp.to_docx(p)
    if data is not None:
        import io
        from docx import Document
        doc = Document(io.BytesIO(data))
        assert len(doc.tables) == 2  # timeline + budget
        assert any("B1: Extended Synopsis" in para.text for para in doc.paragraphs)


def test_feature_is_pro_and_up():
    assert billing.required_tier("grant_proposal") == "pro"
    assert "grant_proposal" not in billing.PLANS["free"].unlocks
