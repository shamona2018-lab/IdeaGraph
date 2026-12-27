"""benchmarks/experiments.py — experiments A (mixed models) and B (learning swarm).

The rules were written before any run, in benchmarks/experiments_plan.md.

Free steps (cloud container, local llama.cpp server):
  cands --model qwen --base-url http://127.0.0.1:8080/v1     -> exp/cands_qwen.json
  cands --model jais --base-url http://127.0.0.1:8081/v1     -> exp/cands_jais.json
  ar-open --model jais|qwen ...                              -> exp/ar_<model>.json

Paid steps (MOHAMMAD's PC, his key; total stop at $14, his cap is $15):
  a0      Claude alone, the app's prompt                      -> exp/a0.json
  a1      Qwen + Jais drafts, Claude judges and writes        -> exp/a1.json
  ar      Claude's Arabic titles for the 3 Arabic topics      -> exp/ar_claude.json
  b       learning swarm, 6 cycles x 5 topics                 -> exp/b.json
  all     a0, a1, ar, b in that order

Each paid step writes the cost, the tokens and the seconds per gap next to its titles,
and adds its spend to exp/spend.json. The script stops before a call once the
spend reaches CAP_USD.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from typing import Any, Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

EXP = os.path.join(ROOT, "benchmarks", "exp")
CAP_USD = 14.0
CLAUDE_MODEL = "claude-sonnet-4-6"
CRITIC_MODEL = "claude-haiku-4-5"
B_TOPICS = [1, 2, 3, 5, 8]          # 0-based: green roofs, remote work, perovskite, groundwater, carbon pricing
B_CYCLES = 6
# Free variant only: the first gap of each topic (a 4-core CPU needs about 160 s per gap per cycle).
B_GAPS_PER_TOPIC = int(os.environ.get("IDEAGRAPH_B_GAPS_PER_TOPIC", "0") or 0)
AR_TOPICS = {                        # 0-based topic index -> the topic as an Arabic user types it
    2: "العمل عن بعد ورفاهية الموظفين",
    5: "تملح المياه الجوفية في الخزانات الساحلية",
    7: "إعادة إعمار المساكن بعد الحرب",
}
STANCES = [
    "Borrow a method or tool from a different field and apply it here.",
    "Move the question to a population, region or setting the listed papers did not study.",
    "Test a risky or contrary hypothesis that the listed papers take for granted.",
]


# ── io ───────────────────────────────────────────────────────────────────────

def _read(name: str) -> Any:
    with open(os.path.join(EXP, name), encoding="utf-8") as f:
        return json.load(f)


def _write(name: str, obj: Any) -> None:
    os.makedirs(EXP, exist_ok=True)
    with open(os.path.join(EXP, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)


def _gaps() -> List[Dict[str, Any]]:
    return _read("gaps_r2.json")


def _gap_obj(g: Dict[str, Any]) -> Dict[str, Any]:
    return {"statement": g["statement"], "sources": g["sources"]}


def _all_gaps(topics: Optional[List[int]] = None):
    for t in _gaps():
        if topics is not None and t["topic_index"] not in topics:
            continue
        for g in t["gaps"]:
            yield t, g


# ── clients and spend ────────────────────────────────────────────────────────

def _key() -> str:
    k = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if k:
        return k
    env = os.environ.get("IDEAGRAPH_ENV_FILE") or os.path.join(ROOT, ".env")
    if os.path.exists(env):
        for line in open(env, encoding="utf-8", errors="ignore"):
            m = re.match(r"\s*ANTHROPIC_API_KEY\s*=\s*['\"]?([^'\"\s]+)", line)
            if m:
                return m.group(1)
    return ""


LOCAL_LEADER: Dict[str, str] = {}      # free variant: {"model": ..., "base_url": ...}, set by --local


def _claude(model: str = CLAUDE_MODEL) -> Any:
    if LOCAL_LEADER:
        return _local(LOCAL_LEADER["model"], LOCAL_LEADER["base_url"])
    from claude_provider import ClaudeClient
    key = _key()
    if not key:
        raise SystemExit("No ANTHROPIC_API_KEY in the environment or .env")
    # The key is his own Console key: always the direct API, never a proxy.
    return ClaudeClient(api_key=key, model=model, base_url="https://api.anthropic.com", call_budget=5000)


def _local(model: str, base_url: str) -> Any:
    from claude_provider import OpenAICompatClient
    return OpenAICompatClient(api_key="local", model=model, base_url=base_url, provider_name="local",
                              call_budget=100_000)


class Spend:
    """Total spend across steps, kept in exp/spend.json, with a hard stop."""

    def __init__(self) -> None:
        p = os.path.join(EXP, "spend.json")
        self.d = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {"total_usd": 0.0, "steps": {}}

    def add(self, step: str, usd: float) -> None:
        self.d["total_usd"] = round(self.d["total_usd"] + usd, 6)
        self.d["steps"][step] = round(self.d["steps"].get(step, 0.0) + usd, 6)
        _write("spend.json", self.d)

    def ok(self) -> bool:
        return self.d["total_usd"] < CAP_USD


def _call(client: Any, spend: Spend, step: str, **kw: Any) -> str:
    if not spend.ok():
        raise SystemExit(f"Spend cap reached: ${spend.d['total_usd']:.2f} of ${CAP_USD}")
    before = client.usage_totals["cost_usd"] if hasattr(client, "usage_totals") else 0.0
    resp = client.call(**kw)
    if hasattr(client, "usage_totals"):
        spend.add(step, client.usage_totals["cost_usd"] - before)
    return (getattr(resp, "text", "") or "") if getattr(resp, "success", False) else ""


def _usage(client: Any) -> Dict[str, Any]:
    u = dict(getattr(client, "usage_totals", {}) or {})
    u["cost_usd"] = round(u.get("cost_usd", 0.0), 5)
    return u


# ── free: open-model drafts ──────────────────────────────────────────────────

def cmd_cands(a: argparse.Namespace) -> None:
    import gap_flow
    client = _local(a.model, a.base_url)
    out, secs = {}, {}
    for t, g in _all_gaps():
        t0 = time.time()
        out[g["id"]] = gap_flow.model_titles(_gap_obj(g), t["topic"], client, a.n)
        secs[g["id"]] = round(time.time() - t0, 1)
        print(g["id"], out[g["id"]], flush=True)
    _write(f"cands_{a.model}.json", {"titles": out, "seconds": secs, "model": a.model, "n": a.n})


def cmd_ar_open(a: argparse.Namespace) -> None:
    import gap_flow
    client = _local(a.model, a.base_url)
    _ar(client, f"ar_{a.model}.json", a.model, None)


def _ar(client: Any, name: str, model: str, spend: Optional[Spend]) -> None:
    import gap_flow
    out, secs = {}, {}
    for t, g in _all_gaps(list(AR_TOPICS)):
        topic_ar = AR_TOPICS[t["topic_index"]]
        t0 = time.time()
        if spend is not None and not spend.ok():
            raise SystemExit("Spend cap reached")
        before = client.usage_totals["cost_usd"] if spend is not None else 0.0
        pairs = gap_flow.model_titles_translated(_gap_obj(g), topic_ar, client, 2, "Arabic")
        if spend is not None:
            spend.add("ar", client.usage_totals["cost_usd"] - before)
        out[g["id"]] = [{"en": e, "ar": r} for e, r in pairs]
        secs[g["id"]] = round(time.time() - t0, 1)
        print(g["id"], out[g["id"]], flush=True)
    _write(name, {"titles": out, "seconds": secs, "model": model, "topics_ar": AR_TOPICS,
                  "usage": _usage(client) if spend is not None else {}})


# ── paid: A0, A1, Arabic ─────────────────────────────────────────────────────

def cmd_a0(a: argparse.Namespace) -> None:
    import gap_flow
    client, spend = _claude(), Spend()
    out, secs = {}, {}
    for t, g in _all_gaps():
        if not spend.ok():
            raise SystemExit("Spend cap reached")
        before = client.usage_totals["cost_usd"]
        t0 = time.time()
        out[g["id"]] = gap_flow.model_titles(_gap_obj(g), t["topic"], client, 2)
        secs[g["id"]] = round(time.time() - t0, 1)
        spend.add("a0", client.usage_totals["cost_usd"] - before)
        print(g["id"], out[g["id"]], flush=True)
    _write("a0.json", {"titles": out, "seconds": secs, "model": CLAUDE_MODEL, "usage": _usage(client)})


_A1_SYSTEM_EXTRA = (
    " You are also the judge. Two smaller models wrote draft titles below. Judge them against the gap: drop "
    "drafts that are off topic, that invent datasets or standards, or that repeat a listed paper. Then write "
    "the final titles: keep, merge or rewrite the best drafts, or write better ones. Reply with JSON only: "
    "{\"titles\": [...]}."
)


def cmd_a1(a: argparse.Namespace) -> None:
    import gap_flow
    client, spend = _claude(), Spend()
    drafts = {m: _read(f"cands_{m}.json")["titles"] for m in ("qwen", "jais")}
    out, secs = {}, {}
    for t, g in _all_gaps():
        ds = [d for m in ("qwen", "jais") for d in drafts[m].get(g["id"], [])]
        user = gap_flow._title_prompt(_gap_obj(g), t["topic"], 2) + "\n\nDraft titles from two smaller models:\n" \
            + "\n".join(f"- {d}" for d in ds or ["(none)"])
        t0 = time.time()
        text = _call(client, spend, "a1", system=gap_flow._TITLE_SYSTEM + _A1_SYSTEM_EXTRA, user=user,
                     max_tokens=500, temperature=0.7, json_mode=True)
        out[g["id"]] = gap_flow._parse_titles(text)[:2]
        secs[g["id"]] = round(time.time() - t0, 1)
        print(g["id"], out[g["id"]], flush=True)
    _write("a1.json", {"titles": out, "seconds": secs, "model": CLAUDE_MODEL, "drafts_from": ["qwen", "jais"],
                       "usage": _usage(client)})


def cmd_ar(a: argparse.Namespace) -> None:
    client, spend = _claude(), Spend()
    _ar(client, "ar_claude.json", CLAUDE_MODEL, spend)


# ── paid: B, learning swarm ──────────────────────────────────────────────────

_WRITER_SYSTEM = (
    "You are one writer in a small team that proposes research titles for a student. Your stance: {stance} "
    "Each title must address the stated gap, stay on the topic, and name the problem, the method and the data "
    "or setting. Never invent dataset names or standard numbers. At most 22 words each. Reply with JSON only: "
    "{{\"titles\": [\"...\", \"...\"]}}."
)
_CRITIC_SYSTEM = (
    "You grade research titles strictly. For each numbered title give: problem, method, data (a concrete "
    "dataset, population, site, sample, instrument or setting; vague words do not count), on_topic, "
    "fills_gap, and close_paper (true if one of the listed existing papers already asks the same question). "
    "All true/false. Reply with JSON only: {\"grades\": [{\"i\": 1, \"problem\": true, ...}, ...]}."
)
_MEMORY_SYSTEM = (
    "You are a writer in a team proposing research titles. Below are your stance, your current lessons, and "
    "how a strict critic graded your last titles. Rewrite your lessons: at most 6 short, concrete rules that "
    "will make your next titles score higher (specific, on topic, not already studied). Also give one lesson "
    "worth sharing with the team. Reply with JSON only: {\"lessons\": [...], \"share\": \"...\"}."
)


def _title_value(gr: Dict[str, Any]) -> float:
    if not (gr.get("on_topic") and gr.get("fills_gap")):
        return 0.0
    prec = (bool(gr.get("problem")) + bool(gr.get("method")) + bool(gr.get("data"))) / 3
    return 0.45 * prec + 0.55 * (0.0 if gr.get("close_paper") else 1.0)


def _json(text: str) -> Dict[str, Any]:
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        return json.loads(m.group(0)) if m else {}
    except ValueError:
        return {}


def cmd_b(a: argparse.Namespace) -> None:
    import gap_flow
    from benchmarks import field_score as fs
    writer, critic, spend = _claude(), _claude(CRITIC_MODEL), Spend()
    memories: List[List[str]] = [[] for _ in STANCES]
    shared: List[str] = []
    board: Dict[str, List[Dict[str, Any]]] = {}       # gap id -> best titles so far (title, value)
    hits_cache: Dict[str, List[str]] = {}
    history = []
    t_start = time.time()
    for cycle in range(1, B_CYCLES + 1):
        per_writer: List[List[Dict[str, Any]]] = [[] for _ in STANCES]
        for t, g in _all_gaps(B_TOPICS):
            limit = B_GAPS_PER_TOPIC or (1 if LOCAL_LEADER else 0)
            if limit and int(g["id"].split("-")[1]) > limit:
                continue
            gid = g["id"]
            cands: List[Dict[str, Any]] = []
            for w, stance in enumerate(STANCES):
                user = (gap_flow._title_prompt(_gap_obj(g), t["topic"], 2)
                        + "\n\nYour lessons so far:\n" + "\n".join(f"- {x}" for x in memories[w] or ["(none yet)"])
                        + "\n\nTeam lessons:\n" + "\n".join(f"- {x}" for x in shared or ["(none yet)"])
                        + "\n\nBest titles on the team board for this gap (beat them, do not copy them):\n"
                        + "\n".join(f"- {b['title']}" for b in board.get(gid, [])) )
                text = _call(writer, spend, "b", system=_WRITER_SYSTEM.format(stance=stance), user=user,
                             max_tokens=400, temperature=0.9, json_mode=True)
                for ti in gap_flow._parse_titles(text)[:2]:
                    cands.append({"title": ti, "writer": w})
            for c in cands:
                if c["title"] not in hits_cache:
                    hits_cache[c["title"]] = [h["title"] for h in fs._search_title(c["title"])[:5]]
            listing = "\n".join(
                f"{i + 1}. {c['title']}\n   existing papers: " + " | ".join(hits_cache[c["title"]] or ["(none found)"])
                for i, c in enumerate(cands))
            text = _call(critic, spend, "b", system=_CRITIC_SYSTEM,
                         user=f"Topic: {t['topic']}\nGap: {g['statement']}\n\nTitles:\n{listing}",
                         max_tokens=1500, temperature=0.0, json_mode=True)
            grades = {int(x.get("i", 0)): x for x in _json(text).get("grades") or [] if isinstance(x, dict)}
            for i, c in enumerate(cands):
                c["grade"] = grades.get(i + 1, {})
                c["value"] = round(_title_value(c["grade"]), 3)
                per_writer[c["writer"]].append({"gap": g["statement"][:200], **c})
            pool = board.get(gid, []) + cands
            board[gid] = sorted(pool, key=lambda c: -c["value"])[:2]
        # each writer rewrites its private memory from its own grades
        new_shared = []
        for w, stance in enumerate(STANCES):
            mine = "\n".join(f"- {c['title']} -> value {c['value']}, grade {json.dumps(c['grade'])}"
                             for c in per_writer[w][:40])
            text = _call(writer, spend, "b", system=_MEMORY_SYSTEM,
                         user=f"Stance: {stance}\nCurrent lessons:\n" + "\n".join(memories[w] or ["(none)"])
                              + f"\n\nYour graded titles this cycle:\n{mine}",
                         max_tokens=500, temperature=0.3, json_mode=True)
            obj = _json(text)
            memories[w] = [str(x)[:200] for x in obj.get("lessons") or memories[w]][:6]
            if obj.get("share"):
                new_shared.append(str(obj["share"])[:200])
        shared = (new_shared + shared)[:6]
        vals = [b["value"] for bs in board.values() for b in bs]
        snap = {"cycle": cycle, "board_mean_value": round(sum(vals) / max(1, len(vals)), 4),
                "board": {k: [b["title"] for b in v] for k, v in board.items()},
                "new_titles_mean_value": round(sum(c["value"] for pw in per_writer for c in pw)
                                               / max(1, sum(len(pw) for pw in per_writer)), 4),
                "spend_usd": round(spend.d["steps"].get("b", 0.0), 4),
                "seconds": round(time.time() - t_start, 1)}
        history.append(snap)
        print(f"cycle {cycle}: board {snap['board_mean_value']}, new {snap['new_titles_mean_value']}, "
              f"${snap['spend_usd']}", flush=True)
        _write("b.json", {"cycles": history, "memories": memories, "shared": shared,
                          "writer_usage": _usage(writer), "critic_usage": _usage(critic)})


def cmd_all(a: argparse.Namespace) -> None:
    for f in (cmd_a0, cmd_a1, cmd_ar, cmd_b):
        f(a)
    print("spend", json.dumps(Spend().d), flush=True)


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn in (("cands", cmd_cands), ("ar-open", cmd_ar_open), ("a0", cmd_a0), ("a1", cmd_a1),
                     ("ar", cmd_ar), ("b", cmd_b), ("all", cmd_all)):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        s.add_argument("--model", default="qwen")
        s.add_argument("--base-url", default="http://127.0.0.1:8080/v1")
        s.add_argument("--n", type=int, default=4)
        s.add_argument("--local", action="store_true",
                       help="free variant: --model/--base-url lead in place of Claude; files get a _free suffix")
    a = p.parse_args(argv)
    if a.local:
        LOCAL_LEADER.update(model=a.model, base_url=a.base_url)
        global _write
        _plain_write = _write

        def _write(name: str, obj: Any) -> None:  # noqa: F811
            keep = name.startswith(("cands_", "ar_jais", "ar_qwen"))
            _plain_write(name if keep else name.replace(".json", "_free.json"), obj)
    a.fn(a)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
