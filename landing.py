"""
landing.py - Marketing landing page for IdeaGraph.

Shows hero section, features, demo video placeholder, pricing tiers,
email capture, public leaderboard, and social proof.

Usage: called from app.py when user is not logged in or visits ?landing=1
"""

from __future__ import annotations

import random
from typing import List, Optional

import streamlit as st

import db
import newsletter
from i18n import language_choice, t as _t, tr
from stripe_integration import format_tier_comparison


def _start_tier_checkout(tier_key: str) -> None:
    """Pricing-card button: sign up for Free, otherwise go to Stripe.

    A visitor who isn't signed in is sent to sign in first; the chosen
    tier is remembered and checkout opens right after (see
    resume_pending_upgrade).
    """
    import billing

    user_id = st.session_state.get("user_id")
    if tier_key == "free" or not user_id:
        if tier_key != "free":
            st.session_state["_pending_upgrade_tier"] = tier_key
        st.session_state["_show_auth"] = True
        st.rerun()
        return
    billing.show_checkout_link(st, billing.start_upgrade_flow(int(user_id), tier_key))


def resume_pending_upgrade(st_module, user_id) -> None:
    """After sign-in, open the checkout the visitor picked on the landing page."""
    tier_key = st_module.session_state.pop("_pending_upgrade_tier", None)
    if not tier_key or not user_id:
        return
    import billing

    st_module.markdown(f"**Finishing your {billing.PLANS[tier_key].label} upgrade**")
    billing.show_checkout_link(st_module, billing.start_upgrade_flow(int(user_id), tier_key))


# Starter topics for people who arrive without one. Mixed on purpose: a
# student, a founder, a clinician, a policy person and a hobbyist should each
# see something that is theirs. Short enough to read on a phone button.
STARTER_TOPICS = (
    "early wildfire detection from satellite images",
    "cheaper insulin delivery in low-income countries",
    "AI tutors that adapt to a student's mood",
    "reducing food waste in restaurants",
    "drug repurposing for rare diseases",
    "carbon-negative concrete",
    "fair credit scoring without bank history",
    "detecting fake product reviews",
    "water-saving irrigation for small farms",
    "loneliness in older adults living alone",
    "battery recycling at city scale",
    "faster diagnosis of sepsis in emergency rooms",
    "making open-source software maintainers sustainable",
    "teaching Arabic reading to children with dyslexia",
    "urban heat islands and street trees",
    "privacy-preserving medical data sharing",
    "microplastics in drinking water",
    "remote work and team creativity",
    "early warning for crop disease from phone photos",
    "small language models on cheap phones",
)


# The Arabic page's starters. Each has its English search phrase in
# i18n.SEARCH_PHRASES, because the papers searched are in English.
STARTER_TOPICS_AR = (
    "الكشف المبكر عن حرائق الغابات من صور الأقمار الصناعية",
    "اللدائن الدقيقة في مياه الشرب",
    "تعليم القراءة العربية للأطفال ذوي عسر القراءة",
    "تقليل هدر الطعام في المطاعم",
    "الوحدة لدى كبار السن الذين يعيشون بمفردهم",
    "ترشيد مياه الري في المزارع الصغيرة",
    "الجزر الحرارية في المدن وأشجار الشوارع",
)


def starter_topics(n: int = 3, seed: Optional[int] = None, lang: str = "en") -> List[str]:
    """`n` different starter topics; the first is always the box's own
    placeholder example so the page reads as one story."""
    pool = STARTER_TOPICS_AR if lang == "ar" else STARTER_TOPICS
    rest = list(pool[1:])
    random.Random(seed).shuffle(rest)
    return [pool[0]] + rest[:max(0, n - 1)]


def surprise_topic(seed: Optional[int] = None, lang: str = "en") -> str:
    return random.Random(seed).choice(STARTER_TOPICS_AR if lang == "ar" else STARTER_TOPICS)


def render_landing_page() -> None:
    """Render the full landing page."""
    L = language_choice(st)

    # ── Custom CSS ────────────────────────────────────────────────────────
    st.markdown(
        """
        <style>
        .hero {
            background: linear-gradient(135deg, #0ea5e9 0%, #0284c7 50%, #0369a1 100%);
            padding: 60px 30px;
            border-radius: 16px;
            text-align: center;
            margin-bottom: 40px;
            color: white;
        }
        .hero h1 {
            /* !important: app.py's global heading rules force navy text
               and a small size, unreadable on this blue background. */
            font-size: 42px !important;
            margin: 0 0 16px 0;
            color: white !important;
            line-height: 1.2;
            font-weight: 800;
        }
        .hero p {
            font-size: 18px;
            opacity: 0.92;
            max-width: 640px;
            margin: 0 auto 24px auto;
            line-height: 1.6;
        }
        .pricing-card {
            background: #f0f9ff;
            border: 1px solid #bae6fd;
            border-radius: 12px;
            padding: 24px;
            height: 100%;
        }
        .pricing-card.popular {
            border: 2px solid #0ea5e9;
            position: relative;
            background: #e0f2fe;
        }
        .pricing-card.popular::before {
            content: "%s";
            position: absolute;
            top: -12px;
            left: 50%;
            transform: translateX(-50%);
            background: #0ea5e9;
            color: white;
            padding: 4px 16px;
            border-radius: 20px;
            font-size: 10px;
            font-weight: bold;
            letter-spacing: 1px;
        }
        .pricing-price {
            font-size: 36px;
            font-weight: 800;
            color: #0284c7;
            margin: 8px 0;
        }
        .feature-icon {
            font-size: 40px;
            margin-bottom: 12px;
        }
        .feature-card {
            background: #f0f9ff;
            border: 1px solid #e0f2fe;
            border-radius: 12px;
            padding: 24px;
            text-align: center;
            height: 100%;
        }
        .feature-card h3 {
            color: #0c4a6e;
            margin: 8px 0;
        }
        .feature-card p {
            color: #475569;
            font-size: 14px;
            line-height: 1.5;
        }
        /* Example topics wrap instead of ending in "…". */
        [class*="st-key-_landing_ex_"] button * { white-space: normal !important; overflow: visible !important; }
        [class*="st-key-_landing_ex_"] button { height: 100%; }
        @media (max-width: 640px) {
            .hero h1 { font-size: 24px !important; }
            .hero { padding: 22px 16px !important; margin-bottom: 12px !important; }
            .hero p { font-size: 15px !important; }
        }
        </style>
        """.replace("%s", _t("l_popular", L)),
        unsafe_allow_html=True,
    )

    # ── Hero Section ──────────────────────────────────────────────────────
    st.markdown(
        f"""
        <div class="hero">
            <h1>{_t("l_h1", L)}</h1>
            <p>{_t("l_sub", L)}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Try-it box: type a topic on the landing page, press one button, and the
    # ideas start as soon as the free account exists (app.py picks up
    # _pending_topic after sign-in).
    _t1, try_col, _t3 = st.columns([1, 3, 1])
    with try_col:
        # Plain widgets, not st.form (a form left open by a bare import of
        # app.py breaks every later page in the same process).
        tc1, tc2 = st.columns([3, 1.2])
        try_topic = tc1.text_input(
            _t("l_topic", L), key="_landing_topic", label_visibility="collapsed",
            placeholder=_t("l_ph", L),
        )
        try_go = tc2.button(_t("l_go", L), type="primary", use_container_width=True,
                            key="_landing_go")
        st.caption(_t("l_free", L))
        # A blank box is the hardest screen for a first-time visitor: one
        # click on an example (or "Surprise me") starts a run without typing.
        st.caption(_t("l_try", L))
        # Kept in the session: a fresh shuffle on the click's rerun would
        # give the pressed button a different topic.
        if "_landing_examples" not in st.session_state or st.session_state.get("_landing_examples_lang", L) != L:
            st.session_state["_landing_examples"] = starter_topics(3, lang=L)
        st.session_state["_landing_examples_lang"] = L
        ex = list(st.session_state["_landing_examples"])
        ecols = st.columns(len(ex) + 1)
        picked = None
        for i, t in enumerate(ex):
            if ecols[i].button(t, key=f"_landing_ex_{i}", use_container_width=True):
                picked = t
        if ecols[-1].button(_t("l_surprise", L), key="_landing_surprise", use_container_width=True):
            picked = surprise_topic(lang=L)
        if picked:
            st.session_state["_pending_topic"] = picked
            st.session_state["_show_auth"] = True
            st.rerun()
        if try_go:
            if str(try_topic or "").strip():
                st.session_state["_pending_topic"] = str(try_topic).strip()[:300]
                st.session_state["_show_auth"] = True
                st.rerun()
            else:
                st.warning(_t("l_empty", L))

    # CTA buttons
    cta_col1, cta_col2, cta_col3 = st.columns([1, 2, 1])
    with cta_col2:
        c1, c2 = st.columns(2)
        with c1:
            # One primary action on the page (the Find gaps button above);
            # returning users sign in here.
            if st.button(_t("l_signin", L), type="secondary", use_container_width=True):
                st.session_state["_show_auth"] = True
                st.rerun()
        with c2:
            if st.button(_t("l_how", L), type="secondary", use_container_width=True):
                st.session_state["_show_demo"] = True

    if st.session_state.get("_show_demo"):
        st.markdown(_t("l_how_h", L))
        st.info(_t("l_how_body", L))

    st.divider()

    # ── Features Section ──────────────────────────────────────────────────
    st.markdown(_t("l_why", L))

    f1, f2, f3 = st.columns(3)
    with f1:
        st.markdown(
            '<div class="feature-card">'
            '<div class="feature-icon">🧠</div>'
            f'<h3>{_t("l_f1", L)}</h3>'
            f'<p>{_t("l_f1b", L)}</p></div>',
            unsafe_allow_html=True,
        )
    with f2:
        st.markdown(
            '<div class="feature-card">'
            '<div class="feature-icon">📚</div>'
            f'<h3>{_t("l_f2", L)}</h3>'
            f'<p>{_t("l_f2b", L)}</p></div>',
            unsafe_allow_html=True,
        )
    with f3:
        st.markdown(
            '<div class="feature-card">'
            '<div class="feature-icon">⚡</div>'
            f'<h3>{_t("l_f3", L)}</h3>'
            f'<p>{_t("l_f3b", L)}</p></div>',
            unsafe_allow_html=True,
        )

    st.divider()

    # ── Public Leaderboard ────────────────────────────────────────────────
    st.markdown("## 🏆 Community Leaderboard")
    st.caption("Top research ideas generated by the community this week")

    try:
        top_ideas = db.get_top_shared_ideas(limit=5)
        if top_ideas:
            for i, item in enumerate(top_ideas, 1):
                idea = item.get("idea", {})
                title = idea.get("title", "Untitled")[:80]
                topic = item.get("topic", "Research")[:40]
                views = item.get("views", 0)
                likes = item.get("likes", 0)
                q = idea.get("quality_score", 0)

                rank_emoji = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"][min(i - 1, 4)]

                st.markdown(
                    f"""
                    <div style="background: rgba(52, 152, 219, 0.05); border-left: 3px solid #3498db;
                                padding: 12px 16px; border-radius: 8px; margin-bottom: 8px;">
                        <div style="font-size: 11px; color: #7f8c8d; text-transform: uppercase;">
                            {rank_emoji} {topic}
                        </div>
                        <div style="font-weight: bold; font-size: 15px; margin: 4px 0;">{title}</div>
                        <div style="font-size: 12px; color: #95a5a6;">
                            Quality: {q:.2f} · 👁️ {views} · ❤️ {likes}
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
        else:
            st.info("Be the first to share an idea! Sign up and create one to appear here.")
    except Exception:
        st.info("Leaderboard loading...")

    st.divider()

    # ── Pricing Section ───────────────────────────────────────────────────
    st.markdown(_t("l_price", L))
    st.caption(_t("l_price_sub", L))
    st.caption(_t("l_selfhost", L))

    tiers = format_tier_comparison()
    price_cols = st.columns(4)

    for i, (tier_key, tier_data) in enumerate(tiers.items()):
        with price_cols[i]:
            price, per_month = tier_data["price"], ""
            if L == "ar" and price.endswith("/mo"):
                price, per_month = price[:-3], '<span style="font-size: 16px;"> شهريًا</span>'
            popular_class = "popular" if tier_data.get("popular") else ""
            features_html = "".join(
                f"<li style='color: #475569; font-size: 13px; line-height: 2;'>✓ {tr(f, L)}</li>"
                for f in tier_data["features"]
            )
            st.markdown(
                f"""
                <div class="pricing-card {popular_class}">
                    <h3 style="margin: 0;">{tr(tier_data['name'], L)}</h3>
                    <div class="pricing-price"><bdi dir="ltr">{price}</bdi>{per_month}</div>
                    <ul style="list-style: none; padding: 0; margin: 16px 0;">
                        {features_html}
                    </ul>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if st.button(tr(tier_data["cta"], L), key=f"tier_{tier_key}", use_container_width=True):
                _start_tier_checkout(tier_key)

    st.divider()

    # ── Email Capture ─────────────────────────────────────────────────────
    st.markdown(_t("l_digest", L))
    st.caption(_t("l_digest_sub", L))

    email_col1, email_col2 = st.columns([3, 1])
    with email_col1:
        email_input = st.text_input(
            _t("l_email", L),
            placeholder="you@university.edu",
            key="landing_email_input",
            label_visibility="collapsed",
            autocomplete="email",
        )
    with email_col2:
        if st.button(_t("l_subscribe", L), type="primary", use_container_width=True):
            if email_input:
                success, msg = newsletter.subscribe(email_input)
                if success:
                    st.success(msg)
                else:
                    st.error(tr(msg, L))
            else:
                st.warning(_t("l_email_empty", L))

    st.divider()

    # ── Footer ────────────────────────────────────────────────────────────
    st.markdown(
        f"""
        <div class="ig-centre" style="text-align: center; padding: 30px; color: #475569; font-size: 12px;">
            <p><strong>IdeaGraph</strong> — {_t("l_foot1", L)}</p>
            <p>{_t("l_foot2", L)}</p>
            <p>© 2026 IdeaGraph · <a href="#" style="color: #475569;">{_t("l_privacy", L)}</a> · <a href="#" style="color: #475569;">{_t("l_terms", L)}</a> · <a href="#" style="color: #475569;">{_t("l_contact", L)}</a></p>
        </div>
        """,
        unsafe_allow_html=True,
    )
