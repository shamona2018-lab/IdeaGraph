"""
creative_ops.py — two creativity operators the swarm did not have yet.

The swarm (novelty_swarm.SKILLS) already covers analogy, TRIZ contradiction,
constraint inversion ("inversion", "heretic"), revive-an-abandoned-thread
("counterfactual") and eight more. Two classic moves were missing:

  SCAMPER         Substitute, Combine, Adapt, Modify, Put to other use,
                  Eliminate, Reverse. Each idea applies ONE named letter to
                  the usual way the field works and says what it changed.
  Option matrix   Morphological analysis: name 3 to 4 design dimensions of
                  the problem, list options for each, then pick combinations
                  nobody tries. Each idea states its combination, so ideas
                  differ by construction instead of by luck.

  Revive         Pick a published idea that stalled or failed, say what has
                  changed since, and design the new attempt. The old work must
                  be one of the papers listed in the prompt (the swarm lists
                  the papers its literature tool found); with no papers listed
                  the operator returns nothing rather than invent a source.

All three are swarm skills ("scamper", "option_matrix", "revive") but are not in the
default line-up: Balanced stays the benchmarked v2 config until a paid
benchmark shows the new operators help. Turn them on under
Advanced settings → Skill agents.

Ideas carry source_strategy "J" (SCAMPER) or "O" (option matrix) and an
execution_meta entry saying which move or cell produced them, so lineage
learning (lineage.py) can credit the operator.

Public API
    SCAMPER_MOVES                                     → {letter: (name, instruction)}
    scamper_batch(topic, claude_client, n=3, seed=None, moves=None) → List[dict]
    option_matrix_batch(topic, claude_client, n=3)    → List[dict]
    listed_papers(topic_text) → List[str]             (titles the swarm put in the brief)
    revive_batch(topic, claude_client, n=3)           → List[dict]
"""
from __future__ import annotations

import json
import random
import re
from typing import Any, Dict, List, Optional, Sequence

from models.idea import METHODOLOGY_TYPES, NOVELTY_LEVELS

_AUTOLOAD = object()

SCAMPER_MOVES: Dict[str, tuple] = {
    "S": ("Substitute", "Replace one component, material, data source or actor the field always uses with a different one."),
    "C": ("Combine", "Merge two methods, tools or goals that are normally kept apart into one design."),
    "A": ("Adapt", "Take a solution that already works for a similar problem elsewhere and adjust it to this one."),
    "M": ("Modify", "Magnify or shrink one property (scale, speed, frequency, cost) far beyond the usual range."),
    "P": ("Put to other use", "Use an existing method, dataset or by-product for a purpose it was not built for."),
    "E": ("Eliminate", "Remove a step, component or requirement everyone assumes is necessary and show what still works."),
    "R": ("Reverse", "Reverse the order, direction or roles in the usual process (who acts, what comes first)."),
}

_IDEA_FIELDS = ('"title": "<at most 12 words>", "motivation": "<why this matters>", '
                '"method": "<what you would actually do>", "hypothesis": "<a claim a test could prove wrong>", '
                '"resources": "<data, tools, people>", "expected_outcome": "<a measurable result>", '
                '"risk_assessment": "<the main risk>", "why_novel": "<one plain sentence, at most 25 words>", '
                f'"methodology_type": "<one of: {", ".join(METHODOLOGY_TYPES)}>", '
                f'"novelty_level": "<one of: {", ".join(NOVELTY_LEVELS)}>"')

_SCAMPER_SYSTEM = (
    "You are a creative research designer using the SCAMPER method. You apply exactly one named "
    "SCAMPER move to the way a field usually works and turn it into one concrete, testable idea. "
    "Say plainly what you changed. Never invent a paper or a citation. Answer with JSON only."
)

_MATRIX_SYSTEM = (
    "You are a creative research designer using morphological analysis (an option matrix). You "
    "split a problem into independent design dimensions, list real options for each, and pick "
    "combinations of options that the field rarely or never tries. Every idea must use a different "
    "combination. Never invent a paper or a citation. Answer with JSON only."
)


def _client(c: Any) -> Any:
    if c is _AUTOLOAD:
        try:
            from claude_provider import get_claude_client
            return get_claude_client()
        except Exception:  # noqa: BLE001
            return None
    return c


def _parse_json(raw: str) -> Optional[Dict[str, Any]]:
    s = (raw or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s)
        s = re.sub(r"\s*```\s*$", "", s)
    start, end = s.find("{"), s.rfind("}")
    if start >= 0 and end > start:
        s = s[start:end + 1]
    try:
        out = json.loads(s)
        return out if isinstance(out, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _call(client: Any, system: str, user: str, max_tokens: int = 1400) -> Optional[Dict[str, Any]]:
    try:
        resp = client.call(system=system, user=user, max_tokens=max_tokens, temperature=0.8, json_mode=True)
    except Exception:  # noqa: BLE001 — one failed call must not sink the batch
        return None
    if not getattr(resp, "success", False):
        return None
    return _parse_json(getattr(resp, "text", ""))


def _build(parsed: Dict[str, Any], topic: str, code: str, meta: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(parsed, dict):
        return None
    if not all(str(parsed.get(k) or "").strip() for k in ("title", "method", "hypothesis")):
        return None
    mt = parsed.get("methodology_type")
    nl = parsed.get("novelty_level")
    return {
        "title": str(parsed["title"])[:200],
        "motivation": str(parsed.get("motivation") or "")[:1000],
        "method": str(parsed["method"])[:2000],
        "hypothesis": str(parsed["hypothesis"])[:1000],
        "resources": str(parsed.get("resources") or "")[:500],
        "expected_outcome": str(parsed.get("expected_outcome") or "")[:500],
        "risk_assessment": str(parsed.get("risk_assessment") or "")[:500],
        "why_novel": str(parsed.get("why_novel") or "")[:300],
        "source_strategy": code,
        "methodology_type": mt if mt in METHODOLOGY_TYPES else None,
        "novelty_level": nl if nl in NOVELTY_LEVELS else None,
        "topic": topic,
        "generation": 0,
        "execution_meta": dict(meta),
    }


# ── SCAMPER ──────────────────────────────────────────────────────────────────

def scamper_batch(topic: str, claude_client: Any = _AUTOLOAD, n: int = 3,
                  seed: Optional[int] = None, moves: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    """`n` ideas, each from a different SCAMPER letter (one call each)."""
    if not topic or not str(topic).strip():
        raise ValueError("topic must be non-empty")
    if n <= 0:
        return []
    client = _client(claude_client)
    if client is None:
        return []
    if moves is None:
        pool = list(SCAMPER_MOVES)
        (random.Random(seed) if seed is not None else random).shuffle(pool)
        moves = pool[:n]
    out: List[Dict[str, Any]] = []
    for letter in list(moves)[:n]:
        letter = str(letter).upper()[:1]
        if letter not in SCAMPER_MOVES:
            raise ValueError(f"unknown SCAMPER move {letter!r}")
        name, how = SCAMPER_MOVES[letter]
        user = (f"Topic: {topic.strip()}\n\nSCAMPER move: {name}. {how}\n\n"
                "First name the usual approach in this field in one sentence, then apply the move to it.\n"
                'Return JSON: {"usual_approach": "<one sentence>", "what_changed": "<one sentence>", '
                + _IDEA_FIELDS + "}")
        parsed = _call(client, _SCAMPER_SYSTEM, user)
        idea = _build(parsed or {}, topic.strip(), "J", {
            "regen_mode": "scamper", "scamper_move": name,
            "usual_approach": str((parsed or {}).get("usual_approach") or "")[:300],
            "what_changed": str((parsed or {}).get("what_changed") or "")[:300],
        })
        if idea:
            out.append(idea)
    return out


# ── Option matrix ────────────────────────────────────────────────────────────

def _clean_dimensions(raw: Any) -> List[Dict[str, Any]]:
    dims = []
    for d in raw if isinstance(raw, list) else []:
        if not isinstance(d, dict):
            continue
        name = str(d.get("name") or "").strip()
        opts = [str(o).strip() for o in (d.get("options") or []) if str(o).strip()]
        if name and len(opts) >= 2:
            dims.append({"name": name[:80], "options": opts[:6]})
    return dims[:5]


def option_matrix_batch(topic: str, claude_client: Any = _AUTOLOAD, n: int = 3,
                        seed: Optional[int] = None) -> List[Dict[str, Any]]:
    """One call: a design matrix plus `n` ideas from unusual, distinct
    combinations of its options. Ideas whose combination repeats an
    earlier one are dropped."""
    if not topic or not str(topic).strip():
        raise ValueError("topic must be non-empty")
    if n <= 0:
        return []
    client = _client(claude_client)
    if client is None:
        return []
    user = (f"Topic: {topic.strip()}\n\nStep 1: name 3 or 4 independent design dimensions of this problem "
            "(for example who it is for, what data it uses, how it is delivered, what is measured) and "
            "3 to 5 real options for each.\n"
            f"Step 2: pick {n} combinations (one option per dimension) that the field rarely tries, each "
            "different from the others, and turn each into one concrete idea.\n"
            'Return JSON: {"dimensions": [{"name": "<dimension>", "options": ["<option>"]}], '
            '"ideas": [{"combination": {"<dimension>": "<option>"}, "why_unusual": "<one sentence>", '
            + _IDEA_FIELDS + "}]}")
    parsed = _call(client, _MATRIX_SYSTEM, user, max_tokens=2600)
    if not parsed:
        return []
    dims = _clean_dimensions(parsed.get("dimensions"))
    out: List[Dict[str, Any]] = []
    seen: set = set()
    for raw in parsed.get("ideas") or []:
        if not isinstance(raw, dict):
            continue
        combo = raw.get("combination") if isinstance(raw.get("combination"), dict) else {}
        combo = {str(k)[:80]: str(v)[:120] for k, v in combo.items() if str(v).strip()}
        sig = tuple(sorted((k.lower(), v.lower()) for k, v in combo.items()))
        if sig and sig in seen:
            continue
        seen.add(sig)
        idea = _build(raw, topic.strip(), "O", {
            "regen_mode": "option_matrix", "combination": combo, "dimensions": dims,
            "why_unusual": str(raw.get("why_unusual") or "")[:300],
        })
        if idea:
            out.append(idea)
        if len(out) >= n:
            break
    return out


# ── Revive a failed or stalled idea ──────────────────────────────────────────

_REVIVE_SYSTEM = (
    "You are a research historian and designer. You take a published idea that stalled, failed or "
    "was abandoned, explain honestly why it did not work then, name what has changed since "
    "(new data, hardware, methods, costs, regulation, user habits), and design the new attempt. "
    "You may only cite papers from the list you are given, by their exact title. If none of the "
    "listed papers describes work that stalled or failed, answer with an empty ideas list. "
    "Never invent a paper, author or result. Answer with JSON only."
)

_PAPERS_MARK = "already published, go beyond: "


def listed_papers(topic_text: str) -> List[str]:
    """Paper titles the swarm appended to the topic (novelty_swarm.fenced_topic)."""
    text = str(topic_text or "")
    i = text.find(_PAPERS_MARK)
    if i < 0:
        return []
    tail = text[i + len(_PAPERS_MARK):]
    tail = tail[:-1] if tail.endswith(")") else tail
    return [t.strip() for t in tail.split("; ") if t.strip()]


def _matches_listed(claim: str, titles: Sequence[str]) -> Optional[str]:
    c = re.sub(r"\W+", " ", str(claim or "")).strip().lower()
    if not c:
        return None
    for t in titles:
        tt = re.sub(r"\W+", " ", t).strip().lower()
        if tt and (tt in c or c in tt or tt[:60] == c[:60]):
            return t
    return None


def revive_batch(topic: str, claude_client: Any = _AUTOLOAD, n: int = 3,
                 papers: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    """`n` ideas that revive stalled work from the listed papers (one call).
    `papers` overrides the titles parsed from the topic text. An idea whose
    source is not one of the listed titles is dropped."""
    if not topic or not str(topic).strip():
        raise ValueError("topic must be non-empty")
    if n <= 0:
        return []
    titles = [str(t) for t in (papers if papers is not None else listed_papers(topic)) if str(t).strip()]
    if not titles:
        # No real source to revive: say so rather than invent one.
        raise ValueError("no papers in the brief; turn on the paper search so there is work to revive")
    client = _client(claude_client)
    if client is None:
        return []
    plain_topic = str(topic).split(" (", 1)[0].strip() or str(topic).strip()
    user = (f"Topic: {plain_topic}\n\nPapers you may cite (exact titles):\n"
            + "\n".join(f"- {t}" for t in titles[:12])
            + f"\n\nPick up to {n} of them that describe an idea which stalled, failed or was dropped, "
            "and revive each one.\n"
            'Return JSON: {"ideas": [{"source_title": "<exact title from the list>", '
            '"why_it_failed": "<one sentence>", "what_changed": "<one sentence>", '
            + _IDEA_FIELDS + "}]}")
    parsed = _call(client, _REVIVE_SYSTEM, user, max_tokens=2400)
    if not parsed:
        return []
    out: List[Dict[str, Any]] = []
    for raw in parsed.get("ideas") or []:
        if not isinstance(raw, dict):
            continue
        src = _matches_listed(raw.get("source_title"), titles)
        if not src:
            continue                                 # cites something we never showed it
        idea = _build(raw, plain_topic, "V", {
            "regen_mode": "revive", "revived_from": src,
            "why_it_failed": str(raw.get("why_it_failed") or "")[:300],
            "what_changed": str(raw.get("what_changed") or "")[:300],
        })
        if idea:
            out.append(idea)
        if len(out) >= n:
            break
    return out
