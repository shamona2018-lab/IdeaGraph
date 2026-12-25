"""
sharing.py - Public share links for research ideas.

Provides:
  - create_share_url(): generates a public token + URL for an idea
  - render_owner_link(): shows that link to its owner, who can remove it
  - render_shared_idea_page(): beautiful public display page
  - build_share_meta(): OpenGraph meta tags for social sharing
"""

from __future__ import annotations

import html
import re
from typing import Any, Dict, Optional

import streamlit as st

import db


def get_base_url() -> str:
    """Get the base URL for share links."""
    # In production, set APP_BASE_URL env var
    import os
    return os.getenv("APP_BASE_URL", "http://localhost:8510")


def create_share_url(user_id: int, idea: Dict[str, Any], topic: str = "") -> str:
    """Create a public share URL for an idea."""
    token = db.create_share_token(user_id, idea, topic)
    base = get_base_url()
    return f"{base}/?share={token}"


def showcase_enabled() -> bool:
    """May shared ideas be listed on the public front page? Off unless the
    deployment says so (IDEAGRAPH_PUBLIC_SHOWCASE=1): a share link is meant for
    the people its owner sends it to."""
    import os
    return os.getenv("IDEAGRAPH_PUBLIC_SHOWCASE", "0").strip().lower() in ("1", "true", "yes", "on")


def render_owner_link(user_id: int, url_key: str, lang: str = "en") -> None:
    """The link kept in st.session_state[url_key], with a button that removes it."""
    url = st.session_state.get(url_key)
    if not url:
        return
    ar = lang == "ar"
    st.code(url, language=None)
    if showcase_enabled():
        st.caption("قد تظهر الأفكار المشاركة أيضًا في الصفحة الأولى العامة." if ar
                   else "Shared ideas can also appear on the public front page.")
    if st.button("إزالة هذا الرابط" if ar else "Remove this link", key=f"{url_key}_remove"):
        token = str(url).rpartition("share=")[2]
        db.delete_share_token(token, int(user_id))
        st.session_state.pop(url_key, None)
        st.toast("أُزيل الرابط." if ar else "Link removed.")
        st.rerun()


def _flat(v: Any) -> Any:
    """Idea data with every text on one line: an empty line inside an HTML
    block ends it, and what follows would be read as Markdown again."""
    if isinstance(v, str):
        return " ".join(v.split())
    if isinstance(v, dict):
        return {k: _flat(x) for k, x in v.items()}
    return [_flat(x) for x in v] if isinstance(v, (list, tuple)) else v


def _shown(text: Any) -> str:
    """Idea text on the public page: a stranger wrote it, so no images, links
    or HTML. Paragraphs, bold words and list marks keep their look."""
    from gap_flow_ui import md
    if isinstance(text, dict):
        text = "\n".join(f"{k}: {v}" for k, v in text.items())
    elif isinstance(text, (list, tuple)):
        text = "\n".join(f"- {v}" for v in text)
    lines = [md(ln) for ln in str(text or "").replace("\r", "\n").split("\n")]
    out = [re.sub(r"^\\([-*+] )", r"\1", ln).replace("\\*\\*", "**") for ln in lines]
    return "\n\n".join(ln for ln in out if ln) or "N/A"


def render_shared_idea_page(token: str) -> bool:
    """
    Render a beautiful public landing page for a shared idea.
    Returns True if the idea was found and rendered, False otherwise.
    """
    data = db.get_shared_idea(token)
    if not data:
        st.error("This share link was not found, has expired, or was turned off by its owner.")
        return False

    idea = data.get("idea", {})
    flat = _flat(idea)
    topic = _flat(str(data.get("topic") or "Research"))
    views = data.get("views", 0)
    likes = data.get("likes", 0)
    created = data.get("created_at", "")[:10]
    marked = owner_watermarked(data.get("user_id"))
    badge = (
        "<div style='display:inline-block;margin-top:10px;padding:3px 10px;"
        "border-radius:999px;background:rgba(255,255,255,0.2);font-size:12px'>"
        "✨ Made with IdeaGraph Free</div>"
        if marked else ""
    )

    # Hero section
    st.markdown(
        f"""
        <div style='background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                    padding: 40px; border-radius: 12px; color: white; margin-bottom: 20px;'>
            <div style='font-size: 12px; opacity: 0.9; letter-spacing: 2px; text-transform: uppercase;'>
                Research Idea • {html.escape(str(topic)[:50])}
            </div>
            <h1 style='margin: 10px 0; font-size: 28px; color: white;'>
                {html.escape(str(flat.get('title') or 'Untitled')[:100])}
            </h1>
            <div style='font-size: 14px; opacity: 0.85;'>
                👁️ {views} views · ❤️ {likes} likes · {html.escape(created)}
            </div>
            {badge}
        </div>
        """,
        unsafe_allow_html=True,
    )

    # The plain card first (same as in the app): novelty label with the
    # closest paper, why it is new, a plain summary and ways to do it. Two
    # columns, not four, so it reads on a phone.
    try:
        from novelty_swarm_ui import novelty_badge_html, routes_html
        cand = {"idea": flat}
        if idea.get("novelty_check") or idea.get("novelty_label"):
            st.markdown(novelty_badge_html(cand), unsafe_allow_html=True)
        why = str(flat.get("why_new") or "")
        if why:
            st.markdown(f'<div style="font-size:15px;margin:2px 0 8px 0"><b>Why this is new.</b> '
                        f'{html.escape(why)}</div>', unsafe_allow_html=True)
        if idea.get("plain_summary"):
            st.markdown(_shown(idea["plain_summary"]))
        if idea.get("method_routes"):
            st.markdown(routes_html(list(flat["method_routes"])), unsafe_allow_html=True)
    except Exception:  # noqa: BLE001 — the rest of the page still renders
        pass

    q = idea.get("quality_score", 0)
    badge_text = "Excellent" if q >= 0.7 else "Good" if q >= 0.5 else "Experimental"
    col1, col2 = st.columns(2)
    col1.metric("Kind of work", (idea.get("methodology_type") or "?").replace("_", " ").title()[:22])
    col2.metric("Size of step", (idea.get("novelty_level") or "?").capitalize())

    # Content sections
    st.markdown("### 💡 Motivation")
    st.markdown(_shown(idea.get("motivation")))

    st.markdown("### 🔬 Method")
    st.markdown(_shown(idea.get("method")))

    st.markdown("### 🎯 Hypothesis")
    st.markdown(_shown(idea.get("hypothesis")))

    # Novelty check: the prior-art report stamped on the idea, with its date,
    # so a shared link doubles as a dated record of what existed then.
    report = novelty_report(flat)
    if report is not None:
        try:
            from prior_art import render_prior_art_html
            st.markdown(f"### 🔎 Novelty check · {checked_on(report)}")
            st.markdown(render_prior_art_html(report), unsafe_allow_html=True)
        except Exception:
            pass

    with st.expander("See more details"):
        st.markdown("**Resources**")
        st.markdown(_shown(idea.get("resources")))
        st.markdown("**Expected Outcome**")
        st.markdown(_shown(idea.get("expected_outcome")))
        st.markdown("**Risk Assessment**")
        st.markdown(_shown(idea.get("risk_assessment")))

    # Like button
    st.divider()
    action_col1, action_col2, action_col3 = st.columns([1, 1, 2])
    with action_col1:
        if st.button(f"❤️ Like ({likes})", type="primary", use_container_width=True):
            new_likes = db.like_shared_idea(token)
            st.success(f"Thanks! Now at {new_likes} likes.")
            st.rerun()
    with action_col2:
        share_link = f"{get_base_url()}/?share={token}"
        st.code(share_link, language=None)
    with action_col3:
        # The one thing a visitor can do next: make their own ideas on the
        # same topic. The landing page picks the topic up from _pending_topic.
        if st.button("✨ Get ideas on your own topic", type="secondary", use_container_width=True,
                     key="_share_try"):
            st.session_state.clear()
            st.session_state["_pending_topic"] = str(topic)[:300]
            st.query_params.clear()
            st.rerun()
        if marked:
            st.caption("Made with IdeaGraph Free")
        else:
            st.caption("Shared from IdeaGraph")

    return True


def novelty_report(idea: Dict[str, Any]):
    """The prior-art report stamped on a shared idea, or None."""
    try:
        from prior_art import report_from_dict
    except Exception:
        return None
    meta = idea.get("execution_meta") if isinstance(idea, dict) else None
    return report_from_dict((meta or {}).get("prior_art")) if isinstance(meta, dict) else None


def checked_on(report) -> str:
    import time
    ts = getattr(report, "generated_at", 0) or 0
    return time.strftime("checked %Y-%m-%d %H:%M UTC", time.gmtime(ts)) if ts else "date unknown"


def owner_watermarked(owner_id: Optional[int]) -> bool:
    """Shares by free-plan users carry the "Made with IdeaGraph Free" badge.
    Decided by the owner's plan now, so upgrading clears old shares too."""
    try:
        import billing
        return billing.watermarked(int(owner_id)) if owner_id else True
    except Exception:
        return False


def build_share_meta(idea: Dict[str, Any], topic: str) -> str:
    """Build OpenGraph HTML meta tags for social sharing."""
    title = html.escape(str(idea.get("title") or "Research Idea")[:100], quote=True)
    report = novelty_report(idea)
    lead = (f"{report.verdict_label} ({checked_on(report)}). " if report is not None else "")
    description = html.escape(
        (lead + str(idea.get("motivation", "") or idea.get("method", "") or ""))[:200], quote=True,
    )

    return f"""
    <meta property="og:title" content="{title}">
    <meta property="og:description" content="{description}">
    <meta property="og:type" content="article">
    <meta name="twitter:card" content="summary_large_image">
    <meta name="twitter:title" content="{title}">
    <meta name="twitter:description" content="{description}">
    """
