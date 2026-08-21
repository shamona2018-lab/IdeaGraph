"""Machine-checked specification-implementation agreement test for CrossVal-100.

Freezes two contracts the paper depends on:

  1. EMBEDDING SERIALIZATION (evaluation/metrics.py:idea_to_text) -- canonical
     text = the non-empty fields of
       (title, motivation, hypothesis, method, method_sketch,
        dataset, metrics, baselines, expected_outcome)
     in that order, stripped, joined by '. '; raises when nothing usable.
     This is the text behind Div-Pair and the FD lengths.

  2. JUDGE PAYLOAD (evaluation/judges.py:_judge_user_prompt) -- a TOPIC line
     plus exactly the seven schema fields
       (motivation, hypothesis, method_sketch, dataset, metrics, baselines,
        expected_outcome)
     in that order, empty fields skipped; title, source, provenance and id
     NEVER appear even when present in the item.

Run from the repository root:  pytest tests/test_serialization_contract.py -q
Any behavioral change to either serialization must fail here first.
"""
import pytest

metrics = pytest.importorskip("evaluation.metrics")
judges = pytest.importorskip("evaluation.judges")
from evaluation import EvaluationError

FROZEN_TEXT_FIELDS = (
    "title", "motivation", "hypothesis", "method", "method_sketch",
    "dataset", "metrics", "baselines", "expected_outcome",
)
FROZEN_JUDGE_FIELDS = (
    "motivation", "hypothesis", "method_sketch", "dataset",
    "metrics", "baselines", "expected_outcome",
)

class TestEmbeddingSerialization:
    def test_field_order_is_frozen(self):
        assert tuple(metrics._TEXT_FIELDS) == FROZEN_TEXT_FIELDS

    def test_join_order_and_separator(self):
        idea = {k: f"V{k}" for k in FROZEN_TEXT_FIELDS}
        assert metrics.idea_to_text(idea) == ". ".join(f"V{k}" for k in FROZEN_TEXT_FIELDS)

    def test_empty_and_whitespace_fields_are_skipped(self):
        idea = {"title": "", "motivation": "  m  ", "hypothesis": None,
                "method": "   ", "method_sketch": "s", "dataset": 0,
                "metrics": "x", "baselines": "", "expected_outcome": "e"}
        assert metrics.idea_to_text(idea) == "m. s. x. e"

    def test_unknown_keys_ignored(self):
        idea = {"motivation": "m", "source": "generated", "id": "gen-1",
                "provenance": {"a": 1}, "topic": "t"}
        assert metrics.idea_to_text(idea) == "m"

    def test_raises_when_nothing_usable(self):
        with pytest.raises(EvaluationError):
            metrics.idea_to_text({"title": "  ", "quality": 0.9})

    def test_unicode_passthrough(self):
        idea = {"motivation": "نموذج عربي", "hypothesis": "h–dash"}
        assert metrics.idea_to_text(idea) == "نموذج عربي. h–dash"

class TestJudgePayload:
    ITEM = {"topic": "TOPICLABEL", "title": "SECRET-TITLE", "source": "published",
            "id": "pub-001", "provenance": {"arxiv": "0000.0000"},
            **{k: f"VAL-{k}" for k in FROZEN_JUDGE_FIELDS}}

    def test_topic_line_present(self):
        assert "TOPIC: TOPICLABEL" in judges._judge_user_prompt(self.ITEM)

    def test_exactly_seven_fields_in_order(self):
        p = judges._judge_user_prompt(self.ITEM)
        idx = [p.index(f"  {k}: VAL-{k}") for k in FROZEN_JUDGE_FIELDS]
        assert idx == sorted(idx)

    def test_blinding_fields_never_leak(self):
        # NOTE: do not assert on the literal string "published" here. The
        # novelty rubric anchor contains "already published as stated", so a
        # naive substring check collides with prompt boilerplate and fails on
        # a correctly-blinded prompt. Assert on distinctive sentinel VALUES
        # instead, and on the invariant that actually matters (below).
        p = judges._judge_user_prompt(self.ITEM)
        for leak in ("SECRET-TITLE", "pub-001", "provenance", "0000.0000"):
            assert leak not in p

    def test_arm_is_not_recoverable_from_prompt(self):
        """The real blinding property: two items differing ONLY in source/id
        must produce byte-identical prompts. This is stronger than any
        substring check and cannot be fooled by rubric wording."""
        base = {k: f"VAL-{k}" for k in FROZEN_JUDGE_FIELDS}
        pub = judges._judge_user_prompt(
            {"topic": "T", "title": "SECRET", "source": "published",
             "id": "pub-001", **base})
        gen = judges._judge_user_prompt(
            {"topic": "T", "title": "SECRET", "source": "generated",
             "id": "gen-001", **base})
        assert pub == gen

    def test_empty_fields_skipped(self):
        item = dict(self.ITEM); item["dataset"] = ""; item["baselines"] = None
        p = judges._judge_user_prompt(item)
        assert "  dataset:" not in p and "  baselines:" not in p

    def test_rubric_and_json_instruction_present(self):
        p = judges._judge_user_prompt(self.ITEM)
        assert "novelty" in p and '"overall": n' in p
