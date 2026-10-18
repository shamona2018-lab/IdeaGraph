"""
novelty_swarm_ui.py — Streamlit panel for the Novelty Swarm.

Kept out of app.py so the panel is small enough to read, and so the
pure helpers (presets, call estimate, result summary) are unit-testable
without Streamlit.

Public API:
    PRESETS                                → Dict[id, preset]
    config_for(preset_id, overrides=None)  → SwarmConfig
    estimate_calls(config)                 → int
    summarize(result_dict)                 → dict for the metrics row
    render_swarm_mode(st, results, ideas)  → None   (the panel)
"""
from __future__ import annotations

import json
import socket
import threading
import time
from typing import Any, Dict, List, Optional

from novelty_swarm import (
    SKILLS, DEFAULT_SKILLS, JUDGE_AXES, CROSSOVER_SKILL_ID,
    SwarmConfig, SwarmError, run_swarm, result_to_markdown, _AUTOLOAD,
)
import novelty_swarm as _ns

# ── Demo mode (no API key) ───────────────────────────────────────────────────
# A first-time visitor should be able to press the button and see the swarm
# work before they paste a key. Demo mode starts the repo's stand-in LLM
# (tools/stub_llm.py) inside this process once and points an ordinary
# OpenAICompatClient at it, so every real code path runs; only the prose is
# placeholder, and the UI says so loudly.

DEMO_MODEL = "stub-1"
_demo_lock = threading.Lock()
_demo_state: Dict[str, Any] = {"server": None, "port": None, "client": None}


def provider_ready() -> bool:
    """True when the app has a usable LLM provider configured."""
    try:
        return _ns._client_ready(_ns._resolve_client(_AUTOLOAD))
    except Exception:
        return False


def demo_client() -> Any:
    """Return a client wired to an in-process stand-in LLM (started once)."""
    with _demo_lock:
        if _demo_state["client"] is not None:
            return _demo_state["client"]
        from tools import stub_llm
        from claude_provider import OpenAICompatClient
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = stub_llm.serve(port)
        client = OpenAICompatClient(
            api_key="sk-local-stub", model=DEMO_MODEL,
            base_url=f"http://127.0.0.1:{port}/v1", provider_name="kimi",
            timeout_s=30.0, call_budget=100_000,
        )
        sess = getattr(client, "_session", None)
        if sess is not None:
            sess.trust_env = False          # never route loopback through a corporate proxy
        _demo_state.update(server=server, port=port, client=client)
        return client


def demo_port() -> Optional[int]:
    return _demo_state["port"]


def is_demo_result(d: Dict[str, Any]) -> bool:
    return bool((d or {}).get("demo"))

PRESETS: Dict[str, Dict[str, Any]] = {
    "quick": {
        "label": "⚡ Quick",
        "blurb": "6 agents, 1 idea each. About a minute.",
        "skills": ("analogy", "heretic", "contradiction", "extremum", "future_back", "failure_mode"),
        "n_per_skill": 1, "rounds": 1, "judge": True, "critic": False,
        "prior_art": False, "crossover_pairs": 1,
    },
    "balanced": {
        "label": "⚖️ Balanced",
        "blurb": "All 12 agents, 2 ideas each, 2 cross-breeds. The default.",
        "skills": DEFAULT_SKILLS,
        "n_per_skill": 2, "rounds": 1, "judge": True, "critic": False,
        "prior_art": False, "crossover_pairs": 2,
    },
    "deep": {
        "label": "🔬 Deep",
        "blurb": "Two rounds with adaptive re-allocation, adversarial critic, "
                 "prior-art check and 3 cross-breeds. Slow and thorough.",
        "skills": DEFAULT_SKILLS,
        "n_per_skill": 2, "rounds": 2, "judge": True, "critic": True,
        "prior_art": True, "crossover_pairs": 3,
    },
}
DEFAULT_PRESET = "balanced"


def config_for(preset_id: str, overrides: Optional[Dict[str, Any]] = None) -> SwarmConfig:
    p = PRESETS.get(preset_id) or PRESETS[DEFAULT_PRESET]
    kw: Dict[str, Any] = {k: v for k, v in p.items() if k not in ("label", "blurb")}
    if overrides:
        kw.update({k: v for k, v in overrides.items() if v is not None})
    kw["skills"] = tuple(s for s in kw.get("skills", DEFAULT_SKILLS) if s in SKILLS)
    return SwarmConfig(**kw)


def estimate_calls(cfg: SwarmConfig) -> int:
    """Rough LLM-call count so the user knows the cost before clicking.
    Skills average ~2 calls per idea (extract + generate); judge is one per
    candidate, critic one per candidate, crossover one per pair."""
    n_ideas = len(cfg.skills) * cfg.n_per_skill * max(1, cfg.rounds)
    calls = n_ideas * 2
    if cfg.judge:
        calls += n_ideas + cfg.crossover_pairs
    if cfg.critic:
        calls += n_ideas
    calls += cfg.crossover_pairs
    return int(calls)


def summarize(d: Dict[str, Any]) -> Dict[str, Any]:
    stats = d.get("skill_stats") or {}
    ok = [s for s, v in stats.items() if not v.get("error") and s != CROSSOVER_SKILL_ID]
    failed = [s for s, v in stats.items() if v.get("error")]
    return {
        "ideas": len(d.get("candidates") or []),
        "duplicates": len(d.get("duplicates") or []),
        "agents_ok": len(ok),
        "agents_failed": len(failed),
        "failed": failed,
        "llm_calls": int(d.get("llm_calls") or 0),
        "elapsed_s": float(d.get("elapsed_s") or 0.0),
        "judge_mode": d.get("judge_mode") or "heuristic",
    }


def _skill_display(skill_id: str) -> str:
    if skill_id in SKILLS:
        return SKILLS[skill_id].display
    if skill_id == CROSSOVER_SKILL_ID:
        return "🧬 Crossover"
    return skill_id


def _score_chip(label: str, value: float, color: str) -> str:
    return (
        f'<span style="display:inline-block;background:{color}14;border:1px solid {color}55;'
        f'color:{color};border-radius:999px;padding:2px 9px;font-size:11px;font-weight:700;'
        f'margin:2px 4px 2px 0">{label} {value:.2f}</span>'
    )


# ── Panel ────────────────────────────────────────────────────────────────────

def render_swarm_mode(st: Any, results: Dict[str, Any], ideas: List[Dict[str, Any]]) -> None:
    st.markdown(
        '<div style="background:linear-gradient(135deg,#fffbeb,#fef3c7);border:2px solid #f59e0b;'
        'border-radius:12px;padding:14px 18px;margin:6px 0 12px 0;color:#78350f;font-size:13px">'
        '<div style="font-size:17px;font-weight:800;margin-bottom:4px">🐝 Novelty Swarm</div>'
        'Twelve specialised idea agents work on your topic at the same time, each with a '
        'different creative move. A judge agent scores every idea, near-duplicates are folded, '
        'the best ideas from different agents are cross-bred, and you get one ranked list with a '
        'plain-language reason each idea is new. One click, no settings needed.'
        '</div>',
        unsafe_allow_html=True,
    )

    topic = st.text_input(
        "Topic", value=(results or {}).get("topic", "") if isinstance(results, dict) else "",
        key="_swarm_topic", autocomplete="off",
        placeholder="e.g. few-shot learning for medical NLP",
    )
    preset = st.radio(
        "Effort", options=list(PRESETS.keys()),
        format_func=lambda k: f"{PRESETS[k]['label']} — {PRESETS[k]['blurb']}",
        index=list(PRESETS.keys()).index(DEFAULT_PRESET), key="_swarm_preset",
    )

    # The Advanced widgets are keyed per preset. A changed key is a new widget
    # to Streamlit, so switching presets always shows that preset's defaults;
    # popping session_state is not enough because the browser re-sends the
    # old widget values on every rerun.
    k = lambda name: f"{name}__{preset}"  # noqa: E731

    overrides: Dict[str, Any] = {}
    with st.expander("Advanced settings", expanded=False):
        base = PRESETS[preset]
        chosen = st.multiselect(
            "Skill agents", options=list(SKILLS.keys()),
            default=list(base["skills"]), format_func=_skill_display, key=k("_swarm_skills"),
        )
        c1, c2, c3 = st.columns(3)
        n_per = c1.slider("Ideas per agent", 1, 4, int(base["n_per_skill"]), key=k("_swarm_n"))
        rounds = c2.slider("Rounds", 1, 3, int(base["rounds"]), key=k("_swarm_rounds"),
                           help="Round 2+ gives more budget to the agents whose ideas scored best.")
        pairs = c3.slider("Cross-breeds", 0, 6, int(base["crossover_pairs"]), key=k("_swarm_pairs"))
        c4, c5, c6 = st.columns(3)
        judge = c4.toggle("Judge agent", value=bool(base["judge"]), key=k("_swarm_judge"),
                          help="One LLM call per idea. Off = transparent heuristic scoring.")
        critic = c5.toggle("Adversarial critic", value=bool(base["critic"]), key=k("_swarm_critic"),
                           help="Attacks each idea's originality. Doubles the cost.")
        prior = c6.toggle("Prior-art check", value=bool(base["prior_art"]), key=k("_swarm_prior"),
                          help="Searches arXiv / Semantic Scholar / OpenAlex for the nearest existing work. Needs network.")
        overrides = {
            "skills": tuple(chosen) if chosen else None, "n_per_skill": n_per, "rounds": rounds,
            "crossover_pairs": pairs, "judge": judge, "critic": critic, "prior_art": prior,
        }
    cfg = config_for(preset, overrides)
    st.caption(
        f"{len(cfg.skills)} agents · {cfg.n_per_skill} idea(s) each · {cfg.rounds} round(s) · "
        f"≈ {estimate_calls(cfg)} LLM calls"
    )

    ready = provider_ready()
    if not ready:
        st.info(
            "No LLM provider is connected yet, so the swarm will run in **demo mode**: a built-in "
            "stand-in model answers instantly with placeholder ideas (every line is tagged "
            "`[stub]`). You see exactly how the swarm works; connect a provider in "
            "Admin → LLM Provider (or `.env`) for real research ideas."
        )
    demo = st.toggle(
        "Demo mode (no API key, placeholder ideas)", value=not ready, key="_swarm_demo",
        help="Runs the whole swarm against a local stand-in model. Free and instant, "
             "but the text is placeholder prose, not research.",
    )

    run_col, clear_col = st.columns([3, 1])
    run_clicked = run_col.button(
        "🐝 Launch the swarm", type="primary", use_container_width=True,
        disabled=not topic.strip(), key="_swarm_run",
    )
    if clear_col.button("Clear", use_container_width=True, key="_swarm_clear"):
        st.session_state.pop("_swarm_result", None)
        st.rerun()

    if run_clicked:
        with st.status("Swarm launching…", expanded=True) as status:
            log_box = st.empty()
            lines: List[str] = []

            def on_event(ev: Dict[str, Any]) -> None:
                icon = {"skill": "🤖", "judge": "⚖️", "critic": "🎯", "prior_art": "🔎",
                        "dedupe": "🧹", "crossover": "🧬", "allocate": "📊", "scout": "🚀",
                        "start": "🐝", "done": "✅"}.get(ev.get("phase"), "•")
                if ev.get("ok") is False:
                    icon = "⚠️"
                lines.append(f"{icon} {ev.get('msg','')}")
                log_box.markdown("\n".join(f"- {l}" for l in lines[-14:]))
                status.update(label=f"Swarm: {ev.get('msg','')[:70]}")

            try:
                client = demo_client() if demo else _AUTOLOAD
                result = run_swarm(topic.strip(), cfg, claude_client=client, on_event=on_event)
                d_out = result.to_dict()
                d_out["demo"] = bool(demo)
                st.session_state["_swarm_result"] = d_out
                if result.error and not result.candidates:
                    status.update(label="Swarm finished with no ideas", state="error", expanded=True)
                else:
                    status.update(label=f"Swarm finished: {len(result.candidates)} ranked ideas",
                                  state="complete", expanded=False)
            except SwarmError as e:
                status.update(label="Swarm could not start", state="error")
                st.error(str(e))
                return
            except Exception as e:  # noqa: BLE001 — never leave the user with a traceback
                status.update(label="Swarm failed", state="error")
                st.error(f"The swarm hit an unexpected error: {type(e).__name__}: {str(e)[:200]}")
                return

    d = st.session_state.get("_swarm_result")
    if not d:
        return
    _render_result(st, d, ideas)


def _render_result(st: Any, d: Dict[str, Any], ideas: List[Dict[str, Any]]) -> None:
    s = summarize(d)
    st.markdown("---")
    if is_demo_result(d):
        st.warning(
            "**Demo run.** These ideas came from the built-in stand-in model, so the text is "
            "placeholder prose. Everything else (12 agents, judge, dedupe, cross-breeding, "
            "ranking) ran for real. Connect an LLM provider and run again for research-grade ideas."
        )
    if d.get("error") and not d.get("candidates"):
        st.error(d["error"])
        failed = [(sid, v.get("error")) for sid, v in (d.get("skill_stats") or {}).items() if v.get("error")]
        if failed:
            with st.expander("What each agent reported", expanded=True):
                for sid, err in failed:
                    st.caption(f"{_skill_display(sid)}: {err}")
        if not is_demo_result(d):
            st.info("Want to see the swarm work while you fix the provider connection? "
                    "Switch on **Demo mode** above and launch again. No key needed.")
        return
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Ranked ideas", s["ideas"])
    m2.metric("Agents", f"{s['agents_ok']} ok", delta=(f"-{s['agents_failed']} failed" if s["agents_failed"] else None),
              delta_color="inverse")
    m3.metric("LLM calls", s["llm_calls"])
    m4.metric("Time", f"{s['elapsed_s']:.0f}s")
    m5.metric("Judge", "LLM" if s["judge_mode"] == "llm" else "heuristic")
    if s["failed"]:
        st.warning("Some agents failed and were skipped: "
                   + ", ".join(_skill_display(x) for x in s["failed"])
                   + ". The ranking still covers every agent that answered.")

    with st.expander("Agent scoreboard", expanded=False):
        rows = []
        for sid, v in (d.get("skill_stats") or {}).items():
            rows.append({
                "Agent": _skill_display(sid), "Requested": v.get("requested", 0),
                "Produced": v.get("produced", 0), "Kept": v.get("kept", 0),
                "Mean score": round(float(v.get("mean_composite") or 0), 2),
                "Best": round(float(v.get("best_composite") or 0), 2),
                "Status": "ok" if not v.get("error") else f"failed: {v['error'][:60]}",
            })
        rows.sort(key=lambda r: r["Best"], reverse=True)
        st.dataframe(rows, use_container_width=True, hide_index=True)
        with st.expander("Swarm log", expanded=False):
            for ev in d.get("events") or []:
                st.caption(f"{ev.get('t', 0):>6.1f}s · {ev.get('phase','')} · {ev.get('msg','')}")

    cands = d.get("candidates") or []
    st.markdown(f"### {len(cands)} ranked idea(s)")
    for i, c in enumerate(cands, 1):
        idea = c.get("idea") or {}
        sc = c.get("scores") or {}
        comp = float(c.get("composite") or 0)
        color = "#10b981" if comp >= 0.7 else "#f59e0b" if comp >= 0.5 else "#64748b"
        with st.expander(
            f"#{i} · {comp:.2f} · {idea.get('title','Untitled')} · {_skill_display(c.get('skill',''))}",
            expanded=(i == 1),
        ):
            chips = _score_chip("overall", comp, color)
            for ax in JUDGE_AXES:
                if ax in sc:
                    chips += _score_chip(ax, float(sc[ax]), "#0ea5e9")
            if "prior_art" in sc:
                chips += _score_chip("prior-art novelty", float(sc["prior_art"]), "#8b5cf6")
            st.markdown(chips, unsafe_allow_html=True)
            if c.get("why_novel"):
                st.markdown(
                    f'<div style="background:#f0fdf4;border-left:4px solid #10b981;border-radius:6px;'
                    f'padding:8px 12px;font-size:13px;color:#14532d;margin:6px 0 10px 0">'
                    f'<b>Why this is new.</b> {c["why_novel"]}</div>',
                    unsafe_allow_html=True,
                )
            if c.get("parents"):
                st.caption("Parents: " + " × ".join(c["parents"]))
            for k, lbl in (("motivation", "Motivation"), ("hypothesis", "Hypothesis"),
                           ("method", "Method"), ("expected_outcome", "Expected outcome"),
                           ("risk_assessment", "Risks")):
                if idea.get(k):
                    st.markdown(f"**{lbl}.** {idea[k]}")
            b_add, b_up, b_down = st.columns([4, 1, 1])
            if b_add.button("➕ Add this idea to the session", key=f"_swarm_add_{i}",
                            use_container_width=True):
                ideas.append(dict(idea))
                st.success("Added. It now shows in the Ideas tab with its swarm metadata.")
            if b_up.button("👍", key=f"_swarm_up_{i}", use_container_width=True, help="Useful"):
                _record_feedback(st, d, idea.get("title", ""), "useful")
            if b_down.button("👎", key=f"_swarm_down_{i}", use_container_width=True, help="Not useful"):
                _record_feedback(st, d, idea.get("title", ""), "not_useful")

    _render_run_feedback(st, d)

    a1, a2, a3, a4 = st.columns(4)
    if a1.button("➕ Add all to session", use_container_width=True, key="_swarm_add_all"):
        ideas.extend(dict(c.get("idea") or {}) for c in cands)
        st.success(f"Added {len(cands)} idea(s) to the session.")
        st.rerun()
    if a2.button("💾 Save as a run", use_container_width=True, key="_swarm_save"):
        try:
            import db
            uid = st.session_state.get("user_id")
            if not uid:
                st.info("Log in to save runs.")
            else:
                payload = {
                    "topic": f"[swarm{' demo' if is_demo_result(d) else ''}] {d.get('topic','')}",
                    "ideas": [c.get("idea") for c in cands],
                    "coverage": 0.0, "mode": "novelty_swarm",
                    "swarm": {k: d.get(k) for k in ("skill_stats", "llm_calls", "elapsed_s", "judge_mode", "config")},
                    "stats": {"elapsed_seconds": d.get("elapsed_s", 0), "estimated_cost_usd": 0},
                }
                rid = db.save_result(user_id=uid, topic=payload["topic"], coverage=0.0,
                                     ideas_count=len(cands), results_dict=payload)
                try:
                    import db_cache
                    db_cache.invalidate_user_results()
                except Exception:
                    pass
                st.success(f"Saved as run #{rid}. Find it under My results in the sidebar.")
        except Exception as e:  # noqa: BLE001
            st.error(f"Save failed: {e}")
    a3.download_button("📥 JSON", data=json.dumps(d, ensure_ascii=False, indent=2),
                       file_name=f"novelty_swarm_{int(time.time())}.json", mime="application/json",
                       use_container_width=True, key="_swarm_dl_json")
    try:
        from novelty_swarm import SwarmResult, SwarmCandidate, SkillStats
        md_src = SwarmResult(
            topic=d.get("topic", ""),
            candidates=[SwarmCandidate(**{k: v for k, v in c.items() if k in SwarmCandidate.__dataclass_fields__})
                        for c in cands],
            duplicates=[SwarmCandidate(**{k: v for k, v in c.items() if k in SwarmCandidate.__dataclass_fields__})
                        for c in (d.get("duplicates") or [])],
            skill_stats={k: SkillStats(**v) for k, v in (d.get("skill_stats") or {}).items()},
            elapsed_s=float(d.get("elapsed_s") or 0), llm_calls=int(d.get("llm_calls") or 0),
            judge_mode=d.get("judge_mode") or "heuristic",
        )
        md = result_to_markdown(md_src)
    except Exception:
        md = f"# Novelty Swarm — {d.get('topic','')}\n\n(markdown export unavailable)"
    a4.download_button("📥 Markdown", data=md, file_name=f"novelty_swarm_{int(time.time())}.md",
                       mime="text/markdown", use_container_width=True, key="_swarm_dl_md")


# ── Feedback (how real users judge the swarm) ────────────────────────────────
# Every rating lands in db.idea_feedback, the same table the Ideas tab uses,
# so admins can read "useful / not useful" rates and run ratings per topic
# with one query: SELECT feedback, COUNT(*) FROM idea_feedback GROUP BY 1.

RUN_FEEDBACK_PREFIX = "[swarm run]"


def _record_feedback(st: Any, d: Dict[str, Any], title: str, verdict: str, comment: str = "") -> bool:
    uid = st.session_state.get("user_id")
    if not uid:
        st.info("Log in to send feedback. It takes one click and helps us rank agents better.")
        return False
    try:
        import db
        tag = " (demo)" if is_demo_result(d) else ""
        db.save_idea_feedback(int(uid), f"{title}{tag}"[:200], verdict, comment)
        st.session_state.setdefault("_swarm_feedback_sent", set()).add(title)
        st.toast("Thanks, recorded.", icon="✅")
        return True
    except Exception as e:  # noqa: BLE001
        st.warning(f"Could not record feedback: {e}")
        return False


def _render_run_feedback(st: Any, d: Dict[str, Any]) -> None:
    with st.expander("How was this swarm run?", expanded=False):
        c1, c2 = st.columns([1, 3])
        stars = c1.radio("Rating", options=[5, 4, 3, 2, 1], index=0, horizontal=True,
                         format_func=lambda n: "⭐" * n, key="_swarm_rating")
        note = c2.text_input("What should be better? (optional)", key="_swarm_rating_note",
                             placeholder="e.g. ideas too similar, judge too generous, took too long")
        if st.button("Send feedback", key="_swarm_rating_send"):
            if _record_feedback(st, d, f"{RUN_FEEDBACK_PREFIX} {d.get('topic','')}", f"rating:{stars}", note):
                st.success("Recorded. Thank you.")
