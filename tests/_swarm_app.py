"""Minimal Streamlit script that mounts the Novelty Swarm panel. Used by
tests/test_swarm_ui_apptest.py through streamlit.testing.v1.AppTest."""
import streamlit as st

from novelty_swarm_ui import render_swarm_mode

if "ideas" not in st.session_state:
    st.session_state["ideas"] = []
results = {"topic": "few-shot learning for medical NLP", "ideas": st.session_state["ideas"]}
render_swarm_mode(st, results, st.session_state["ideas"])
st.caption(f"session ideas: {len(st.session_state['ideas'])}")
