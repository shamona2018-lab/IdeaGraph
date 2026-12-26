"""Mounts Protocol Studio alone for tests/test_protocol_studio.py (AppTest).
Session key the test may set: lang."""
import streamlit as st

import protocol_studio_ui as psui

psui.render_protocol_studio(st, st.session_state.get("lang", "en"))
