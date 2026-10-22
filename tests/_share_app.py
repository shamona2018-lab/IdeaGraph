"""Minimal Streamlit script that renders a public share page. Used by tests
and for phone screenshots: SHARE_TOKEN names the token and SHARE_DB_DIR an
optional throwaway database folder."""
import os

import streamlit as st

import db
import sharing

if os.environ.get("SHARE_DB_DIR"):
    db._DB_DIR = os.environ["SHARE_DB_DIR"]
    db._DB_PATH = os.path.join(db._DB_DIR, "ui.db")
    if hasattr(db._conn_local, "wrapped"):
        del db._conn_local.wrapped

sharing.render_shared_idea_page(os.environ.get("SHARE_TOKEN") or st.query_params.get("share", ""))
