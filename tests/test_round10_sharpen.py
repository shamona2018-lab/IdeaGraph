"""Round ten: three searches per labelled idea, and sharpening Known /
Adjacent ideas past their closest paper (docs/idea-engine/round10.md).
Nothing here touches the network or a paid model."""
from __future__ import annotations

import json
from typing import Any, Dict, List

import pytest

import idea_cards
import novelty_swarm as ns


class _Resp:
    def __init__(self, text: str, success: bool = True):
        self.text = text
        self.success = success


class _Client:
    """Answers each prompt with the next scripted JSON and records prompts."""
    is_configured = True

    def __init__(self, answers: List[Dict[str, Any]]):
        self.answers = list(answers)
        self.prompts: List[str] = []

    def call(self, system: str = "", user: str = "", **kw: Any) -> _Resp:
        self.prompts.append(user)
        return _Resp(json.dumps(self.answers.pop(0)) if self.answers else "")


IDEA = {"title": "Graph neural networks repurpose approved drugs for rare diseases",
        "hypothesis": "A GNN over the drug-target graph ranks known drugs for 50 rare diseases",
        "mechanism": "Message passing over protein interaction edges",
        "method": "Train on DrugBank, test on held-out rare disease indications"}
PAPERS = [{"title": "Drug repurposing with graph neural networks", "year": 2021, "via": "live",
           "abstract": "We use GNNs over a drug-target graph.", "similarity": 0.62},
          {"title": "Rare disease drug discovery review", "via": "live", "similarity": 0.3}]
REWRITE = {"title": "Patient forum side-effect reports reveal drug repurposing signals for rare diseases",
           "hypothesis": "Unexpected improvements reported on rare disease forums predict trial success better than graph scores",
           "mechanism": "Patients notice off-target benefits before any database records them",
           "method": "Mine 20k forum posts, rank drug-symptom pairs, compare with 30 published repurposing trials",
           "falsification_criterion": "No better than the GNN ranking at top-10 recall",
           "closest": "P1", "difference": "[P1] ranks drugs from a graph; this reads patient reports instead."}


# ── sharpen_gain ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("old,new,ok", [
    ({"label": "known"}, {"label": "adjacent"}, True),
    ({"label": "adjacent"}, {"label": "new"}, True),
    ({"label": "known"}, {"label": "new"}, True),
    ({"label": "adjacent"}, {"label": "known"}, False),
    ({"label": "adjacent"}, {"label": "unchecked"}, False),     # a dead search is not novelty
    ({"label": "adjacent", "max_similarity": 0.40}, {"label": "adjacent", "max_similarity": 0.30}, True),
    ({"label": "adjacent", "max_similarity": 0.40}, {"label": "adjacent", "max_similarity": 0.38}, False),
    ({"label": "adjacent"}, {"label": "adjacent"}, False),
])
def test_sharpen_gain(old, new, ok):
    assert idea_cards.sharpen_gain(old, new) is ok


# ── sharpen_idea ─────────────────────────────────────────────────────────────

def test_sharpen_rewrites_away_from_the_closest_paper():
    client = _Client([REWRITE])
    new = idea_cards.sharpen_idea(IDEA, {"label": "adjacent"}, PAPERS, "drug repurposing", client)
    assert new is not None and new is not IDEA
    assert new["title"] == REWRITE["title"] and new["mechanism"] == REWRITE["mechanism"]
    info = new["sharpened"]
    assert info["from_label"] == "adjacent" and info["from_title"] == IDEA["title"]
    assert info["away_from"]["title"] == PAPERS[0]["title"]
    # [P1] becomes the paper's real title; nothing else is cited.
    assert "“Drug repurposing with graph neural networks”" in info["difference"]
    # The prompt showed the papers and said which label the check gave.
    assert "ADJACENT" in client.prompts[0] and "Drug repurposing with graph neural networks" in client.prompts[0]
    assert IDEA.get("sharpened") is None          # the original is untouched


@pytest.mark.parametrize("label", ["new", "unchecked", ""])
def test_nothing_to_sharpen_unless_known_or_adjacent(label):
    client = _Client([REWRITE])
    assert idea_cards.sharpen_idea(IDEA, {"label": label}, PAPERS, "t", client) is None
    assert client.prompts == []


def test_sharpen_needs_real_papers_and_a_client():
    offline = [dict(p, via="offline_index") for p in PAPERS]
    assert idea_cards.sharpen_idea(IDEA, {"label": "known"}, offline, "t", _Client([REWRITE])) is None
    assert idea_cards.sharpen_idea(IDEA, {"label": "known"}, PAPERS, "t", None) is None


def test_a_rewrite_that_drops_a_core_field_is_refused():
    bad = dict(REWRITE, method="tbd")
    assert idea_cards.sharpen_idea(IDEA, {"label": "known"}, PAPERS, "t", _Client([bad])) is None
    same = {k: IDEA.get(k, "") for k in idea_cards.SHARPEN_FIELDS}
    assert idea_cards.sharpen_idea(IDEA, {"label": "known"}, PAPERS, "t", _Client([same])) is None
    assert idea_cards.sharpen_idea(IDEA, {"label": "known"}, PAPERS, "t", _Client([])) is None


def test_sharpen_line_in_both_languages():
    info = {"away_from": {"title": "Paper X"}, "difference": "It reads patient reports."}
    assert idea_cards.sharpen_line(info, "en") == "Sharpened: moved away from “Paper X”. It reads patient reports."
    ar = idea_cards.sharpen_line(info, "ar")
    assert "Paper X" in ar and "حُسّنت" in ar
    assert idea_cards.sharpen_line({}, "en") == ""


# ── in the swarm ─────────────────────────────────────────────────────────────

class _Tool:
    """A LiteratureTool stand-in: every query finds the same close paper
    unless the query is about the sharpened (forum) idea."""
    def __init__(self, *a: Any, **k: Any):
        self.log: List[Dict[str, Any]] = []

    def search_with_status(self, q: str, limit: int = 5, agent: str = "", purpose: str = ""):
        self.log.append({"query": q, "agent": agent, "via": "live", "answered": ["openalex"], "n": 1})
        if "forum" in q.lower() or "patient" in q.lower():
            return ([{"title": "Unrelated forum study", "via": "live", "similarity": 0.05}],
                    {"via": "live", "answered": ["openalex"]})
        return ([{"title": "Drug repurposing with graph neural networks", "via": "live",
                  "abstract": "GNNs over drug-target graphs.", "similarity": 0.62}],
                {"via": "live", "answered": ["openalex"]})

    def summary(self) -> Dict[str, Any]:
        return {"searches": len(self.log)}


def _run(monkeypatch, rewrite_quality: float, sharpen_k: int = 2):
    import literature
    from novelty_swarm_ui import demo_client
    monkeypatch.setattr(literature, "LiteratureTool", _Tool)
    monkeypatch.setattr(idea_cards, "check_novelty",
                        lambda idea, papers, status, client=None, topic="", **kw: idea_cards.lexical_label(papers, status))
    monkeypatch.setattr(idea_cards, "sharpen_idea",
                        lambda idea, nov, papers, topic, client, **kw: dict(
                            idea, **{k: v for k, v in REWRITE.items() if k in idea_cards.SHARPEN_FIELDS},
                            sharpened={"from_label": nov.get("label"), "from_title": idea.get("title"),
                                       "away_from": {"title": papers[0]["title"]},
                                       "difference": "It reads patient reports."}))
    real_judge = ns.heuristic_judge

    def judge(idea):
        out = real_judge(idea)
        if idea.get("sharpened"):
            out = {k: rewrite_quality for k in out}
        return out
    monkeypatch.setattr(ns, "heuristic_judge", judge)
    cfg = ns.SwarmConfig(skills=("analogy", "heretic", "contradiction"), n_per_skill=1, judge=False,
                         crossover_pairs=0, lit_tool=True, lit_scouts=False, lit_prior_work_k=3,
                         novelty_label_k=3, routes_top_k=0, novelty_queries=3, sharpen_top_k=sharpen_k,
                         seed=1)
    events: List[Dict[str, Any]] = []
    res = ns.run_swarm("drug repurposing for rare diseases", cfg, claude_client=demo_client(),
                       on_event=events.append)
    return res, events


def test_swarm_keeps_a_sharpened_idea_that_moved_away_and_scores_well(monkeypatch):
    res, events = _run(monkeypatch, rewrite_quality=1.0)
    assert res.sharpen["tried"] >= 1 and res.sharpen["kept"] >= 1
    sharp = [c for c in res.candidates if c.sharpened]
    assert len(sharp) == res.sharpen["kept"]
    c = sharp[0]
    assert c.idea["title"] == REWRITE["title"]
    assert c.idea["sharpened"]["away_from"]["title"] == "Drug repurposing with graph neural networks"
    assert c.idea["execution_meta"]["swarm"]["sharpened"]
    assert idea_cards.label_key(c.novelty) != "known"
    assert any(e.get("phase") == "sharpen" for e in events)
    # Three searches per labelled idea: queries written by the novelty check.
    assert res.to_dict()["sharpen"] == res.sharpen


def test_swarm_drops_a_sharpened_idea_that_scores_lower(monkeypatch):
    res, _ = _run(monkeypatch, rewrite_quality=0.0)
    assert res.sharpen["tried"] >= 1 and res.sharpen["kept"] == 0
    assert not any(c.sharpened for c in res.candidates)
    assert any("scored lower" in n for c in res.candidates for n in c.notes)


def test_sharpen_off_by_config(monkeypatch):
    res, events = _run(monkeypatch, rewrite_quality=1.0, sharpen_k=0)
    assert res.sharpen == {} and not any(e.get("phase") == "sharpen" for e in events)


def test_presets_turn_it_on_and_the_estimate_counts_it():
    import novelty_swarm_ui as ui
    for p in ("quick", "balanced", "deep"):
        cfg = ui.config_for(p)
        assert cfg.novelty_queries == 3 and (cfg.sharpen_top_k > 0) == (p != "quick")
    on = ui.config_for("balanced")
    off = ui.config_for("balanced", {"sharpen_top_k": 0})
    assert ui.estimate_calls(on) - ui.estimate_calls(off) == 3 * on.sharpen_top_k


def test_benchmark_has_a_round_nine_arm():
    from benchmarks import novelty_bench as nb
    cfg = nb.arm_config("balanced_r9")
    assert cfg.novelty_queries == 1 and cfg.sharpen_top_k == 0
    assert nb.arm_config("balanced").sharpen_top_k > 0


# ── MCP ──────────────────────────────────────────────────────────────────────

def test_mcp_lists_sharpen_idea(monkeypatch):
    import mcp_server as m
    names = [t["name"] for t in m.TOOLS]
    assert "sharpen_idea" in names and "sharpen_idea" in m.HANDLERS
    monkeypatch.setattr(m, "_lit_tool", lambda *a, **k: _Tool())
    monkeypatch.setattr(m, "_real_client", lambda: None)
    out = m.tool_sharpen_idea({"title": IDEA["title"], "description": IDEA["hypothesis"]})
    assert out["before"]["label"] in ("Known", "Adjacent") and out["kept"] is False
    assert "AI provider" in out["note"]
    with pytest.raises(ValueError):
        m.tool_sharpen_idea({})


def test_mcp_sharpen_keeps_a_rewrite_that_moved_away(monkeypatch):
    import mcp_server as m
    monkeypatch.setattr(m, "_lit_tool", lambda *a, **k: _Tool())
    monkeypatch.setattr(m, "_real_client", lambda: _Client([
        {"label": "adjacent", "closest": "P1", "why_new": "Close to [P1]."},
        REWRITE,
        {"label": "new", "closest": "none", "why_new": "No paper reads patient forums for this."}]))
    out = m.tool_sharpen_idea({"title": IDEA["title"], "description": IDEA["hypothesis"],
                               "topic": "drug repurposing"})
    assert out["before"]["label"] == "Adjacent" and out["after"]["label"] == "New"
    assert out["kept"] is True and out["sharpened"]["title"] == REWRITE["title"]


def test_label_bench_counts_with_a_fake_tool():
    from benchmarks import label_bench as lb

    class _T:
        def search_with_status(self, q, limit=5, agent="", purpose=""):
            # Only mechanism-style queries (with "attention") find the paper.
            if "attention" in q.lower():
                return ([{"title": "Attention is all you need", "via": "live", "similarity": 0.6}],
                        {"via": "live", "answered": ["arxiv"]})
            return [], {"via": "live", "answered": ["arxiv"]}
    out = lb.run(lb.PROBES[:1], tool=_T())
    r = out["rows"][0]
    assert r["one_search"] == "new" and r["three_searches"] == "known"
    assert out["caught_1"] == 0 and out["caught_3"] == 1 and out["target_found_3"] == 1
    assert len(lb.PROBES) >= 12


def test_queries_skip_method_words_and_run_side_by_side():
    import threading
    import time
    idea = {"title": "Lactate sweat patch for sepsis wards",
            "mechanism": "Provenance ablation of lactate electrode readings streamed to nurses",
            "hypothesis": "Falsification: alerts arrive two hours before qSOFA in emergency patients"}
    qs = idea_cards.idea_queries(idea, 3)
    joined = " ".join(qs).lower()
    assert "provenance" not in joined and "ablation" not in joined and "falsification" not in joined

    class _Slow:
        def __init__(self):
            self.active = 0
            self.peak = 0
            self.lock = threading.Lock()

        def search_with_status(self, q, limit=5, agent="", purpose=""):
            with self.lock:
                self.active += 1
                self.peak = max(self.peak, self.active)
            time.sleep(0.2)
            with self.lock:
                self.active -= 1
            return [], {"via": "live", "answered": ["arxiv"]}
    t = _Slow()
    t0 = time.time()
    idea_cards.search_idea(t, idea, 3)
    assert t.peak == len(qs) == 3 and time.time() - t0 < 0.5
