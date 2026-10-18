"""Minimal Streamlit script that mounts the first-run banner and Start-here
card the way app.py does. Used by tests/test_onboarding_ui.py through
streamlit.testing.v1.AppTest, so the card can be driven without booting
the whole app. Session keys the test sets: has_results, running, _home_swarm_open."""
import streamlit as st

import novelty_swarm_ui as ui

provider_ok = ui.provider_ready()
flags = ui.onboarding_flags(
    has_results=bool(st.session_state.get("has_results")),
    running=bool(st.session_state.get("running")),
    dismissed=bool(st.session_state.get(ui.ONBOARD_DISMISSED_KEY)),
    provider_ok=provider_ok,
    swarm_open=bool(st.session_state.get("_home_swarm_open")),
)
action = None
if flags["show_banner"] and ui.render_provider_banner(st, offer_demo=flags["banner_demo_btn"]):
    action = "demo"
if flags["show_card"]:
    action = ui.render_start_here(st, provider_ok=provider_ok) or action
if action:
    st.session_state["last_action"] = action
st.caption(f"sidebar topic: {st.session_state.get('_preset_topic', '')}")
