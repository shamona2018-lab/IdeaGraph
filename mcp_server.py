"""
mcp_server.py — IdeaGraph as an MCP server.

Lets any MCP client (Claude Desktop, Claude Code, Cursor, VS Code, …) use the
IdeaGraph engine from inside the chat a person already works in, without
opening the web app. It also gives Claude sessions on this repo the same
tools the app's own agents use, so the skills in .claude/skills/ can call
them.

Tools
  generate_ideas   run the novelty swarm (Quick / Balanced / Deep) on a topic;
                   each top idea comes back with a Known / Adjacent / New label
                   against real papers, the closest paper, and ways to do it
  check_novelty    label one idea Known / Adjacent / New / Unchecked against a
                   live paper search (arXiv, Semantic Scholar, OpenAlex,
                   Crossref, PubMed); never invents a reference
  sharpen_idea     check an idea and, when it is Known or Adjacent, rewrite it
                   away from its closest paper and check the rewrite again
  search_papers    the literature tool the agents use, on its own
  find_gaps        the app's gap finder: gaps authors state in real papers,
                   claims that contradict each other, and method × domain
                   cells nobody has tried, with later work and titles
  creative_move    one creativity operator (SCAMPER, option matrix, revive a
                   failed idea) applied to a topic

Transport: MCP over stdio (newline-delimited JSON-RPC 2.0). No extra
dependency: the protocol subset a tools-only server needs is small, so it is
implemented here directly.

Model: the provider configured in .env (IDEAGRAPH_PROVIDER + its key, and
ANTHROPIC_BASE_URL=https://api.anthropic.com for Claude). With no provider,
generate_ideas and creative_move run on the built-in stand-in model and say
so ("demo": true); check_novelty, search_papers and find_gaps work without
any model.

Run
  python mcp_server.py                    # stdio, for an MCP client
  python mcp_server.py --list-tools       # print the tool list and exit
Client config: see docs/MCP.md (.mcp.json in the repo root registers it for
Claude Code).
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import threading
import traceback
from typing import Any, Callable, Dict, List, Optional, TextIO, Tuple

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

SERVER_NAME = "ideagraph"
SERVER_VERSION = "1.0.0"
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_TOPIC = 500


# ── helpers ──────────────────────────────────────────────────────────────────

def _load_env() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(_HERE, ".env"))
    except Exception:  # noqa: BLE001
        pass


def _text(v: Any, n: int = MAX_TOPIC) -> str:
    return " ".join(str(v or "").split())[:n]


def _client() -> Tuple[Any, bool]:
    """(client, demo). The configured provider, else the stand-in model."""
    import novelty_swarm_ui as ui
    if ui.provider_ready():
        import novelty_swarm as ns
        return ns._resolve_client(ns._AUTOLOAD), False
    return ui.demo_client(), True


def _real_client() -> Optional[Any]:
    """The configured provider or None (never the stand-in)."""
    try:
        import novelty_swarm_ui as ui
        if ui.provider_ready():
            import novelty_swarm as ns
            return ns._resolve_client(ns._AUTOLOAD)
    except Exception:  # noqa: BLE001
        pass
    return None


def _lit_tool(client: Any = None) -> Any:
    import literature
    return literature.LiteratureTool(client, web_budget=0)


def _cite(p: Dict[str, Any]) -> Dict[str, Any]:
    return {k: p.get(k) for k in ("title", "year", "url", "source") if p.get(k)}


def _idea_out(c: Any) -> Dict[str, Any]:
    idea = c.idea or {}
    nov = c.novelty or {}
    return {
        "title": c.title,
        "summary": c.plain_summary or _text(idea.get("description"), 600),
        "why_new": c.why_new or c.why_novel,
        "novelty_label": (nov.get("label") or "unchecked").title(),
        "closest_papers": [_cite(p) for p in (nov.get("closest") or [])][:3],
        "ways_to_do_it": [{k: r.get(k) for k in ("name", "approach", "tradeoff", "first_step") if r.get(k)}
                          for r in (c.routes or [])][:3],
        "hypothesis": _text(idea.get("hypothesis"), 400),
        "first_experiment": _text(idea.get("method") or idea.get("methodology"), 400),
        "agent": c.skill,
        "score": round(float(c.composite or 0.0), 3),
    }


# ── tools ────────────────────────────────────────────────────────────────────

def tool_generate_ideas(args: Dict[str, Any]) -> Dict[str, Any]:
    import novelty_swarm as ns
    import novelty_swarm_ui as ui
    topic = _text(args.get("topic"))
    if not topic:
        raise ValueError("topic is required")
    effort = str(args.get("effort") or "quick").lower()
    if effort not in ui.PRESETS and effort != "arena":
        raise ValueError(f"effort must be one of {', '.join(list(ui.PRESETS) + ['arena'])}")
    n = max(1, min(20, int(args.get("max_ideas") or 6)))
    client, demo = _client()
    if effort == "arena":
        import arena
        acfg = arena.ArenaConfig(n_agents=max(10, min(1000, int(args.get("agents") or 1000))),
                                 cost_cap_usd=max(0.5, min(50.0, float(args.get("cost_cap_usd") or 5.0))))
        res = arena.run_arena(topic, acfg, claude_client=client)
    else:
        res = ns.run_swarm(topic, ui.config_for(effort), claude_client=client)
    ideas = [_idea_out(c) for c in res.candidates[:n]]
    labels: Dict[str, int] = {}
    for i in ideas:
        labels[i["novelty_label"]] = labels.get(i["novelty_label"], 0) + 1
    out = {"topic": topic, "effort": effort, "demo": demo, "ideas": ideas, "labels": labels,
           "cost_usd": round(float(getattr(res, "cost_usd", 0.0) or 0.0), 4)}
    if effort == "arena":
        import novelty_swarm_ui as _ui
        out["arena"] = _ui.arena_funnel(res.to_dict())
    if demo:
        out["note"] = ("No AI provider is set, so these ideas come from IdeaGraph's stand-in model and are "
                       "placeholders. Set IDEAGRAPH_PROVIDER and its API key in .env for real ideas.")
    return out


def tool_check_novelty(args: Dict[str, Any]) -> Dict[str, Any]:
    import idea_cards
    import literature
    title = _text(args.get("title"), 300)
    desc = _text(args.get("description"), 2000)
    if not title and not desc:
        raise ValueError("title or description is required")
    idea = {"title": title or desc[:120], "description": desc, "hypothesis": desc}
    client = _real_client() if args.get("use_model", True) else None
    tool = _lit_tool(None)
    # Three searches (title, then the description's key words), merged: one
    # title search misses papers that say the same thing in other words.
    papers, status = idea_cards.search_idea(tool, idea, 3, limit=6, agent="mcp")
    lab = idea_cards.check_novelty(idea, papers, status, client=client, topic=_text(args.get("topic")))
    return {
        "label": lab.get("label", "unchecked").title(),
        "why": lab.get("why", ""),
        "closest_papers": [_cite(p) for p in lab.get("closest") or []],
        "sources_searched": lab.get("sources") or status.get("answered") or [],
        "method": lab.get("method"),
        "note": ("Unchecked means no paper source answered (offline or blocked), not that the idea is new."
                 if lab.get("label") == "unchecked" else
                 "Only papers a search returned are cited. Lexical labels are a first pass; read the closest paper."),
    }


def tool_sharpen_idea(args: Dict[str, Any]) -> Dict[str, Any]:
    """Check an idea; when it is Known or Adjacent, rewrite it away from its
    closest paper and check the rewrite. The rewrite is returned as kept only
    when the fresh check is further from the literature."""
    import idea_cards
    title = _text(args.get("title"), 300)
    desc = _text(args.get("description"), 2000)
    if not title and not desc:
        raise ValueError("title or description is required")
    topic = _text(args.get("topic"))
    idea = {"title": title or desc[:120], "hypothesis": desc, "method": _text(args.get("method"), 1500)}
    client = _real_client()
    tool = _lit_tool(None)
    papers, status = idea_cards.search_idea(tool, idea, 3, limit=5, agent="mcp")
    before = idea_cards.check_novelty(idea, papers, status, client=client, topic=topic)
    out: Dict[str, Any] = {"before": {"label": before.get("label", "unchecked").title(), "why": before.get("why", ""),
                                      "closest_papers": [_cite(p) for p in before.get("closest") or []]}}
    if idea_cards.label_key(before) not in ("known", "adjacent"):
        out.update(kept=False, note=("Unchecked: no paper source answered, so there is nothing to sharpen against."
                                     if before.get("label") == "unchecked" else
                                     "Already New against the papers searched; nothing to sharpen."))
        return out
    if client is None:
        out.update(kept=False, note="Sharpening needs an AI provider: set IDEAGRAPH_PROVIDER and its key in .env.")
        return out
    new = idea_cards.sharpen_idea(idea, before, papers, topic, client)
    if not new:
        out.update(kept=False, note="The AI did not return a usable rewrite.")
        return out
    p2, s2 = idea_cards.search_idea(tool, new, 3, limit=5, agent="mcp")
    after = idea_cards.check_novelty(new, p2, s2, client=client, topic=topic)
    kept = idea_cards.sharpen_gain(before, after)
    out.update(kept=kept,
               sharpened={k: new.get(k, "") for k in idea_cards.SHARPEN_FIELDS},
               difference=(new.get("sharpened") or {}).get("difference", ""),
               after={"label": after.get("label", "unchecked").title(), "why": after.get("why", ""),
                      "closest_papers": [_cite(p) for p in after.get("closest") or []]},
               note=("The rewrite is further from the papers searched." if kept else
                     "The rewrite was not further from the papers; keep the original or try another angle."))
    return out


def tool_search_papers(args: Dict[str, Any]) -> Dict[str, Any]:
    q = _text(args.get("query"), 300)
    if not q:
        raise ValueError("query is required")
    limit = max(1, min(15, int(args.get("limit") or 6)))
    papers, status = _lit_tool().search_with_status(q, limit=limit, agent="mcp", purpose="search")
    return {
        "query": q, "via": status.get("via"), "sources_answered": status.get("answered") or [],
        "papers": [{**_cite(p), "similarity": round(float(p.get("similarity") or 0), 3),
                    "abstract": _text(p.get("abstract"), 400), "authors": (p.get("authors") or [])[:4]}
                   for p in papers],
    }


def tool_sample_size(args: Dict[str, Any]) -> Dict[str, Any]:
    """Protocol Studio's sample-size engine: formula, inputs and steps shown."""
    import protocol_studio as ps
    design = str(args.get("design") or "cross_sectional")
    if design not in ps.DESIGNS:
        raise ValueError(f"design must be one of {sorted(ps.DESIGNS)}")
    otype = str(args.get("outcome_type") or "binary")
    if otype not in ps.OUTCOME_TYPES:
        raise ValueError("outcome_type must be binary or continuous")
    keys = ("alpha", "power", "confidence", "margin", "population", "p1", "p2", "delta", "sd",
            "cluster_size", "icc", "attrition")
    return ps.sample_size(design, otype, {k: args[k] for k in keys if args.get(k) is not None})


def tool_verify_references(args: Dict[str, Any]) -> Dict[str, Any]:
    """Check DOIs against OpenAlex: real record, title match, retraction."""
    import protocol_studio as ps
    dois = ps.find_dois(_text(args.get("text"), 20000))
    if not dois:
        raise ValueError("no DOI found in text")
    rows = ps.verify_references(dois)
    return {"checked": len(rows), "verified": sum(1 for r in rows if r["status"] == "verified"), "references": rows}


def tool_find_gaps(args: Dict[str, Any]) -> Dict[str, Any]:
    """The app's own gap finder (gap_flow), plus the contradictions and empty
    cells the app hides when no model reads the claims."""
    import gap_flow
    import gap_mining
    import literature
    topic = _text(args.get("topic"))
    if not topic:
        raise ValueError("topic is required")
    n = max(1, min(12, int(args.get("max_gaps") or 8)))
    client = _real_client() if args.get("use_model", False) else None
    res = gap_flow.find_gaps_and_titles(
        topic, tool=literature.LiteratureTool(None, web_budget=0, per_source=8), client=client,
        max_gaps=max(1, n - gap_flow.EXTRA_FOLDED))
    found = [dict(g, _i=i) for i, g in enumerate(res["gaps"])]
    if res["papers"] and res["extractor"] == "heuristic":
        rep = gap_mining.mine_gaps(topic, papers=res["papers"], limit=len(res["papers"]), max_gaps=n,
                                   include_stated=False)
        found += [g.to_dict() for g in rep.gaps]
    stated = [g for g in found if g["kind"] == "stated" and not g.get("fold")]
    other = [g for g in found if g["kind"] != "stated"]
    folded = [g for g in found if g["kind"] == "stated" and g.get("fold")]
    # up to two places are kept for the contradictions and empty cells
    room = min(2, len(other)) if n > 2 else 0
    picked = (stated + folded)[:n - room]
    picked += other[:n - len(picked)]
    order = {id(g): i for i, g in enumerate(stated + other + folded)}
    picked.sort(key=lambda g: order[id(g)])

    def out(g: Dict[str, Any]) -> Dict[str, Any]:
        d = {k: g.get(k) for k in ("kind", "statement", "question", "score", "sources", "caveat")}
        d["status"] = g.get("status") or ""
        d["less_certain"] = bool(g.get("fold"))
        d["later_work"] = g.get("later_work")
        d["later_work_checked"] = bool(g.get("later_checked"))
        d["cited_by"] = g.get("citing_count")
        if (g.get("judge") or {}).get("why"):
            d["ai_reader_reason"] = g["judge"]["why"]
        # "near": the closest papers were found, but nobody compared them with
        # the title, so no novelty is claimed.
        d["titles"] = [{"title": t.get("title"),
                        "novelty_label": "Not compared" if t.get("label") == "near"
                        else str(t.get("label") or "unchecked").title(),
                        "closest_paper": _cite(t.get("closest") or {}) or None,
                        "also_close": [_cite(p) for p in t.get("also") or []],
                        "differs": t.get("differs") or ""}
                       for t in res["titles"] if "_i" in g and t.get("gap_index") == g["_i"]]
        return d

    notes = list(res["notes"])
    if not res["papers"]:
        notes.append({"other_script": "Gap finding reads English abstracts: give the topic in English.",
                      "off_topic": "The paper sources returned nothing that matches this topic."}.get(
                          res["reason"], "No paper source answered, so there was nothing to mine."))
    elif not picked:
        notes.append("None of the papers read names a gap.")
    if res["degraded"]:
        notes.append("No live paper source answered: these papers come from the small built-in index.")
    if picked and client is None:
        notes.append("Titles need a model: call again with use_model=true and an AI provider set in .env.")
    return {"topic": topic, "gaps": [out(g) for g in picked], "papers_read": len(res["papers"]),
            "extractor": res["extractor"], "notes": notes}


_MOVES = {"scamper": "scamper_batch", "option_matrix": "option_matrix_batch", "revive": "revive_batch"}


def tool_creative_move(args: Dict[str, Any]) -> Dict[str, Any]:
    import creative_ops
    topic = _text(args.get("topic"))
    if not topic:
        raise ValueError("topic is required")
    move = str(args.get("move") or "scamper").lower()
    if move not in _MOVES:
        raise ValueError(f"move must be one of {', '.join(_MOVES)}")
    n = max(1, min(6, int(args.get("n") or 3)))
    client, demo = _client()
    ideas = getattr(creative_ops, _MOVES[move])(topic, client, n=n)
    keep = ("title", "description", "hypothesis", "method", "why_novel", "scamper_move",
            "usual_approach", "what_changed", "combination", "revived_from")
    return {"topic": topic, "move": move, "demo": demo,
            "ideas": [{k: i.get(k) for k in keep if i.get(k)} for i in ideas]}


_STR = {"type": "string"}
TOOLS: List[Dict[str, Any]] = [
    {
        "name": "generate_ideas",
        "description": ("Generate novel research or product ideas on a topic with IdeaGraph's swarm of creative "
                        "agents. Each top idea comes with a Known / Adjacent / New label checked against real "
                        "papers, the closest paper, and ways to carry it out. Quick takes about a minute."),
        "inputSchema": {"type": "object", "required": ["topic"], "properties": {
            "topic": {**_STR, "description": "The field, problem or question, in plain words"},
            "effort": {"type": "string", "enum": ["quick", "balanced", "deep", "arena"], "default": "quick",
                       "description": "arena = up to 1000 small agents and a head-to-head arena (quote the "
                                      "cost first: about $2 on Haiku 4.5 for 1000 agents)"},
            "max_ideas": {"type": "integer", "minimum": 1, "maximum": 20, "default": 6},
            "agents": {"type": "integer", "minimum": 10, "maximum": 1000, "default": 1000,
                       "description": "arena only: how many agents"},
            "cost_cap_usd": {"type": "number", "minimum": 0.5, "maximum": 50, "default": 5,
                             "description": "arena only: stop spending at this many dollars"},
        }},
        "annotations": {"title": "Generate ideas", "readOnlyHint": True, "openWorldHint": True},
    },
    {
        "name": "check_novelty",
        "description": ("Check whether an idea is already published: searches arXiv, Semantic Scholar, OpenAlex, "
                        "Crossref and PubMed and labels it Known, Adjacent, New or Unchecked, citing only papers "
                        "the search returned."),
        "inputSchema": {"type": "object", "properties": {
            "title": {**_STR, "description": "The idea in one line"},
            "description": {**_STR, "description": "A few sentences on what is new and how it would be tested"},
            "topic": _STR,
            "use_model": {"type": "boolean", "default": True,
                          "description": "Let the configured AI refine the word-overlap label (one short call)"},
        }},
        "annotations": {"title": "Check novelty", "readOnlyHint": True, "openWorldHint": True},
    },
    {
        "name": "sharpen_idea",
        "description": ("Check an idea against real papers and, when it is Known or Adjacent, rewrite it so it "
                        "is clearly different from the closest paper, then check the rewrite. Says whether the "
                        "rewrite is further from the literature. Needs an AI provider."),
        "inputSchema": {"type": "object", "properties": {
            "title": {**_STR, "description": "The idea in one line"},
            "description": {**_STR, "description": "The hypothesis or a few sentences on the idea"},
            "method": {**_STR, "description": "How it would be done (optional)"},
            "topic": _STR,
        }},
        "annotations": {"title": "Sharpen idea", "readOnlyHint": True, "openWorldHint": True},
    },
    {
        "name": "search_papers",
        "description": "Search five free paper databases at once (arXiv, Semantic Scholar, OpenAlex, Crossref, PubMed), deduplicated and ranked by closeness to the query.",
        "inputSchema": {"type": "object", "required": ["query"], "properties": {
            "query": _STR, "limit": {"type": "integer", "minimum": 1, "maximum": 15, "default": 6}}},
        "annotations": {"title": "Search papers", "readOnlyHint": True, "openWorldHint": True},
    },
    {
        "name": "find_gaps",
        "description": ("Find research gaps on a topic from real papers: gaps the authors state themselves (quoted "
                        "word for word), findings that contradict each other, and method-by-domain combinations not "
                        "reported in the papers read. Each gap cites its papers, says whether later work may address "
                        "it, and with use_model comes with titles checked against the literature."),
        "inputSchema": {"type": "object", "required": ["topic"], "properties": {
            "topic": _STR, "max_gaps": {"type": "integer", "minimum": 1, "maximum": 12, "default": 8},
            "use_model": {"type": "boolean", "default": False,
                          "description": "Use the configured AI to read claims and write titles (costs a few calls)"}}},
        "annotations": {"title": "Find gaps", "readOnlyHint": True, "openWorldHint": True},
    },
    {
        "name": "creative_move",
        "description": ("Apply one creativity method to a topic: SCAMPER (substitute, combine, adapt, modify, put "
                        "to other use, eliminate, reverse), an option matrix of rarely tried combinations, or "
                        "reviving an idea the field dropped."),
        "inputSchema": {"type": "object", "required": ["topic"], "properties": {
            "topic": _STR,
            "move": {"type": "string", "enum": list(_MOVES), "default": "scamper"},
            "n": {"type": "integer", "minimum": 1, "maximum": 6, "default": 3}}},
        "annotations": {"title": "Creative move", "readOnlyHint": True, "openWorldHint": True},
    },
    {
        "name": "sample_size",
        "description": ("Compute a study's sample size in code, with the formula, inputs, steps and textbook source "
                        "shown: cross-sectional survey, cohort, two-arm or cluster randomised trial, or before-after "
                        "study; yes/no or numeric outcome; with drop-out allowance."),
        "inputSchema": {"type": "object", "required": ["design"], "properties": {
            "design": {"type": "string", "enum": ["cross_sectional", "cohort", "rct", "cluster_rct", "pre_post"]},
            "outcome_type": {"type": "string", "enum": ["binary", "continuous"], "default": "binary"},
            **{k: {"type": "number"} for k in ("alpha", "power", "confidence", "margin", "population", "p1", "p2",
                                               "delta", "sd", "cluster_size", "icc", "attrition")}}},
        "annotations": {"title": "Sample size", "readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "verify_references",
        "description": ("Check every DOI in a text against OpenAlex: does it resolve to a real paper, and is that "
                        "paper retracted? Use before handing over any reference list."),
        "inputSchema": {"type": "object", "required": ["text"], "properties": {"text": _STR}},
        "annotations": {"title": "Verify references", "readOnlyHint": True, "openWorldHint": True},
    },
]
HANDLERS: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {
    "generate_ideas": tool_generate_ideas,
    "check_novelty": tool_check_novelty,
    "sharpen_idea": tool_sharpen_idea,
    "search_papers": tool_search_papers,
    "find_gaps": tool_find_gaps,
    "creative_move": tool_creative_move,
    "sample_size": tool_sample_size,
    "verify_references": tool_verify_references,
}


# ── protocol ─────────────────────────────────────────────────────────────────

def _result(id_: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "result": result}


def _error(id_: Any, code: int, msg: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": msg}}


def call_tool(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """An MCP CallToolResult. Tool failures are results with isError, not
    protocol errors, so the model can read and recover from them."""
    fn = HANDLERS.get(name)
    if fn is None:
        return {"content": [{"type": "text", "text": f"Unknown tool: {name}"}], "isError": True}
    try:
        # Engine code may print progress; stdout carries the protocol, so
        # anything printed during a call goes to stderr instead.
        with contextlib.redirect_stdout(sys.stderr):
            out = fn(dict(args or {}))
    except ValueError as e:
        return {"content": [{"type": "text", "text": f"Invalid input: {e}"}], "isError": True}
    except Exception as e:  # noqa: BLE001
        traceback.print_exc(file=sys.stderr)
        return {"content": [{"type": "text", "text": f"{name} failed: {type(e).__name__}: {str(e)[:300]}"}],
                "isError": True}
    return {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=1)}],
            "structuredContent": out, "isError": False}


def handle(msg: Any) -> Optional[Dict[str, Any]]:
    """One JSON-RPC message in, the reply out (None for notifications)."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return _error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid Request")
    method, id_, params = msg["method"], msg.get("id"), msg.get("params") or {}
    is_note = "id" not in msg
    if method == "initialize":
        asked = str(params.get("protocolVersion") or "")
        ver = asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        return _result(id_, {
            "protocolVersion": ver,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "title": "IdeaGraph", "version": SERVER_VERSION},
            "instructions": ("IdeaGraph generates novel ideas and checks them against real papers. Use "
                             "generate_ideas for a topic, check_novelty before calling an idea new, find_gaps to "
                             "see what the literature leaves open. Never present an Unchecked idea as new."),
        })
    if is_note:
        return None                      # notifications/initialized, cancelled, …
    if method == "ping":
        return _result(id_, {})
    if method == "tools/list":
        return _result(id_, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(name, str) or not isinstance(args, dict):
            return _error(id_, -32602, "tools/call needs a name and an arguments object")
        return _result(id_, call_tool(name, args))
    if method in ("resources/list", "prompts/list"):
        return _result(id_, {method.split("/")[0]: []})
    return _error(id_, -32601, f"Method not found: {method}")


def serve(stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> None:
    """Read messages line by line; answer each tool call on its own thread so
    a long generate_ideas doesn't block pings."""
    lock = threading.Lock()

    def send(obj: Dict[str, Any]) -> None:
        with lock:
            stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
            stdout.flush()

    def work(m: Any) -> None:
        r = handle(m)
        if r is not None:
            send(r)

    threads: List[threading.Thread] = []
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            send(_error(None, -32700, "Parse error"))
            continue
        if isinstance(msg, list):          # batches are not part of the 2025-06 spec
            send(_error(None, -32600, "Batch requests are not supported"))
            continue
        if isinstance(msg, dict) and msg.get("method") == "tools/call":
            t = threading.Thread(target=work, args=(msg,), daemon=True)
            t.start()
            threads.append(t)
        else:
            work(msg)
    for t in threads:
        t.join()


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="IdeaGraph MCP server (stdio)")
    ap.add_argument("--list-tools", action="store_true", help="print the tools and exit")
    a = ap.parse_args(argv)
    if a.list_tools:
        for t in TOOLS:
            print(f"{t['name']:16} {t['description']}")
        return 0
    _load_env()
    real_stdout = sys.stdout
    sys.stdout = sys.stderr              # stray prints at import time must not corrupt the stream
    serve(sys.stdin, real_stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
