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
        "about": "About",
        "st_open": "🟢 Authors call this still open",
        "st_background": "🟡 Named as the paper's starting point; the paper may fill part of it",
        "st_later": "🟠 A newer paper may already address this",
        "repo": "⚠️ unreviewed upload",
        "need_model": "Titles need an AI model, and none is connected. The gap and its paper above are real; "
                      "connect a model to get titles checked against the literature.",
        "no_title": "The model gave no usable title for this gap.",
        "draft": "draft",
        "pool_only": "compared only with this topic's papers",
        "papers_read": "📚 The {n} papers read",
        "limit": "You have run {n} gap searches in the last hour, which is the limit. "
                 "Your last result is still below; try a new topic later.",
        "check_head": "🧑‍🏫 Check a gap you already have",
        "check_help": "Paste the gap a student claims (one or two sentences). IdeaGraph searches real papers "
                      "and shows what it found.",
        "check_box": "The claimed gap",
        "check_field": "Field (optional)",
        "check_go": "Check this gap",
        "v_addressed": "🔴 A paper is very close to this claim by its wording. Read it before accepting the gap; "
                       "it may study another population or setting.",
        "v_still_stated": "🟢 Authors of the papers below name a gap like this one, and no very close paper was "
                          "found. Check the year of each quote.",
        "v_no_close_work": "🟡 No close paper and nobody names this gap in the papers found. It may be open, "
                           "or the wording may differ from the field's; try other words.",
        "v_unchecked": "⚪ No paper site answered, so nothing can be said yet. Try again in a minute.",
        "closest_papers": "Closest papers found",
        "also_stated": "Authors who name a similar gap",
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
        "about": "عن",
        "st_open": "🟢 يصفها المؤلفون بأنها ما زالت مفتوحة",
        "st_background": "🟡 ذُكرت كنقطة انطلاق للبحث؛ قد يعالج البحث جزءاً منها",
        "st_later": "🟠 ربما عالجها بحث أحدث",
        "repo": "⚠️ ملف غير محكَّم",
        "need_model": "لا يوجد عنوان مقترح: تحتاج هذه الفجوة إلى نموذج ذكاء اصطناعي لصياغة عنوان جيد.",
        "draft": "مسودة",
        "pool_only": "قورن بأبحاث هذا الموضوع فقط",
        "papers_read": "📚 الأبحاث الـ{n} التي قُرئت",
        "limit": "أجريت {n} عملية بحث عن الفجوات في الساعة الأخيرة وهو الحد الأقصى. نتيجتك الأخيرة في الأسفل.",
        "check_head": "🧑‍🏫 تحقّق من فجوة لديك",
        "check_help": "الصق الفجوة التي يدّعيها الطالب (جملة أو جملتان). يبحث IdeaGraph في أبحاث حقيقية ويعرض ما وجده.",
        "check_box": "الفجوة المدّعاة",
        "check_field": "المجال (اختياري)",
        "check_go": "تحقّق من هذه الفجوة",
        "v_addressed": "🔴 يوجد بحث قريب جداً من هذا. اقرأه قبل قبول الفجوة.",
        "v_still_stated": "🟢 مؤلفو الأبحاث أنفسهم يذكرون هذه الفجوة، ولم نجد بحثاً قريباً جداً.",
        "v_no_close_work": "🟡 لا يوجد بحث قريب ولا أحد يذكر هذه الفجوة فيما وجدناه. قد تكون مفتوحة أو تختلف صياغتها؛ جرّب كلمات أخرى.",
        "v_unchecked": "⚪ لم يُجب أي موقع أبحاث، فلا يمكن الحكم الآن. حاول بعد دقيقة.",
        "closest_papers": "أقرب الأبحاث",
        "also_stated": "مؤلفون يذكرون فجوة مشابهة",
    },
}


def _tx(lang: str, key: str, **fmt: Any) -> str:
    s = TEXT.get(lang, TEXT["en"]).get(key) or TEXT["en"][key]
    return s.format(**fmt) if fmt else s


_MD = re.compile(r"([\\`*_{}\[\]()#+\-!|>~<$:&])")


def md(text: Any) -> str:
    """Escape Markdown and HTML control characters in external text."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    # Break bare web addresses so Markdown does not turn text from a paper
    # record into a live link ("www.x" / "http://x" autolinking).
    text = re.sub(r"(?i)\bwww\.", "www\u200b.", text)
    return _MD.sub(r"\\\1", text)


def safe_link(p: Dict[str, Any]) -> str:
    url = str(p.get("url") or "")
    if not url and p.get("doi"):
        url = "https://doi.org/" + str(p["doi"]).split("doi.org/")[-1]
    title = md(p.get("title") or "untitled")
    yr = f" ({p['year']})" if p.get("year") else ""
    if re.match(r"^https?://[^\s()<>]+$", url):
        return f"[{title}]({url}){yr}"
    return f"{title}{yr}"


def _src(sx: Dict[str, Any], lang: str) -> str:
    out = safe_link(sx)
    if isinstance(sx.get("citations"), int) and sx["citations"] > 0:
        out += f" · {sx['citations']} citations"
    if sx.get("trust") == "repository":
        out += f" · {_tx(lang, 'repo')}"
    return out


def gap_status(g: Dict[str, Any], lang: str = "en") -> str:
    """One plain verdict line per gap."""
    if g.get("later_work"):
        return _tx(lang, "st_later")
    if g.get("status") == "open":
        return _tx(lang, "st_open")
    if g.get("status") == "background":
        return _tx(lang, "st_background")
    return ""


def gap_markdown(g: Dict[str, Any], i: int, lang: str = "en") -> str:
    """The quoted sentence is the headline: it is the evidence, word for
    word. The short phrase cut from it is only an "about" hint."""
    lines = [f"**{_tx(lang, 'gap', i=i)}**", f"> “{md(g.get('statement'))}”"]
    srcs = "; ".join(_src(sx, lang) for sx in g.get("sources") or [])
    if srcs:
        lines.append(f"{_tx(lang, 'said_by')}: {srcs}")
    status = gap_status(g, lang)
    if status:
        lines.append(status)
    if g.get("later_work"):
        lines.append(f"{_tx(lang, 'later')}: {safe_link(g['later_work'])}")
    elif g.get("caveat") and not g.get("status"):
        lines.append(f"_{md(g['caveat'])}_")
    return "\n\n".join(lines)


def title_markdown(t: Dict[str, Any], lang: str = "en", draft: bool = False) -> str:
    lab = LABEL_TEXT.get(lang, LABEL_TEXT["en"]).get(str(t.get("label") or "checking"), "")
    tag = f" _({_tx(lang, 'draft')})_" if draft else ""
    line = f"- **{md(t.get('title'))}**{tag}  \n  {lab}"
    c = t.get("closest") or {}
    if c.get("title") and t.get("label") in ("known", "adjacent", "new"):
        short = dict(c, title=(str(c["title"])[:70] + "…") if len(str(c["title"])) > 70 else c["title"])
        line += f" · {_tx(lang, 'closest')}: {safe_link(short)}"
    if t.get("live_search") is False and t.get("label") in ("known", "adjacent", "new"):
        line += f" · _{_tx(lang, 'pool_only')}_"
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


def _papers_expander(st: Any, papers: List[Dict[str, Any]], lang: str) -> None:
    real = [p for p in papers or [] if isinstance(p, dict) and p.get("title")]
    if not real:
        return
    with st.expander(_tx(lang, "papers_read", n=len(real)), expanded=False):
        st.markdown("\n".join(f"- {safe_link(p)}" for p in real))


def _render_result(st: Any, res: Dict[str, Any], lang: str) -> None:
    gaps: List[Dict[str, Any]] = res.get("gaps") or []
    titles: List[Dict[str, Any]] = res.get("titles") or []
    papers = res.get("papers") or []
    if not papers:
        st.info(_tx(lang, "no_papers"))
        return
    if not gaps:
        st.info(_tx(lang, "no_gaps", n=len(papers)))
        _papers_expander(st, papers, lang)
        return
    draft = res.get("title_source") == "template"
    for i, g in enumerate(gaps, 1):
        with st.container(border=True):
            st.markdown(gap_markdown(g, i, lang))
            mine = [t for t in titles if t.get("gap_index") == i - 1]
            if mine:
                st.caption(_tx(lang, "titles"))
                st.markdown("\n".join(title_markdown(t, lang, draft) for t in mine))
            elif res.get("title_source") == "model":
                st.caption(_tx(lang, "no_title"))
    if draft and not titles:
        st.info(_tx(lang, "need_model"))
    if draft and titles:
        st.caption(_tx(lang, "template"))
    if titles:
        with st.expander(_tx(lang, "copy"), expanded=False):
            st.code(result_text(res), language=None)
    _papers_expander(st, papers, lang)
    st.caption(_tx(lang, "trust"))


def result_text(res: Dict[str, Any]) -> str:
    """Plain text of the whole result: each gap's quote and source link
    with its titles, so what is copied keeps its evidence."""
    out: List[str] = [f"Topic: {res.get('topic', '')}", ""]
    titles = res.get("titles") or []
    for i, g in enumerate(res.get("gaps") or [], 1):
        out.append(f"Gap {i}: \"{g.get('statement', '')}\"")
        for sx in g.get("sources") or []:
            link = sx.get("url") or (f"https://doi.org/{sx['doi']}" if sx.get("doi") else "")
            out.append(f"  Source: {sx.get('title', '')}" + (f" ({sx['year']})" if sx.get("year") else "")
                       + (f" {link}" if link else ""))
        for t in [t for t in titles if t.get("gap_index") == i - 1]:
            out.append(f"  Title: {t.get('title', '')} [{t.get('label', 'unchecked')}]")
        out.append("")
    return "\n".join(out).strip()


# ── run limit ────────────────────────────────────────────────────────────────
# A gap search costs ~10-20 paper-site calls and, with a model, a few model
# calls on the owner's key; the swarm and the pipeline have run limits and
# this did not (Round 2 security audit).

import os  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

MAX_TOPIC_CHARS = 300
_RUNS: Dict[str, List[float]] = {}
_RUNS_LOCK = threading.Lock()


def runs_per_hour() -> int:
    try:
        return max(1, int(os.environ.get("IDEAGRAPH_GAP_RUNS_PER_HOUR", "20")))
    except ValueError:
        return 20


def allow_run(user_key: Any, now: Optional[float] = None) -> bool:
    """True (and counted) while this user is under the hourly limit."""
    now = time.time() if now is None else now
    key = str(user_key or "anon")
    with _RUNS_LOCK:
        if len(_RUNS) > 50_000:
            _RUNS.clear()
        recent = [t for t in _RUNS.get(key, []) if now - t < 3600.0]
        if len(recent) >= runs_per_hour():
            _RUNS[key] = recent
            return False
        recent.append(now)
        _RUNS[key] = recent
        return True


def _user_key(st: Any) -> str:
    try:
        ss = st.session_state
        # Signed-out sessions share one key: a page refresh must not hand out
        # a fresh allowance.
        return str(ss.get("user_id") or "anon")
    except Exception:  # noqa: BLE001
        return "anon"


def render_gap_finder(st: Any, topic: str, lang: str = "en", tool: Any = None,
                      client: Any = "auto") -> Optional[Dict[str, Any]]:
    """Show gaps and titles for `topic`; runs once per topic and keeps the
    result in session state."""
    topic = re.sub(r"\s+", " ", str(topic or "")).strip()[:MAX_TOPIC_CHARS]
    if not topic:
        return None
    st.markdown(_tx(lang, "head"))
    cached = st.session_state.get(_STATE)
    if isinstance(cached, dict) and cached.get("topic") == topic:
        _render_result(st, cached, lang)
        return cached
    if not allow_run(_user_key(st)):
        st.warning(_tx(lang, "limit", n=runs_per_hour()))
        if isinstance(cached, dict):
            _render_result(st, cached, lang)
        return cached if isinstance(cached, dict) else None
    import gap_flow
    import literature
    if tool is None:
        tool = literature.LiteratureTool(None, web_budget=0, per_source=8)
    if client == "auto":
        client = _client()
    status = st.empty()
    live = st.empty()
    status.caption(_tx(lang, "searching", topic=md(topic)))
    shown: Dict[str, Any] = {"papers": [], "gaps": [], "titles": [], "title_source": ""}

    def redraw() -> None:
        with live.container():
            _render_result(st, {"topic": topic, **shown}, lang)

    def on_event(kind: str, payload: Any) -> None:
        # All events arrive on this script's thread (gap_flow collects its
        # workers' results before emitting), so each one can redraw.
        if kind == "papers":
            shown["papers"] = payload or []
            status.caption(_tx(lang, "found_papers", n=len(payload or [])))
        elif kind == "gaps":
            shown["gaps"] = payload or []
            if payload:
                redraw()
        elif kind == "titles":
            shown["titles"] = payload or []
            shown["title_source"] = "pending"
            redraw()
        elif kind in ("title_checked", "gap_updated"):
            redraw()

    try:
        res = gap_flow.find_gaps_and_titles(topic, tool=tool, client=client, on_event=on_event,
                                            use_cache=True)
    except Exception as e:  # noqa: BLE001
        status.warning(f"Gap search failed: {type(e).__name__}")
        return None
    status.empty()
    live.empty()
    st.session_state[_STATE] = res
    _render_result(st, res, lang)
    return res


def render_gap_check(st: Any, lang: str = "en", tool: Any = None, field: str = "") -> Optional[Dict[str, Any]]:
    """"Check a gap you already have": paste a claimed gap, get a verdict
    and the papers it rests on."""
    with st.expander(_tx(lang, "check_head"), expanded=False):
        st.caption(_tx(lang, "check_help"))
        claim = st.text_area(_tx(lang, "check_box"), key="_gapcheck_claim", max_chars=600, height=90)
        fld = st.text_input(_tx(lang, "check_field"), key="_gapcheck_field", value=field[:200], max_chars=200)
        go = st.button(_tx(lang, "check_go"), key="_gapcheck_go")
        res = st.session_state.get("_gapcheck_result")
        if go and str(claim or "").strip():
            if not allow_run(_user_key(st)):
                st.warning(_tx(lang, "limit", n=runs_per_hour()))
            else:
                import gap_flow
                import literature
                if tool is None:
                    tool = literature.LiteratureTool(None, web_budget=0, per_source=8)
                with st.spinner(_tx(lang, "searching", topic=md(str(claim)[:80]))):
                    res = gap_flow.check_gap(tool, claim, fld)
                st.session_state["_gapcheck_result"] = res
        if isinstance(res, dict) and res.get("statement"):
            st.markdown(f"> “{md(res['statement'])}”")
            st.markdown(f"**{_tx(lang, 'v_' + str(res.get('verdict') or 'unchecked'))}**")
            if res.get("closest"):
                st.caption(_tx(lang, "closest_papers"))
                st.markdown("\n".join(f"- {_src(p, lang)}" for p in res["closest"]))
            if res.get("stated_by"):
                st.caption(_tx(lang, "also_stated"))
                for sb in res["stated_by"]:
                    st.markdown(f"> “{md(sb.get('quote'))}”\n\n" + "; ".join(_src(x, lang) for x in sb.get("sources") or []))
            _papers_expander(st, res.get("papers") or [], lang)
        return res if isinstance(res, dict) else None
