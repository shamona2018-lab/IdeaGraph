"""B4: three routes, every one to its end, plus route 1b (rare words).

  route 1  search     the top 10 results for the idea title
  route 1b rare words each rare word of the title searched alone in titles; every hit is read
  route 2  family     list A = papers citing the parent; list B = papers citing a must-cite paper
  route 3  neighbours the 3 papers most cited by the top 20 results (each by >= 3 of them);
                      list C = papers citing one of these three
Lists A, B and C are ranked by the sentence model on titles; the top 5 of each
are kept, the top 20 when the list's best cosine is under the reading-depth
cut, and every paper at or above the read-set cut (the read-set). Papers
citing more than 1,000 times are skipped. A failed lookup makes its route
"failed" (never "empty"), which makes the label Cannot tell.

Cuts are never typed by hand: they come from controls.learn_cuts (B7). With
no learned cuts yet, reading depth and read-set are off (top 5 only) and the
sight score has no strong/weak verdict.

`drop(work)` removes papers from every result (Part C world 2: the planted
paper and everything after it). `before` limits every search by date (Part D).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence

from novelty_check import embed, sources, text

TOP_SEARCH = 10
TOP_NEIGHBOURS = 20
KEEP = 5
KEEP_DEEP = 20
HUBS = 3
HUB_MIN = 3
RARE_MAX = 50        # a word is rare when at most this many paper titles in the index hold it


@dataclass
class Cuts:
    depth: Optional[float] = None       # keep top 20 when a list's best cosine is under this
    readset: Optional[float] = None     # keep every paper at or above this
    sight: Optional[int] = None         # sight score >= this is strong


@dataclass
class RouteResult:
    status: Dict[str, str] = field(default_factory=dict)       # route/list -> ok | failed | skipped | not run
    sizes: Dict[str, int] = field(default_factory=dict)        # list -> papers in the list
    kept: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)   # list -> kept papers (with cos)
    readset_size: int = 0
    sight_score: Optional[int] = None
    hubs: List[str] = field(default_factory=list)
    queries: List[str] = field(default_factory=list)
    rare: List[str] = field(default_factory=list)

    def read(self) -> List[Dict[str, Any]]:
        """Every kept paper once, with the lists that kept it (for B5)."""
        out: Dict[str, Dict[str, Any]] = {}
        for name, papers in self.kept.items():
            for p in papers:
                k = p["id"] or p.get("doi") or p["title"].lower()
                if k not in out:
                    out[k] = dict(p, lists=[name])
                elif name not in out[k]["lists"]:
                    out[k]["lists"].append(name)
        return list(out.values())

    def ran_to_end(self) -> bool:
        """Every route ran to its end. List A "not run" is allowed (no parent is
        given in the real case of Part C); list B "not run" means fewer than 2
        must-cite papers, and list B then counts as not read."""
        return all(v in ("ok", "skipped") or (k == "listA" and v == "not run") for k, v in self.status.items())

    def to_dict(self) -> Dict[str, Any]:
        return {"status": self.status, "sizes": self.sizes, "readset_size": self.readset_size,
                "sight_score": self.sight_score, "hubs": self.hubs, "queries": self.queries, "rare": self.rare,
                "kept": {k: [{"id": p["id"], "title": p["title"], "year": p.get("year"),
                              "cos": round(p.get("cos", 0.0), 4)} for p in v] for k, v in self.kept.items()}}


def _rank(titles_for: Sequence[str], papers: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Each paper's cosine with the idea title: the better of its cosines when
    there are two query titles (field-wording query)."""
    if not papers:
        return []
    best = [max(s) for s in zip(*[embed.scores(q, [p["title"] for p in papers]) for q in titles_for])]
    ranked = [dict(p, cos=c) for p, c in zip(papers, best)]
    return sorted(ranked, key=lambda p: p["cos"], reverse=True)


def keep(ranked: List[Dict[str, Any]], cuts: Cuts) -> "tuple[List[Dict[str, Any]], int]":
    """(kept papers, read-set size) for one ranked list."""
    if not ranked:
        return [], 0
    n = KEEP_DEEP if (cuts.depth is not None and ranked[0]["cos"] < cuts.depth) else KEEP
    kept = ranked[:n]
    rs = [p for p in ranked if cuts.readset is not None and p["cos"] >= cuts.readset]
    ids = {p["id"] for p in kept}
    kept += [p for p in rs if p["id"] not in ids]
    return kept, len(rs)


def _union_citing(ids: Sequence[str], before: Optional[str], drop: Callable[[Dict[str, Any]], bool],
                  citing: Callable[..., Dict[str, Any]]) -> "tuple[List[Dict[str, Any]], str]":
    seen: Dict[str, Dict[str, Any]] = {}
    status = "ok"
    any_ok = False
    for i in ids:
        r = citing(i, before=before)
        if r["status"] == "failed":
            return [], "failed"
        if r["status"] == "skipped":
            continue
        any_ok = True
        for w in r["works"]:
            if not drop(w):
                seen.setdefault(w["id"], w)
    if ids and not any_ok:
        status = "skipped"
    return list(seen.values()), status


def run(title: str, *, parent_id: Optional[str], must_cite_ids: Sequence[str], cuts: Optional[Cuts] = None,
        before: Optional[str] = None, drop: Optional[Callable[[Dict[str, Any]], bool]] = None,
        field_title: Optional[str] = None, rare: Optional[Sequence[str]] = None,
        search: Callable[..., Dict[str, Any]] = sources.search,
        citing: Callable[..., Dict[str, Any]] = sources.citing,
        title_word: Callable[..., Dict[str, Any]] = sources.title_word) -> RouteResult:
    cuts = cuts or Cuts()
    drop = drop or (lambda w: False)
    qs = [title] + ([field_title] if field_title else [])
    out = RouteResult(queries=qs)

    # route 1 (and the top 20 for route 3)
    top: List[Dict[str, Any]] = []
    r1_ok = True
    for q in qs:
        r = search(q, TOP_NEIGHBOURS, before=before)
        if r["status"] != "ok":
            r1_ok = False
            continue
        for w in r["works"]:
            if not drop(w) and w["id"] not in {x["id"] for x in top}:
                top.append(w)
    out.status["route1"] = "ok" if r1_ok else "failed"
    first = [w for w in top][:TOP_SEARCH * len(qs)]
    out.kept["route1"] = _rank(qs, first)[: TOP_SEARCH * len(qs)]
    out.sizes["route1"] = len(first)

    # route 1b: every word of the title is looked up in titles; a word held by at
    # most RARE_MAX titles is rare (names, acronyms, coined terms) and every paper
    # found with it is read. A word the index does not know is still searched.
    if rare is not None:
        hits: Dict[str, Dict[str, Any]] = {}
        st = "ok"
        rare_found: List[str] = []
        for w in rare:
            r = title_word(w, limit=RARE_MAX, before=before)
            if r["status"] != "ok":
                st = "failed"
                continue
            if (r.get("count") or 0) > RARE_MAX:
                continue
            rare_found.append(w)
            for p in r["works"]:
                if not drop(p):
                    hits.setdefault(p["id"], p)
        out.rare = rare_found
        out.status["route1b"] = st
        out.kept["route1b"] = _rank(qs, list(hits.values()))
        out.sizes["route1b"] = len(hits)

    # route 2: list A (parent) and list B (must-cite papers)
    rs_total = 0
    if parent_id:
        a, st = _union_citing([parent_id], before, drop, citing)
        out.status["listA"] = st
        out.sizes["listA"] = len(a)
        out.kept["listA"], n = keep(_rank(qs, a), cuts)
        rs_total += n
    else:
        out.status["listA"] = "not run"
    if must_cite_ids:
        b, st = _union_citing(list(must_cite_ids), before, drop, citing)
        out.status["listB"] = st
        out.sizes["listB"] = len(b)
        out.kept["listB"], n = keep(_rank(qs, b), cuts)
        rs_total += n
    else:
        out.status["listB"] = "not run"

    # route 3: neighbours of the top 20
    top20 = top[:TOP_NEIGHBOURS]
    counts = Counter(ref for w in top20 for ref in set(w.get("referenced_works") or []))
    hubs = [h for h, c in counts.most_common() if c >= HUB_MIN][:HUBS]
    out.hubs = hubs
    if counts:
        most, _ = counts.most_common(1)[0]
        out.sight_score = sum(1 for w in top20 if most in (w.get("referenced_works") or []))
    else:
        out.sight_score = 0
    if not r1_ok:
        out.status["listC"] = "failed"
    elif hubs:
        c, st = _union_citing(hubs, before, drop, citing)
        out.status["listC"] = st
        out.sizes["listC"] = len(c)
        out.kept["listC"], n = keep(_rank(qs, c), cuts)
        rs_total += n
    else:
        out.status["listC"] = "ok"          # ran to its end: no paper is cited by 3 of the 20
        out.sizes["listC"] = 0
    out.readset_size = rs_total
    return out


def sight_strong(r: RouteResult, cuts: Cuts) -> Optional[bool]:
    if cuts.sight is None or r.sight_score is None:
        return None
    return r.sight_score >= cuts.sight
