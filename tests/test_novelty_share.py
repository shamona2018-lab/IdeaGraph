"""Shared idea pages carry the dated prior-art (novelty) report."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import sharing  # noqa: E402
from prior_art import PriorArtHit, PriorArtReport, _stamp  # noqa: E402


def _idea_with_report():
    idea = {"title": "T", "motivation": "Because."}
    rep = PriorArtReport(idea_title="T", query="t", verdict="distinct",
                         verdict_label="Likely novel", max_similarity=0.31,
                         novelty_score=0.69, generated_at=1791849600.0,
                         hits=[PriorArtHit(source="arxiv", id="1", title="Near paper",
                                           similarity=0.31)])
    _stamp(idea, rep)
    return idea


def test_novelty_report_round_trips_from_idea():
    rep = sharing.novelty_report(_idea_with_report())
    assert rep is not None and rep.verdict_label == "Likely novel"
    assert rep.hits[0].title == "Near paper"
    assert sharing.checked_on(rep) == "checked 2026-10-13 00:00 UTC"
    assert sharing.novelty_report({"title": "x"}) is None
    assert sharing.novelty_report({"execution_meta": "junk"}) is None


def test_share_meta_leads_with_verdict_and_date():
    meta = sharing.build_share_meta(_idea_with_report(), "t")
    assert "Likely novel (checked 2026-10-13" in meta
    plain = sharing.build_share_meta({"title": "x", "motivation": "m"}, "t")
    assert 'og:description" content="m"' in plain
