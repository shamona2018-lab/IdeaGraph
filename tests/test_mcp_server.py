"""
IdeaGraph as an MCP server (mcp_server.py): protocol handshake, tool list,
each tool on the stand-in model / recorded papers, and the stdio transport.
Nothing touches the network.
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys

import pytest

import mcp_server as ms

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures", "literature")


def _rpc(method, params=None, id_=1):
    m = {"jsonrpc": "2.0", "method": method, "id": id_}
    if params is not None:
        m["params"] = params
    return m


def _call(name, **args):
    r = ms.handle(_rpc("tools/call", {"name": name, "arguments": args}))
    res = r["result"]
    return res, (res.get("structuredContent") or {})


@pytest.fixture(autouse=True)
def _no_provider(monkeypatch):
    import novelty_swarm_ui as ui
    monkeypatch.setattr(ui, "provider_ready", lambda: False)


# ── protocol ─────────────────────────────────────────────────────────────────

def test_initialize_negotiates_version_and_advertises_tools():
    r = ms.handle(_rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                      "clientInfo": {"name": "t", "version": "0"}}))
    res = r["result"]
    assert res["protocolVersion"] == "2025-03-26"
    assert "tools" in res["capabilities"]
    assert res["serverInfo"]["name"] == "ideagraph"
    # An unknown version gets the newest one the server speaks.
    r2 = ms.handle(_rpc("initialize", {"protocolVersion": "1999-01-01"}))
    assert r2["result"]["protocolVersion"] == ms.PROTOCOL_VERSIONS[0]


def test_notifications_get_no_reply_and_ping_works():
    assert ms.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert ms.handle(_rpc("ping"))["result"] == {}


def test_tools_list_has_six_tools_with_valid_schemas():
    tools = ms.handle(_rpc("tools/list"))["result"]["tools"]
    names = [t["name"] for t in tools]
    assert names == ["generate_ideas", "check_novelty", "sharpen_idea", "search_papers", "find_gaps", "creative_move",
                     "sample_size", "verify_references"]
    for t in tools:
        assert t["description"] and t["inputSchema"]["type"] == "object"
        assert set(t["inputSchema"].get("required", [])) <= set(t["inputSchema"]["properties"])
        assert t["name"] in ms.HANDLERS


def test_bad_requests_get_json_rpc_errors():
    assert ms.handle({"method": "ping", "id": 1})["error"]["code"] == -32600
    assert ms.handle(_rpc("nope"))["error"]["code"] == -32601
    assert ms.handle(_rpc("tools/call", {"name": 3}))["error"]["code"] == -32602


def test_tool_errors_are_results_the_model_can_read():
    res, _ = _call("generate_ideas")
    assert res["isError"] and "topic is required" in res["content"][0]["text"]
    res, _ = _call("no_such_tool")
    assert res["isError"]
    res, _ = _call("creative_move", topic="x", move="telepathy")
    assert res["isError"] and "move must be one of" in res["content"][0]["text"]


# ── tools ────────────────────────────────────────────────────────────────────

def test_generate_ideas_runs_the_swarm_and_flags_demo():
    res, out = _call("generate_ideas", topic="early sepsis detection in emergency rooms",
                     effort="quick", max_ideas=4)
    assert not res["isError"]
    assert out["demo"] is True and "stand-in" in out["note"]
    assert 1 <= len(out["ideas"]) <= 4
    for i in out["ideas"]:
        assert i["title"] and i["novelty_label"] in ("Known", "Adjacent", "New", "Unchecked")
    # Papers are offline in tests, so nothing may be called New.
    assert all(i["novelty_label"] == "Unchecked" for i in out["ideas"])
    assert json.loads(res["content"][0]["text"]) == out


def test_check_novelty_offline_is_unchecked_never_new():
    res, out = _call("check_novelty", title="Graph neural networks for drug repurposing",
                     description="Rank approved drugs for rare diseases with a knowledge-graph GNN.")
    assert not res["isError"]
    assert out["label"] == "Unchecked" and out["closest_papers"] == []
    assert "not that the idea is new" in out["note"]


def _recorded_pubmed(monkeypatch):
    """Only PubMed answers (with its recorded records); the other four are down."""
    import prior_art as pa
    from tools import circuit_breaker as cb
    from tools import pubmed as pm

    class _R:
        def __init__(self, body):
            self.status_code, self.text = 200, body

    def get(url, params=None, **k):
        name = "pubmed_esearch.json" if "esearch" in url else "pubmed_efetch.xml"
        with open(os.path.join(FIX, name), encoding="utf-8") as fh:
            return _R(fh.read())

    def down(*a, **k):
        raise pa.SourceDown("network error: proxy refused")
    cb.reset_all()
    pm.clear_cache()
    monkeypatch.setattr(pm, "_MIN_GAP", 0.0)
    monkeypatch.setattr(pm._SESSION, "get", get)
    for src in ("arxiv", "semantic_scholar", "openalex", "crossref"):
        monkeypatch.setitem(pa._ADAPTERS, src, down)
    monkeypatch.setenv("IDEAGRAPH_LIT_LIVE", "1")
    monkeypatch.setattr(pa, "_dense_similarities", lambda t, c: None, raising=False)


def test_check_novelty_with_pubmed_cites_only_returned_papers(monkeypatch):
    _recorded_pubmed(monkeypatch)
    res, out = _call("check_novelty", title="Graph foundation model for zero-shot drug repurposing",
                     description="A graph neural network ranks drugs for diseases with no treatments.",
                     use_model=False)
    assert not res["isError"]
    assert out["label"] in ("Known", "Adjacent", "New")
    assert out["sources_searched"] == ["pubmed"]
    recorded = {"Graph neural networks driven acceleration in drug discovery",
                "Knowledge mapping of graph neural networks for drug discovery: a bibliometric and visualized analysis",
                "A foundation model for clinician-centered drug repurposing"}
    assert out["closest_papers"] and {p["title"] for p in out["closest_papers"]} <= recorded
    assert all(p["url"].startswith("https://pubmed.ncbi.nlm.nih.gov/") for p in out["closest_papers"])


def test_search_papers_returns_ranked_pubmed_hits(monkeypatch):
    _recorded_pubmed(monkeypatch)
    res, out = _call("search_papers", query="graph neural networks drug repurposing", limit=3)
    assert not res["isError"] and out["via"] == "live" and out["sources_answered"] == ["pubmed"]
    sims = [p["similarity"] for p in out["papers"]]
    assert len(sims) == 3 and sims == sorted(sims, reverse=True)


def test_find_gaps_offline_says_why_it_found_nothing():
    res, out = _call("find_gaps", topic="microplastics in drinking water")
    assert not res["isError"]
    assert out["gaps"] == [] and out["papers_read"] == 0
    assert out["notes"]


def test_creative_move_scamper_on_stand_in_model():
    res, out = _call("creative_move", topic="reducing food waste in restaurants", move="scamper", n=2)
    assert not res["isError"] and out["demo"] is True
    assert 1 <= len(out["ideas"]) <= 2 and all(i.get("title") for i in out["ideas"])


# ── transport ────────────────────────────────────────────────────────────────

def test_stdio_serve_answers_line_by_line():
    msgs = [_rpc("initialize", {"protocolVersion": "2025-06-18"}, 1),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            _rpc("tools/list", None, 2),
            _rpc("tools/call", {"name": "check_novelty", "arguments": {"title": "x y z"}}, 3)]
    inp = io.StringIO("\n".join(json.dumps(m) for m in msgs) + "\nnot json\n")
    out = io.StringIO()
    ms.serve(inp, out)
    replies = [json.loads(x) for x in out.getvalue().splitlines()]
    by_id = {r.get("id"): r for r in replies}
    assert set(by_id) == {1, 2, 3, None}
    assert by_id[None]["error"]["code"] == -32700
    assert by_id[3]["result"]["structuredContent"]["label"] == "Unchecked"


def test_server_process_speaks_mcp_over_stdio(tmp_path):
    env = {**os.environ, "IDEAGRAPH_LIT_LIVE": "0", "IDEAGRAPH_PROVIDER": "none",
           "IDEAGRAPH_LIT_CACHE_DIR": str(tmp_path), "IDEAGRAPH_PAPER_INDEX": str(tmp_path / "i.jsonl")}
    msgs = [_rpc("initialize", {"protocolVersion": "2025-06-18"}, 1), _rpc("tools/list", None, 2)]
    p = subprocess.run([sys.executable, os.path.join(ROOT, "mcp_server.py")],
                       input="\n".join(json.dumps(m) for m in msgs) + "\n",
                       capture_output=True, text=True, timeout=120, cwd=str(tmp_path), env=env)
    lines = [json.loads(x) for x in p.stdout.splitlines() if x.strip()]
    assert [r["id"] for r in lines] == [1, 2], p.stderr[-2000:]
    assert len(lines[1]["result"]["tools"]) == 8


def test_repo_registers_the_server_for_claude_code():
    with open(os.path.join(ROOT, ".mcp.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    srv = cfg["mcpServers"]["ideagraph"]
    assert srv["args"] == ["mcp_server.py"]


# ── installed skills ─────────────────────────────────────────────────────────

SKILLS = ("novelty-check", "gap-mine", "creative-ops", "ideate")


@pytest.mark.parametrize("name", SKILLS)
def test_skill_is_installed_with_front_matter(name):
    p = os.path.join(ROOT, ".claude", "skills", name, "SKILL.md")
    with open(p, encoding="utf-8") as fh:
        text = fh.read()
    assert text.startswith("---\n")
    head = text.split("---", 2)[1]
    assert f"name: {name}" in head and "description:" in head
    # Each skill names the MCP tools it calls, and they exist.
    used = set(__import__("re").findall(r"mcp__ideagraph__(\w+)", text))
    assert used and used <= set(ms.HANDLERS)
    # The shared rule: never invent a reference.
    assert "cite" in text.lower()
