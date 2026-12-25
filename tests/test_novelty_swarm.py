"""
Tests for novelty_swarm.py. No network, no real LLM: skills, judge,
critic and crossover are all faked.
"""
from __future__ import annotations

import json
import sys
import types

import pytest

import novelty_swarm as ns
from novelty_swarm import SwarmConfig, SwarmSkill, SwarmCandidate, SKILLS


# ── Fakes ────────────────────────────────────────────────────────────────────

class _Resp:
    def __init__(self, text, success=True):
        self.text, self.success, self.error, self.cost_usd = text, success, None if success else "fail", 0.0


class _JudgeClient:
    """Returns calibrated judge JSON; novelty keyed off the title so tests
    can control ranking. Counts calls."""

    def __init__(self, configured=True, fail=False):
        self.calls = []
        self._configured = configured
        self._fail = fail

    def is_configured(self):
        return self._configured

    def call(self, system, user, **kw):
        self.calls.append({"system": system[:40], "user": user[:80], **kw})
        if self._fail:
            return _Resp("", success=False)
        title = next((l for l in user.splitlines() if l.startswith("Title:")), "Title: ")[7:]
        nov = 0.9 if "HIGH" in title else 0.4
        return _Resp(json.dumps({
            "novelty": nov, "feasibility": 0.7, "impact": 0.6, "clarity": 0.8,
            "rigor": 0.5, "one_line_verdict": f"verdict for {title[:20]}",
        }))


def _idea(title, skill_code="X", **kw):
    d = {
        "title": title,
        "motivation": "Because current methods fail on long-tail cases and the cost is high.",
        "hypothesis": "A contrastive objective on domain notes improves transfer by a measurable margin.",
        "method": "Pretrain on public notes, evaluate on three benchmarks with baselines and ablations.",
        "resources": "1 GPU", "expected_outcome": "Higher few-shot F1 across datasets.",
        "risk_assessment": "Domain shift may dominate; control with held-out hospitals.",
        "source_strategy": skill_code, "execution_meta": {},
    }
    d.update(kw)
    return d


@pytest.fixture
def fake_skills(monkeypatch):
    """Replace every skill fn with a fake that returns n titled ideas; one
    skill raises, one returns an object with to_dict()."""
    produced = {}

    class _Obj:
        def __init__(self, d): self._d = d
        def to_dict(self): return dict(self._d)

    def resolver(skill: SwarmSkill):
        def fn(topic, claude_client=None, n=1, **kw):
            produced.setdefault(skill.id, []).append(n)
            if skill.id == "heretic":
                raise RuntimeError("heretic exploded")
            out = []
            for i in range(n):
                t = f"{skill.label} idea {i} HIGH" if skill.id == "analogy" else f"{skill.label} idea {i}"
                d = _idea(t, skill_code="")
                out.append(_Obj(d) if skill.id == "inversion" else d)
            return out
        return fn

    monkeypatch.setattr(ns, "_resolve_skill_fn", resolver)
    return produced


@pytest.fixture
def fake_crossover(monkeypatch):
    calls = []
    mod = types.ModuleType("genetic_ideation")

    def crossover(a, b, claude_client=None, rng=None, **kw):
        calls.append((a["title"], b["title"]))
        return _idea(f"Hybrid of {a['title'][:10]} and {b['title'][:10]}", skill_code="G")

    mod.crossover = crossover
    monkeypatch.setitem(sys.modules, "genetic_ideation", mod)
    return calls


# ── composite / allocate / judge units ───────────────────────────────────────

def test_composite_renormalises_missing_keys():
    assert ns.composite_score({"quality": 1.0, "originality": 1.0}) == 1.0
    full = ns.composite_score({"quality": 1.0, "originality": 0.0, "prior_art": 0.0})
    assert full == pytest.approx(0.45)
    assert ns.composite_score({}) == 0.0
    assert ns.composite_score({"quality": 2.0}) == 1.0     # clamped


def test_allocate_favours_better_skills_and_keeps_total():
    stats = {
        "a": ns.SkillStats("a", produced=2, mean_composite=0.9),
        "b": ns.SkillStats("b", produced=2, mean_composite=0.3),
        "c": ns.SkillStats("c", produced=0, error="boom"),
    }
    alloc = ns.allocate(stats, ["a", "b", "c"], total=9)
    assert sum(alloc.values()) == 9
    assert alloc["a"] > alloc["b"] >= 1
    assert alloc["c"] == 1                      # failed skill gets the floor only
    assert ns.allocate(stats, [], 5) == {}
    assert ns.allocate(stats, ["a", "b"], 1) == {"a": 1, "b": 1}   # floor dominates


def test_heuristic_judge_rewards_specific_complete_ideas():
    rich = ns.heuristic_judge(_idea("Contrastive pretraining for clinical few-shot NER"))
    thin = ns.heuristic_judge({"title": "Idea"})
    assert all(0.0 <= v <= 1.0 for v in rich.values())
    assert rich["clarity"] > thin["clarity"]
    assert rich["rigor"] > thin["rigor"]
    assert rich["feasibility"] > thin["feasibility"]


def test_judge_candidate_llm_then_fallback():
    c = SwarmCandidate(idea=_idea("HIGH title"), skill="analogy")
    scores, used = ns.judge_candidate(c, "topic", _JudgeClient())
    assert used and scores["novelty"] == 0.9
    assert any(n.startswith("Judge:") for n in c.notes)
    c2 = SwarmCandidate(idea=_idea("x"), skill="analogy")
    scores2, used2 = ns.judge_candidate(c2, "topic", _JudgeClient(fail=True))
    assert not used2 and set(scores2) == set(ns.JUDGE_AXES)


# ── run_swarm ────────────────────────────────────────────────────────────────

def test_run_swarm_end_to_end(fake_skills, fake_crossover):
    client = _JudgeClient()
    events = []
    cfg = SwarmConfig(skills=("analogy", "heretic", "inversion", "extremum"),
                      n_per_skill=2, rounds=1, crossover_pairs=1, seed=7,
                      dedupe_threshold=1.01)   # fixture bodies are identical
    r = ns.run_swarm("few-shot medical NLP", cfg, claude_client=client, on_event=events.append)

    # Three skills produced 2 each; heretic failed and is recorded, not raised.
    assert r.skill_stats["heretic"].error and "exploded" in r.skill_stats["heretic"].error
    assert r.skill_stats["analogy"].produced == 2
    assert r.skill_stats["inversion"].produced == 2       # to_dict() objects accepted
    # Crossover produced one child from two different skills.
    assert len(fake_crossover) == 1
    assert fake_crossover[0][0] != fake_crossover[0][1]
    assert r.skill_stats["crossover"].produced == 1
    # 6 scouted + 1 child, none duplicate (titles differ enough).
    assert len(r.candidates) == 7
    assert r.judge_mode == "llm"
    assert r.llm_calls == 7 + 1                           # 7 judge calls + 1 crossover
    # The HIGH-novelty analogy ideas rank first.
    assert r.candidates[0].skill == "analogy"
    assert r.candidates[0].composite >= r.candidates[-1].composite
    # Source strategy filled from the skill code when the module left it blank.
    assert r.candidates[0].idea["source_strategy"] == "M"
    # Stamped metadata + narrative.
    meta = r.candidates[0].idea["execution_meta"]["swarm"]
    assert meta["rank"] == 1 and meta["skill"] == "analogy"
    assert "Analogy bridge" in r.candidates[0].why_novel
    assert "Judge:" in r.candidates[0].why_novel
    child = next(c for c in r.candidates if c.skill == "crossover")
    assert "Combined from two top ideas" in child.why_novel and len(child.parents) == 2
    assert child.idea["parent_title"].count(" × ") == 1
    # quality_score surfaced for the rest of the app.
    assert all(c.idea["quality_score"] > 0 for c in r.candidates)
    # Coverage bonus: first idea of each skill got it, second did not.
    analogy = [c for c in r.candidates if c.skill == "analogy"]
    assert analogy[0].scores["coverage_bonus"] == ns.COVERAGE_BONUS
    assert analogy[1].scores["coverage_bonus"] == 0.0
    # Events narrate every phase in order.
    phases = [e["phase"] for e in events]
    assert phases[0] == "start" and phases[-1] == "done"
    for p in ("scout", "judge", "crossover"):
        assert p in phases
    assert r.events == events
    assert r.elapsed_s >= 0


def test_run_swarm_two_rounds_reallocates(fake_skills, fake_crossover):
    cfg = SwarmConfig(skills=("analogy", "extremum"), n_per_skill=2, rounds=2,
                      crossover_pairs=0, dedupe_threshold=1.01, seed=1)
    r = ns.run_swarm("t", cfg, claude_client=_JudgeClient())
    # Round 2 gave analogy (HIGH novelty) more than extremum.
    assert fake_skills["analogy"][0] == 2 and fake_skills["extremum"][0] == 2
    assert fake_skills["analogy"][1] > fake_skills["extremum"][1]
    assert fake_skills["analogy"][1] + fake_skills["extremum"][1] == 4
    assert any(e["phase"] == "allocate" for e in r.events)
    assert "crossover" not in r.skill_stats


def test_run_swarm_dedupes_near_duplicates(monkeypatch, fake_crossover):
    def resolver(skill):
        def fn(topic, claude_client=None, n=1, **kw):
            return [_idea("Same idea about contrastive clinical pretraining") for _ in range(n)]
        return fn
    monkeypatch.setattr(ns, "_resolve_skill_fn", resolver)
    cfg = SwarmConfig(skills=("analogy", "extremum"), n_per_skill=2, crossover_pairs=0)
    r = ns.run_swarm("t", cfg, claude_client=_JudgeClient())
    assert len(r.candidates) == 1
    assert len(r.duplicates) == 3
    assert all(d.duplicate_of == r.candidates[0].title for d in r.duplicates)


def test_run_swarm_heuristic_judge_when_disabled(fake_skills, fake_crossover):
    client = _JudgeClient()
    cfg = SwarmConfig(skills=("analogy",), n_per_skill=1, judge=False, crossover_pairs=0)
    r = ns.run_swarm("t", cfg, claude_client=client)
    assert r.judge_mode == "heuristic"
    assert client.calls == []
    assert r.candidates and "quality" in r.candidates[0].scores


def test_run_swarm_critic_and_prior_art(fake_skills, fake_crossover, monkeypatch):
    class _Crit:
        originality_score = 0.95
        overall_verdict = "genuinely new"
        pivots = ["try a harder baseline"]
        error = None
    crit_mod = types.ModuleType("agents.novelty_critic")
    crit_mod.critique_novelty = lambda idea, claude_client=None, **kw: _Crit()
    monkeypatch.setitem(sys.modules, "agents.novelty_critic", crit_mod)

    class _Rep:
        def __init__(self, unchecked):
            self._u = unchecked
        def to_dict(self):
            if self._u:
                return {"verdict": "unchecked", "verdict_label": "Prior art not checked", "hits": []}
            return {"verdict": "related", "verdict_label": "Related but distinct",
                    "novelty_score": 0.6, "hits": [{"title": "Closest paper"}]}
    seen = {"n": 0}
    pa_mod = types.ModuleType("prior_art")
    def gen(idea, topic="", top_k=3, stamp=True, **kw):
        seen["n"] += 1
        return _Rep(unchecked=(seen["n"] == 1))
    pa_mod.generate_prior_art_report = gen
    monkeypatch.setitem(sys.modules, "prior_art", pa_mod)

    cfg = SwarmConfig(skills=("analogy", "extremum"), n_per_skill=1, critic=True,
                      prior_art=True, crossover_pairs=1, dedupe_threshold=1.01)
    r = ns.run_swarm("t", cfg, claude_client=_JudgeClient())
    scouted = [c for c in r.candidates if c.skill != "crossover"]
    assert all(c.scores["originality"] == 0.95 for c in scouted)
    assert any("genuinely new" in c.why_novel for c in scouted)
    assert any("Closest paper" in c.why_novel for c in scouted)
    assert any("could not run" in c.why_novel for c in scouted)
    checked = [c for c in scouted if "prior_art" in c.scores]
    assert len(checked) == 1 and checked[0].scores["prior_art"] == 0.6
    child = next(c for c in r.candidates if c.skill == "crossover")
    assert child.scores.get("prior_art") == 0.6     # inherited from best parent


def test_run_swarm_errors(fake_skills):
    with pytest.raises(ns.SwarmError):
        ns.run_swarm("   ", SwarmConfig(), claude_client=_JudgeClient())
    with pytest.raises(ns.SwarmError):
        ns.run_swarm("t", SwarmConfig(skills=("nope",)), claude_client=_JudgeClient())
    with pytest.raises(ns.SwarmError, match="No LLM provider"):
        ns.run_swarm("t", SwarmConfig(skills=("analogy",)), claude_client=_JudgeClient(configured=False))
    with pytest.raises(ns.SwarmError):
        ns.run_swarm("t", SwarmConfig(skills=("analogy",)), claude_client=None)


def test_skill_timeout_is_recorded(monkeypatch, fake_crossover):
    import time as _t
    def resolver(skill):
        def fn(topic, claude_client=None, n=1, **kw):
            _t.sleep(0.5)
            return [_idea("late")]
        return fn
    monkeypatch.setattr(ns, "_resolve_skill_fn", resolver)
    cfg = SwarmConfig(skills=("analogy",), n_per_skill=1, skill_timeout_s=0.05, crossover_pairs=0)
    r = ns.run_swarm("t", cfg, claude_client=_JudgeClient())
    assert r.candidates == []
    assert "timed out" in (r.skill_stats["analogy"].error or "")


def test_markdown_and_dict_export(fake_skills, fake_crossover):
    cfg = SwarmConfig(skills=("analogy", "inversion"), n_per_skill=1, crossover_pairs=1,
                      dedupe_threshold=1.01)
    r = ns.run_swarm("t", cfg, claude_client=_JudgeClient())
    md = ns.result_to_markdown(r)
    assert md.startswith("# Novelty Swarm — t")
    assert "| 🌉 Analogy bridge |" in md
    assert "🧬 Crossover" in md
    assert "### 1." in md
    d = r.to_dict()
    json.dumps(d)                                   # fully serialisable
    assert d["candidates"][0]["composite"] == r.candidates[0].composite
    assert "analogy" in d["skill_stats"]


def test_registry_points_at_real_functions():
    """Every registered skill resolves to a callable in the repo."""
    for s in SKILLS.values():
        fn = ns._resolve_skill_fn(s)
        assert callable(fn), s.id


# ── UI helpers (pure, no Streamlit) ──────────────────────────────────────────

def test_ui_presets_and_estimates():
    import novelty_swarm_ui as ui
    for pid in ui.PRESETS:
        cfg = ui.config_for(pid)
        assert cfg.skills and all(s in SKILLS for s in cfg.skills)
        assert ui.estimate_calls(cfg) > 0
    quick, deep = ui.config_for("quick"), ui.config_for("deep")
    assert ui.estimate_calls(quick) < ui.estimate_calls(deep)
    assert deep.critic and deep.prior_art and deep.rounds == 2
    # Overrides win, None is ignored, unknown skills dropped.
    cfg = ui.config_for("balanced", {"n_per_skill": 3, "rounds": None, "skills": ("analogy", "bogus")})
    assert cfg.n_per_skill == 3 and cfg.rounds == 1 and cfg.skills == ("analogy",)
    assert ui.config_for("nope").skills == ui.config_for("balanced").skills


def test_ui_summarize(fake_skills, fake_crossover):
    import novelty_swarm_ui as ui
    cfg = SwarmConfig(skills=("analogy", "heretic"), n_per_skill=1, crossover_pairs=0)
    r = ns.run_swarm("t", cfg, claude_client=_JudgeClient())
    s = ui.summarize(r.to_dict())
    assert s["ideas"] == 1 and s["agents_ok"] == 1 and s["agents_failed"] == 1
    assert s["failed"] == ["heretic"] and s["judge_mode"] == "llm"


def test_run_swarm_reports_when_no_agent_produces(monkeypatch, fake_crossover):
    def resolver(skill):
        def fn(topic, claude_client=None, n=1, **kw):
            if skill.id == "analogy":
                raise RuntimeError("provider unreachable")
            return []
        return fn
    monkeypatch.setattr(ns, "_resolve_skill_fn", resolver)
    client = _JudgeClient()
    r = ns.run_swarm("t", SwarmConfig(skills=("analogy", "extremum"), n_per_skill=1), claude_client=client)
    assert r.candidates == [] and r.error
    assert "No agent produced an idea" in r.error and "2 of 2 agents" in r.error
    # The agent that raised keeps its exception; the one that quietly returned
    # nothing is reported too, so the scoreboard never shows a blank failure.
    assert "provider unreachable" in r.skill_stats["analogy"].error
    assert r.skill_stats["extremum"].error.startswith("returned 0 ideas")
    assert r.events[-1]["phase"] == "done" and r.events[-1].get("ok") is False
    assert client.calls == []                       # no judge calls on nothing
    import novelty_swarm_ui as ui
    assert ui.summarize(r.to_dict())["ideas"] == 0


# ── Review regressions ───────────────────────────────────────────────────────

def test_allocate_exact_total_when_every_skill_failed():
    stats = {s: ns.SkillStats(s, error="boom") for s in ("a", "b", "c")}
    alloc = ns.allocate(stats, ["a", "b", "c"], total=9)
    assert sum(alloc.values()) == 9
    assert max(alloc.values()) - min(alloc.values()) <= 1       # spread evenly


def test_zero_ideas_per_skill_is_clamped_not_crash(fake_skills, fake_crossover):
    cfg = SwarmConfig(skills=("analogy", "extremum"), n_per_skill=0, crossover_pairs=0,
                      dedupe_threshold=1.01)
    r = ns.run_swarm("t", cfg, claude_client=_JudgeClient())
    assert r.error is None and len(r.candidates) == 2
    assert all(v.requested == 1 for v in r.skill_stats.values())


def test_skill_error_resets_between_rounds(monkeypatch, fake_crossover):
    calls = {"n": 0}
    def resolver(skill):
        def fn(topic, claude_client=None, n=1, **kw):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("transient 429")
            return [_idea(f"{skill.label} ok {calls['n']} {i}") for i in range(n)]
        return fn
    monkeypatch.setattr(ns, "_resolve_skill_fn", resolver)
    cfg = SwarmConfig(skills=("analogy",), n_per_skill=1, rounds=2, crossover_pairs=0, max_workers=1)
    r = ns.run_swarm("t", cfg, claude_client=_JudgeClient())
    st = r.skill_stats["analogy"]
    assert st.error is None                   # round 2 succeeded, so not "failed"
    assert st.produced == 1 and len(r.candidates) == 1
    import novelty_swarm_ui as ui
    assert ui.summarize(r.to_dict())["failed"] == []


def test_children_get_their_own_prior_art_check(fake_skills, fake_crossover, monkeypatch):
    seen = []
    class _Rep:
        def to_dict(self):
            return {"verdict": "related", "verdict_label": "Related but distinct",
                    "novelty_score": 0.6 if len(seen) < 3 else 0.1, "hits": []}
    pa_mod = types.ModuleType("prior_art")
    def gen(idea, topic="", top_k=3, stamp=True, **kw):
        seen.append(idea["title"]); return _Rep()
    pa_mod.generate_prior_art_report = gen
    monkeypatch.setitem(sys.modules, "prior_art", pa_mod)
    cfg = SwarmConfig(skills=("analogy", "extremum"), n_per_skill=1, prior_art=True,
                      crossover_pairs=1, dedupe_threshold=1.01)
    r = ns.run_swarm("t", cfg, claude_client=_JudgeClient())
    child = next(c for c in r.candidates if c.skill == "crossover")
    assert any(t.startswith("Hybrid") for t in seen)           # the child itself was checked
    assert child.scores["prior_art"] == 0.1                     # its own score, not a parent's 0.6


def test_round_is_bounded_by_wall_clock_not_per_skill(monkeypatch, fake_crossover):
    import time as _t
    def resolver(skill):
        def fn(topic, claude_client=None, n=1, **kw):
            _t.sleep(0.4)
            return [_idea(f"{skill.label} late")]
        return fn
    monkeypatch.setattr(ns, "_resolve_skill_fn", resolver)
    cfg = SwarmConfig(skills=("analogy", "extremum", "inversion"), n_per_skill=1,
                      skill_timeout_s=0.15, crossover_pairs=0, max_workers=1)
    t0 = _t.time()
    r = ns.run_swarm("t", cfg, claude_client=_JudgeClient())
    assert _t.time() - t0 < 1.5            # not 3 × 0.4 s of serial waiting
    assert all("timed out" in (v.error or "") for v in r.skill_stats.values())
    assert r.error and "3 of 3 agents" in r.error


def test_pmap_preserves_order_and_isolates_errors():
    def fn(x):
        if x == 2:
            raise ValueError("two")
        return x * 10
    out = ns._pmap(fn, [1, 2, 3], workers=3)
    assert out[0] == 10 and out[2] == 30 and isinstance(out[1], ValueError)
    assert ns._pmap(fn, [], 3) == []


def test_humanize_llm_error_is_actionable():
    h = ns.humanize_llm_error
    raw = ("All 3 attempts failed. Last: HTTPSConnectionPool(host='api.deepseek.com', port=443): "
           "Max retries exceeded with url: /chat/completions (Caused by ProxyError('Unable to connect to proxy'))")
    assert h(raw) == "cannot reach api.deepseek.com (network, firewall or proxy blocks it)"
    assert h("API 401: {\"error\": \"invalid key\"}").startswith("API key rejected (HTTP 401)")
    assert "HTTP 429" in h("API 429: slow down")
    assert "outage" in h("API 503: upstream")
    assert "timed out" in h("Request timeout")
    assert h("") == "" and h("something odd" * 30).__len__() <= 160
