"""
tools/stub_llm.py — a local OpenAI-compatible stand-in LLM for offline runs.

Why: the pipeline, the Novelty Lab skills and the Novelty Swarm all talk to
an OpenAI-style /chat/completions endpoint. Developers, CI and demos often
have no key or no network. This tiny server answers every request with
syntactically valid, schema-conforming JSON so the *real* code paths run
end to end (prompt building, JSON parsing, Idea construction, judging,
crossover, ranking). The content is placeholder prose, not research, and
the server says so in every string it returns.

How it answers:
  • Prompts in this repo end with a "Return JSON:" skeleton whose string
    values are "<descriptions>", numbers are "<number …>" and lists end
    with "...". The stub extracts that skeleton, fills every placeholder,
    expands each list to three varied items and returns the result.
  • The swarm's judge prompt gets five calibrated-looking scores.
  • Anything else gets a generic idea object.

Run:
    python -m tools.stub_llm --port 8099
Point IdeaGraph at it (Kimi is the provider whose base URL is env-driven):
    IDEAGRAPH_PROVIDER=kimi KIMI_BASE_URL=http://127.0.0.1:8099/v1 \
    KIMI_API_KEY=sk-local-stub streamlit run app.py

Public API (importable for tests):
    fill_template(prompt_text) → str (JSON)
    make_app() → http.server handler class
    serve(port, quiet=True) → ThreadingHTTPServer (started in a thread)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional

TAG = "stub"   # every generated string carries this so nobody mistakes it for research

_GENERIC_IDEA = {
    "title": "Stub idea: contrastive probes for the topic",
    "motivation": "Stub motivation: current methods are evaluated on narrow benchmarks.",
    "method": "Stub method: pretrain on public data, evaluate against three baselines with ablations.",
    "hypothesis": "Stub hypothesis: the proposed objective improves transfer by a measurable margin.",
    "resources": "1 GPU, public datasets",
    "expected_outcome": "Stub outcome: higher held-out F1 on two benchmarks.",
    "risk_assessment": "Stub risk: domain shift; control with held-out sources.",
    "methodology_type": "empirical_study",
    "novelty_level": "moderate",
}


def _topic_of(text: str) -> str:
    m = re.search(r"Topic:\s*(.+)", text)
    topic = m.group(1).strip() if m else "the topic"
    # The swarm's strategist appends "(angle: …)" to the topic a scout sees;
    # echoing it into every placeholder would make all stub ideas look alike.
    topic = re.sub(r"\s*\(angle:.*$", "", topic)
    # …and the obvious-idea fence appends "(avoid the obvious: …)".
    topic = re.sub(r"\s*\(avoid the obvious:.*$", "", topic)
    # …and the notes on language and quality (novelty_swarm.language_note, quality_note).
    topic = re.sub(r"\s*\((?:write every field of your answer in|Quality bar for every idea:).*$", "", topic)
    return topic[:80]


def _seeded(text: str) -> float:
    h = int(hashlib.md5(text.encode("utf-8", "ignore"), usedforsecurity=False).hexdigest()[:8], 16)
    return 0.35 + (h % 1000) / 1000.0 * 0.6          # 0.35 .. 0.95


def _extract_skeleton(text: str) -> Optional[str]:
    idx = text.rfind("Return JSON")
    if idx < 0:
        idx = text.rfind("Return ONLY")
    start = text.find("{", idx if idx >= 0 else 0)
    if start < 0:
        return None
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None


_ENUM = "__ENUM__:"


def _listed_options(prompt: str) -> List[str]:
    """Options from a '<Label>: a, b, c' line in the prompt (e.g. the
    stakeholder skill's 'Roles to instantiate: …'). Empty when none."""
    for line in prompt.splitlines():
        m = re.match(r"^\s*[A-Za-z][A-Za-z /_-]{2,40}:\s*(.+)$", line)
        if m and "," in m.group(1):
            opts = [o.strip() for o in m.group(1).split(",") if o.strip()]
            if 2 <= len(opts) <= 20 and all(len(o) <= 60 for o in opts):
                return opts
    return []


def _fill(skeleton: str, topic: str, prompt: str = "") -> str:
    s = skeleton
    # A judge seat (novelty_agents: "Panel seat: …") gets numbers seeded by
    # the seat and the idea title, so the panel ranks ideas differently per
    # seat instead of answering every idea with the same score.
    seat = re.search(r"Panel seat:\s*(.+)", prompt)
    title = re.search(r"Title:\s*(.+)", prompt)
    salt = f"{seat.group(1)}|{title.group(1) if title else ''}" if seat else ""
    # "<one of: a, b, c>" → enum marker (variants pick successive options)
    s = re.sub(r'"<one of:\s*([^>]+)>"',
               lambda m: json.dumps(_ENUM + "|".join(o.strip() for o in m.group(1).split(",") if o.strip())), s)
    # "<one of the roles above>" style → options listed earlier in the prompt
    listed = _listed_options(prompt)
    if listed:
        s = re.sub(r'"<[^"]*\babove\b[^"]*>"', lambda m: json.dumps(_ENUM + "|".join(listed)), s)
    # quoted descriptive placeholders → placeholder prose
    def _str(m: re.Match) -> str:
        desc = re.sub(r"\s+", " ", m.group(1)).strip()[:70]
        return json.dumps(f"[{TAG}] {desc} — for {topic}")
    s = re.sub(r'"<([^"]*?)>"', _str, s, flags=re.S)
    # bare numeric placeholders (not inside quotes): : <number …> / : <0..1 …>
    s = re.sub(r':\s*<[^>]*>', lambda m: f": {_seeded(m.group(0) + salt):.2f}", s)
    # list continuation markers "..." (own line or trailing element)
    s = re.sub(r",?\s*\.\.\.\s*(?=[\]\}])", "", s)
    s = re.sub(r"^\s*\.\.\.\s*,?\s*$", "", s, flags=re.M)
    # dangling commas before closing brackets
    s = re.sub(r",(\s*[\]\}])", r"\1", s)
    return s


def _expand_lists(obj: Any, n: int = 3) -> Any:
    """Turn every single-element list of dicts into n varied items."""
    if isinstance(obj, dict):
        return {k: _expand_lists(v, n) for k, v in obj.items()}
    if isinstance(obj, list):
        items = [_expand_lists(v, n) for v in obj]
        if len(items) == 1 and isinstance(items[0], dict):
            out = []
            for k in range(n):
                copy = json.loads(json.dumps(items[0]))
                for key, val in copy.items():
                    if isinstance(val, str) and val.startswith(_ENUM):
                        opts = val[len(_ENUM):].split("|")
                        copy[key] = opts[k % len(opts)]
                    elif isinstance(val, str):
                        copy[key] = f"{val} (variant {k + 1})"
                    elif isinstance(val, (int, float)) and not isinstance(val, bool):
                        copy[key] = round(min(0.99, float(val) + 0.07 * k), 2)
                out.append(copy)
            return out
        return items
    return obj


def _resolve_enums(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _resolve_enums(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_resolve_enums(v) for v in obj]
    if isinstance(obj, str) and obj.startswith(_ENUM):
        return obj[len(_ENUM):].split("|")[0]
    return obj


_FLAVOUR = ("cohort", "ablation", "sensor", "graph", "causal", "sparse", "federated", "audit",
            "curriculum", "retrieval", "symbolic", "privacy", "latency", "calibration", "robotics",
            "genomics", "climate", "fairness", "compression", "simulation", "tutoring", "triage",
            "multilingual", "provenance", "uncertainty", "energy", "wearable", "satellite",
            "protein", "legal", "pricing", "logistics")


def _vary_fields(obj: Dict[str, Any], prompt_text: str) -> None:
    """Append a few prompt-seeded words to every prose field so two stub
    ideas from different prompts are not lexically identical (otherwise the
    swarm's near-duplicate folding collapses a demo run to one idea)."""
    h = hashlib.md5(prompt_text.encode("utf-8", "ignore"), usedforsecurity=False).hexdigest()
    for i, (k, v) in enumerate(list(obj.items())):
        if k == "title" or not isinstance(v, str) or not v.startswith(f"[{TAG}]"):
            continue
        words = [_FLAVOUR[int(h[(i * 3 + j * 2) % 30:(i * 3 + j * 2) % 30 + 2], 16) % len(_FLAVOUR)]
                 for j in range(4)]
        obj[k] = f"{v} ({' '.join(words)})"


def _nested_ideas(obj: Any) -> List[Dict[str, Any]]:
    """Idea objects nested inside a list answer (e.g. {"gaps": [{"idea": {...}}]})."""
    out: List[Dict[str, Any]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, dict) and "title" in v and "method" in v:
                out.append(v)
            else:
                out += _nested_ideas(v)
    elif isinstance(obj, list):
        for v in obj:
            out += _nested_ideas(v)
    return out


def fill_template(prompt_text: str) -> str:
    """Return the JSON string the stub would answer for this prompt."""
    topic = _topic_of(prompt_text)
    if "judge agent" in prompt_text:
        title = re.search(r"Title:\s*(.+)", prompt_text)
        seed = title.group(1) if title else prompt_text[-200:]
        base = _seeded(seed)
        return json.dumps({
            "novelty": round(base, 2),
            "feasibility": round(min(0.95, 1.1 - base), 2),
            "impact": round(_seeded(seed + "i"), 2),
            "clarity": round(_seeded(seed + "c"), 2),
            "rigor": round(_seeded(seed + "r"), 2),
            "one_line_verdict": f"[{TAG}] plausible but needs a stronger baseline",
        })
    if "Agents on this panel:" in prompt_text:
        # arena.py panels: one idea per listed agent, worded from that
        # agent's brief so 1000 stand-in ideas are not 1000 copies.
        rows = re.findall(r"^- (a[0-9c]+): (.+)$", prompt_text, flags=re.M)
        ideas = []
        for aid, brief in rows:
            m = re.search(r"think like an? ([^(]+?) \(([^)]+)\)\. (.+)", brief)
            role, field, how = (m.group(1), m.group(2), m.group(3)) if m else ("agent", "its field", brief)
            h = hashlib.md5((prompt_text + aid).encode("utf-8", "ignore"), usedforsecurity=False).hexdigest()
            flav = " ".join(_FLAVOUR[int(h[j:j + 2], 16) % len(_FLAVOUR)] for j in (0, 2, 4))
            ideas.append({
                "agent": aid,
                "title": f"[{TAG}] {role} {flav} idea for {topic} #{h[:4]}",
                "mechanism": f"[{TAG}] borrowed from {field}: {how[:90]} ({flav})",
                "hypothesis": f"[{TAG}] the {field} mechanism improves the main metric by 10% ({flav})",
                "method": f"[{TAG}] compare against the cheapest strong baseline on public data ({flav})",
                "why_novel": f"[{TAG}] nobody has applied {field} this way to {topic}",
            })
        return json.dumps({"ideas": ideas})
    if "screening judge" in prompt_text:
        titles = re.findall(r"^\[(\d+)\] (.+)$", prompt_text, flags=re.M)
        return json.dumps({"ratings": [
            {"n": n, "novelty": round(1 + 9 * (_seeded(t + "n") - 0.35) / 0.6, 1),
             "testability": round(1 + 9 * (_seeded(t + "t") - 0.35) / 0.6, 1),
             "impact": round(1 + 9 * (_seeded(t + "i") - 0.35) / 0.6, 1)} for n, t in titles]})
    if "tournament judge" in prompt_text:
        # Pick by a per-title seed, so the stub has a stable preference that
        # does not depend on which idea it reads first (the swarm replays each
        # match with the order swapped).
        ta = re.search(r"Idea A\s*\nTitle:\s*(.+)", prompt_text)
        tb = re.search(r"Idea B\s*\nTitle:\s*(.+)", prompt_text)
        a_t, b_t = (ta.group(1) if ta else "A"), (tb.group(1) if tb else "B")
        # A named juror (arena.JURORS) gets its own stable taste, so a
        # three-judge jury can disagree on the stand-in too.
        jm = re.search(r"^Juror:\s*(.+)$", prompt_text, flags=re.M)
        salt = jm.group(1).strip() if jm else ""
        win = "A" if _seeded(salt + a_t) >= _seeded(salt + b_t) else "B"
        return json.dumps({"winner": win,
                           "reason": f"[{TAG}] stand-in preference for idea {win}; not a research judgement"})
    skel = _extract_skeleton(prompt_text)
    if skel:
        try:
            obj = json.loads(_fill(skel, topic, prompt_text))
            obj = _expand_lists(obj)
            obj = _resolve_enums(obj)
            for nested in _nested_ideas(obj):
                _vary_fields(nested, prompt_text + nested.get("title", "") + str(id(nested)))
                nested["title"] = f"{nested['title']} #{hashlib.md5((prompt_text + str(id(nested))).encode('utf-8','ignore'), usedforsecurity=False).hexdigest()[:4]}"
            if isinstance(obj, dict) and "title" in obj:
                _vary_fields(obj, prompt_text)
                # Make titles distinct per prompt so dedupe has work to do.
                obj["title"] = f"{obj['title']} #{hashlib.md5(prompt_text.encode('utf-8','ignore'), usedforsecurity=False).hexdigest()[:4]}"
            return json.dumps(obj)
        except Exception:
            pass
    idea = dict(_GENERIC_IDEA)
    idea["title"] = f"{idea['title']} #{hashlib.md5(prompt_text.encode('utf-8','ignore'), usedforsecurity=False).hexdigest()[:4]}"
    return json.dumps(idea)


def make_app(quiet: bool = True):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:  # noqa: D401
            if not quiet:
                super().log_message(fmt, *args)

        def _send(self, code: int, payload: Dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            if self.path.rstrip("/").endswith("/models"):
                self._send(200, {"object": "list", "data": [{"id": "stub-1", "object": "model"}]})
            else:
                self._send(200, {"ok": True, "stub": True})

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                req = json.loads(raw.decode("utf-8", "ignore") or "{}")
            except Exception:
                req = {}
            msgs: List[Dict[str, Any]] = req.get("messages") or []
            text = "\n".join(str(m.get("content") or "") for m in msgs if isinstance(m, dict))
            content = fill_template(text)
            self._send(200, {
                "id": f"stub-{int(time.time() * 1000)}",
                "object": "chat.completion",
                "model": req.get("model") or "stub-1",
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": content}}],
                "usage": {"prompt_tokens": max(1, len(text) // 4),
                          "completion_tokens": max(1, len(content) // 4),
                          "total_tokens": max(2, (len(text) + len(content)) // 4)},
            })
    return Handler


def serve(port: int = 8099, quiet: bool = True) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_app(quiet))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Local stand-in LLM (OpenAI-compatible)")
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args(argv)
    srv = serve(args.port, quiet=not args.verbose)
    print(f"stub LLM listening on http://127.0.0.1:{args.port}/v1  (placeholder answers, not research)")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        srv.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
