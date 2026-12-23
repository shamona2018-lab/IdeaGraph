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
        "no_gaps": "None of the {n} papers read names a gap in its abstract. Try the topic in other words, or "
                   "narrow it to a population, a place or a method.",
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
        "st_background": "🟡 The paper's own starting point; that paper may already fill part of it",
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
        "st_review": "🟢 A review names this as missing from the literature",
        "st_later_full": "🟠 A later paper may already work on this: {link}, which cites this paper and shares the "
                         "words {words}. Read it before building on this gap.",
        "st_later_kw": "🟠 A newer paper has similar wording: {link} (shared words: {words}). It may already work on this.",
        "cited_none": "Later work: cited by {n} later papers; none of the most cited ones shares this gap's wording.",
        "cited_zero": "Later work: no paper cites this one yet.",
        "later_unchecked": "Later work: not checked (no citation record for this paper).",
        "missing_word": "⚠️ The source paper does not mention {words}, so it may be off your topic.",
        "review": "review",
        "model_none": "No titles yet: the connected AI model returned nothing usable. The built-in demo model cannot "
                      "write titles; connect a real model (Claude, DeepSeek or a local one) in the settings to get "
                      "titles, each checked against the literature. The gaps and their papers above are real.",
        "other_script": "Gap finding reads English abstracts for now. Type the topic in English (its usual English "
                        "term) and try again.",
        "off_topic": "The paper sites returned nothing that matches “{topic}”. Check the spelling, or use the "
                     "field's usual words.",
        "few_papers": "Only {n} matched this topic, and no gap is named there. Try a broader topic.",
        "one_paper": "1 paper",
        "n_papers": "{n} papers",
        "degraded": "⚠️ No paper site answered just now. These papers come from the small built-in index and may be "
                    "off topic; try again in a minute.",
        "sent_to": "Your topic is sent as a search query to OpenAlex, PubMed, arXiv, Crossref and Semantic Scholar"
                   "{model}. Nothing else about you is sent.",
        "sent_model": ", and to the connected AI model to write titles",
        "another": "Search gaps for another topic",
        "another_go": "🔎 Find gaps",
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
        "st_review": "🟢 مراجعة علمية تذكر أن هذا ناقص في الأدبيات",
        "st_later_full": "🟠 ربما يعالجها بحث أحدث: {link}، وهو يستشهد بهذا البحث ويشاركه الكلمات {words}. اقرأه قبل البناء على هذه الفجوة.",
        "st_later_kw": "🟠 بحث أحدث بصياغة مشابهة: {link} (كلمات مشتركة: {words}). ربما يعالج هذه الفجوة.",
        "cited_none": "أعمال لاحقة: استشهد به {n} بحثاً لاحقاً؛ لا يشارك أيٌّ من أكثرها استشهاداً صياغة هذه الفجوة.",
        "cited_zero": "أعمال لاحقة: لم يستشهد أي بحث بهذا البحث بعد.",
        "later_unchecked": "أعمال لاحقة: لم تُفحص (لا يوجد سجل استشهادات لهذا البحث).",
        "missing_word": "⚠️ البحث المصدر لا يذكر {words}، فقد يكون خارج موضوعك.",
        "review": "مراجعة",
        "no_title": "لم يعطِ النموذج عنواناً صالحاً لهذه الفجوة.",
        "model_none": "لا عناوين بعد: النموذج المتصل لم يُرجع شيئاً صالحاً. النموذج التجريبي لا يكتب عناوين؛ صِل نموذجاً حقيقياً من الإعدادات للحصول على عناوين مفحوصة. الفجوات وأبحاثها أعلاه حقيقية.",
        "other_script": "البحث عن الفجوات يقرأ الملخصات الإنجليزية حالياً. اكتب الموضوع بالإنجليزية (بمصطلحه المعتاد) وحاول مجدداً.",
        "off_topic": "لم تُرجع مواقع الأبحاث شيئاً يطابق «{topic}». راجع الإملاء أو استخدم المصطلحات المعتادة في المجال.",
        "few_papers": "طابق هذا الموضوعَ {n} فقط ولا تُذكر فيه فجوة. جرّب موضوعاً أوسع.",
        "one_paper": "بحث واحد",
        "n_papers": "{n} أبحاث",
        "degraded": "⚠️ لم يُجب أي موقع أبحاث الآن. هذه الأبحاث من الفهرس الصغير المدمج وقد تكون خارج الموضوع؛ حاول بعد دقيقة.",
        "sent_to": "يُرسل موضوعك كاستعلام بحث إلى OpenAlex وPubMed وarXiv وCrossref وSemantic Scholar{model}. لا يُرسل شيء آخر عنك.",
        "sent_model": "، وإلى نموذج الذكاء الاصطناعي المتصل لكتابة العناوين",
        "another": "ابحث عن فجوات موضوع آخر",
        "another_go": "🔎 ابحث عن الفجوات",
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


_MD = re.compile(r"([\\`*_{}\[\]()#+\-!|>~<$:&@])")
_BIDI = re.compile("[\u202a-\u202e\u2066-\u2069\u200e\u200f]")


def md(text: Any) -> str:
    """Escape Markdown and HTML control characters in external text."""
    text = re.sub(r"\s+", " ", _BIDI.sub("", str(text or ""))).strip()
    # Break bare web addresses and emails so Markdown does not turn text
    # from a paper record into a live link ("www.x", "http://x", "a@b.c":
    # the last two still rendered as links in Round 3).
    text = re.sub(r"(?i)\bwww\.", "www\u200b.", text)
    text = text.replace("://", ":\u200b//")
    return _MD.sub(r"\\\1", text)


def _short(title: Any, n: int = 90) -> str:
    t = re.sub(r"\s+", " ", str(title or "")).strip()
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def safe_link(p: Dict[str, Any], cap: int = 0) -> str:
    url = str(p.get("url") or "")
    if not url and p.get("doi"):
        url = "https://doi.org/" + str(p["doi"]).split("doi.org/")[-1]
    title = md(_short(p.get("title"), cap) if cap else (p.get("title") or "untitled")) or "untitled"
    yr = f" ({p['year']})" if p.get("year") else ""
    # http(s) only, no spaces or brackets, and no "user:password@host" part
    if re.match(r"^https?://[^\s()<>@]+$", url.split("?")[0].split("#")[0]) and re.match(r"^https?://[^\s()<>]+$", url):
        return f"[{title}]({url}){yr}"
    return f"{title}{yr}"


def _src(sx: Dict[str, Any], lang: str, cap: int = 0) -> str:
    out = safe_link(sx, cap)
    if sx.get("review"):
        out += f" · {_tx(lang, 'review')}"
    if isinstance(sx.get("citations"), int) and sx["citations"] > 0:
        out += f" · {sx['citations']} citations"
    if sx.get("trust") == "repository":
        out += f" · {_tx(lang, 'repo')}"
    return out


def gap_status(g: Dict[str, Any], lang: str = "en") -> str:
    """One plain verdict line per gap."""
    lw = g.get("later_work")
    if lw:
        words = ", ".join(md(w) for w in (lw.get("shared") or [])[:5])
        if words:
            key = "st_later_full" if lw.get("cites_source") else "st_later_kw"
            return _tx(lang, key, link=safe_link(lw, 90), words=words)
        return f"{_tx(lang, 'st_later')}: {safe_link(lw, 90)}"
    if g.get("status") == "open":
        if any(sx.get("review") for sx in g.get("sources") or []) and "review" in str(g.get("caveat") or "").lower():
            return _tx(lang, "st_review")
        return _tx(lang, "st_open")
    if g.get("status") == "background":
        return _tx(lang, "st_background")
    return ""


def later_note(g: Dict[str, Any], lang: str = "en") -> str:
    """What the later-work check found when it found no paper to name."""
    if g.get("later_work") or "later_checked" not in g:
        return ""
    if not g.get("later_checked"):
        return _tx(lang, "later_unchecked")
    n = g.get("citing_count")
    if isinstance(n, int):
        return _tx(lang, "cited_zero") if n == 0 else _tx(lang, "cited_none", n=n)
    return ""


def gap_markdown(g: Dict[str, Any], i: int, lang: str = "en") -> str:
    """The quoted sentence is the headline: it is the evidence, word for
    word, in full-strength bold text (a Markdown blockquote renders at 60%
    opacity, the faintest text on the card: Round 4 design audit)."""
    lines = [f"{_tx(lang, 'gap', i=i)}", f"**“{md(g.get('statement'))}”**"]
    srcs = "; ".join(_src(sx, lang, 90) for sx in g.get("sources") or [])
    if srcs:
        lines.append(f"{_tx(lang, 'said_by')}: {srcs}")
    status = gap_status(g, lang)
    if status:
        lines.append(status)
    elif g.get("caveat") and not g.get("status"):
        lines.append(f"_{md(g['caveat'])}_")
    note = later_note(g, lang)
    if note:
        lines.append(f"_{note}_")
    miss = re.search(r"does not mention (.+?)\.(?:\s|$)", str(g.get("caveat") or ""))
    if miss:
        lines.append(_tx(lang, "missing_word", words=md(miss.group(1))))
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


def _count(lang: str, n: int) -> str:
    return _tx(lang, "one_paper") if n == 1 else _tx(lang, "n_papers", n=n)


def _render_result(st: Any, res: Dict[str, Any], lang: str) -> None:
    gaps: List[Dict[str, Any]] = res.get("gaps") or []
    titles: List[Dict[str, Any]] = res.get("titles") or []
    papers = res.get("papers") or []
    reason = str(res.get("reason") or "")
    if reason == "other_script":
        st.info(_tx(lang, "other_script"))
        return
    if reason == "off_topic":
        st.info(_tx(lang, "off_topic", topic=md(res.get("topic"))))
        return
    if not papers:
        st.info(_tx(lang, "no_papers"))
        return
    if res.get("degraded"):
        st.warning(_tx(lang, "degraded"))
    if not gaps:
        st.info(_tx(lang, "few_papers", n=_count(lang, len(papers))) if len(papers) <= 3
                else _tx(lang, "no_gaps", n=len(papers)))
        _papers_expander(st, papers, lang)
        return
    draft = res.get("title_source") == "template"
    by_model = res.get("title_source") == "model"
    for i, g in enumerate(gaps, 1):
        with st.container(border=True):
            st.markdown(gap_markdown(g, i, lang))
            mine = [t for t in titles if t.get("gap_index") == i - 1]
            if mine:
                st.caption(_tx(lang, "titles"))
                st.markdown("\n".join(title_markdown(t, lang, draft) for t in mine))
            elif by_model and titles:
                st.caption(_tx(lang, "no_title"))
    # One notice for the whole list, not one per card.
    if by_model and not titles:
        st.info(_tx(lang, "model_none"))
    if draft and not titles:
        st.info(_tx(lang, "need_model"))
    if draft and titles:
        st.caption(_tx(lang, "template"))
    if titles:
        with st.expander(_tx(lang, "copy"), expanded=False):
            st.code(result_text(res), language=None)
    _papers_expander(st, papers, lang)
    st.caption(_tx(lang, "trust") + " " + _tx(lang, "sent_to", model=_tx(lang, "sent_model") if by_model else ""))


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


ANON_RUNS_PER_HOUR = 200      # all signed-out sessions together


def _user_key(st: Any) -> str:
    """The signed-in user, or this browser session. Round 3 gave every
    signed-out visitor the one key "anon", so 20 runs by one visitor
    blocked all the others; now each session has its own allowance and
    signed-out sessions together share a larger cap (see _allow)."""
    try:
        ss = st.session_state
        if ss.get("user_id"):
            return str(ss["user_id"])
        if not ss.get("_gap_anon"):
            import uuid
            ss["_gap_anon"] = uuid.uuid4().hex[:16]
        return "anon:" + str(ss["_gap_anon"])
    except Exception:  # noqa: BLE001
        return "anon"


def _allow(st: Any) -> bool:
    key = _user_key(st)
    if key.startswith("anon"):
        now = time.time()
        with _RUNS_LOCK:
            pool = [t for t in _RUNS.get("anon:*", []) if now - t < 3600.0]
            if len(pool) >= ANON_RUNS_PER_HOUR:
                _RUNS["anon:*"] = pool
                return False
            pool.append(now)
            _RUNS["anon:*"] = pool
    return allow_run(key)


_OVERRIDE = "_gapflow_topic_run"


def _another_topic(st: Any, base_topic: str, lang: str) -> None:
    """A topic box under the result, so a second topic does not need the
    page closed and retyped (Round 4 new-user test)."""
    try:
        with st.form("_gapflow_again", border=False):
            c1, c2 = st.columns([4, 1])
            new = c1.text_input(_tx(lang, "another"), key="_gapflow_again_topic", max_chars=MAX_TOPIC_CHARS)
            go = c2.form_submit_button(_tx(lang, "another_go"), use_container_width=True)
        if go and str(new or "").strip():
            st.session_state[_OVERRIDE] = (base_topic, re.sub(r"\s+", " ", str(new)).strip()[:MAX_TOPIC_CHARS])
            st.rerun()
    except Exception as e:  # noqa: BLE001 — a rerun request must pass; anything else only hides the box
        if type(e).__name__ in ("RerunException", "StopException"):
            raise


def render_gap_finder(st: Any, topic: str, lang: str = "en", tool: Any = None,
                      client: Any = "auto") -> Optional[Dict[str, Any]]:
    """Show gaps and titles for `topic`; runs once per topic and keeps the
    result in session state."""
    topic = re.sub(r"\s+", " ", str(topic or "")).strip()[:MAX_TOPIC_CHARS]
    if not topic:
        return None
    base_topic = topic
    ov = st.session_state.get(_OVERRIDE)
    if isinstance(ov, (tuple, list)) and len(ov) == 2 and ov[0] == base_topic and ov[1]:
        topic = str(ov[1])            # a second topic typed under the result
    st.markdown(_tx(lang, "head"))
    if topic != base_topic:
        st.caption(f"{_tx(lang, 'about')}: {md(topic)}")
    cached = st.session_state.get(_STATE)
    if isinstance(cached, dict) and cached.get("topic") == topic:
        _render_result(st, cached, lang)
        _another_topic(st, base_topic, lang)
        return cached
    import gap_flow
    import literature
    if client == "auto":
        client = _client()
    # A topic already answered for someone else costs nothing, so it does
    # not use up a run.
    if not gap_flow.has_cached(topic, client) and not _allow(st):
        st.warning(_tx(lang, "limit", n=runs_per_hour()))
        if isinstance(cached, dict):
            _render_result(st, cached, lang)
        return cached if isinstance(cached, dict) else None
    if tool is None:
        tool = literature.LiteratureTool(None, web_budget=0, per_source=8)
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
            if payload:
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
    _another_topic(st, base_topic, lang)
    return res


def render_gap_check(st: Any, lang: str = "en", tool: Any = None, field: str = "") -> Optional[Dict[str, Any]]:
    """"Check a gap you already have": paste a claimed gap, get a verdict
    and the papers it rests on."""
    opened = bool(str(st.session_state.get("_gapcheck_claim") or "").strip()
                  or st.session_state.get("_gapcheck_result"))
    with st.expander(_tx(lang, "check_head"), expanded=opened):
        st.caption(_tx(lang, "check_help") + " " + _tx(lang, "sent_to", model=""))
        claim = st.text_area(_tx(lang, "check_box"), key="_gapcheck_claim", max_chars=600, height=90)
        fld = st.text_input(_tx(lang, "check_field"), key="_gapcheck_field", value=field[:200], max_chars=200)
        go = st.button(_tx(lang, "check_go"), key="_gapcheck_go")
        res = st.session_state.get("_gapcheck_result")
        if go and str(claim or "").strip():
            if not _allow(st):
                st.warning(_tx(lang, "limit", n=runs_per_hour()))
            else:
                import gap_flow
                import literature
                if tool is None:
                    tool = literature.LiteratureTool(None, web_budget=0, per_source=8)
                with st.spinner(_tx(lang, "searching", topic=md(str(claim)[:80]))):
                    try:
                        res = gap_flow.check_gap(tool, claim, fld)
                    except Exception as e:  # noqa: BLE001
                        st.warning(f"Gap check failed: {type(e).__name__}")
                        res = None
                st.session_state["_gapcheck_result"] = res
        if isinstance(res, dict) and res.get("statement"):
            st.markdown(f"**“{md(res['statement'])}”**")
            st.markdown(_tx(lang, 'v_' + str(res.get('verdict') or 'unchecked')))
            if res.get("closest"):
                st.caption(_tx(lang, "closest_papers"))
                st.markdown("\n".join(f"- {_src(p, lang)}" for p in res["closest"]))
            if res.get("stated_by"):
                st.caption(_tx(lang, "also_stated"))
                for sb in res["stated_by"]:
                    st.markdown(f"**“{md(sb.get('quote'))}”**\n\n" + "; ".join(_src(x, lang, 90) for x in sb.get("sources") or []))
            _papers_expander(st, res.get("papers") or [], lang)
        return res if isinstance(res, dict) else None
