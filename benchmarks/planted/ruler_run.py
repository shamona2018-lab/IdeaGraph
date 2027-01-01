"""Question tests before the loop (RULES) and the ruler (B5), open half only.

  python -m benchmarks.planted.ruler_run prepare          # free: pairs and abstracts from OpenAlex
  python -m benchmarks.planted.ruler_run changes --cap 1   # paid: 25 one-part changes written by the app's model
  python -m benchmarks.planted.ruler_run run --cap 7       # paid: 20-pair tests in both orders + ruler (titles, abstracts)

20-pair tests (each kind of question, both orders): 10 reworded titles with their own
paper (same) and 10 with the nearest other paper of the pool (not same).
Ruler: 30 reworded titles with their own papers (same study), 25 ideas with their
own parents (close; the changed part is known because the writer was told which
part to change), 30 reworded titles with the nearest other paper of the pool (not
the same; pairs that cannot be told apart from the titles are marked by hand in
ruler_other_marks.json and reported apart).
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

from novelty_check import embed, judge, memory, shape, sources, text
from novelty_check.llm import choice, from_client
from benchmarks.planted.part_a import CappedClient

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
PAIRS = DATA / "ruler_pairs.json"
OUT = DATA / "ruler_results.json"
SEED = 11
PART_ORDER = ["studied", "method", "third", "outcome"]


def _load(p: Path) -> List[Dict[str, Any]]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def _paper(w: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": w["id"], "title": w["title"], "abstract": w.get("abstract", ""), "year": w.get("year")}


def prepare() -> None:
    rows = _load(DATA / "planted_open.jsonl")          # never the sealed half
    ids = [r["id"] for r in rows] + [x["id"] for r in rows for x in r["references"]]
    got = sources.works(ids)
    if got["status"] != "ok":
        raise SystemExit("OpenAlex lookup failed: " + got["error"])
    by = {w["id"]: w for w in got["works"]}
    pool = [by[i] for i in dict.fromkeys(ids) if i in by and by[i]["title"]]
    rng = random.Random(SEED)
    order = rows[:]
    rng.shuffle(order)

    def nearest_other(title: str, own: str) -> Dict[str, Any]:
        cand = [w for w in pool if w["id"] != own]
        sc = embed.scores(title, [w["title"] for w in cand])
        return max(zip(cand, sc), key=lambda x: x[1])[0]

    same, other, test20 = [], [], []
    for i, r in enumerate(order[:30]):
        kind = "close" if i % 2 == 0 else "everyday"
        t = r[kind]
        same.append({"pid": r["pid"], "kind": kind, "idea": t, "paper": _paper(by.get(r["id"], r))})
        other.append({"pid": r["pid"], "kind": kind, "idea": t, "paper": _paper(nearest_other(t, r["id"]))})
    for i, r in enumerate(order[30:50]):
        kind = "close" if i % 2 == 0 else "everyday"
        t = r[kind]
        if i < 10:
            test20.append({"pid": r["pid"], "idea": t, "paper": _paper(by.get(r["id"], r)), "answer": "same"})
        else:
            test20.append({"pid": r["pid"], "idea": t, "paper": _paper(nearest_other(t, r["id"])), "answer": "not same"})
    change_src = [{"pid": r["pid"], "paper": _paper(by.get(r["id"], r)), "part": PART_ORDER[i % 4]}
                  for i, r in enumerate(order[:25])]
    PAIRS.write_text(json.dumps({"same": same, "other": other, "test20": test20, "change_src": change_src},
                                ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[prepare] same {len(same)}, other {len(other)}, test20 {len(test20)}, change sources {len(change_src)}")


CHANGE_SYSTEM = "You write research ideas that change exactly one part of a published study."


def write_changes(client: Any) -> None:
    d = json.loads(PAIRS.read_text(encoding="utf-8"))
    label = dict(judge.PARTS)
    out = []
    for c in d["change_src"]:
        t = c["paper"]["title"]
        resp = client.call(system=CHANGE_SYSTEM, max_tokens=200, temperature=0.4, json_mode=True,
                           user=f"Published title:\n{t}\n\nCopy from the title the words that name {label[c['part']]}, "
                                f"and replace them with something else that makes a new study. Change nothing else.\n"
                                'Return JSON only: {"old_part": "<words copied exactly from the title>", '
                                '"new_part": "<the words that replace them>"}')
        m = re.search(r"\{.*\}", getattr(resp, "text", "") or "", re.S)
        try:
            obj = json.loads(m.group(0)) if m else {}
        except ValueError:
            obj = {}
        old, new = str(obj.get("old_part") or ""), str(obj.get("new_part") or "")
        if old and new and old in t:
            cut = text.cut_change(old, new)
            out.append(dict(c, idea=t.replace(old, new, 1), old_part=old, new_part=new, left=cut["left"],
                            came=cut["came"], accepted=[c["part"]]))
    d["change"] = out
    PAIRS.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[changes] {len(out)} of {len(d['change_src'])} usable")


def test20(ask) -> Dict[str, Any]:
    d = json.loads(PAIRS.read_text(encoding="utf-8"))
    res: Dict[str, Any] = {}
    # question 1 (B5) and the catch-memory question (B6), both orders
    for kind in ("q1", "memory"):
        right = {"idea first": 0, "paper first": 0}
        disagree = 0
        for p in d["test20"]:
            ans = {}
            for order, pf in (("idea first", False), ("paper first", True)):
                if kind == "q1":
                    a = judge.q1(p["idea"], p["paper"], ask, True, paper_first=pf)
                    got = "same" if a == "same" else "not same"
                else:
                    body = (f"Paper title: {p['paper']['title']}\nPaper abstract: {p['paper']['abstract']}\n\nTitle: {p['idea']}"
                            if pf else f"Title: {p['idea']}\n\nPaper title: {p['paper']['title']}\nPaper abstract: {p['paper']['abstract']}")
                    a = choice(ask(memory.SYSTEM, body + "\n\nIs this title the same study as the paper? Answer YES or NO."),
                               ["YES", "NO"])
                    got = "same" if a == "YES" else "not same"
                ans[order] = got
                right[order] += int(got == p["answer"])
            disagree += int(ans["idea first"] != ans["paper first"])
        res[kind] = {"right": right, "n": len(d["test20"]), "orders_disagree": disagree,
                     "ask_both_orders_in_loop": disagree > 2}
    return res


def ruler(ask, with_abstract: bool) -> Dict[str, Any]:
    d = json.loads(PAIRS.read_text(encoding="utf-8"))
    marks = {}
    mfile = DATA / "ruler_other_marks.json"
    if mfile.exists():
        marks = json.loads(mfile.read_text(encoding="utf-8"))
    rows = []

    def run(kind: str, p: Dict[str, Any]) -> str:
        v = judge.compare(p["idea"], p["paper"], ask, with_abstract=with_abstract)
        rows.append({"kind": kind, "pid": p["pid"], "outcome": v.outcome, "q1": v.q1, "parts": v.parts})
        return v.outcome
    same = [run("same", p) for p in d["same"]]
    change = [run("change", p) for p in d.get("change", [])]
    other = [(run("other", p), marks.get(p["pid"], "clear")) for p in d["other"]]
    named = []
    for p in d.get("change", []):
        part, _ = judge.grade(p["left"], p["came"], ask)
        named.append(part in p["accepted"])
    count = lambda xs, o: sum(1 for x in xs if x == o)
    clear = [o for o, m in other if m == "clear"]
    unclear = [o for o, m in other if m != "clear"]
    return {
        "with_abstract": with_abstract,
        "same": {"n": len(same), "taken": count(same, "taken"), "cannot tell": count(same, "cannot tell"),
                 "not the same": len(same) - count(same, "taken") - count(same, "cannot tell")},
        "change": {"n": len(change), "taken": count(change, "taken"), "close": count(change, "close"),
                   "cannot tell": count(change, "cannot tell"), "part named right": sum(named)},
        "other_clear": {"n": len(clear), "taken": count(clear, "taken"), "cannot tell": count(clear, "cannot tell")},
        "other_unclear": {"n": len(unclear), "taken": count(unclear, "taken"), "cannot tell": count(unclear, "cannot tell")},
        "line": f"the judge kept {count(same, 'taken')} of {len(same)} reworded papers",
        "rows": rows,
    }


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["prepare", "changes", "run"])
    ap.add_argument("--cap", type=float, default=7.0)
    a = ap.parse_args(argv)
    if a.stage == "prepare":
        prepare()
        return 0
    from claude_provider import get_claude_client
    base = get_claude_client()
    if base is None or not getattr(base, "is_configured", False):
        print("No model configured.", file=sys.stderr)
        return 2
    client = CappedClient(base, a.cap)
    try:
        if a.stage == "changes":
            write_changes(client)
        else:
            ask = from_client(client, max_tokens=300)
            res = {"test20": test20(ask), "ruler_titles": ruler(ask, False), "ruler_abstracts": ruler(ask, True)}
            OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
            summary = {k: ({kk: vv for kk, vv in v.items() if kk != "rows"} if isinstance(v, dict) else v)
                       for k, v in res.items()}
            print(json.dumps(summary, indent=1))
    except RuntimeError as e:
        print(f"[ruler] {e}", file=sys.stderr)
    print(f"[ruler] {a.stage}: spent about ${client.spent:.2f}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
