"""Round 12 look: indigo/violet brand, softer cards, a home screen with three
tool tiles and a "What's new" strip. Injected after app.py's own CSS so these
rules win; the colours in the older inline styles were moved to the same
indigo scale (sky #0ea5e9 → indigo #6366f1 and so on)."""
from __future__ import annotations

import html
from typing import Any, Optional

BRAND = "#4f46e5"
BRAND_2 = "#7c3aed"
INK = "#1e1b4b"

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
html, body, [class*="css"], .stMarkdown, button, input, textarea, select {
    font-family: 'Inter', 'Segoe UI', 'Noto Sans Arabic', system-ui, -apple-system, sans-serif !important;
}
[data-testid="stAppViewContainer"] {
    background:
        radial-gradient(900px 380px at 85% -8%, rgba(124,58,237,0.10) 0%, transparent 60%),
        radial-gradient(700px 300px at -5% 10%, rgba(79,70,229,0.08) 0%, transparent 60%),
        #fafaff !important;
}
[data-testid="stHeader"] { background: transparent !important; }
.skip-to-content:not(:focus):not(:focus-visible) { opacity: 0 !important; pointer-events: none; top: -200px !important; }
h1, h2, h3, h4 { color: #1e1b4b !important; letter-spacing: -0.02em; font-weight: 750 !important; }

/* sidebar: clean white panel */
[data-testid="stSidebar"] {
    background: linear-gradient(180deg, #ffffff 0%, #f5f3ff 100%) !important;
    border-right: 1px solid #e0e7ff !important;
    box-shadow: 2px 0 18px rgba(30,27,75,0.04);
}

/* buttons */
.stButton > button, [data-testid="stDownloadButton"] button, [data-testid="stFormSubmitButton"] button {
    border-radius: 12px !important;
    min-height: 2.6rem;
    font-weight: 600 !important;
    transition: transform .12s ease, box-shadow .2s ease, background .2s ease !important;
}
.stButton > button[kind="primary"], [data-testid="stFormSubmitButton"] button[kind="primaryFormSubmit"],
[data-testid="stDownloadButton"] button[kind="primary"] {
    background: linear-gradient(135deg, #4f46e5 0%, #7c3aed 100%) !important;
    border: none !important;
    color: #fff !important;
    box-shadow: 0 6px 18px rgba(79,70,229,0.28) !important;
}
.stButton > button[kind="primary"]:hover { transform: translateY(-1px); box-shadow: 0 10px 24px rgba(79,70,229,0.34) !important; }
.stButton > button[kind="secondary"]:hover { transform: translateY(-1px); }

/* cards */
[data-testid="stVerticalBlock"] > div[data-testid="stVerticalBlockBorderWrapper"],
[data-testid="stVerticalBlockBorderWrapper"] {
    border-radius: 16px !important;
    border-color: #e6e8fb !important;
    background: #ffffff !important;
    box-shadow: 0 1px 2px rgba(30,27,75,0.04), 0 10px 28px rgba(30,27,75,0.05);
}
[data-testid="stExpander"] { border-radius: 14px !important; }
[data-testid="stExpander"] summary { font-weight: 600; }
[data-testid="stTextInput"] input, [data-testid="stTextArea"] textarea { border-radius: 12px !important; }
[data-testid="stAlert"] { border-radius: 14px !important; }

/* home hero + tiles */
.ig-hero {
    background: linear-gradient(120deg, #312e81 0%, #4f46e5 45%, #7c3aed 100%);
    border-radius: 22px; padding: 30px 34px 26px; color: #fff; margin: 4px 0 18px;
    box-shadow: 0 18px 40px rgba(79,70,229,0.25); position: relative; overflow: hidden;
}
.ig-hero:after { content: ""; position: absolute; width: 340px; height: 340px; border-radius: 50%;
    right: -80px; top: -120px; background: radial-gradient(circle, rgba(255,255,255,0.18), transparent 70%); }
.ig-hero .ig-hi { font-size: 30px; font-weight: 800; letter-spacing: -0.02em; line-height: 1.2; }
.ig-hero .ig-sub { font-size: 16px; opacity: .92; margin-top: 6px; max-width: 760px; }
.ig-new-row { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 16px; }
.ig-chip { background: rgba(255,255,255,0.16); border: 1px solid rgba(255,255,255,0.28);
    padding: 5px 12px; border-radius: 999px; font-size: 13px; font-weight: 500; }
.ig-chip b { color: #fde68a; }
.ig-tile { background: #fff; border: 1px solid #e6e8fb; border-radius: 18px; padding: 20px 20px 14px;
    min-height: 176px; box-shadow: 0 1px 2px rgba(30,27,75,0.04), 0 10px 28px rgba(30,27,75,0.06); }
.ig-tile .ig-ico { width: 46px; height: 46px; border-radius: 14px; display: flex; align-items: center;
    justify-content: center; font-size: 24px; margin-bottom: 12px; }
.ig-tile .ig-t { font-size: 18px; font-weight: 700; color: #1e1b4b; }
.ig-tile .ig-d { font-size: 14px; color: #475569; margin-top: 6px; line-height: 1.45; }
.ig-badge { display: inline-block; font-size: 11px; font-weight: 700; letter-spacing: .04em;
    background: linear-gradient(135deg,#f59e0b,#f97316); color: #fff; border-radius: 999px;
    padding: 2px 8px; margin-inline-start: 8px; vertical-align: middle; }
.ig-section { font-size: 13px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase;
    color: #6366f1; margin: 22px 0 8px; }
@media (max-width: 640px) {
    .ig-hero { padding: 22px 20px; border-radius: 18px; }
    .ig-hero .ig-hi { font-size: 23px; }
    .ig-tile { min-height: 0; }
}
</style>
"""

TXT = {
    "hi": {"en": "Welcome back, {name}.", "ar": "مرحباً بعودتك يا {name}."},
    "hi_anon": {"en": "Welcome to IdeaGraph.", "ar": "مرحباً بك في IdeaGraph."},
    "sub": {"en": "From a real gap in the literature to a study plan your supervisor can check, with every paper "
                  "and every number traceable.",
            "ar": "من فجوة حقيقية في الأدبيات إلى خطة دراسة يستطيع مشرفك مراجعتها، مع إمكانية تتبع كل بحث وكل رقم."},
    "new": {"en": "<b>New</b> Protocol Studio", "ar": "<b>جديد</b> استوديو البروتوكول"},
    "new2": {"en": "<b>New</b> sample size in code", "ar": "<b>جديد</b> حجم العينة بالشيفرة"},
    "new3": {"en": "<b>New</b> references checked against real records",
             "ar": "<b>جديد</b> التحقق من المراجع في سجلات حقيقية"},
    "new4": {"en": "<b>New</b> look", "ar": "<b>جديد</b> تصميم جديد"},
    "tools": {"en": "Start with one of three tools", "ar": "ابدأ بإحدى الأدوات الثلاث"},
    "t1": {"en": "Find research gaps", "ar": "اكتشف الفجوات البحثية"},
    "d1": {"en": "Gaps quoted word for word from real papers, each with its link, and titles that fill them.",
           "ar": "فجوات مقتبسة حرفياً من أبحاث حقيقية مع روابطها، وعناوين تملؤها."},
    "b1": {"en": "Type a topic below ↓", "ar": "اكتب موضوعاً بالأسفل ↓"},
    "t2": {"en": "Protocol Studio", "ar": "استوديو البروتوكول"},
    "d2": {"en": "Turn a question into a study protocol: design, sample size, checked references, supervisor score.",
           "ar": "حوّل سؤالاً إلى بروتوكول دراسة: التصميم، حجم العينة، مراجع مُتحقق منها، تقييم المشرف."},
    "b2": {"en": "Open Protocol Studio", "ar": "افتح استوديو البروتوكول"},
    "t3": {"en": "Brainstorm new ideas", "ar": "ولّد أفكاراً جديدة"},
    "d3": {"en": "Twelve AI agents write ideas, check each against the literature and rank them.",
           "ar": "اثنا عشر وكيلاً ذكياً يكتبون أفكاراً، ويتحققون منها في الأدبيات، ويرتبونها."},
    "b3": {"en": "Start a brainstorm", "ar": "ابدأ جلسة أفكار"},
    "badge": {"en": "NEW", "ar": "جديد"},
}


def t(key: str, lang: str = "en", **fmt: Any) -> str:
    row = TXT[key]
    s = row.get(lang) or row["en"]
    return s.format(**fmt) if fmt else s


def inject(st: Any) -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def hero_html(lang: str = "en", name: Optional[str] = None) -> str:
    hi = t("hi", lang, name=html.escape(str(name))) if name else t("hi_anon", lang)
    chips = "".join(f'<span class="ig-chip">{t(k, lang)}</span>' for k in ("new", "new2", "new3", "new4"))
    return (f'<div class="ig-hero"><div class="ig-hi">{hi}</div>'
            f'<div class="ig-sub">{t("sub", lang)}</div><div class="ig-new-row">{chips}</div></div>')


def tile_html(icon: str, bg: str, title: str, desc: str, badge: str = "") -> str:
    b = f'<span class="ig-badge">{badge}</span>' if badge else ""
    return (f'<div class="ig-tile"><div class="ig-ico" style="background:{bg}">{icon}</div>'
            f'<div class="ig-t">{title}{b}</div><div class="ig-d">{desc}</div></div>')


def render_home(st: Any, lang: str = "en", name: Optional[str] = None) -> Optional[str]:
    """Hero + three tool tiles. Returns "protocol" or "swarm" when a tile's
    button was pressed, else None."""
    st.markdown(hero_html(lang, name), unsafe_allow_html=True)
    st.markdown(f'<div class="ig-section">{t("tools", lang)}</div>', unsafe_allow_html=True)
    c1, c2, c3 = st.columns(3)
    action = None
    with c1:
        st.markdown(tile_html("🔎", "#eef2ff", t("t1", lang), t("d1", lang)), unsafe_allow_html=True)
        st.caption(t("b1", lang))
    with c2:
        st.markdown(tile_html("📋", "#fef3c7", t("t2", lang), t("d2", lang), t("badge", lang)), unsafe_allow_html=True)
        if st.button(t("b2", lang), key="home_tile_protocol", type="primary", use_container_width=True):
            action = "protocol"
    with c3:
        st.markdown(tile_html("💡", "#f3e8ff", t("t3", lang), t("d3", lang)), unsafe_allow_html=True)
        if st.button(t("b3", lang), key="home_tile_swarm", use_container_width=True):
            action = "swarm"
    return action
