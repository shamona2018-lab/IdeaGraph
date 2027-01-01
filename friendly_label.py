"""The stamp and the slip of the friendly interface (friendly_ui.py).

This module only READS what a check already returned. It computes nothing.

Two sources, in this order:
1. The new novelty check (package ``novelty_check``, branch novelty-check),
   when a title carries its result under ``"novelty_check"``. Its label
   (New / Taken / Cannot tell), its reasons and its printed lines are shown
   word for word.
2. Otherwise the title check that is in the app today
   (``gap_flow.check_title``: known / adjacent / near / new / unchecked).
   That check cannot say New under the rules of the label: a New stamp must
   carry how new the idea is, the chance that it is taken anyway and the
   planted papers it missed, and today's check measures none of them. So:
   "known" (a paper with almost the same title) is Taken; everything else is
   Cannot tell, with the check's own sentence as the reason.

Rules (from the brief, they win over design):
- every line is the check's own words; numbers are never rounded here;
- a line with no number yet reads "not measured yet";
- a search that failed reads "could not search", never "nothing found".
"""
from __future__ import annotations

import datetime as _dt
from typing import Any, Dict, List, Optional

NEW, TAKEN, CANNOT = "New", "Taken", "Cannot tell"
NOT_MEASURED = "not measured yet"
COULD_NOT_SEARCH = "could not search"

# The words today's title check uses for its labels (gap_flow_ui.LABEL_TEXT,
# English, without the coloured dot).
CHECK_WORDS = {
    "new": "No paper asking the same question among those compared",
    "adjacent": "Close work exists",
    "near": "Closest paper found. Compare it with this title before you choose",
    "known": "A paper already does this",
    "unchecked": "Not checked (no paper site answered)",
    "checking": "Checking papers…",
}

FULL_CHECK_MISSING = ("The full novelty check is not in this version yet, "
                      "so the app cannot say New.")


def _num(v: Any) -> str:
    """A number as the check gave it, or "not measured yet"."""
    if v is None or v == "" or isinstance(v, bool):
        return NOT_MEASURED
    return str(v)


def _pct(v: Any) -> str:
    """A share (0.04) as the check prints it (label._pct: whole percent)."""
    if v is None or isinstance(v, bool):
        return NOT_MEASURED
    try:
        return f"{float(v):.0%}"
    except (TypeError, ValueError):
        return NOT_MEASURED


def _paper(p: Optional[Dict[str, Any]]) -> str:
    p = p or {}
    t = str(p.get("title") or "").strip()
    if not t:
        return "not found"
    return f"{t}, {p['year']}" if p.get("year") else t


def _lists(papers: List[Dict[str, Any]]) -> int:
    return len({str(p.get("source") or "") for p in papers or [] if isinstance(p, dict) and p.get("source")})


def scope_line(gap: Optional[Dict[str, Any]], papers: List[Dict[str, Any]], date: str = "") -> str:
    """Parent paper, papers and lists read, languages and date."""
    src = ((gap or {}).get("sources") or [{}])[0]
    parent = _paper(src)
    n = len([p for p in papers or [] if isinstance(p, dict) and p.get("title")])
    k = _lists(papers)
    d = date or _dt.date.today().isoformat()
    lists = f"{k} list" + ("" if k == 1 else "s") if k else f"lists: {NOT_MEASURED}"
    return f"Parent paper: {parent} · Read {n} papers in {lists} · English only · Checked {d}"


def from_novelty_check(f: Dict[str, Any]) -> Dict[str, Any]:
    """Source 1: the result dict of novelty_check.check.run."""
    label = str(f.get("label") or "")
    reasons = [str(r) for r in f.get("reasons") or []]
    if label == NEW:
        card = [
            ("How new", str(f.get("grade") or NOT_MEASURED)),
            ("Chance it is taken anyway", f"{_pct(f.get('chance'))} (highest {_pct(f.get('chance_high'))})"),
            ("Test of the check", f"Missed {_num(f.get('ctrl_missed'))} of {_num(f.get('ctrl_scored'))} planted papers"),
        ]
        slip = [ln for ln in str(f.get("text") or "").splitlines() if ln.strip()]
        sizes = f.get("sizes") or {}
        scope = (f"Parent paper: {_paper(f.get('parent'))} · Read {_num(f.get('papers_read'))} papers in "
                 f"{len(sizes) or NOT_MEASURED} lists · English only · Checked {f.get('date') or NOT_MEASURED}")
        return {"label": NEW, "reason": "", "card": card, "scope": scope, "slip": slip, "next": ""}
    if label == "Taken":
        by = f.get("catching") or f.get("taken_by") or {}
        reason = str(f.get("taken_reason") or (reasons[0] if reasons else "same study"))
        return {"label": TAKEN, "reason": reason, "taken_by": by, "card": [], "scope": "",
                "slip": [f"Taken: {reason}.", f"Taken by: {_paper(by)}"],
                "next": "Press Another idea. We will steer away from this paper."}
    return {"label": CANNOT, "reason": "; ".join(reasons) or NOT_MEASURED, "card": [], "scope": "",
            "slip": [f"Cannot tell: {r}" for r in reasons] or [f"Cannot tell: {NOT_MEASURED}"],
            "next": "Make the idea narrower, then press Another idea."}


def from_title_check(t: Dict[str, Any]) -> Dict[str, Any]:
    """Source 2: a title dict of gap_flow.find_gaps_and_titles / check_title."""
    lab = str(t.get("label") or "checking")
    why = str(t.get("why") or "").strip()
    closest = t.get("closest") or {}
    live = t.get("live_search")
    slip: List[str] = [f"Title check: {CHECK_WORDS.get(lab, lab)}."]
    if why:
        slip.append(why)
    if not why.startswith("Closest paper"):
        slip.append(f"Closest paper: {_paper(closest)}")
    elif closest.get("year"):
        slip[-1] = f"{why} ({closest['year']})"

    if closest:
        slip.append(f"Closeness to the closest paper (0 to 1): {_num(t.get('closest_similarity'))}")
    for p in (t.get("near") or [])[1:3]:
        slip.append(f"Also close: {_paper(p)}")
    if live is False:
        slip.append("Search for this title: could not search. It was compared only with the papers read for the topic.")
    elif live:
        slip.append("Search for this title: ran.")
    if t.get("differs"):
        slip.append(f"The reader says: {t['differs']}")
    slip += [
        f"Planted papers missed: {NOT_MEASURED}",
        f"Chance that it is taken anyway: {NOT_MEASURED}",
        "Full texts: not read. Papers in other languages: not checked.",
    ]
    if lab == "checking":
        return {"label": "", "reason": "", "card": [], "scope": "", "slip": slip, "next": ""}
    if lab == "known":
        return {"label": TAKEN, "reason": why or CHECK_WORDS["known"], "taken_by": closest, "card": [],
                "scope": "", "slip": slip, "next": "Press Another idea. We will steer away from this paper."}
    if lab == "unchecked":
        reason = "The search for this title " + COULD_NOT_SEARCH + ": no paper site answered."
        nxt = "Try again in a few minutes, or press Another idea."
    else:
        reason = (why + " " if why else CHECK_WORDS.get(lab, "") + ". ") + FULL_CHECK_MISSING
        nxt = "Open Why this label and read the closest paper. Or press Another idea."
    return {"label": CANNOT, "reason": reason.strip(), "card": [], "scope": "", "slip": slip, "next": nxt}


def stamp(t: Dict[str, Any], gap: Optional[Dict[str, Any]] = None,
          papers: Optional[List[Dict[str, Any]]] = None, date: str = "") -> Dict[str, Any]:
    """Everything the idea card and the slip show for one idea."""
    f = t.get("novelty_check")
    out = from_novelty_check(f) if isinstance(f, dict) and f.get("label") else from_title_check(t)
    if not out.get("scope"):
        out["scope"] = scope_line(gap, papers or [], date)
    return out
