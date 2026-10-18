"""
collaborator_finder.py — who is already working right next to an idea.

Takes the papers a prior-art check found (prior_art.PriorArtReport) and
ranks their authors as possible collaborators, co-authors or reviewers to
talk to. An author scores for each close paper, weighted by how close it
is and how recent; several close papers add up. Nothing new is fetched
and no LLM is called, so this costs nothing beyond the prior-art search.

Author names come from arXiv, Semantic Scholar and OpenAlex as plain
strings. "J. Smith" and "John Smith" are merged (first initial plus
surname), which can occasionally merge two different people; the panel
says so.

Public API:
    find_collaborators(report_or_hits, top_n=8, min_similarity=0.25,
                       now_year=None)       → list[Collaborator]
    render_collaborators_html(collabs)      → str
"""
from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import quote_plus

MIN_SIMILARITY = 0.25


@dataclass
class Collaborator:
    name: str
    score: float
    papers: List[Dict[str, Any]] = field(default_factory=list)
    venues: List[str] = field(default_factory=list)
    latest_year: Optional[int] = None

    @property
    def search_url(self) -> str:
        return "https://www.semanticscholar.org/search?q=" + quote_plus(self.name)

    @property
    def why(self) -> str:
        n = len(self.papers)
        bits = [f"{n} close paper{'s' if n != 1 else ''}"]
        if self.latest_year:
            bits.append(f"latest {self.latest_year}")
        if self.venues:
            bits.append(", ".join(self.venues[:2]))
        return " · ".join(bits)

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "score": round(self.score, 4), "papers": self.papers,
                "venues": self.venues, "latest_year": self.latest_year,
                "search_url": self.search_url, "why": self.why}


def _ascii(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def _author_key(name: str) -> str:
    """'J. Smith', 'John Smith' and 'Smith, John' → 'j smith'."""
    n = _ascii(name or "").strip()
    if "," in n:
        last, _, first = n.partition(",")
        n = f"{first} {last}"
    parts = [p for p in re.split(r"[\s.]+", n.lower()) if p]
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    return f"{parts[0][0]} {parts[-1]}"


def _recency(year: Optional[int], now_year: int) -> float:
    if not year:
        return 0.6
    age = now_year - int(year)
    if age <= 3:
        return 1.0
    if age <= 6:
        return 0.75
    return 0.5


def _paper_key(h: Any) -> str:
    doi = (getattr(h, "doi", "") or "").lower().strip()
    if doi:
        return doi
    return " ".join(_ascii(getattr(h, "title", "") or "").lower().split())


def find_collaborators(
    report_or_hits: Any, top_n: int = 8, min_similarity: float = MIN_SIMILARITY,
    now_year: Optional[int] = None,
) -> List[Collaborator]:
    hits: Iterable[Any] = getattr(report_or_hits, "hits", report_or_hits) or []
    now_year = now_year or datetime.now(timezone.utc).year
    seen_papers = set()
    people: Dict[str, Collaborator] = {}
    names: Dict[str, List[str]] = {}
    for h in hits:
        sim = float(getattr(h, "similarity", 0.0) or 0.0)
        if sim < min_similarity:
            continue
        pk = _paper_key(h)
        if not pk or pk in seen_papers:
            continue  # the same paper from a second source counts once
        seen_papers.add(pk)
        year = getattr(h, "year", None)
        weight = sim * _recency(year, now_year)
        paper = {"title": getattr(h, "title", ""), "year": year,
                 "url": getattr(h, "url", ""), "similarity": round(sim, 3)}
        venue = (getattr(h, "venue", "") or "").strip()
        for raw in getattr(h, "authors", None) or []:
            key = _author_key(str(raw))
            if not key:
                continue
            c = people.get(key)
            if c is None:
                c = people[key] = Collaborator(name=str(raw).strip(), score=0.0)
                names[key] = []
            names[key].append(str(raw).strip())
            c.score += weight
            c.papers.append(paper)
            if venue and venue not in c.venues and not venue.lower().startswith("arxiv"):
                c.venues.append(venue)
            if year and (c.latest_year is None or year > c.latest_year):
                c.latest_year = int(year)
    for key, c in people.items():
        c.name = max(names[key], key=len)  # "John Smith" over "J. Smith"
    ranked = sorted(people.values(),
                    key=lambda c: (-c.score, -(c.latest_year or 0), c.name))
    return ranked[:max(0, top_n)]


def safe_url(url: Any) -> str:
    """Only http(s) links reach an href (paper URLs are third-party data)."""
    u = str(url or "").strip()
    return u if re.match(r"(?i)^https?://", u) else ""


def render_collaborators_html(collabs: List[Collaborator]) -> str:
    if not collabs:
        return ("<div style='color:#64748b;font-size:13px'>No authors close enough "
                "to this idea in the papers found.</div>")
    rows = []
    for c in collabs:
        top = c.papers[0]
        paper = html.escape(top["title"] or "")
        url = safe_url(top.get("url"))
        if url:
            paper = f"<a href='{html.escape(url)}' target='_blank' rel='noopener'>{paper}</a>"
        rows.append(
            "<div style='padding:6px 0;border-bottom:1px solid #e2e8f0'>"
            f"<a href='{html.escape(safe_url(c.search_url))}' target='_blank' rel='noopener'><b>{html.escape(c.name)}</b></a>"
            f" <span style='color:#64748b;font-size:12px'>{html.escape(c.why)}</span>"
            f"<div style='font-size:12px'>Closest: {paper}</div></div>"
        )
    return "<div style='font-size:13px'>" + "".join(rows) + "</div>"
