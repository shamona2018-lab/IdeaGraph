"""Build the planted set once (brief: PLANTED SET).

  python -m benchmarks.planted.build_set pick     # free: OpenAlex only
  python -m benchmarks.planted.build_set reword   # paid: the app's own model, cap --cap dollars
  python -m benchmarks.planted.build_set split    # free: OPEN / SEALED halves, fixed seed

pick   : per topic, published papers of the last 5 years (English journal
         articles with a DOI and a reference list); for each, its reference
         list and one parent from that list with 20 to 1,000 citing papers
         (the reference whose title is closest in meaning to the paper's).
reword : two titles per paper written by the app's model: a close rewording
         in the words of the field and one in everyday words, same study.
split  : random halves with SEED; planted_set.jsonl holds every row with
         "half", planted_open.jsonl only the open half. Building code reads
         planted_open.jsonl only.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

from novelty_check import sources

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
SEED = 20270101
PER_TOPIC = 20
FROM_DATE = "2022-01-01"          # "last 5 years" counted from Jan 2027
PARENT_MIN, PARENT_MAX = 20, 1000
MIN_REFS = 10

TOPICS = {   # MOHAMMAD's five topics (2026-12-31), with the search words used for each
    "agentic ai": "agentic AI autonomous agents",
    "llms": "large language models",
    "recursive agents enhance and optimize": "recursive self-improving agents optimization",
    "agents enhance agents": "multi-agent LLM agents feedback improve",
    "agents unlimited": "scalable multi-agent systems many agents",
}


def _jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _write(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def usable_title(t: str) -> bool:
    words = re.findall(r"[A-Za-z][A-Za-z'-]+", t or "")
    return 6 <= len(words) <= 30 and not re.search(r"(?i)\b(erratum|correction|editorial|retracted|review|survey|overview|roadmap|tutorial|perspective|position paper)\b", t)


def _embedder():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer("BAAI/bge-small-en-v1.5")


def pick(topics: Dict[str, str], per_topic: int = PER_TOPIC, seed: int = SEED) -> List[Dict[str, Any]]:
    model = _embedder()
    rows: List[Dict[str, Any]] = []
    taken: set = set()            # a paper is planted once, even when two topics find it
    for topic, query in topics.items():
        res = sources.search(query, 200, extra_filters=[
            f"from_publication_date:{FROM_DATE}", "type:article|preprint", "language:en", "has_doi:true"])
        if res["status"] != "ok":
            print(f"[pick] {topic}: search failed ({res['error']})", file=sys.stderr)
            continue
        cands = [w for w in res["works"] if usable_title(w["title"]) and len(w["referenced_works"]) >= MIN_REFS
                 and w["id"] not in taken]
        random.Random(f"{seed}:{topic}").shuffle(cands)
        got = 0
        for w in cands:
            if got >= per_topic:
                break
            refs = sources.works(w["referenced_works"])
            if refs["status"] != "ok":
                continue
            parents = [r for r in refs["works"] if PARENT_MIN <= r["cited_by_count"] <= PARENT_MAX
                       and r["title"] and r["id"] != w["id"]]
            if not parents:
                continue
            emb = model.encode([w["title"]] + [p["title"] for p in parents], normalize_embeddings=True)
            sims = (emb[1:] @ emb[0]).tolist()
            best = max(range(len(parents)), key=lambda i: sims[i])
            p = parents[best]
            rows.append({
                "pid": f"P{len(rows) + 1:03d}", "topic": topic,
                "id": w["id"], "doi": w["doi"], "title": w["title"], "year": w["year"], "date": w["date"],
                "references": [{"id": r["id"], "title": r["title"], "year": r["year"],
                                "cited_by_count": r["cited_by_count"]} for r in refs["works"]],
                "parent": {"id": p["id"], "title": p["title"], "year": p["year"],
                           "cited_by_count": p["cited_by_count"], "title_cosine": round(sims[best], 4)},
            })
            taken.add(w["id"])
            got += 1
        print(f"[pick] {topic}: {got} papers from {len(cands)} candidates", file=sys.stderr)
    return rows


REWORD_SYSTEM = ("You rewrite research paper titles. Keep the same study: the same thing studied, the same "
                 "method, the same place, group, material or data set, and the same outcome. Change only the wording.")


def reword_prompt(title: str) -> str:
    return ("Published title:\n" + title + "\n\n"
            "Write two new titles for exactly this study.\n"
            "1. close: a close rewording in the words of the field (other terms, other order).\n"
            "2. everyday: a rewording in everyday words that a non-specialist would use.\n"
            "Do not add or drop any part of the study. Do not copy the title.\n"
            'Return JSON only: {"close": "...", "everyday": "..."}')


def reword(rows: List[Dict[str, Any]], client: Any, cap_usd: float) -> List[Dict[str, Any]]:
    spent = 0.0
    for r in rows:
        if r.get("close") and r.get("everyday"):
            continue
        if spent >= cap_usd:
            print(f"[reword] cap ${cap_usd} reached; stopping", file=sys.stderr)
            break
        resp = client.call(system=REWORD_SYSTEM, user=reword_prompt(r["title"]), max_tokens=300,
                           temperature=0.3, json_mode=True)
        spent += float(getattr(resp, "cost_usd", 0.0) or 0.0)
        txt = getattr(resp, "text", "") or ""
        m = re.search(r"\{.*\}", txt, re.S)
        try:
            obj = json.loads(m.group(0)) if m else {}
        except ValueError:
            obj = {}
        close, every = str(obj.get("close") or "").strip(), str(obj.get("everyday") or "").strip()
        if close and every and close.lower() != r["title"].lower():
            r["close"], r["everyday"] = close, every
            r["reword_model"] = getattr(resp, "model", "") or ""
        else:
            r["reword_error"] = "unusable answer" if getattr(resp, "success", False) else str(getattr(resp, "error", ""))[:200]
    print(f"[reword] spent about ${spent:.3f}", file=sys.stderr)
    return rows


def split(rows: List[Dict[str, Any]], seed: int = SEED) -> List[Dict[str, Any]]:
    ids = [r["pid"] for r in rows]
    random.Random(seed).shuffle(ids)
    open_ids = set(ids[: len(ids) // 2])
    for r in rows:
        r["half"] = "open" if r["pid"] in open_ids else "sealed"
    return rows


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["pick", "reword", "split"])
    ap.add_argument("--per-topic", type=int, default=PER_TOPIC)
    ap.add_argument("--cap", type=float, default=2.0)
    a = ap.parse_args(argv)
    cand = DATA / "planted_candidates.jsonl"
    if a.stage == "pick":
        _write(cand, pick(TOPICS, a.per_topic))
    elif a.stage == "reword":
        from claude_provider import get_claude_client
        client = get_claude_client()
        if client is None or not getattr(client, "is_configured", False):
            print("No model configured (IDEAGRAPH_PROVIDER / key in .env).", file=sys.stderr)
            return 2
        rows = reword(_jsonl(cand), client, a.cap)
        _write(cand, rows)
    else:
        rows = [r for r in _jsonl(cand) if r.get("close") and r.get("everyday")]
        rows = split(rows)
        _write(DATA / "planted_set.jsonl", rows)
        _write(DATA / "planted_open.jsonl", [r for r in rows if r["half"] == "open"])
        print(f"[split] {len(rows)} rows, {sum(r['half'] == 'open' for r in rows)} open", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
