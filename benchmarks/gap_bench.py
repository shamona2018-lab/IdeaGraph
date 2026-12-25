"""
benchmarks/gap_bench.py — the "find a gap, then titles that fill it" scorecard.

Ten fixed topics from ten different fields. For each topic the script runs
the app's own path for the job and records, with no AI cost by default:

  speed     seconds to the first list of papers, and to the full result
  evidence  gaps found; share of gaps whose every source is a paper the
            search returned and carries a DOI or link (checkable); with
            --verify-doi, each DOI is resolved on Crossref
  titles    titles offered for the gaps; each is checked against the
            literature and labelled by the app ("no close match" = checked
            and not labelled Known)

The stand-in model writes placeholder text, so title *quality* is not judged
here; with no provider the titles measured are whatever the code path offers
without a model. --provider uses the configured provider (costs money; only
with the owner's word).

Usage
  python -m benchmarks.gap_bench [--out FILE.md] [--json FILE.json]
                                 [--only 1,3] [--verify-doi] [--provider]
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# Fixed for every round. Do not edit: scores are only comparable on the same set.
TOPICS: List[str] = [
    "retrieval-augmented generation for clinical question answering",   # AI / medicine
    "microplastics in freshwater fish",                                 # environmental science
    "remote work and employee wellbeing",                               # organisational psychology
    "perovskite solar cell stability",                                  # materials science
    "mobile health apps for type 2 diabetes self-management",           # public health
    "groundwater salinization in coastal aquifers",                     # hydrology
    "teacher feedback and student motivation in secondary school",      # education
    "post-war housing reconstruction",                                  # urban studies
    "off-target effects of CRISPR base editing",                        # molecular biology
    "graph neural networks for traffic forecasting",                    # transport / ML
]



def _checkable(src: Dict[str, Any], returned: set) -> bool:
    key = str(src.get("title") or "").strip().lower()
    has_link = bool(src.get("doi") or src.get("url"))
    return has_link and key in returned


def _get_status(url: str, timeout: float) -> Optional[int]:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "IdeaGraph-bench/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status
    except Exception as e:  # noqa: BLE001
        return getattr(e, "code", None)


def _doi_resolves(doi: str, timeout: float = 10.0) -> Optional[bool]:
    """True when Crossref or OpenAlex knows the DOI (OpenAlex also covers
    DataCite DOIs such as Zenodo's, which Crossref answers 404 for)."""
    doi = str(doi or "").strip()
    if not doi:
        return None
    doi = doi.split("doi.org/")[-1]
    q = urllib.parse.quote(doi)
    a = _get_status("https://api.crossref.org/works/" + q, timeout)
    if a == 200:
        return True
    b = _get_status("https://api.openalex.org/works/doi:" + q, timeout)
    if b == 200:
        return True
    if a == 404 and b == 404:
        return False
    return None


def run_topic(topic: str, *, client: Any = None, verify_doi: bool = False) -> Dict[str, Any]:
    import literature
    import gap_flow

    tool = literature.LiteratureTool(client, web_budget=0, per_source=8)
    t0 = time.time()
    first: Dict[str, float] = {}

    def on_event(kind: str, payload: Any) -> None:
        if kind not in first:
            first[kind] = round(time.time() - t0, 2)

    res = gap_flow.find_gaps_and_titles(topic, tool=tool, client=client, on_event=on_event)
    total = round(time.time() - t0, 2)
    papers = res.get("papers") or []
    returned = {str(p.get("title") or "").strip().lower() for p in papers}
    all_gaps = res.get("gaps") or []
    gaps = [g for g in all_gaps if not g.get("fold")]        # the gaps shown; broader ones sit behind a fold
    folded = [g for g in all_gaps if g.get("fold")]
    checkable = [g for g in gaps if g.get("sources") and all(_checkable(s, returned) for s in g["sources"])]
    doi_ok = doi_bad = doi_unknown = 0
    bad_dois: List[str] = []
    if verify_doi:
        seen = set()
        for g in gaps:
            for s in g.get("sources") or []:
                d = s.get("doi")
                if not d or d in seen:
                    continue
                seen.add(d)
                ok = _doi_resolves(d)
                if ok is True:
                    doi_ok += 1
                elif ok is False:
                    doi_bad += 1
                    bad_dois.append(d)
                else:
                    doi_unknown += 1
    titles = res.get("titles") or []
    sims = [float(t.get("closest_similarity") or 0.0) for t in titles if t.get("checked")]
    # "No close match" = checked and not labelled Known by the app's own
    # check (a paper at or above idea_cards.KNOWN_AT similarity).
    no_close = sum(1 for t in titles if t.get("checked") and t.get("label") in ("new", "adjacent"))
    return {
        "topic": topic,
        "papers": len(papers),
        "t_first_output": first.get("papers", first.get(next(iter(first), ""), total)) if first else total,
        "t_full": total,
        "gaps": len(gaps),
        "gaps_folded": len(folded),
        "gaps_fulltext": sum(1 for g in gaps if any(s.get("fulltext") for s in g.get("sources") or [])),
        "fulltext": res.get("fulltext") or {},
        "timings": res.get("timings") or {},
        "gaps_checkable": len(checkable),
        "doi_ok": doi_ok, "doi_bad": doi_bad, "doi_unknown": doi_unknown, "bad_dois": bad_dois,
        "labels": {k: sum(1 for t in titles if t.get("label") == k)
                   for k in ("new", "adjacent", "known", "unchecked")},
        "titles": len(titles),
        "titles_checked": len(sims),
        "titles_no_close_match": no_close,
        "closest_median": round(statistics.median(sims), 3) if sims else None,
        "title_source": res.get("title_source", ""),
        "notes": res.get("notes") or [],
        "gap_list": [{"statement": g.get("statement"), "status": g.get("status"),
                      "source": (g.get("sources") or [{}])[0].get("title"),
                      "doi": (g.get("sources") or [{}])[0].get("doi"),
                      "year": (g.get("sources") or [{}])[0].get("year"),
                      "review": bool((g.get("sources") or [{}])[0].get("review")),
                      "caveat": g.get("caveat"),
                      "later_checked": g.get("later_checked"), "citing_count": g.get("citing_count"),
                      "later_work": (g.get("later_work") or {}).get("title"),
                      "later_cites_source": (g.get("later_work") or {}).get("cites_source"),
                      "later_shared": (g.get("later_work") or {}).get("shared"),
                      "fold": bool(g.get("fold")), "rank": g.get("rank"), "relevance": g.get("relevance"), "flags": g.get("flags"),
                      "stale": bool(g.get("stale")), "later_state": g.get("later_state"),
                      "section": (g.get("sources") or [{}])[0].get("section") or "Abstract",
                      "licence": (g.get("sources") or [{}])[0].get("licence_name"),
                      "pmcid": (g.get("sources") or [{}])[0].get("pmcid"),
                      "n_sources": len(g.get("sources") or [])} for g in all_gaps],
        "reason": res.get("reason", ""), "degraded": bool(res.get("degraded")),
        "title_list": [{"title": t.get("title"), "label": t.get("label"),
                        "closest": (t.get("closest") or {}).get("title")} for t in titles],
        "sample_gap": (gaps[0].get("statement") if gaps else ""),
        "sample_titles": [t.get("title") for t in titles[:3]],
    }


def summarise(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(rows) or 1
    gaps = sum(r["gaps"] for r in rows)
    titles_checked = sum(r["titles_checked"] for r in rows)
    return {
        "topics": len(rows),
        "topics_with_gaps": sum(1 for r in rows if r["gaps"]),
        "gaps": gaps,
        "gaps_folded": sum(r.get("gaps_folded", 0) for r in rows),
        "gaps_from_fulltext": sum(r.get("gaps_fulltext", 0) for r in rows),
        "topics_with_fulltext_gap": sum(1 for r in rows if r.get("gaps_fulltext")),
        "fulltexts_read": sum((r.get("fulltext") or {}).get("read", 0) for r in rows),
        "gaps_checkable_pct": round(100 * sum(r["gaps_checkable"] for r in rows) / gaps, 1) if gaps else None,
        "doi_bad": sum(r["doi_bad"] for r in rows),
        "topics_with_titles": sum(1 for r in rows if r["titles"]),
        "titles_known_pct": (round(100 * sum(r.get("labels", {}).get("known", 0) for r in rows)
                                   / max(1, sum(r["titles"] for r in rows)), 1)),
        "titles_no_close_pct": (round(100 * sum(r["titles_no_close_match"] for r in rows) / titles_checked, 1)
                                if titles_checked else None),
        "t_first_median": round(statistics.median(r["t_first_output"] for r in rows), 2),
        "t_full_median": round(statistics.median(r["t_full"] for r in rows), 2),
        "t_full_max": round(max(r["t_full"] for r in rows), 2) if rows else None,
    }


def to_markdown(rows: List[Dict[str, Any]], summ: Dict[str, Any]) -> str:
    out = ["| # | Topic | Papers | First output s | Full s | Gaps | Checkable | Titles | No close match | Closest median |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(rows, 1):
        out.append(f"| {i} | {r['topic']} | {r['papers']} | {r['t_first_output']} | {r['t_full']} | {r['gaps']} | "
                   f"{r['gaps_checkable']} | {r['titles']} | {r['titles_no_close_match']}/{r['titles_checked']} | "
                   f"{r['closest_median'] if r['closest_median'] is not None else '-'} |")
    out.append("")
    out.append("Summary: " + json.dumps(summ))
    return "\n".join(out)


# Eight topics the rules were NOT written on (chosen by the Round 4 critic
# before any Round 4 change). `--heldout` runs these instead of TOPICS, to
# show how far the fixed-topic numbers carry over. Do not tune on them.
HELDOUT: List[str] = [
    "antibiotic resistance in aquaculture",
    "social media use and adolescent sleep",
    "lithium-sulfur battery cathodes",
    "machine translation for low-resource languages",
    "urban heat islands and green roofs",
    "microfinance and women's empowerment",
    "gut microbiome and depression",
    "concrete with recycled aggregates",
]


# Eight topics chosen by the Round 5 critic before any Round 5 change
# (`--fresh`). Seen by the team from Round 5 on: do not tune on them either.
FRESH: List[str] = [
    "intermittent fasting and insulin resistance in prediabetes",
    "telehealth for hypertension management in rural areas",
    "air pollution exposure and childhood asthma",
    "fatigue behaviour of additively manufactured titanium alloys",
    "membrane fouling in reverse osmosis seawater desalination",
    "gamification and student engagement in higher education",
    "minimum wage and youth employment",
    "federated learning for intrusion detection in IoT networks",
]


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="gap → titles scorecard on 10 fixed topics")
    ap.add_argument("--out", default="")
    ap.add_argument("--json", default="")
    ap.add_argument("--only", default="", help="comma list of 1-based topic numbers")
    ap.add_argument("--verify-doi", action="store_true")
    ap.add_argument("--use-cache", action="store_true",
                    help="reuse the literature disk cache (default: a fresh empty cache, so timings are cold)")
    ap.add_argument("--pause", type=float, default=3.0, help="seconds between topics (paper-site rate limits)")
    ap.add_argument("--provider", action="store_true", help="use the configured provider (costs money)")
    ap.add_argument("--heldout", action="store_true", help="run the 8 held-out topics instead of the fixed 10")
    ap.add_argument("--fresh", action="store_true", help="run the 8 Round 5 topics instead of the fixed 10")
    ap.add_argument("--topics-file", default="", help="a text file with one topic per line, instead of the fixed 10")
    a = ap.parse_args(argv)
    topics = HELDOUT if a.heldout else FRESH if a.fresh else TOPICS
    if a.topics_file:
        with open(a.topics_file, "r", encoding="utf-8") as fh:
            topics = [ln.strip() for ln in fh if ln.strip()]
    if not a.use_cache:
        import tempfile
        os.environ["IDEAGRAPH_LIT_CACHE_DIR"] = tempfile.mkdtemp(prefix="gapbench-cache-")
    client = None
    if a.provider:
        import novelty_swarm as ns
        client = ns._resolve_client(ns._AUTOLOAD)
    pick = [int(x) for x in a.only.split(",") if x.strip()] if a.only else list(range(1, len(topics) + 1))
    import relevance
    relevance.warm(wait_s=60)             # a server warms the model at start; the bench waits for it
    print(json.dumps({"relevance": relevance.mode(), "backend": relevance.backend_name()}), flush=True)
    rows = []
    for n, i in enumerate(pick):
        if n and a.pause > 0:
            time.sleep(a.pause)
        r = run_topic(topics[i - 1], client=client, verify_doi=a.verify_doi)
        print(json.dumps(r, ensure_ascii=False), flush=True)
        rows.append(r)
    summ = summarise(rows)
    md = to_markdown(rows, summ)
    print(md)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(md + "\n")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"rows": rows, "summary": summ}, fh, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
