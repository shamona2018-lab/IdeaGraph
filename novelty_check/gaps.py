"""B10 gaps: a quoted sentence in which authors say what is missing.

The papers published after the gap are searched (papers citing the gap's paper
and a search on the gap sentence). When the judge says one fills it, the gap is
dropped and that paper is named. The judge also copies the sentence that says
the missing work was done; code checks it stands in the title or abstract. A
sentence that repeats the gap is no proof ("dropped without a proof sentence").
A gap is never kept only because the proof is missing.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from novelty_check import embed, sources, stats, text
from novelty_check.llm import Asker, choice, strip_quotes

READ = 5
REPEAT_COS = 0.9          # a proof this close to the gap sentence repeats it
# Share of gaps taken up by age (years), published figures for NLP papers; replace with the app's own counts.
TAKEN_UP = {1: 0.24, 2: 0.31, 3: 0.36, 5: 0.39}
SYSTEM = "You judge whether a published paper does the work that another paper said was missing. Answer as asked."


def _p_for_age(age: int) -> float:
    keys = sorted(TAKEN_UP)
    for k in keys:
        if age <= k:
            return TAKEN_UP[k]
    return TAKEN_UP[keys[-1]]


def gap_chance(age_years: int, gap_miss_rate: float) -> float:
    """chance = p x m / (p x m + 1 - p)."""
    p = _p_for_age(max(1, int(age_years)))
    return p * gap_miss_rate / (p * gap_miss_rate + 1 - p)


def gap_miss_rate(missed: int, n: int) -> "tuple[float, float]":
    """((missed + 1) / (n + 1), highest value)."""
    return (missed + 1) / (n + 1), stats.cp_upper(missed + 1, n + 1)


def check_gap(gap: Dict[str, Any], ask: Asker, *, drop: Optional[Callable[[Dict[str, Any]], bool]] = None,
              before: Optional[str] = None,
              search: Callable[..., Dict[str, Any]] = sources.search,
              citing: Callable[..., Dict[str, Any]] = sources.citing) -> Dict[str, Any]:
    """gap: {"sentence", "paper_id", "year"}. Returns {"status": "open"|"filled"|"failed",
    "paper": filling paper, "proof": sentence or "", "note": str}."""
    drop = drop or (lambda w: False)
    year = int(gap.get("year") or 0)
    pool: Dict[str, Dict[str, Any]] = {}
    r = citing(gap["paper_id"], before=before) if gap.get("paper_id") else {"status": "ok", "works": []}
    s = search(gap["sentence"], 20, before=before)
    if r["status"] == "failed" or s["status"] != "ok":
        return {"status": "failed", "paper": None, "proof": "", "note": "a search failed"}
    for w in list(r["works"]) + list(s["works"]):
        if (w.get("year") or 0) >= year and w["id"] != gap.get("paper_id") and not drop(w):
            pool.setdefault(w["id"], w)
    cands = list(pool.values())
    if not cands:
        return {"status": "open", "paper": None, "proof": "", "note": "no later paper found"}
    sc = embed.scores(gap["sentence"], [c["title"] + ". " + (c.get("abstract") or "")[:300] for c in cands])
    for c, _ in sorted(zip(cands, sc), key=lambda x: x[1], reverse=True)[:READ]:
        ans = choice(ask(SYSTEM, f"Missing work, quoted from a {year} paper:\n\"{gap['sentence']}\"\n\n"
                                 f"Later paper title: {c['title']}\nAbstract: {c.get('abstract') or 'not found'}\n\n"
                                 "Does this later paper do the missing work? Answer YES or NO."), ["YES", "NO"])
        if ans != "YES":
            continue
        proof = strip_quotes(ask(SYSTEM, f"Later paper title: {c['title']}\nAbstract: {c.get('abstract') or 'not found'}\n\n"
                                         f"Copy exactly the one sentence of this title or abstract that says this work was "
                                         f"done: \"{gap['sentence']}\". Write NONE if there is none."))
        ok = bool(proof) and not proof.upper().startswith("NONE") and text.quote_in(proof, c["title"], c.get("abstract", ""))
        if ok and embed.scores(gap["sentence"], [proof])[0] >= REPEAT_COS:
            ok = False
        return {"status": "filled", "paper": c, "proof": proof if ok else "",
                "note": "" if ok else "dropped without a proof sentence"}
    return {"status": "open", "paper": None, "proof": "", "note": ""}


def gap_line(gap_year: int, today_year: int, missed: int, n_planted: int, dropped_open: int, n_open: int) -> str:
    m, _hi = gap_miss_rate(missed, n_planted)
    ch = gap_chance(max(1, today_year - gap_year), m)
    return (f"Gap: from a {gap_year} paper; no filling paper found; the gap check missed {missed} of {n_planted} "
            f"planted gaps and dropped {dropped_open} of {n_open} open ones; chance that it is filled anyway: {ch:.0%}.")
