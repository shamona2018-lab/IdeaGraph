"""
Round two of the swarm: the literature scout, the grounding gate, the
plain-language progress view, the share card and the web-search call on the
Anthropic client. No network, no real LLM.
"""
from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

import novelty_swarm as ns
import novelty_swarm_ui as ui
from novelty_swarm import SwarmCandidate, SwarmConfig, SwarmSkill


class _Resp:
    def __init__(self, text, success=True):
        self.text, self.success, self.error, self.cost_usd = text, success, None if success else "fail", 0.0


GOOD_GROUND = {
    "baseline_to_beat": "Fine-tuned BioBERT at 0.71 macro-F1 on MedMentions",
    "impact_claim": "Hospital coders would cut review time because the model flags only uncertain codes",
    "falsification_criterion": "Refuted if macro-F1 gain over BioBERT is below 2 points across 3 seeds",
    "baseline_likely_wins": False, "why": "the baseline is strong but misses rare codes",
}

PAPERS = [{"title": "Prompt-tuned BioBERT for few-shot clinical NER", "year": 2025,
           "url": "https://arxiv.org/abs/2501.00001", "finding": "beats fine-tuning at 8 shots"}]


class _Client:
    """Answers by role. Ideas whose title contains WEAK get a grounding that
    says the cheap baseline would win; NOFILL gets an empty grounding."""

    def __init__(self, web=True):
        self.calls = []
        self.web = web
        self.web_calls = 0

    def is_configured(self):
        return True

    def web_search(self, prompt, max_uses=2, max_tokens=1500, model_override=None):
        self.web_calls += 1
        if not self.web:
            return {"success": False, "error": "no"}
        return {"success": True, "searches": 1, "cost_usd": 0.02,
                "sources": [{"title": PAPERS[0]["title"], "url": PAPERS[0]["url"]}],
                "text": json.dumps({"papers": PAPERS})}

    def call(self, system, user, **kw):
        role = ("ground" if "grounding agent" in system else
                "judge" if "judge agent" in system else
                "fence" if "consensus agent" in system else "other")
        self.calls.append((role, user))
        if role == "ground":
            title = next((l for l in user.splitlines() if l.startswith("Title:")), "Title: ")[7:]
            if "NOFILL" in title:
                return _Resp("{}")
            g = dict(GOOD_GROUND, baseline_likely_wins="WEAK" in title)
            return _Resp(json.dumps(g))
        if role == "judge":
            return _Resp(json.dumps({"novelty": 0.6, "feasibility": 0.6, "impact": 0.6,
                                     "clarity": 0.6, "rigor": 0.6}))
        if role == "fence":
            return _Resp(json.dumps({"obvious": [{"title": "Fine-tune BERT on notes", "summary": "x"}]}))
        return _Resp("{}")


WORDS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel",
         "india", "juliet", "kilo", "lima"]


@pytest.fixture
def skills(monkeypatch):
    seen = {}

    def resolver(skill: SwarmSkill):
        def fn(topic, claude_client=None, n=1, **kw):
            seen.setdefault(skill.id, []).append(topic)
            w = WORDS[list(ns.SKILLS).index(skill.id)]
            tag = {"heretic": " WEAK", "inversion": " NOFILL"}.get(skill.id, "")
            return [{"title": f"{w} {w} idea {i}{tag}", "motivation": f"{w} motivation " * 3,
                     "hypothesis": "h", "method": f"{w} method {i} " * 4, "expected_outcome": "o",
                     "risk_assessment": "r", "topic": topic} for i in range(n)]
        return fn

    monkeypatch.setattr(ns, "_resolve_skill_fn", resolver)
    return seen


# ── Grounding gate ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("baseline,ok", [
    ("existing methods", False),
    ("The standard approach used today", False),
    ("prompting the model with examples", False),
    ("", False),
    ("BM25 retrieval over abstracts", True),
    ("fine-tuned BioBERT at 0.71 F1", True),
    ("state of the art methods like Med-PaLM", True),
    ("retrieval with Contriever embeddings", True),
])
def test_baseline_must_be_concrete(baseline, ok):
    assert ("baseline" not in ns.grounding_gaps({"baseline_to_beat": baseline})) is ok


def test_impact_needs_a_mechanism_and_falsification_needs_words():
    gaps = ns.grounding_gaps({"impact_claim": "this would be very important for the whole field",
                              "falsification_criterion": "if worse"})
    assert "impact" in gaps and "falsification" in gaps
    assert ns.grounding_gaps(dict(GOOD_GROUND)) == []
    assert ns.grounded_score(dict(GOOD_GROUND)) == 1.0
    assert ns.grounded_score({}) == 0.0


def test_apply_grounding_fills_only_missing_fields():
    c = SwarmCandidate(idea={"title": "t", "baseline_to_beat": "LoRA-tuned Llama-3 8B at 62% accuracy"},
                       skill="analogy")
    ns.apply_grounding(c, dict(GOOD_GROUND))
    assert c.idea["baseline_to_beat"] == "LoRA-tuned Llama-3 8B at 62% accuracy"   # already concrete
    assert c.idea["impact_claim"] == GOOD_GROUND["impact_claim"]
    assert c.idea["falsification_criterion"] == GOOD_GROUND["falsification_criterion"]
    assert c.idea["baseline_likely_wins"] is False and c.idea["grounding_note"]


def test_ground_prompt_offers_recent_papers_as_baselines():
    p = ns._ground_prompt({"title": "x"}, "topic", PAPERS)
    assert PAPERS[0]["title"] in p and "baseline_likely_wins" in p


def test_swarm_grounds_and_prunes(skills):
    cfg = SwarmConfig(n_per_skill=1, judge=True, crossover_pairs=0, ground_top_k=12)
    res = ns.run_swarm("clinical NLP", cfg, claude_client=_Client())
    kept_titles = [c.title for c in res.candidates]
    pruned_titles = [c.title for c in res.pruned]
    # WEAK (baseline wins) and NOFILL (still ungrounded) ideas leave the list,
    # but never below the floor.
    assert sorted(pruned_titles) == ["bravo bravo idea 0 WEAK", "charlie charlie idea 0 NOFILL"]
    assert len(res.candidates) == 10 >= ns.MIN_KEEP_AFTER_PRUNE
    assert not any("WEAK" in t or "NOFILL" in t for t in kept_titles)
    top = res.candidates[0]
    assert ns.grounding_gaps(top.idea) == [] and top.scores["grounded"] == 1.0
    assert "grounded" in top.idea["execution_meta"]["swarm"]["scores"]
    d = res.to_dict()
    assert d["pruned"] and json.dumps(d)
    assert any(e["phase"] == "ground" for e in res.events)


def test_swarm_without_prune_keeps_everything(skills):
    cfg = SwarmConfig(n_per_skill=1, judge=True, crossover_pairs=0, ground_top_k=12,
                      ground_prune=False)
    res = ns.run_swarm("clinical NLP", cfg, claude_client=_Client())
    assert not res.pruned and len(res.candidates) == 12
    # Grounded ideas outrank the ones that failed the gate.
    assert res.candidates[0].scores["grounded"] > min(c.scores["grounded"] for c in res.candidates)


# ── Literature scout ─────────────────────────────────────────────────────────

def test_scout_prefers_web_search():
    c = _Client()
    papers, src = ns.scout_literature("clinical NLP", c, 5)
    assert src == "web_search" and papers[0]["title"] == PAPERS[0]["title"]
    assert papers[0]["seen_in_search"] is True and c.web_calls == 1


def test_scout_falls_back_to_paper_apis(monkeypatch):
    monkeypatch.setattr(ns, "_lit_from_paper_apis", lambda topic, n: [dict(PAPERS[0], source="arxiv")])
    papers, src = ns.scout_literature("clinical NLP", _Client(web=False), 5)
    assert src == "paper_search" and papers
    monkeypatch.setattr(ns, "_lit_from_paper_apis", lambda topic, n: [])
    assert ns.scout_literature("clinical NLP", _Client(web=False), 5) == ([], "")


def test_scout_keeps_raw_results_when_model_answers_in_prose():
    class _Prose(_Client):
        def web_search(self, prompt, **kw):
            return {"success": True, "text": "Here are some papers...",
                    "sources": [{"title": "A real paper", "url": "https://x.org/1"}]}
    papers, src = ns.scout_literature("t", _Prose(), 5)
    assert src == "web_search" and papers[0]["title"] == "A real paper"


def test_literature_reaches_fence_and_scouts(skills, monkeypatch, tmp_path):
    monkeypatch.setenv("IDEAGRAPH_PAPER_INDEX", str(tmp_path / "idx.jsonl"))
    c = _Client()
    cfg = SwarmConfig(skills=("analogy", "extremum"), n_per_skill=1, crossover_pairs=0,
                      fence=True, literature=True)
    res = ns.run_swarm("clinical NLP", cfg, claude_client=c)
    assert res.literature_source == "web_search" and res.literature
    fence_prompt = next(u for r, u in c.calls if r == "fence")
    assert PAPERS[0]["title"] in fence_prompt
    assert all("already published" in t for ts in skills.values() for t in ts)
    # Recent papers join the offline evidence index.
    assert PAPERS[0]["title"] in (tmp_path / "idx.jsonl").read_text()
    assert res.to_dict()["literature"][0]["title"] == PAPERS[0]["title"]


def test_estimate_counts_new_stages():
    base = SwarmConfig()
    more = SwarmConfig(literature=True, ground_top_k=10)
    assert ui.estimate_calls(more) == ui.estimate_calls(base) + 11


# ── Progress view and share card ─────────────────────────────────────────────

def test_progress_view_explains_each_stage():
    assert ui.progress_view([]) == (0.0, "Starting the agents")
    f1, t1 = ui.progress_view([{"phase": "literature"}])
    assert "recent papers" in t1
    evs = [{"phase": "scout"}] + [{"phase": "skill"}] * 6
    f2, t2 = ui.progress_view(evs, n_agents=12)
    assert "6 of 12" in t2 and f1 < f2 < 0.55
    f3, t3 = ui.progress_view(evs + [{"phase": "ground"}])
    assert "baseline" in t3 and f3 > f2
    assert ui.progress_view([{"phase": "done"}])[0] == 1.0
    assert ui.progress_view([{"phase": "done", "ok": False}])[1] == "Finished without ideas"


def test_share_text_has_the_essentials():
    cand = {"idea": dict(GOOD_GROUND, title="Bee routing", hypothesis="H", method="m " * 400)}
    txt = ui.idea_share_text("swarm robotics", cand)
    assert txt.startswith("**Bee routing**") and "swarm robotics" in txt
    assert "Baseline to beat:" in txt and "What would prove it wrong:" in txt
    assert "…" in txt and len(txt) < 2000


# ── Web search on the Anthropic client ───────────────────────────────────────

def test_claude_client_web_search_parses_sources_and_bills_searches():
    from claude_provider import ClaudeClient, WEB_SEARCH_TOOL
    c = ClaudeClient(api_key="sk-ant-test", base_url="https://api.anthropic.com", call_budget=10)
    body = {
        "content": [
            {"type": "server_tool_use", "name": "web_search", "input": {"query": "q"}},
            {"type": "web_search_tool_result", "content": [
                {"type": "web_search_result", "title": "Paper A", "url": "https://a.org", "page_age": "2025"},
                {"type": "web_search_result", "title": "Paper A again", "url": "https://a.org"}]},
            {"type": "text", "text": '{"papers": []}'},
        ],
        "usage": {"input_tokens": 1000, "output_tokens": 100,
                  "server_tool_use": {"web_search_requests": 2}},
    }
    resp = MagicMock(status_code=200)
    resp.json.return_value = body
    with patch.object(c._session, "post", return_value=resp) as post:
        out = c.web_search("find papers", max_uses=2, model_override="claude-haiku-4-5")
    sent = post.call_args.kwargs["json"]
    assert sent["tools"][0]["type"] == WEB_SEARCH_TOOL and sent["model"] == "claude-haiku-4-5"
    assert out["success"] and out["searches"] == 2
    assert out["sources"] == [{"title": "Paper A", "url": "https://a.org", "page_age": "2025"}]
    # $1/M in + $5/M out on Haiku, plus $0.01 per search.
    assert out["cost_usd"] == pytest.approx(0.001 + 0.0005 + 0.02)
    assert c.usage_totals["cost_usd"] == pytest.approx(out["cost_usd"])


def test_claude_client_web_search_error_refunds_budget():
    from claude_provider import ClaudeClient
    c = ClaudeClient(api_key="sk-ant-test", call_budget=1)
    resp = MagicMock(status_code=400, text="bad tool")
    with patch.object(c._session, "post", return_value=resp):
        out = c.web_search("q")
    assert not out["success"] and "400" in out["error"] and c.remaining_budget == 1
