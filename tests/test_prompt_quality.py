"""Round five: the quality bar (SwarmConfig.quality_bar) reaches the scouts,
the strategist and the reviser, and nothing changes when it is off."""
from __future__ import annotations

import json
from types import SimpleNamespace

import novelty_swarm as ns
import novelty_swarm_ui as ui


class _Client:
    is_configured = True

    def __init__(self, reply):
        self.reply = reply
        self.systems, self.users = [], []

    def call(self, system, user, **kw):
        self.systems.append(system); self.users.append(user)
        return SimpleNamespace(success=True, text=json.dumps(self.reply))


def test_quality_note_off_by_default():
    assert ns.quality_note(False) == "" and ns.SwarmConfig().quality_bar is False
    assert "mechanism" in ns.quality_note(True) and ns.quality_note(True).startswith(" (")


def test_strategist_and_reviser_get_the_bar():
    c = _Client({"angles": [{"angle": "a1"}]})
    ns.plan_angles("t", c, 2)
    ns.plan_angles("t", c, 2, quality=True)
    assert "different class of mechanism" not in c.systems[0]
    assert "different class of mechanism" in c.systems[1]
    idea = {"title": "x", "method": "m", "hypothesis": "h"}
    r = _Client({"title": "y", "method": "m2"})
    cand = ns.SwarmCandidate(idea=dict(idea), skill="analogy")
    ns.revise_candidate(cand, {"verdict": "revise", "threats": []}, "t", r)
    ns.revise_candidate(cand, {"verdict": "revise", "threats": []}, "t", r, quality=True)
    assert "Sharpen impact" not in r.systems[0] and "Sharpen impact" in r.systems[1]


def test_scouts_see_the_bar_in_a_run():
    cfg = ns.SwarmConfig(skills=("analogy",), n_per_skill=1, crossover_pairs=0, quality_bar=True)
    res = ns.run_swarm("battery recycling", cfg, claude_client=ui.demo_client())
    assert res.candidates
    assert res.config["quality_bar"] is True
    cfg2 = ns.SwarmConfig(skills=("analogy",), n_per_skill=1, crossover_pairs=0)
    res2 = ns.run_swarm("battery recycling", cfg2, claude_client=ui.demo_client())
    assert res2.config["quality_bar"] is False


def test_v2p_arm_is_v2_plus_the_bar():
    from benchmarks import novelty_bench as nb
    v2, v2p = nb.arm_config("v2"), nb.arm_config("v2p")
    assert v2p.quality_bar and not v2.quality_bar
    v2p.quality_bar = False
    assert v2p == v2
    assert "v2p" in nb.ARMS


def test_ui_toggle_sets_the_bar():
    from streamlit.testing.v1 import AppTest
    from pathlib import Path
    app = Path(__file__).resolve().parent / "_swarm_app.py"
    at = AppTest.from_file(str(app), default_timeout=120).run()
    key = f"_swarm_qbar__{at.session_state['_swarm_preset']}"
    assert at.toggle(key=key).value is False
    at.toggle(key=key).set_value(True)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert ui.config_for(at.session_state["_swarm_preset"], {"quality_bar": True}).quality_bar
