"""
benchmarks/field_score.py — the 0-100 "best in its field" score.

Fixed before the first measurement (2026-12-27). gap_bench.TOPICS with
topic 9 replaced (see TOPICS below). Five parts:

  Friendly  20  10 x clip((180 - t) / 150)  t = seconds from opening the app to the
                first gap card, for a first-time visitor (browser script)
              + 10 x clip(1 - (c - 3) / 10)  c = choices (buttons, inputs, links,
                tabs) visible on the first screen at 1366x768
  Accurate  25  per topic: share of cited sources (on gaps shown) that are real
                (DOI known to OpenAlex/Crossref, or a PubMed record) AND contain
                the quoted gap sentence (abstract or PMC full text) AND the
                Opponent agrees the sentence states an open gap on the topic.
                A topic with no gap scores 0. Mean over 10 topics.
  Precise   15  per title: (names problem + method + data) / 3, judged by the
                Opponent with a frozen rubric. Topic mean; a topic with no
                title scores 0.
  Novel     25  per topic: share of titles that are on topic and fill the gap
                (Opponent) AND whose closest paper in an independent OpenAlex
                search of the title (top 10) has meaning similarity < 0.80
                (all-MiniLM-L6-v2, title vs title).
  Creative  15  per topic: clip((1 - mean pairwise similarity of the valid
                titles) / 0.7); fewer than 2 valid titles scores 0.

Subcommands (run in order; files go in --dir):
  gaps     run the app's gap finder on the topics          -> gaps.json
  prompts  the app's own title prompt for every shown gap  -> prompts.jsonl
  gen      write titles with an OpenAI-compatible endpoint -> titles.json
  check    verify sources, search each title, embed        -> checks.json
  score    combine with judge.json (Opponent) and friendly.json -> score.json/score.md

The judge file is written by someone other than the builder:
  {"gaps": {gap_id: {"states_gap": bool, "on_topic": bool}},
   "titles": {title: {"problem": b, "method": b, "data": b, "on_topic": b, "fills_gap": b}}}
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from benchmarks.gap_bench import TOPICS as _GAP_TOPICS  # noqa: E402

# gap_bench's ten fields, except topic 9: Claude helper agents (used here as
# judges) are stopped by a biology safety filter on the CRISPR topic, so it was
# replaced before any measurement by a field from economics.
TOPICS: List[str] = list(_GAP_TOPICS)
TOPICS[8] = "carbon pricing and industrial emissions"
# 2026-12-27, before round 1 was graded: the Claude judge (Opus 5.5) was stopped
# by the same [bio] safety filter on a batch holding topics 2 and 5, so both were
# replaced and the baseline was re-measured on the new set.
TOPICS[1] = "urban heat islands and green roofs"
TOPICS[4] = "e-commerce return policies and consumer trust"

CLOSE_AT = 0.80
UA = {"User-Agent": "IdeaGraph-field-score/1.0"}


# ── small helpers ────────────────────────────────────────────────────────────

def _get_json(url: str, timeout: float = 20.0, tries: int = 4) -> Optional[Any]:
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:  # noqa: BLE001
            code = getattr(e, "code", None)
            if code == 404:
                return {"_404": True}
            time.sleep(1.5 * (i + 1) if code == 429 else 0.5)
    return None


def _get_text(url: str, timeout: float = 30.0) -> str:
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return ""


def _norm(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = re.sub(r"[^\w\s]", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def quote_in(quote: str, text: str) -> bool:
    """True when the quote appears in the text (after removing case,
    punctuation and markup), allowing 10% drift for hyphens, symbols and
    sub/superscripts that sources render differently."""
    q, t = _norm(quote), _norm(text)
    if not q or not t:
        return False
    if q in t:
        return True
    m = difflib.SequenceMatcher(None, t, q, autojunk=False)
    blocks = sum(b.size for b in m.get_matching_blocks())
    return blocks >= 0.9 * len(q)


def _abstract(inv: Optional[Dict[str, List[int]]]) -> str:
    if not inv:
        return ""
    pos = sorted((p, w) for w, ps in inv.items() for p in ps)
    return " ".join(w for _, w in pos)


def gap_id(ti: int, gi: int) -> str:
    return f"{ti + 1}-{gi + 1}"


# ── gaps ─────────────────────────────────────────────────────────────────────

def cmd_gaps(a: argparse.Namespace) -> None:
    import literature
    import gap_flow
    out = []
    titles: Dict[str, List[str]] = {}
    topics = _topics(a)
    client = _local_client(a) if a.with_model else None
    for ti, topic in topics:
        tool = literature.LiteratureTool(client, web_budget=0, per_source=8)
        t0 = time.time()
        res = gap_flow.find_gaps_and_titles(topic, tool=tool, client=client, titles_per_gap=a.n)
        shown = [g for g in res.get("gaps") or [] if not g.get("fold")]
        for t in res.get("titles") or []:
            gi = t.get("gap_index")
            if gi is not None and gi < len(shown):
                titles.setdefault(gap_id(ti, gi), []).append(t["title"])
        out.append({"topic_index": ti, "topic": topic, "seconds": round(time.time() - t0, 2),
                    "gaps": [{"id": gap_id(ti, gi), "statement": g.get("statement"), "kind": g.get("kind"),
                              "sources": [{k: s.get(k) for k in ("title", "doi", "url", "year", "pmcid",
                                                                 "section", "source", "abstract_head")}
                                          for s in g.get("sources") or []]}
                             for gi, g in enumerate(shown)]})
        print(f"{ti + 1}. {topic}: {len(shown)} gaps, {out[-1]['seconds']} s", flush=True)
    if a.only and os.path.exists(os.path.join(a.dir, "gaps.json")):   # replace just these topics
        done = {t["topic_index"] for t in out}
        out = sorted([t for t in _read(a.dir, "gaps.json") if t["topic_index"] not in done] + out,
                     key=lambda t: t["topic_index"])
    _write(a.dir, "gaps.json", out)
    if client is not None:
        _write(a.dir, "titles.json", {"titles": titles, "model": a.model, "source": "app end to end"})


def _topics(a: argparse.Namespace) -> List[tuple]:
    idx = [int(x) - 1 for x in a.only.split(",")] if getattr(a, "only", "") else range(len(TOPICS))
    return [(i, TOPICS[i]) for i in idx]


# ── prompts and generation ───────────────────────────────────────────────────

def _gap_obj(g: Dict[str, Any]) -> Dict[str, Any]:
    return {"statement": g["statement"], "sources": g["sources"]}


def cmd_prompts(a: argparse.Namespace) -> None:
    import gap_flow
    rows = []
    for t in _read(a.dir, "gaps.json"):
        for g in t["gaps"]:
            rows.append({"gap_id": g["id"], "topic": t["topic"], "system": gap_flow._TITLE_SYSTEM,
                         "user": gap_flow._title_prompt(_gap_obj(g), t["topic"], a.n)})
    with open(os.path.join(a.dir, "prompts.jsonl"), "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"{len(rows)} prompts")


def _local_client(a: argparse.Namespace) -> Any:
    from claude_provider import OpenAICompatClient
    return OpenAICompatClient(api_key="local", model=a.model, base_url=a.base_url, provider_name="local",
                              call_budget=10_000)


def cmd_gen(a: argparse.Namespace) -> None:
    """Titles through the app's own model_titles() with a local
    OpenAI-compatible server (free) or any configured client."""
    import gap_flow
    client = _local_client(a)
    out: Dict[str, List[str]] = {}
    keep = {i for i, _ in _topics(a)}
    prev = os.path.join(a.dir, a.out)
    if a.only and os.path.exists(prev):        # top up one topic, keep the rest
        out = {k: v for k, v in _read(a.dir, a.out)["titles"].items() if int(k.split("-")[0]) - 1 not in keep}
    t0 = time.time()
    for t in _read(a.dir, "gaps.json"):
        if t["topic_index"] not in keep:
            continue
        for g in t["gaps"]:
            out[g["id"]] = gap_flow.model_titles(_gap_obj(g), t["topic"], client, a.n)
            print(g["id"], out[g["id"]], flush=True)
    _write(a.dir, a.out, {"titles": out, "seconds": round(time.time() - t0, 1), "model": a.model})


# ── checks ───────────────────────────────────────────────────────────────────

def _work_for(src: Dict[str, Any]) -> Dict[str, Any]:
    doi = str(src.get("doi") or "").split("doi.org/")[-1].strip()
    rec: Optional[Dict[str, Any]] = None
    if doi:
        r = _get_json("https://api.openalex.org/works/doi:" + urllib.parse.quote(doi))
        if r and not r.get("_404"):
            rec = r
        elif r and r.get("_404"):
            c = _get_json("https://api.crossref.org/works/" + urllib.parse.quote(doi))
            if c and not c.get("_404"):
                rec = {"title": (c.get("message", {}).get("title") or [""])[0], "crossref_only": True}
    pmid = ""
    m = re.search(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d+)", str(src.get("url") or ""))
    if m:
        pmid = m.group(1)
    if rec is None and pmid:
        r = _get_json("https://api.openalex.org/works/pmid:" + pmid)
        if r and not r.get("_404"):
            rec = r
    text = _abstract((rec or {}).get("abstract_inverted_index")) if rec else ""
    if pmid:
        x = _get_text("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&rettype=abstract"
                      f"&retmode=text&id={pmid}")
        text += " " + x
    pmcid = str(src.get("pmcid") or "")
    if pmcid:
        x = _get_text("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id="
                      + pmcid.replace("PMC", ""))
        text += " " + x
    if not text.strip() and src.get("source") == "arxiv" and src.get("url"):
        aid = str(src["url"]).rstrip("/").split("/")[-1]
        text = _get_text("https://export.arxiv.org/api/query?id_list=" + urllib.parse.quote(aid))
    title_ok = True
    if rec and rec.get("title") and src.get("title"):
        title_ok = difflib.SequenceMatcher(None, _norm(rec["title"]), _norm(src["title"])).ratio() >= 0.8
    return {"real": bool(rec) and title_ok, "text": text}


def _search_title(title: str) -> List[Dict[str, Any]]:
    url = ("https://api.openalex.org/works?per-page=10&select=title,doi,publication_year&search="
           + urllib.parse.quote(title))
    r = _get_json(url) or {}
    return [{"title": w.get("title") or "", "doi": w.get("doi"), "year": w.get("publication_year")}
            for w in r.get("results") or [] if w.get("title")]


def _embed(texts: List[str]) -> List[List[float]]:
    import relevance
    relevance.warm(wait_s=60)
    v = relevance.vectors(texts)
    if v is None:
        raise SystemExit("embedding model not ready: set IDEAGRAPH_EMBED_ONNX_DIR")
    return [list(map(float, x)) for x in v]


def _cos(a: List[float], b: List[float]) -> float:
    na = sum(x * x for x in a) ** 0.5 or 1.0
    nb = sum(x * x for x in b) ** 0.5 or 1.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)


def cmd_check(a: argparse.Namespace) -> None:
    gaps = _read(a.dir, "gaps.json")
    titles = _read(a.dir, a.titles)["titles"]
    # sources
    srcs = [(g["id"], si, s, g["statement"]) for t in gaps for g in t["gaps"] for si, s in enumerate(g["sources"])]

    def one(x):
        gid, si, s, st = x
        w = _work_for(s)
        return {"gap_id": gid, "source": si, "title": s.get("title"), "doi": s.get("doi"),
                "real": w["real"], "quote_found": quote_in(st, w["text"] + " " + str(s.get("abstract_head") or ""))
                if w["real"] else False, "text_chars": len(w["text"])}
    with ThreadPoolExecutor(max_workers=4) as ex:
        src_rows = list(ex.map(one, srcs))
    # titles
    flat = [(gid, t) for gid, ts in titles.items() for t in ts]
    with ThreadPoolExecutor(max_workers=3) as ex:
        found = list(ex.map(lambda x: _search_title(x[1]), flat))
    title_rows = []
    for (gid, t), papers in zip(flat, found):
        sims: List[float] = []
        if papers:
            vec = _embed([t] + [p["title"] for p in papers])
            sims = [_cos(vec[0], v) for v in vec[1:]]
        best = max(range(len(sims)), key=lambda i: sims[i]) if sims else None
        title_rows.append({"gap_id": gid, "title": t, "searched": bool(papers) or papers == [],
                           "max_sim": round(sims[best], 3) if best is not None else 0.0,
                           "closest": papers[best] if best is not None else None})
    _write(a.dir, a.out, {"sources": src_rows, "titles": title_rows})
    print(f"{sum(r['real'] for r in src_rows)}/{len(src_rows)} real, "
          f"{sum(r['quote_found'] for r in src_rows)} quote found; {len(title_rows)} titles searched")


# ── score ────────────────────────────────────────────────────────────────────

def _clip(x: float) -> float:
    return max(0.0, min(1.0, x))


def score(gaps: List[Dict[str, Any]], checks: Dict[str, Any], judge: Dict[str, Any],
          friendly: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    jg, jt = judge.get("gaps", {}), judge.get("titles", {})
    by_topic: Dict[int, Dict[str, list]] = {}
    for t in gaps:
        by_topic[t["topic_index"]] = {"src": [], "tit": []}
    tid = {g["id"]: t["topic_index"] for t in gaps for g in t["gaps"]}
    for r in checks["sources"]:
        j = jg.get(r["gap_id"], {})
        ok = r["real"] and r["quote_found"] and j.get("states_gap", False) and j.get("on_topic", False)
        by_topic[tid[r["gap_id"]]]["src"].append(ok)
    for r in checks["titles"]:
        by_topic[tid[r["gap_id"]]]["tit"].append(r)
    acc, pre, nov, cre, rows = [], [], [], [], []
    for ti, d in sorted(by_topic.items()):
        a_ = sum(d["src"]) / len(d["src"]) if d["src"] else 0.0
        ps, valid, novel = [], [], 0
        for r in d["tit"]:
            j = jt.get(r["title"], {})
            ps.append((bool(j.get("problem")) + bool(j.get("method")) + bool(j.get("data"))) / 3)
            if j.get("on_topic") and j.get("fills_gap"):
                valid.append(r["title"])
                if r["max_sim"] < CLOSE_AT:
                    novel += 1
        p_ = sum(ps) / len(ps) if ps else 0.0
        n_ = novel / len(d["tit"]) if d["tit"] else 0.0
        c_ = 0.0
        if len(valid) >= 2:
            v = _embed(valid)
            sims = [_cos(v[i], v[j]) for i in range(len(v)) for j in range(i + 1, len(v))]
            c_ = _clip((1 - sum(sims) / len(sims)) / 0.7)
        acc.append(a_); pre.append(p_); nov.append(n_); cre.append(c_)
        rows.append({"topic": TOPICS[ti], "accurate": round(a_, 3), "precise": round(p_, 3),
                     "novel": round(n_, 3), "creative": round(c_, 3), "titles": len(d["tit"]),
                     "valid": len(valid), "sources": len(d["src"])})
    n = len(TOPICS)
    parts = {"accurate": 25 * sum(acc) / n, "precise": 15 * sum(pre) / n,
             "novel": 25 * sum(nov) / n, "creative": 15 * sum(cre) / n}
    if friendly:
        t, c = float(friendly["seconds_to_first_gap"]), int(friendly["first_screen_choices"])
        parts["friendly"] = 10 * _clip((180 - t) / 150) + 10 * _clip(1 - (c - 3) / 10)
    else:
        parts["friendly"] = None
    total = sum(v for v in parts.values() if v is not None)
    return {"total": round(total, 1), "parts": {k: (round(v, 2) if v is not None else None) for k, v in parts.items()},
            "topics": rows, "friendly_raw": friendly}


def cmd_score(a: argparse.Namespace) -> None:
    gaps = _read(a.dir, "gaps.json")
    checks = _read(a.dir, a.checks)
    judge = _read(a.dir, a.judge)
    fr = _read(a.dir, "friendly.json") if os.path.exists(os.path.join(a.dir, "friendly.json")) else None
    s = score(gaps, checks, judge, fr)
    _write(a.dir, a.out, s)
    lines = [f"Total {s['total']} / 100", "", "| Part | Points |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in s["parts"].items()]
    lines += ["", "| Topic | Accurate | Precise | Novel | Creative | Titles (valid) | Sources |", "|---|---|---|---|---|---|---|"]
    lines += [f"| {r['topic']} | {r['accurate']} | {r['precise']} | {r['novel']} | {r['creative']} | "
              f"{r['titles']} ({r['valid']}) | {r['sources']} |" for r in s["topics"]]
    with open(os.path.join(a.dir, a.out.replace(".json", ".md")), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))


# ── io ───────────────────────────────────────────────────────────────────────

def _read(d: str, name: str) -> Any:
    with open(os.path.join(d, name), encoding="utf-8") as f:
        return json.load(f)


def _write(d: str, name: str, obj: Any) -> None:
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("gaps", "prompts", "gen", "check", "score"):
        p = sub.add_parser(name)
        p.add_argument("--dir", required=True)
        p.add_argument("--only", default="")
        p.add_argument("--with-model", action="store_true", help="gaps: run the app end to end with the local model")
        p.add_argument("--n", type=int, default=2)
        p.add_argument("--titles", default="titles.json")
        p.add_argument("--checks", default="checks.json")
        p.add_argument("--judge", default="judge.json")
        p.add_argument("--model", default="qwen")
        p.add_argument("--base-url", default="http://127.0.0.1:8080/v1")
        p.add_argument("--out", default={"gen": "titles.json", "check": "checks.json",
                                         "score": "score.json"}.get(name, ""))
    a = ap.parse_args(argv)
    {"gaps": cmd_gaps, "prompts": cmd_prompts, "gen": cmd_gen, "check": cmd_check, "score": cmd_score}[a.cmd](a)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
