"""
gap_flow_ui.py — the "Gaps and titles" card on the home screen.

Runs gap_flow.find_gaps_and_titles for the user's topic and shows, as they
arrive: the gaps (each quoting the sentence of a real paper, with a link),
then titles for each gap, then each title's literature check. Everything is
plain text (no raw HTML), so paper metadata can't inject markup.

    render_gap_finder(st, topic, lang="en") -> dict | None
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

_STATE = "_gapflow_result"

LABEL_TEXT = {
    "en": {"new": "🟢 No close paper found", "adjacent": "🟡 Close work exists",
           "known": "🔴 A paper already does this", "unchecked": "⚪ Not checked (no paper site answered)",
           "checking": "⏳ Checking papers…"},
    "ar": {"new": "🟢 لم نجد بحثاً قريباً", "adjacent": "🟡 توجد أعمال قريبة",
           "known": "🔴 يوجد بحث ينفّذ هذا", "unchecked": "⚪ لم يُفحص (لم يُجب أي موقع أبحاث)",
           "checking": "⏳ جارٍ فحص الأبحاث…"},
}

TEXT = {
    "en": {
        "head": "#### 🔎 Gaps in the literature, and titles that fill them",
        "searching": "Searching real papers on “{topic}”…",
        "found_papers": "Read {n} papers. Looking for gaps their authors name…",
        "no_papers": "No paper site answered for this topic right now. Try again in a minute, or use different words.",
        "no_gaps": "None of the {n} most relevant papers names a gap in its abstract. Try a narrower topic "
                   "(a population, a place or a method), or see the ideas below.",
        "gap": "Gap {i}",
        "said_by": "Stated in",
        "later": "May already be addressed by",
        "titles": "Titles that would fill this gap",
        "closest": "closest paper",
        "template": "No AI model is connected, so these titles are built from the gap's own words. "
                    "Connect a model for better titles.",
        "copy": "📋 Copy all titles",
        "trust": "Every gap quotes a sentence from a real paper; open the link to check it. "
                 "“No close paper found” means none in the sources searched today, not proof that nobody did it.",
        "again": "Search again",
    },
    "ar": {
        "head": "#### 🔎 فجوات في الأدبيات، وعناوين تسدّها",
        "searching": "نبحث في أبحاث حقيقية عن «{topic}»…",
        "found_papers": "قرأنا {n} بحثاً. نبحث عن فجوات يذكرها مؤلفوها…",
        "no_papers": "لم يُجب أي موقع أبحاث لهذا الموضوع الآن. حاول بعد دقيقة أو بكلمات أخرى.",
        "no_gaps": "لا يذكر أيٌّ من أهم {n} أبحاث فجوةً في ملخصه. جرّب موضوعاً أضيق (فئة أو مكان أو طريقة).",
        "gap": "الفجوة {i}",
        "said_by": "مذكورة في",
        "later": "ربما عالجها",
        "titles": "عناوين تسدّ هذه الفجوة",
        "closest": "أقرب بحث",
        "template": "لا يوجد نموذج ذكاء اصطناعي متصل، لذا بُنيت العناوين من كلمات الفجوة نفسها.",
        "copy": "📋 نسخ كل العناوين",
        "trust": "كل فجوة تقتبس جملة من بحث حقيقي؛ افتح الرابط للتحقق.",
        "again": "ابحث مجدداً",
    },
}


def _tx(lang: str, key: str, **fmt: Any) -> str:
    s = TEXT.get(lang, TEXT["en"]).get(key) or TEXT["en"][key]
    return s.format(**fmt) if fmt else s


_MD = re.compile(r"([\\`*_{}\[\]()#+\-!|>~<])")


def md(text: Any) -> str:
    """Escape Markdown and HTML control characters in external text."""
    return _MD.sub(r"\\\1", re.sub(r"\s+", " ", str(text or "")).strip())


def safe_link(p: Dict[str, Any]) -> str:
    url = str(p.get("url") or "")
    if not url and p.get("doi"):
        url = "https://doi.org/" + str(p["doi"]).split("doi.org/")[-1]
    title = md(p.get("title") or "untitled")
    yr = f" ({p['year']})" if p.get("year") else ""
    if re.match(r"^https?://[^\s()<>]+$", url):
        return f"[{title}]({url}){yr}"
    return f"{title}{yr}"


def gap_markdown(g: Dict[str, Any], i: int, lang: str = "en") -> str:
    lines = [f"**{_tx(lang, 'gap', i=i)}: {md(g.get('outcome') or g.get('question') or '')}**",
             f"> “{md(g.get('statement'))}”"]
    srcs = "; ".join(safe_link(s) for s in g.get("sources") or [])
    if srcs:
        lines.append(f"{_tx(lang, 'said_by')}: {srcs}")
    if g.get("caveat"):
        lines.append(f"_{md(g['caveat'])}_")
    if g.get("later_work"):
        lines.append(f"⚠️ {_tx(lang, 'later')}: {safe_link(g['later_work'])}")
    return "\n\n".join(lines)


def title_markdown(t: Dict[str, Any], lang: str = "en") -> str:
    lab = LABEL_TEXT.get(lang, LABEL_TEXT["en"]).get(str(t.get("label") or "checking"), "")
    line = f"- **{md(t.get('title'))}**  \n  {lab}"
    c = t.get("closest") or {}
    if c.get("title") and t.get("label") in ("known", "adjacent", "new"):
        line += f" · {_tx(lang, 'closest')}: {safe_link(c)}"
    return line


def _client() -> Optional[Any]:
    """The configured model, or None (titles then come from a template)."""
    try:
        import novelty_swarm_ui as ui
        if ui.provider_ready() and not ui.demo_port():
            import novelty_swarm as ns
            return ns._resolve_client(ns._AUTOLOAD)
    except Exception:  # noqa: BLE001
        pass
    return None


def _render_result(st: Any, res: Dict[str, Any], lang: str) -> None:
    gaps: List[Dict[str, Any]] = res.get("gaps") or []
    titles: List[Dict[str, Any]] = res.get("titles") or []
    if not res.get("papers"):
        st.info(_tx(lang, "no_papers"))
        return
    if not gaps:
        st.info(_tx(lang, "no_gaps", n=len(res.get("papers") or [])))
        return
    for i, g in enumerate(gaps, 1):
        with st.container(border=True):
            st.markdown(gap_markdown(g, i, lang))
            mine = [t for t in titles if t.get("gap_index") == i - 1]
            if mine:
                st.markdown(f"**{_tx(lang, 'titles')}**")
                st.markdown("\n".join(title_markdown(t, lang) for t in mine))
    if res.get("title_source") == "template":
        st.caption(_tx(lang, "template"))
    with st.expander(_tx(lang, "copy"), expanded=False):
        st.code("\n".join(f"{n}. {t.get('title')}" for n, t in enumerate(titles, 1)), language=None)
    st.caption(_tx(lang, "trust"))


def render_gap_finder(st: Any, topic: str, lang: str = "en", tool: Any = None,
                      client: Any = "auto") -> Optional[Dict[str, Any]]:
    """Show gaps and titles for `topic`; runs once per topic and keeps the
    result in session state."""
    topic = re.sub(r"\s+", " ", str(topic or "")).strip()
    if not topic:
        return None
    st.markdown(_tx(lang, "head"))
    cached = st.session_state.get(_STATE)
    if isinstance(cached, dict) and cached.get("topic") == topic:
        _render_result(st, cached, lang)
        return cached
    import gap_flow
    import literature
    if tool is None:
        tool = literature.LiteratureTool(None, web_budget=0, per_source=8)
    if client == "auto":
        client = _client()
    status = st.empty()
    live = st.empty()
    status.caption(_tx(lang, "searching", topic=md(topic)))
    shown: Dict[str, Any] = {}

    def on_event(kind: str, payload: Any) -> None:
        # papers/gaps/titles come from this script's thread and are drawn at
        # once; per-title checks land from worker threads (no Streamlit
        # context there) and are drawn when the run ends.
        if kind not in ("papers", "gaps", "titles"):
            return
        if kind == "papers":
            status.caption(_tx(lang, "found_papers", n=len(payload or [])))
        elif kind == "gaps":
            shown["gaps"] = payload
        elif kind == "titles":
            shown["titles"] = payload
            with live.container():
                _render_result(st, {"papers": [1], "gaps": shown.get("gaps") or [], "titles": payload,
                                    "title_source": ""}, lang)

    try:
        res = gap_flow.find_gaps_and_titles(topic, tool=tool, client=client, on_event=on_event)
    except Exception as e:  # noqa: BLE001
        status.warning(f"Gap search failed: {type(e).__name__}")
        return None
    status.empty()
    live.empty()
    st.session_state[_STATE] = res
    _render_result(st, res, lang)
    return res
