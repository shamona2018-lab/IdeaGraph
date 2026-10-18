"""Tests for collaborator_finder.py (pure ranking, no network)."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import billing  # noqa: E402
import collaborator_finder as cf  # noqa: E402
from prior_art import PriorArtHit  # noqa: E402


def _hit(title, authors, sim, year=2025, doi="", venue="", source="openalex"):
    return PriorArtHit(source=source, id=title, title=title, authors=authors,
                       similarity=sim, year=year, doi=doi, venue=venue,
                       url=f"https://example.org/{title}")


def test_author_key_merges_initials_and_comma_form():
    k = cf._author_key
    assert k("J. Smith") == k("John Smith") == k("Smith, John") == "j smith"
    assert k("José Núñez") == "j nunez"
    assert k("Plato") == "plato" and k("") == ""


def test_ranks_by_closeness_and_sums_papers():
    hits = [
        _hit("A", ["Ada Lovelace", "Bob Ray"], 0.9),
        _hit("B", ["A. Lovelace"], 0.6, venue="NeurIPS"),
        _hit("C", ["Cy Young"], 0.8),
    ]
    out = cf.find_collaborators(hits, now_year=2026)
    assert [c.name for c in out] == ["Ada Lovelace", "Bob Ray", "Cy Young"]
    ada = out[0]
    assert len(ada.papers) == 2 and ada.venues == ["NeurIPS"]
    assert abs(ada.score - 1.5) < 1e-9
    assert "2 close papers" in ada.why and "NeurIPS" in ada.why


def test_older_papers_weigh_less():
    hits = [_hit("Old", ["Old Timer"], 0.9, year=2010),
            _hit("New", ["New Comer"], 0.7, year=2025)]
    out = cf.find_collaborators(hits, now_year=2026)
    assert out[0].name == "New Comer"  # 0.7 × 1.0 beats 0.9 × 0.5


def test_same_paper_from_two_sources_counts_once():
    hits = [_hit("Same", ["Ann Lee"], 0.8, doi="10.1/x", source="openalex"),
            _hit("Same", ["Ann Lee"], 0.8, doi="10.1/X", source="semantic_scholar")]
    out = cf.find_collaborators(hits, now_year=2026)
    assert len(out[0].papers) == 1


def test_filters_far_papers_and_caps_count_and_accepts_report():
    hits = [_hit(f"P{i}", [f"Person{i} X{i}"], 0.5) for i in range(12)]
    hits.append(_hit("Far", ["Far Away"], 0.1))
    out = cf.find_collaborators(SimpleNamespace(hits=hits), top_n=8)
    assert len(out) == 8 and all(c.name != "Far Away" for c in out)
    assert cf.find_collaborators(SimpleNamespace(hits=None)) == []


def test_arxiv_venue_not_listed_and_html_escapes():
    out = cf.find_collaborators([_hit("<i>t</i>", ["<b>Eve</b> Q"], 0.9, venue="arXiv cs.LG")])
    assert out[0].venues == []
    page = cf.render_collaborators_html(out)
    assert "<b>Eve" not in page and "&lt;b&gt;" in page
    assert "semanticscholar.org/search?q=" in page
    assert "No authors" in cf.render_collaborators_html([])


def test_feature_is_pro_and_up():
    assert billing.required_tier("collaborator_finder") == "pro"
    for t in ("pro", "team", "enterprise"):
        assert "collaborator_finder" in billing.PLANS[t].unlocks
    assert "collaborator_finder" not in billing.PLANS["free"].unlocks
