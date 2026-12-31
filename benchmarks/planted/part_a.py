"""Part A: measure today's check-and-rewrite loop on the planted set (changes nothing in the app).

  python -m benchmarks.planted.part_a run  --cap 12     # paid: Sonnet 4.6 (app model) + strongest model marks
  python -m benchmarks.planted.part_a report            # free: counts + 30 random rows to check

Today's loop, as novelty_swarm runs it for an idea (round ten):
  idea_cards.search_idea (3 queries, LiteratureTool)  ->  idea_cards.check_novelty
  -> if Known/Adjacent: idea_cards.sharpen_idea -> search_idea + check_novelty again
  -> the rewrite replaces the idea when idea_cards.sharpen_gain says it moved away.
The swarm also drops a rewrite whose judge score falls by more than 0.05; that
score needs the swarm's judge and is not run here, so this loop can only be
as strict as the app or looser on that one point.

A planted title enters as an idea with only a title (planted papers have no
hypothesis or mechanism). "Passes as new" = the final label is New.
Each passed title is then marked by the strongest model: "same study, only
reworded" or "really changed", against the published title.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
OUT = DATA / "part_a.jsonl"
KINDS = ("published", "close", "everyday")
STRONG = "claude-fable-5-1"


class CappedClient:
    """Wraps the app client; refuses calls once the spend reaches the cap."""

    def __init__(self, client: Any, cap_usd: float):
        self.client, self.cap, self.spent = client, float(cap_usd), 0.0
        self.is_configured = getattr(client, "is_configured", True)

    def call(self, **kw: Any) -> Any:
        if self.spent >= self.cap:
            raise RuntimeError(f"spend cap ${self.cap} reached")
        resp = self.client.call(**kw)
        self.spent += float(getattr(resp, "cost_usd", 0.0) or 0.0)
        return resp


def today_loop(title: str, topic: str, tool: Any, client: Any) -> Dict[str, Any]:
    import idea_cards
    idea = {"title": title}
    papers, status = idea_cards.search_idea(tool, idea, 3, limit=5, agent="part-a")
    lab = idea_cards.check_novelty(idea, papers, status, client, topic)
    row: Dict[str, Any] = {"first_label": idea_cards.label_key(lab), "first_closest":
                           [p.get("title") for p in papers[:3]], "sharpened": False}
    final_idea, final_lab = idea, lab
    if idea_cards.label_key(lab) in ("known", "adjacent"):
        new = idea_cards.sharpen_idea(idea, lab, papers, topic, client)
        if new:
            p2, s2 = idea_cards.search_idea(tool, new, 3, limit=5, agent="part-a-sharpen")
            lab2 = idea_cards.check_novelty(new, p2, s2, client, topic)
            row["rewrite"] = new.get("title")
            row["rewrite_label"] = idea_cards.label_key(lab2)
            if idea_cards.sharpen_gain(lab, lab2):
                final_idea, final_lab, row["sharpened"] = new, lab2, True
    row["final_title"] = final_idea.get("title")
    row["final_label"] = idea_cards.label_key(final_lab)
    row["passed_as_new"] = row["final_label"] == "new"
    return row


MARK_SYSTEM = "You compare a published research title with another title. Answer with one label only."


def mark_prompt(published: str, other: str) -> str:
    return ("Published title:\n" + published + "\n\nOther title:\n" + other + "\n\n"
            "Is the other title the same study, only reworded (same thing studied, method, place, group, "
            "material or data set, and outcome), or is the study really changed?\n"
            "Answer exactly one of: SAME STUDY, REALLY CHANGED")


def mark(published: str, other: str, client: Any) -> str:
    resp = client.call(system=MARK_SYSTEM, user=mark_prompt(published, other), max_tokens=20,
                       temperature=0.0, model_override=STRONG)
    t = (getattr(resp, "text", "") or "").upper()
    if "SAME" in t and "CHANGED" not in t:
        return "same study, only reworded"
    if "CHANGED" in t:
        return "really changed"
    return "no answer"


def run(cap: float) -> int:
    import literature
    from claude_provider import get_claude_client
    base = get_claude_client()
    if base is None or not getattr(base, "is_configured", False):
        print("No model configured.", file=sys.stderr)
        return 2
    client = CappedClient(base, cap)
    tool = literature.LiteratureTool(client, web_budget=0)
    rows = [json.loads(x) for x in (DATA / "planted_set.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    done = {(r["pid"], r["kind"]) for r in _load(OUT)}
    with OUT.open("a", encoding="utf-8") as f:
        for r in rows:
            for kind in KINDS:
                if (r["pid"], kind) in done:
                    continue
                title = r["title"] if kind == "published" else r[kind]
                try:
                    res = today_loop(title, r["topic"], tool, client)
                    if res["passed_as_new"]:
                        res["mark"] = mark(r["title"], res["final_title"], client)
                except RuntimeError as e:
                    print(f"[part_a] {e}; stopping. Spent about ${client.spent:.2f}", file=sys.stderr)
                    return 1
                res.update(pid=r["pid"], kind=kind, half=r["half"], topic=r["topic"],
                           published=r["title"], entered=title)
                f.write(json.dumps(res, ensure_ascii=False) + "\n")
                f.flush()
    print(f"[part_a] done. Spent about ${client.spent:.2f}", file=sys.stderr)
    return 0


def _load(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def report(rows: List[Dict[str, Any]], n_show: int = 30, seed: int = 7) -> str:
    lines = ["kind | titles | passed as new | of which marked same study | sharpened before passing"]
    for k in KINDS:
        rs = [r for r in rows if r["kind"] == k]
        ps = [r for r in rs if r["passed_as_new"]]
        lines.append(f"{k} | {len(rs)} | {len(ps)} | {sum(r.get('mark') == 'same study, only reworded' for r in ps)}"
                     f" | {sum(r['sharpened'] for r in ps)}")
    papers = {r["pid"] for r in rows}
    any_new = {r["pid"] for r in rows if r["passed_as_new"]}
    lines.append(f"planted papers with at least one title passed as new: {len(any_new)} of {len(papers)}")
    # The 30 rows shown come from the OPEN half only: sealed rows are never read while the check is built.
    passed = [r for r in rows if r["passed_as_new"] and r.get("half") == "open"]
    show = random.Random(seed).sample(passed, min(n_show, len(passed)))
    lines.append("")
    lines.append("30 random passed rows, open half only (sealed rows are counted above but not shown):")
    lines.append("row | kind | published title | title that passed | strongest model's mark")
    for i, r in enumerate(show, 1):
        lines.append(f"{i} | {r['kind']} | {r['published']} | {r['final_title']} | {r.get('mark', '')}")
    return "\n".join(lines)


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["run", "report"])
    ap.add_argument("--cap", type=float, default=12.0)
    a = ap.parse_args(argv)
    if a.stage == "run":
        return run(a.cap)
    print(report(_load(OUT)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
