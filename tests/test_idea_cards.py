"""Phase 1 idea cards: novelty label, method routes, one-line why, live
previews, and the card UI. See idea_cards.py and docs/idea-engine/plan.md."""
from __future__ import annotations

import json
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest

import idea_cards as ic


def _p(title, sim, via="live", year=2024, url="https://arxiv.org/abs/1"):
    return {"title": title, "similarity": sim, "via": via, "year": year, "url": url,
            "source": "arxiv", "abstract": "abstract of " + title}


LIVE = {"via": "live", "answered": ["arxiv", "openalex"]}


class _Client:
    """Returns canned replies in order and records each prompt."""
    is_configured = True

    def __init__(self, *replies, ok=True):
        self.replies = list(replies)
        self.prompts = []
        self.ok = ok

    def call(self, system, user, **kw):
        self.prompts.append((system, user, kw))
        text = self.replies.pop(0) if self.replies else ""
        return SimpleNamespace(success=self.ok, text=text if isinstance(text, str) else json.dumps(text))


# ── lexical label ────────────────────────────────────────────────────────────

def test_unchecked_when_no_source_answered():
    lab = ic.lexical_label([], {"via": "live", "answered": []})
    assert lab["label"] == "unchecked" and lab["closest"] == []
    # Offline-index neighbours are never a check.
    lab = ic.lexical_label([_p("x", 0.9, via="offline_index")], {"via": "offline_index"})
    assert lab["label"] == "unchecked"


def test_answered_with_nothing_close_is_new():
    lab = ic.lexical_label([], LIVE)
    assert lab["label"] == "new" and lab["sources"] == ["arxiv", "openalex"]
    lab = ic.lexical_label([_p("far away", 0.05)], LIVE)
    assert lab["label"] == "new" and "far away" in lab["why"]


@pytest.mark.parametrize("sim,label", [(0.80, "known"), (ic.KNOWN_AT, "known"),
                                       (0.30, "adjacent"), (ic.ADJACENT_AT - 0.01, "new")])
def test_lexical_bands(sim, label):
    lab = ic.lexical_label([_p("close", sim)], LIVE)
    assert lab["label"] == label
    assert lab["closest"][0]["title"] == "close"


def test_cached_papers_count_as_checked():
    lab = ic.lexical_label([_p("close", 0.6, via="cache")], {"via": "cache"})
    assert lab["label"] == "known"


# ── model-refined label ──────────────────────────────────────────────────────

IDEA = {"title": "Bird-flock routing for drones", "hypothesis": "h", "method": "m"}


def test_model_label_cites_only_given_papers():
    papers = [_p("Paper one", 0.2), _p("Paper two", 0.3)]
    cl = _Client({"label": "known", "closest": "P2", "why_new": "Already done in [P2] with drones."})
    lab = ic.check_novelty(IDEA, papers, LIVE, cl, topic="drones")
    assert lab["label"] == "known" and lab["method"] == "model"
    assert lab["closest"][0]["title"] == "Paper two"
    assert "“Paper two”" in lab["why"] and "[P2]" not in lab["why"]
    # The prompt listed the papers as [P1], [P2] and nothing else.
    assert "[P1] Paper one" in cl.prompts[0][1] and "[P3]" not in cl.prompts[0][1]


def test_model_cannot_invent_a_reference():
    papers = [_p("Paper one", 0.1)]
    cl = _Client({"label": "new", "closest": "P7", "why_new": "Unlike [P7] and [P1], it adds a twist."})
    lab = ic.check_novelty(IDEA, papers, LIVE, cl)
    assert lab["label"] == "new"
    assert "P7" not in lab["why"] and "“Paper one”" in lab["why"]


def test_known_without_a_real_closest_paper_falls_back():
    # The model says "known" but points at nothing; with no lexical closest
    # either (answered, zero papers) the lexical label stands.
    cl = _Client({"label": "known", "closest": "none", "why_new": "x"})
    assert ic.check_novelty(IDEA, [], LIVE, cl)["label"] == "new"
    assert cl.prompts == []        # no papers to show, so no call at all


@pytest.mark.parametrize("reply", ["not json", {"label": "maybe"}, {}])
def test_bad_model_answer_keeps_lexical(reply):
    papers = [_p("Close one", 0.6)]
    lab = ic.check_novelty(IDEA, papers, LIVE, _Client(reply))
    assert lab["label"] == "known" and lab["method"] == "lexical"


def test_unchecked_never_calls_the_model():
    cl = _Client({"label": "new"})
    assert ic.check_novelty(IDEA, [], {"answered": []}, cl)["label"] == "unchecked"
    assert cl.prompts == []


def test_model_override_is_passed_through():
    cl = _Client({"label": "adjacent", "closest": "P1", "why_new": "Close to [P1]."})
    ic.check_novelty(IDEA, [_p("A", 0.3)], LIVE, cl, model_override="claude-haiku-4-5")
    assert cl.prompts[0][2]["model_override"] == "claude-haiku-4-5"


# ── method routes ────────────────────────────────────────────────────────────

ROUTES = {"plain_summary": "Drones copy birds. They avoid crashes.",
          "routes": [{"name": f"Route {k}", "approach": "do it", "tradeoff": "t", "data_needed": "d",
                      "main_risk": "r", "first_experiment": "e", "effort": eff}
                     for k, eff in ((1, "low"), (2, "Medium"), (3, "huge"), (4, "high"))]}


def test_design_routes_cleans_and_caps():
    out = ic.design_routes(IDEA, "drones", _Client(ROUTES))
    assert [r["name"] for r in out["routes"]] == ["Route 1", "Route 2", "Route 3"]
    assert [r["effort"] for r in out["routes"]] == ["low", "medium", ""]
    assert out["routes"][0]["trade_off"] == "t"          # old "tradeoff" key is accepted
    assert out["plain_summary"].startswith("Drones copy birds")


@pytest.mark.parametrize("reply", ["prose", {"routes": []}, {"routes": [{"name": "", "approach": ""}]}])
def test_design_routes_returns_none_rather_than_fake(reply):
    assert ic.design_routes(IDEA, "t", _Client(reply)) is None


def test_design_routes_without_client():
    assert ic.design_routes(IDEA, "t", None) is None
    assert ic.design_routes(IDEA, "t", _Client(ROUTES, ok=False)) is None


# ── one-line why ─────────────────────────────────────────────────────────────

def test_one_line_why_prefers_checked_label():
    c = {"novelty": {"label": "new", "why": "No close paper found. Second sentence."}, "angle": "a"}
    assert ic.one_line_why(c) == "No close paper found."


def test_one_line_why_falls_back_to_angle_then_operator():
    assert ic.one_line_why({"novelty": {"label": "unchecked"}, "angle": "Treats noise as signal"}) \
        == "It treats noise as signal"
    why = "Produced by the Heretic agent, which targets a settled belief. Novelty review: revise."
    assert ic.one_line_why({"why_novel": why}) == "It targets a settled belief."


def test_first_sentence_caps_words():
    long = " ".join(["word"] * 50) + "."
    out = ic.first_sentence(long)
    assert out.endswith("…") and len(out.split()) == ic.WHY_MAX_WORDS


# ── swarm integration ────────────────────────────────────────────────────────

@pytest.fixture
def demo():
    import novelty_swarm_ui as ui
    return ui.demo_client()


def _fake_search(monkeypatch, papers, status):
    import literature

    def fake(self, query, limit=6, *, agent="", purpose=""):
        self.log.append({"agent": agent, "purpose": purpose, "query": query, **status})
        return [dict(p) for p in papers], dict(status)
    monkeypatch.setattr(literature.LiteratureTool, "search_with_status", fake)


def test_quick_run_labels_routes_and_streams(monkeypatch, demo):
    import novelty_swarm as ns
    import novelty_swarm_ui as ui
    _fake_search(monkeypatch, [_p("A close paper about batteries", 0.3)], LIVE)
    events = []
    res = ns.run_swarm("battery recycling", ui.config_for("quick"), claude_client=demo, on_event=events.append)
    assert res.candidates
    top = res.candidates[0]
    assert top.novelty["label"] in ("known", "adjacent", "new")
    assert top.novelty["closest"][0]["title"] == "A close paper about batteries"
    assert len(top.routes) == 3 and top.plain_summary
    assert top.why_new and len(top.why_new.split()) <= ic.WHY_MAX_WORDS
    # Stamped onto the idea for exports and share pages.
    assert top.idea["method_routes"] == top.routes and top.idea["novelty_check"]["label"] == top.novelty["label"]
    assert top.idea["novelty_label"] == ic.LABEL_STYLE[top.novelty["label"]]["text"]    # same as PR #23
    assert top.idea["execution_meta"]["swarm"]["why_new"] == top.why_new
    # Ideas without a route call simply have none.
    k = ui.config_for("quick").routes_top_k
    assert all(not c.routes for c in res.candidates[k:])
    # Scouts report their drafts as they finish.
    previews = [e for e in events if e.get("phase") == "skill" and e.get("preview")]
    assert previews and previews[0]["preview"][0]["title"]
    assert any(e.get("phase") == "novelty" for e in events) and any(e.get("phase") == "routes" for e in events)


def test_offline_run_labels_unchecked_never_new(monkeypatch, demo):
    import novelty_swarm as ns
    import novelty_swarm_ui as ui
    _fake_search(monkeypatch, [_p("index neighbour", 0.9, via="offline_index")],
                 {"via": "offline_index", "answered": []})
    res = ns.run_swarm("battery recycling", ui.config_for("quick"), claude_client=demo)
    assert res.candidates and all(c.novelty["label"] == "unchecked" for c in res.candidates)


def test_cards_off_by_default_config():
    cfg = __import__("novelty_swarm").SwarmConfig()
    assert cfg.novelty_label_k == 0 and cfg.routes_top_k == 0


def test_card_model_only_for_claude_clients(monkeypatch, demo):
    """The stand-in is an OpenAI-compatible client: no Claude model override."""
    import novelty_swarm as ns
    import novelty_swarm_ui as ui
    seen = []
    real = ic.design_routes

    def spy(idea, topic, client, **kw):
        seen.append(kw)
        return real(idea, topic, client, **kw)
    monkeypatch.setattr(ic, "design_routes", spy)
    ns.run_swarm("t", ui.config_for("quick"), claude_client=demo)
    assert seen and all("model_override" not in kw for kw in seen)


# ── card UI pieces ───────────────────────────────────────────────────────────

def test_share_text_carries_label_and_routes():
    import novelty_swarm_ui as ui
    cand = {"idea": {"title": "T", "hypothesis": "H"}, "why_new": "Nobody did X.",
            "novelty": {"label": "new", "closest": [{"title": "P", "year": 2023, "url": "https://x.org"}]},
            "routes": ROUTES["routes"][:2], "plain_summary": "Plain."}
    text = ui.idea_share_text("topic", cand)
    assert "🟢 **New**: Nobody did X." in text and "Closest paper: P (2023) https://x.org" in text
    assert "**Ways to do it**" in text and "Route 2" in text and "Plain." in text


def test_label_of_defaults_and_not_searched():
    import novelty_swarm_ui as ui
    assert ui.label_of({})["key"] == "unchecked"
    assert "Not checked" in ui.label_of({"novelty": {"label": "unchecked", "method": "not_searched"}})["note"]
    assert ui.label_of({"idea": {"novelty_label": {"label": "known"}}})["text"] == "Known"
    assert ui.label_of({"idea": {"novelty_label": "Adjacent"}})["key"] == "adjacent"     # PR #23 style
    assert ic.label_key("New") == "new" and ic.label_key({"label": "known"}) == "known" and ic.label_key("x") == ""


def test_routes_and_badge_html_escape():
    import novelty_swarm_ui as ui
    html_ = ui.routes_html([{"name": "<b>x</b>", "approach": "a & b", "effort": "low"}])
    assert "&lt;b&gt;x&lt;/b&gt;" in html_ and "a &amp; b" in html_ and "low effort" in html_
    assert ui.routes_html([]) == ""
    badge = ui.novelty_badge_html({"novelty": {"label": "known", "sources": ["arxiv"],
                                               "closest": [{"title": "<i>t</i>", "url": "javascript:x"}]}})
    assert "&lt;i&gt;t&lt;/i&gt;" in badge and "javascript" not in badge and "searched arxiv" in badge


def test_preview_markdown():
    import novelty_swarm_ui as ui
    md = ui.preview_markdown([{"title": f"T{i}", "hypothesis": "h " * 200} for i in range(10)], limit=3)
    assert md.startswith("**First ideas (10)") and "… and 7 more" in md and md.count("- **T") == 3


def test_progress_view_has_a_card_stage():
    import novelty_swarm_ui as ui
    f, t = ui.progress_view([{"phase": "routes"}])
    assert "real papers" in t and 0.88 < f < 0.96


APP = Path(__file__).resolve().parent / "_swarm_app.py"


@pytest.fixture
def stub_client(monkeypatch):
    from tools import stub_llm
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    srv = stub_llm.serve(port)
    import config, claude_provider, novelty_swarm
    monkeypatch.setattr(config, "PROVIDER", "kimi", raising=False)
    monkeypatch.setattr(config, "KIMI_BASE_URL", f"http://127.0.0.1:{port}/v1", raising=False)
    monkeypatch.setenv("KIMI_API_KEY", "sk-local-stub")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    client = claude_provider.get_claude_client(reload=True)
    monkeypatch.setattr(novelty_swarm, "_resolve_client", lambda c: client)
    yield client
    srv.shutdown()


def test_panel_shows_plain_cards_with_share_per_idea(stub_client, monkeypatch):
    from streamlit.testing.v1 import AppTest
    _fake_search(monkeypatch, [_p("A close paper", 0.3)], LIVE)
    at = AppTest.from_file(str(APP), default_timeout=300).run()
    at.radio(key="_swarm_preset").set_value("quick")
    at.button(key="_swarm_run").click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    text = " ".join(str(m.value) for m in at.markdown)
    assert "Ways to do it" in text and "Why this is new." in text and "Closest paper" in text
    n = sum(1 for b in at.button if str(b.key or "").startswith("_swarm_up_"))
    downloads = [w for w in at.get("download_button") if str(w.key or "").startswith("_swarm_card_")]
    assert n > 0 and len(downloads) == n
