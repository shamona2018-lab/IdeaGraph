"""
benchmarks/persona_run.py — scripted 5-persona first-time-user run.

Each persona opens the real app (app.py through Streamlit's AppTest, a
throwaway database, the stand-in model), types its own topic into the
first box it sees, presses the first button, and the script records what
a first-time user would meet: how many boxes and buttons compete for
attention, whether ideas arrive, whether each one says why it is new in one
line, whether it can be shared or exported in one click, how much jargon is
on screen, and whether the persona's language and level are served.

This is a scripted check, not a study with people: it measures the things
the plan promises (one box, plain language, one-click share, Arabic, guided
vs power mode) the same way before and after each change. The stand-in
model writes placeholder text, so idea quality is not judged here.

Usage
  python -m benchmarks.persona_run [--out FILE.md] [--json FILE.json]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from benchmarks.engine_baseline import is_one_line, why_text  # noqa: E402

APP = os.path.join(ROOT, "app.py")

# Words a student or founder should not have to decode on the first screen.
JARGON = ("composite", "MMR", "prior art", "prior-art", "QD", "MAP-Elites", "Elo", "rigor",
          "provenance", "falsification", "ablation", "heuristic", "LLM", "token", "preset",
          "cross-breed", "strategist", "Pareto", "TRIZ")
ARABIC = re.compile(r"[؀-ۿ]")


@dataclass
class Persona:
    key: str
    who: str
    topic: str
    lang: str
    needs: Tuple[str, ...]          # checks this persona cannot do without


PERSONAS: Tuple[Persona, ...] = (
    Persona("phd", "PhD student, machine learning", "few-shot learning for medical NLP", "en",
            ("ideas_shown", "why_new_shown", "sources_on_card", "method_routes", "export_one_click")),
    Persona("prof", "Professor planning a grant", "graph neural networks for drug repurposing", "en",
            ("ideas_shown", "sources_on_card", "method_routes", "export_one_click", "power_mode")),
    Persona("founder", "Startup founder, non-technical", "subscription app that cuts home energy bills", "en",
            ("one_topic_box", "ideas_shown", "why_new_one_line", "low_jargon", "share_each_idea")),
    Persona("pm", "Product manager in a small team", "reduce churn in a meal-kit delivery app", "en",
            ("one_topic_box", "ideas_shown", "share_each_idea", "export_one_click", "guided_mode")),
    Persona("ar_student", "Arabic-speaking university student", "إعادة تدوير البطاريات في المدن الصغيرة", "ar",
            ("one_topic_box", "ideas_shown", "arabic_ui", "low_jargon", "guided_mode")),
)


def _visible_text(at) -> str:
    """Markdown the user reads: skip raw HTML/meta blocks injected for SEO and CSS."""
    parts = []
    for m in at.markdown:
        v = str(m.value)
        if v.lstrip().startswith("<style") or v.lstrip().startswith("<meta") or "<!--" in v[:200]:
            continue
        parts.append(re.sub(r"<[^>]+>", " ", v))
    parts += [str(c.value) for c in at.caption]
    return "\n".join(parts)


IDEA_FIELDS = ("title", "motivation", "method", "hypothesis", "resources", "expected_outcome",
               "risk_assessment", "falsification_criterion", "baseline_to_beat", "impact_claim")


def _strip_idea_text(text: str, ideas: List[Dict[str, Any]]) -> str:
    """Drop the model's own idea prose so jargon counts measure the app's
    wording, not what the (stand-in) model happened to write."""
    for i in ideas:
        for f in IDEA_FIELDS:
            v = str(i.get(f) or "").strip()
            if len(v) > 8:
                text = text.replace(v, " ")
                text = text.replace(v[:120], " ")
    # Paper titles in links are the papers' own words, not the app's.
    text = re.sub(r"\[([^\]]*)\]\(https?://[^)]*\)", " ", text)
    return re.sub(r"\[stub\][^\n]*", " ", text)


def jargon_hits(text: str) -> Dict[str, int]:
    out = {}
    for w in JARGON:
        n = len(re.findall(r"(?<![A-Za-z])" + re.escape(w) + r"(?![A-Za-z])", text, re.I))
        if n:
            out[w] = n
    return out


_LATIN_WORD = re.compile(r"(?<![A-Za-z])[A-Za-z]{2,}(?![A-Za-z])")


def english_lines(text: str, labels: List[str] = ()) -> List[str]:
    """Lines an Arabic reader would meet in English: four or more English
    words and no Arabic letter. Idea prose and paper titles are stripped
    before this is called, so what is left is the app's own wording."""
    out: List[str] = []
    for line in list(re.split(r"[\n]+", text)) + list(labels):
        line = re.sub(r"`[^`]*`|https?://\S+|\.env|API|[A-Z]{2,}", " ", line).strip()
        if not line or ARABIC.search(line):
            continue
        if len(_LATIN_WORD.findall(line)) >= 4:
            out.append(re.sub(r"\s+", " ", line)[:120])
    return out


def _labels(at) -> List[str]:
    labels = []
    for kind in ("button", "selectbox", "radio", "toggle", "checkbox", "text_input", "text_area",
                 "download_button", "segmented_control", "pills"):
        try:
            labels += [str(w.label) for w in at.get(kind)]
            if kind in ("radio", "selectbox"):     # the choices are on screen too
                for w in at.get(kind):
                    labels += [str(o) for o in (getattr(w, "options", None) or [])]
        except Exception:
            pass
    return labels


def _setup_db() -> int:
    import db as _db
    d = tempfile.mkdtemp(prefix="persona_db_")
    _db._DB_DIR = d
    _db._DB_PATH = os.path.join(d, "ui.db")
    if hasattr(_db._conn_local, "wrapped"):
        del _db._conn_local.wrapped
    _db.init_db()
    return _db.register_user(f"persona_{int(time.time() * 1000) % 10**8}", "a-long-test-password")


def _force_demo() -> None:
    """No provider configured, so the first-run card offers the stand-in model."""
    import novelty_swarm
    novelty_swarm._resolve_client = lambda c: None if c is novelty_swarm._AUTOLOAD else c


def run_persona(p: Persona, pick_lang: bool = False) -> Dict[str, Any]:
    """Run one persona; module state it patches (database path, provider
    lookup) is restored afterwards so callers such as tests are unaffected.
    pick_lang=True switches the app to the persona's language first (the
    scored run leaves it on English, as earlier rounds measured it)."""
    import db as _db
    import novelty_swarm
    saved = (_db._DB_DIR, _db._DB_PATH, novelty_swarm._resolve_client)
    try:
        return _run_persona(p, pick_lang)
    finally:
        _db._DB_DIR, _db._DB_PATH, novelty_swarm._resolve_client = saved
        if hasattr(_db._conn_local, "wrapped"):
            del _db._conn_local.wrapped


def _run_persona(p: Persona, pick_lang: bool = False) -> Dict[str, Any]:
    from streamlit.testing.v1 import AppTest
    _force_demo()
    uid = _setup_db()
    at = AppTest.from_file(APP, default_timeout=240)
    at.session_state["logged_in"] = True
    at.session_state["user_id"] = uid
    at.session_state["username"] = "persona"
    if pick_lang and p.lang != "en":
        # The persona picks its language first, as a newcomer would.
        from i18n import LANG_KEY
        at.session_state[LANG_KEY] = p.lang
    at.run()
    first_errors = [str(e.value) for e in at.exception]
    topic_boxes = [w for w in list(at.text_input) + list(at.text_area)
                   if re.search(r"topic", str(w.label), re.I)]
    first_buttons = len(at.button)
    first_labels = _labels(at)
    first_text = _visible_text(at)

    # The persona uses the first topic box and the first button, like a newcomer.
    actions = 0
    t0 = time.time()
    try:
        at.text_input(key="_ob_topic").input(p.topic)
        actions += 1
        at.button(key="_ob_go_btn").click().run()
        actions += 1
    except Exception as exc:  # the card is missing: record it, keep going
        first_errors.append(f"first-run card not usable: {exc}")
    wall = round(time.time() - t0, 2)
    errors = first_errors + [str(e.value) for e in at.exception]

    res = at.session_state["_swarm_result"] if "_swarm_result" in at.session_state else {}
    cands = list((res or {}).get("candidates") or [])
    ideas = [c.get("idea") or {} for c in cands]
    for c, i in zip(cands, ideas):
        if c.get("why_novel") and not why_text(i):
            i["why_novel"] = c["why_novel"]
    text = _strip_idea_text(_visible_text(at), ideas)
    labels = _labels(at)
    n_ideas = sum(1 for b in at.button if str(b.key or "").startswith("_swarm_up_"))
    share_buttons = sum(1 for lab in labels if re.search(r"share", lab, re.I))
    downloads = [str(w.label) for w in at.get("download_button")]
    jh = jargon_hits(text)
    all_labels = " ".join(first_labels + labels)

    checks = {
        "one_topic_box": len(topic_boxes) == 1,
        "ideas_shown": n_ideas >= 3,
        "why_new_shown": n_ideas > 0 and text.count("Why this is new") >= n_ideas,
        "why_new_one_line": bool(ideas) and all(is_one_line(why_text(i)) for i in ideas),
        # A checked label (not Unchecked) with the paper it was checked against.
        "sources_on_card": bool(re.search(r"(Known|Adjacent|New)\b", text)) and "Closest paper" in text,
        "method_routes": any(len(i.get("method_routes") or []) >= 3 for i in ideas),
        "share_each_idea": n_ideas > 0 and share_buttons >= n_ideas,
        "export_one_click": bool(downloads),
        "low_jargon": sum(jh.values()) <= 3,
        "arabic_ui": bool(ARABIC.search(" ".join(first_labels)))
                     or any(re.match(r"\s*(🌐\s*)?(language|lang|اللغة)\b", lab, re.I) for lab in first_labels),
        "guided_mode": bool(re.search(r"guided|beginner|step by step", all_labels, re.I)),
        "power_mode": bool(re.search(r"power mode|expert|advanced", all_labels, re.I)),
        "no_errors": not errors,
    }
    met = [n for n in p.needs if checks.get(n)]
    return {
        "persona": p.key, "who": p.who, "topic": p.topic, "lang": p.lang,
        "topic_boxes_first_screen": len(topic_boxes),
        "buttons_first_screen": first_buttons,
        "actions_to_ideas": actions,
        "seconds_to_ideas_stub": wall,
        "ideas_shown": n_ideas,
        "share_buttons": share_buttons,
        "downloads": downloads,
        "jargon": jh,
        "jargon_first_screen": jargon_hits(first_text),
        "checks": checks,
        "needs": list(p.needs),
        "needs_met": met,
        "needs_score": round(len(met) / len(p.needs), 2),
        "english_lines_first_screen": english_lines(first_text, first_labels),
        "english_lines": english_lines(text, labels),
        "errors": errors[:5],
    }


def to_markdown(rows: List[Dict[str, Any]]) -> str:
    check_names = list(rows[0]["checks"].keys()) if rows else []
    lines = ["| persona | topic boxes | buttons on first screen | actions | ideas | needs met | jargon words |",
             "|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['who']} | {r['topic_boxes_first_screen']} | {r['buttons_first_screen']} | "
                     f"{r['actions_to_ideas']} | {r['ideas_shown']} | "
                     f"{len(r['needs_met'])}/{len(r['needs'])} | {sum(r['jargon'].values())} |")
    lines += ["", "| check | " + " | ".join(r["persona"] for r in rows) + " |",
              "|---|" + "---|" * len(rows)]
    for c in check_names:
        lines.append(f"| {c} | " + " | ".join(
            ("✅" if r["checks"][c] else "❌") + ("*" if c in r["needs"] else "") for r in rows) + " |")
    lines.append("")
    lines.append("`*` = this persona cannot do without it.")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="scripted 5-persona first-time-user run")
    ap.add_argument("--out", default="")
    ap.add_argument("--json", default="")
    ap.add_argument("--only", default="", help="comma list of persona keys")
    ap.add_argument("--arabic", action="store_true",
                    help="also run the Arabic persona with the app switched to Arabic and list "
                         "the English lines still on screen")
    a = ap.parse_args(argv)
    keys = {k for k in a.only.split(",") if k}
    rows = [run_persona(p) for p in PERSONAS if not keys or p.key in keys]
    md = to_markdown(rows)
    if a.arabic:
        ar = run_persona(next(p for p in PERSONAS if p.lang == "ar"), pick_lang=True)
        rows.append({**ar, "persona": "ar_student_in_arabic"})
        md += ("\n\nArabic persona with the app in Arabic: "
               f"{len(ar['english_lines_first_screen'])} English line(s) on the first screen, "
               f"{len(ar['english_lines'])} after the ideas arrive, {ar['ideas_shown']} ideas, "
               f"errors: {len(ar['errors'])}.\n"
               + "\n".join(f"- {x}" for x in ar["english_lines"][:40]))
    print(md)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(md + "\n")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, indent=1, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
