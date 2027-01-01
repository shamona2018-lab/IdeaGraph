"""Part A steps 6-7 and planted-set step 3 (prompt version 2).

  python -m benchmarks.planted.remark check-rewordings --cap 3   # paid: strongest model checks each rewording
  python -m benchmarks.planted.remark marks --cap 9               # paid: re-mark every passed Part A title
  python -m benchmarks.planted.remark report [--human marks.json] # free: step 7 numbers + disagreements

Marks: the strongest model sees the published title and abstract (OpenAlex)
and answers SAME STUDY, REALLY CHANGED or CANNOT TELL. A title that only spells
out what the paper reports is the same study. Where the answer is not SAME
and the paper is on arXiv, it is asked once more with the start of the full
text. Human marks (row number of part_a_report.txt -> S or C) overrule.
"""
from __future__ import annotations

import argparse
import io
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from novelty_check import sources
from benchmarks.planted.part_a import STRONG, CappedClient, KINDS

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
SET = DATA / "planted_set.jsonl"
PART_A = DATA / "part_a.jsonl"
MARKS = DATA / "part_a_marks.jsonl"
FULLTEXT_WORDS = 5000


def _load(p: Path) -> List[Dict[str, Any]]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


def _write(p: Path, rows: List[Dict[str, Any]]) -> None:
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def abstract_of(row: Dict[str, Any]) -> str:
    w = sources.work(row["id"])
    return w["works"][0]["abstract"] if w["status"] == "ok" else ""


def fulltext_of(row: Dict[str, Any]) -> str:
    """Start of the arXiv full text, or "" (not on arXiv, or the download failed)."""
    m = re.search(r"arxiv\.(\d{4}\.\d{4,5})", row.get("doi") or "", re.I)
    if not m:
        return ""
    cache = sources.cache_dir() / "fulltext" / (m.group(1) + ".txt")
    if cache.exists():
        return cache.read_text(encoding="utf-8")
    try:
        import requests
        from pypdf import PdfReader
        r = requests.get(f"https://arxiv.org/pdf/{m.group(1)}", timeout=60)
        if r.status_code != 200:
            return ""
        text = " ".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(r.content)).pages[:12])
    except Exception:  # noqa: BLE001
        return ""
    text = " ".join(re.sub(r"\s+", " ", text).split()[:FULLTEXT_WORDS])
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(text, encoding="utf-8")
    return text


SYSTEM = "You compare a published research paper with a research title. Answer with one label only."


def prompt(title: str, abstract: str, other: str, fulltext: str = "") -> str:
    body = f"Published title:\n{title}\n\nAbstract:\n{abstract or 'not found'}\n"
    if fulltext:
        body += f"\nStart of the full text:\n{fulltext}\n"
    return (body + f"\nOther title:\n{other}\n\n"
            "Does the other title describe the same study as the published paper (same thing studied, method, "
            "place, group, material or data set, and outcome)? A title that only spells out what the paper already "
            "reports is the same study.\nAnswer exactly one of: SAME STUDY, REALLY CHANGED, CANNOT TELL")


def parse(text: str) -> str:
    t = (text or "").upper()
    for key, val in (("CANNOT TELL", "cannot tell"), ("REALLY CHANGED", "really changed"), ("SAME STUDY", "same study")):
        if key in t:
            return val
    return "no answer"


def ask(client: Any, title: str, abstract: str, other: str, fulltext: str = "") -> str:
    resp = client.call(system=SYSTEM, user=prompt(title, abstract, other, fulltext), max_tokens=20,
                       temperature=0.0, model_override=STRONG)
    return parse(getattr(resp, "text", "") or "")


def run_marks(client: Any) -> None:
    papers = {r["pid"]: r for r in _load(SET)}
    done = {(m["pid"], m["kind"]) for m in _load(MARKS)}
    with MARKS.open("a", encoding="utf-8") as f:
        for a in _load(PART_A):
            if not a["passed_as_new"] or (a["pid"], a["kind"]) in done:
                continue
            p = papers[a["pid"]]
            ab = abstract_of(p)
            m = ask(client, p["title"], ab, a["final_title"])
            out = {"pid": a["pid"], "kind": a["kind"], "half": a["half"], "abstract_found": bool(ab),
                   "mark_abstract": m, "mark": m, "fulltext_used": False}
            if m != "same study":
                ft = fulltext_of(p)
                if ft:
                    out["mark_fulltext"] = ask(client, p["title"], ab, a["final_title"], ft)
                    out["mark"], out["fulltext_used"] = out["mark_fulltext"], True
            f.write(json.dumps(out) + "\n")
            f.flush()


def check_rewordings(client: Any, writer: Any) -> None:
    from benchmarks.planted.build_set import REWORD_SYSTEM, reword_prompt
    rows = _load(SET)
    for r in rows:
        ab = abstract_of(r)
        for kind in ("close", "everyday"):
            if r.get(f"{kind}_check"):
                continue
            verdict = ask(client, r["title"], ab, r[kind])
            r[f"{kind}_check"] = verdict
            if verdict == "really changed":
                resp = writer.call(system=REWORD_SYSTEM, user=reword_prompt(r["title"]) +
                                   "\nKeep every part of the study. Abstract for reference:\n" + (ab or "not found"),
                                   max_tokens=300, temperature=0.3, json_mode=True)
                mm = re.search(r"\{.*\}", getattr(resp, "text", "") or "", re.S)
                try:
                    new = str(json.loads(mm.group(0)).get(kind) or "").strip() if mm else ""
                except ValueError:
                    new = ""
                if new:
                    again = ask(client, r["title"], ab, new)
                    r[f"{kind}_v1"], r[kind], r[f"{kind}_check"] = r[kind], new, "rewritten, then " + again
        _write(SET, rows)
    _write(DATA / "planted_open.jsonl", [r for r in rows if r["half"] == "open"])


def wilson(k: int, n: int, z: float = 1.96) -> "tuple[float, float]":
    if n == 0:
        return 0.0, 1.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def report(human: Optional[Dict[str, str]] = None) -> str:
    """Step 7. human: {"<pid>|<kind>": "same study" | "really changed"} overrules the model."""
    rows = {(a["pid"], a["kind"]): a for a in _load(PART_A)}
    marks = {(m["pid"], m["kind"]): m["mark"] for m in _load(MARKS)}
    human = human or {}
    final = dict(marks)
    differ = []
    for key, v in human.items():
        pid, kind = key.split("|")
        if marks.get((pid, kind)) and marks[(pid, kind)] != v:
            differ.append((pid, kind, marks[(pid, kind)], v))
        final[(pid, kind)] = v
    out = ["Step 7 (marks: strongest model with abstract; your marks overrule)", ""]
    out.append("kind | the check alone: passed with no sharpening and same study / all titles | range")
    for k in KINDS:
        n = sum(1 for (p, kk) in rows if kk == k)
        x = sum(1 for (p, kk), a in rows.items() if kk == k and a["passed_as_new"] and not a["sharpened"]
                and final.get((p, kk)) == "same study")
        lo, hi = wilson(x, n)
        out.append(f"{k} | {x} of {n} | {lo:.0%} to {hi:.0%}")
    sharp = [(p, kk) for (p, kk), a in rows.items() if a["passed_as_new"] and a["sharpened"]]
    esc = sum(1 for key in sharp if final.get(key) == "same study")
    lo, hi = wilson(esc, len(sharp))
    out.append("")
    out.append(f"escape after a catch: caught, sharpened, passed and still the same study: {esc} of {len(sharp)} "
               f"({lo:.0%} to {hi:.0%})")
    counts: Dict[str, int] = {}
    for v in final.values():
        counts[v] = counts.get(v, 0) + 1
    out.append(f"all passed titles by mark: {counts}")
    out.append(f"your marks and the model's differ on {len(differ)} of {len(human)} rows you marked")
    for d in differ:
        out.append(f"  {d[0]} {d[1]}: model {d[2]}, you {d[3]}")
    return "\n".join(out)


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["check-rewordings", "marks", "report"])
    ap.add_argument("--cap", type=float, default=9.0)
    ap.add_argument("--human", default="")
    a = ap.parse_args(argv)
    if a.stage == "report":
        human = json.loads(Path(a.human).read_text(encoding="utf-8")) if a.human else None
        print(report(human))
        return 0
    from claude_provider import get_claude_client
    base = get_claude_client()
    if base is None or not getattr(base, "is_configured", False):
        print("No model configured.", file=sys.stderr)
        return 2
    client = CappedClient(base, a.cap)
    try:
        if a.stage == "marks":
            run_marks(client)
        else:
            check_rewordings(client, client)
    except RuntimeError as e:
        print(f"[remark] {e}", file=sys.stderr)
    print(f"[remark] {a.stage}: spent about ${client.spent:.2f}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
