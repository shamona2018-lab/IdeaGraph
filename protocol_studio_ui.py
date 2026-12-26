"""Protocol Studio screen (Streamlit). Logic lives in protocol_studio.py.

Open it with `open_studio(session_state, question=..., papers=...)` from any
card, or from the sidebar button. The page asks six short steps and keeps a
live supervisor score; the protocol downloads as Word or Markdown.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, List, Optional

import protocol_studio as ps

SHOW = "_show_protocol_studio"
PREFILL = "_protocol_prefill"
_K = "ps_"          # widget key prefix

T: Dict[str, Dict[str, str]] = {
    "title": {"en": "📋 Protocol Studio", "ar": "📋 استوديو البروتوكول"},
    "sub": {"en": "Turn a research question into a study protocol your supervisor can check. "
                  "**You design, it checks:** the sample size is computed in code with every input shown, every "
                  "reference is checked against real records, and nothing is written for you that you have not chosen.",
            "ar": "حوّل سؤال بحثك إلى بروتوكول دراسة يستطيع مشرفك مراجعته. **أنت تصمّم، وهو يتحقق:** "
                  "يُحسب حجم العينة بالشيفرة مع إظهار كل المدخلات، ويُتحقق من كل مرجع في سجلات حقيقية، "
                  "ولا يُكتب لك شيء لم تختره."},
    "vs_chat": {"en": "Why not just ask a chatbot? A chat answer can invent references and sample sizes. Here a "
                      "reference that does not resolve to a real paper is flagged, and every number can be re-done by hand.",
                "ar": "لماذا لا تسأل روبوت محادثة؟ قد يخترع روبوت المحادثة مراجع وأحجام عينات. هنا يُعلَّم كل مرجع لا "
                      "يطابق بحثاً حقيقياً، ويمكن إعادة حساب كل رقم يدوياً."},
    "back": {"en": "← Back to IdeaGraph", "ar": "→ العودة إلى IdeaGraph"},
    "s1": {"en": "1 · Your question", "ar": "1 · سؤالك"},
    "q_ph": {"en": "e.g. What is the effect of a peer-led hand-washing programme on diarrhoea among children in "
                   "primary schools in Idlib?",
             "ar": "مثال: ما أثر برنامج غسل اليدين بقيادة الأقران على الإسهال لدى أطفال المدارس الابتدائية في إدلب؟"},
    "examples": {"en": "Or start from an example:", "ar": "أو ابدأ بمثال:"},
    "from_gap": {"en": "Started from this gap:", "ar": "بدأ من هذه الفجوة:"},
    "s2": {"en": "2 · Who, what, compared with what", "ar": "2 · مَن، وماذا، مقارنةً بماذا"},
    "s2_note": {"en": "Guessed from your question. Correct anything that is wrong.",
                "ar": "مستنتج من سؤالك. صحّح أي خطأ."},
    "population": {"en": "Population (who exactly?)", "ar": "المجتمع (مَن بالضبط؟)"},
    "exposure": {"en": "Exposure or intervention", "ar": "التعرض أو التدخل"},
    "comparator": {"en": "Compared with", "ar": "مقارنةً بـ"},
    "outcome": {"en": "Primary outcome (one)", "ar": "النتيجة الأساسية (واحدة)"},
    "setting": {"en": "Setting (where?)", "ar": "المكان (أين؟)"},
    "s3": {"en": "3 · Study design", "ar": "3 · تصميم الدراسة"},
    "suggested": {"en": "Suggested: **{d}**, because {why}. You choose.",
                  "ar": "المقترح: **{d}**، لأن {why}. القرار لك."},
    "otype": {"en": "The primary outcome is", "ar": "النتيجة الأساسية"},
    "binary": {"en": "Yes/no (a proportion)", "ar": "نعم/لا (نسبة)"},
    "continuous": {"en": "A number or score (a mean)", "ar": "رقم أو درجة (متوسط)"},
    "tool": {"en": "How will you measure it? (questionnaire, scale or test, with its validation study)",
             "ar": "كيف ستقيسها؟ (استبيان أو مقياس أو اختبار، مع دراسة التحقق من صدقه)"},
    "s4": {"en": "4 · Sample size", "ar": "4 · حجم العينة"},
    "p1_prev": {"en": "Expected proportion (from earlier studies; 0.5 if unknown)", "ar": "النسبة المتوقعة (من دراسات سابقة؛ 0.5 إن لم تُعرف)"},
    "margin": {"en": "Margin of error (± how close?)", "ar": "هامش الخطأ (± كم؟)"},
    "pop_n": {"en": "Population size, if known (0 = large)", "ar": "حجم المجتمع إن كان معروفاً (0 = كبير)"},
    "p1": {"en": "Proportion with the outcome in the comparison group", "ar": "نسبة النتيجة في مجموعة المقارنة"},
    "p2": {"en": "Proportion you expect in the study group (the smallest change that matters)",
           "ar": "النسبة المتوقعة في مجموعة الدراسة (أصغر تغيير مهم)"},
    "p_before": {"en": "Proportion before", "ar": "النسبة قبل"},
    "p_after": {"en": "Proportion after (smallest change that matters)", "ar": "النسبة بعد (أصغر تغيير مهم)"},
    "delta": {"en": "Smallest difference that matters", "ar": "أصغر فرق مهم"},
    "sd": {"en": "Standard deviation (from an earlier study)", "ar": "الانحراف المعياري (من دراسة سابقة)"},
    "sd_mean": {"en": "Standard deviation", "ar": "الانحراف المعياري"},
    "margin_mean": {"en": "Margin of error for the mean (same units)", "ar": "هامش الخطأ للمتوسط (بنفس الوحدة)"},
    "power": {"en": "Power", "ar": "القوة الإحصائية"},
    "alpha": {"en": "Significance level (two-sided)", "ar": "مستوى الدلالة (ثنائي الطرف)"},
    "csize": {"en": "People per cluster", "ar": "عدد الأفراد في كل عنقود"},
    "icc": {"en": "ICC (how alike people in one cluster are; 0.01–0.05 is common)",
            "ar": "معامل الارتباط داخل العنقود ICC (عادة 0.01–0.05)"},
    "survey_cluster": {"en": "I will sample by clusters (schools, villages…)", "ar": "سأختار العينة بالعناقيد (مدارس، قرى…)"},
    "attr": {"en": "Expected drop-out or non-response", "ar": "نسبة الانسحاب أو عدم الاستجابة المتوقعة"},
    "recruit": {"en": "Recruit", "ar": "جنّد"},
    "people": {"en": "people", "ar": "مشاركاً"},
    "analysed": {"en": "{n} needed for analysis", "ar": "{n} مطلوب للتحليل"},
    "per_group": {"en": "{a} + {b} per group", "ar": "{a} + {b} لكل مجموعة"},
    "clusters": {"en": "{c} clusters per group", "ar": "{c} عنقوداً لكل مجموعة"},
    "how": {"en": "How this number was computed (show your supervisor)", "ar": "كيف حُسب هذا الرقم (أرِه لمشرفك)"},
    "basis": {"en": "Where do these expected values come from? (cite a study, pilot data or a clinical judgement)",
              "ar": "من أين أتت هذه القيم المتوقعة؟ (اذكر دراسة أو بيانات تجريبية أو حكماً سريرياً)"},
    "ss_err": {"en": "Check the inputs: {e}", "ar": "راجع المدخلات: {e}"},
    "s5": {"en": "5 · Participants and confounders", "ar": "5 · المشاركون والمتغيرات المربكة"},
    "sampling": {"en": "How will participants be chosen?", "ar": "كيف سيُختار المشاركون؟"},
    "sampling_opts": {"en": "Simple random from a list|Systematic (every k-th)|Stratified random|Cluster sampling|"
                            "Consecutive (everyone eligible in a period)|Convenience (say why)",
                      "ar": "عشوائية بسيطة من قائمة|منتظمة (كل k)|عشوائية طبقية|عنقودية|"
                            "متتالية (كل مؤهل خلال فترة)|ملائمة (اذكر السبب)"},
    "sampling_more": {"en": "From which list or place, and who is eligible / excluded?",
                      "ar": "من أي قائمة أو مكان، ومن المؤهل / المستبعد؟"},
    "conf": {"en": "Confounders to adjust for (one per line)", "ar": "المتغيرات المربكة (واحد في كل سطر)"},
    "conf_ph": {"en": "age\nsex\nsocioeconomic status", "ar": "العمر\nالجنس\nالمستوى الاجتماعي الاقتصادي"},
    "s6": {"en": "6 · References, checked", "ar": "6 · المراجع، بعد التحقق"},
    "find": {"en": "🔎 Find the closest real papers", "ar": "🔎 ابحث عن أقرب الأبحاث الحقيقية"},
    "found_none": {"en": "No papers came back. Try fewer words, or English terms.",
                   "ar": "لم تُرجع أي أبحاث. جرّب كلمات أقل أو مصطلحات إنجليزية."},
    "use": {"en": "Cite", "ar": "استشهد"},
    "dois": {"en": "Paste the DOIs of references you plan to cite (any text with DOIs in it works)",
             "ar": "الصق أرقام DOI للمراجع التي تنوي الاستشهاد بها (أي نص يحتوي DOI يصلح)"},
    "verify": {"en": "✓ Check these references", "ar": "✓ تحقق من هذه المراجع"},
    "no_doi": {"en": "No DOI found in that text.", "ar": "لم يُعثر على DOI في النص."},
    "refs_sum": {"en": "{v} of {n} references verified against OpenAlex.", "ar": "تم التحقق من {v} من {n} مرجعاً في OpenAlex."},
    "ai_bg": {"en": "✍️ Draft a background paragraph from the cited papers (uses your AI model)",
              "ar": "✍️ اكتب فقرة خلفية من المراجع المختارة (يستخدم نموذج الذكاء الاصطناعي لديك)"},
    "ai_bg_note": {"en": "The model may cite only the papers above; any other citation is removed.",
                   "ar": "يُسمح للنموذج بالاستشهاد بالمراجع أعلاه فقط؛ ويُحذف أي استشهاد آخر."},
    "ai_fail": {"en": "The model did not answer. You can write the background yourself.",
                "ar": "لم يُجب النموذج. يمكنك كتابة الخلفية بنفسك."},
    "bg": {"en": "Background (edit freely)", "ar": "الخلفية (عدّل كما تشاء)"},
    "s7": {"en": "7 · Ethics", "ar": "7 · الأخلاقيات"},
    "score": {"en": "Supervisor checklist: {s} of {t}", "ar": "قائمة تحقق المشرف: {s} من {t}"},
    "ready": {"en": "Ready to send to your supervisor.", "ar": "جاهز للإرسال إلى مشرفك."},
    "missing": {"en": "What is still missing", "ar": "ما الذي ما زال ناقصاً"},
    "preview": {"en": "👁 Preview the whole protocol", "ar": "👁 معاينة البروتوكول كاملاً"},
    "word": {"en": "⬇️ Word (.docx)", "ar": "⬇️ ملف وورد (.docx)"},
    "md": {"en": "⬇️ Markdown", "ar": "⬇️ ماركداون"},
    "json": {"en": "⬇️ Data (.json)", "ar": "⬇️ بيانات (.json)"},
    "keep": {"en": "This page is not saved to your account yet: download the file to keep it.",
             "ar": "لا تُحفظ هذه الصفحة في حسابك بعد: نزّل الملف للاحتفاظ به."},
    "open_btn": {"en": "📋 Protocol Studio", "ar": "📋 استوديو البروتوكول"},
    "open_help": {"en": "Turn a question into a study protocol: sample size, checked references, analysis plan.",
                  "ar": "حوّل سؤالاً إلى بروتوكول دراسة: حجم العينة، مراجع مُتحقق منها، خطة تحليل."},
    "landing_btn": {"en": "📋 New: plan a study protocol (no account needed)",
                    "ar": "📋 جديد: خطّط لبروتوكول دراسة (دون حساب)"},
    "gap_btn": {"en": "📋 Turn this gap into a study protocol", "ar": "📋 حوّل هذه الفجوة إلى بروتوكول دراسة"},
    "title_btn": {"en": "📋 Plan the study", "ar": "📋 خطّط للدراسة"},
}

WHY_AR = {
    "pre_post": "السؤال يتحدث عن قبل وبعد",
    "cluster_rct": "التدخل يُطبَّق عبر مجموعات كاملة (مدارس، عيادات، قرى)",
    "rct": "السؤال يسأل هل يُجدي تدخل ما",
    "cohort": "السؤال عن خطر أو تعرّض عبر الزمن",
    "cross_sectional": "السؤال عن مدى انتشار أمر ما أو ما يرتبط به",
}

EXAMPLES = {
    "en": ["What is the prevalence of burnout among nurses in public hospitals in Aleppo?",
           "What is the effect of a peer-led hand-washing programme on diarrhoea among children in primary schools in Idlib?",
           "Is the association between screen time and sleep quality stronger in university students who study at night?"],
    "ar": ["ما مدى انتشار الاحتراق الوظيفي بين الممرضين في المستشفيات العامة في حلب؟",
           "ما أثر برنامج غسل اليدين بقيادة الأقران على الإسهال لدى أطفال المدارس الابتدائية في إدلب؟",
           "ما العلاقة بين وقت الشاشة وجودة النوم لدى طلاب الجامعة؟"],
}


def _t(lang: str, key: str, **fmt: Any) -> str:
    row = T.get(key, {})
    s = row.get(lang) or row.get("en") or key
    return s.format(**fmt) if fmt else s


def open_studio(ss: Any, question: str = "", papers: Optional[List[Dict[str, Any]]] = None,
                gap: str = "") -> None:
    """Ask the app to show the studio, prefilled. Call st.rerun() after."""
    ss[PREFILL] = {"question": str(question or "")[:600], "gap": str(gap or "")[:600],
                   "papers": [p for p in (papers or []) if isinstance(p, dict)][:8]}
    ss[SHOW] = True


def _seed(ss: Any) -> None:
    """Move a prefill into the widgets once."""
    pre = ss.pop(PREFILL, None)
    if not pre:
        return
    for k in list(ss.keys()):
        if str(k).startswith(_K):
            del ss[k]
    ss[_K + "question"] = pre.get("question", "")
    ss[_K + "gap"] = pre.get("gap", "")
    refs = []
    for p in pre.get("papers") or []:
        doi = str(p.get("doi") or "").lower().split("doi.org/")[-1]
        refs.append({"doi": doi, "title": p.get("title", ""), "year": p.get("year"),
                     "authors": list(p.get("authors") or [])[:6], "venue": p.get("venue", ""),
                     "url": p.get("url", ""), "status": "found" if not doi else "unchecked"})
    if refs:
        ss[_K + "found"] = refs
        ss[_K + "found_q"] = pre.get("question", "")
        dois = [r["doi"] for r in refs if r["doi"]]
        if dois:
            try:
                checked = {r["doi"]: r for r in ps.verify_references(dois)}
                for r in refs:
                    if r["doi"] in checked and checked[r["doi"]].get("status") != "unchecked":
                        r.update(checked[r["doi"]])
            except Exception:  # noqa: BLE001
                pass


def _frame_defaults(ss: Any, q: str) -> None:
    sig = hashlib.sha1(q.encode("utf-8", "replace")).hexdigest()[:10]
    if ss.get(_K + "frame_sig") == sig:
        return
    ss[_K + "frame_sig"] = sig
    guess = ps.frame_question(q)
    for k, v in guess.items():
        if not ss.get(_K + "f_" + k) or ss.get(_K + "f_auto_" + k):
            ss[_K + "f_" + k] = v
            ss[_K + "f_auto_" + k] = True
    sug = ps.suggest_design(q)
    ss[_K + "suggest"] = sug
    if not ss.get(_K + "design_touched"):
        ss[_K + "design"] = sug["design"]
    if not ss.get(_K + "otype_touched"):
        ss[_K + "otype"] = ps.suggest_outcome_type(q, guess.get("outcome", ""))


def _num(st: Any, col: Any, label: str, key: str, default: float, lo: float, hi: float, step: float,
         fmt: str = "%.2f") -> float:
    if key not in st.session_state:
        st.session_state[key] = default
    return col.number_input(label, min_value=lo, max_value=hi, step=step, format=fmt, key=key)


def _sample_inputs(st: Any, lang: str, design: str, otype: str) -> Dict[str, Any]:
    p: Dict[str, Any] = {}
    c1, c2 = st.columns(2)
    if design == "cross_sectional":
        if otype == "binary":
            p["p1"] = _num(st, c1, _t(lang, "p1_prev"), _K + "cs_p", 0.5, 0.01, 0.99, 0.05)
            p["margin"] = _num(st, c2, _t(lang, "margin"), _K + "cs_m", 0.05, 0.01, 0.3, 0.01)
            pop = _num(st, c1, _t(lang, "pop_n"), _K + "cs_N", 0.0, 0.0, 1e8, 100.0, "%.0f")
            p["population"] = int(pop) if pop >= 10 else None
        else:
            p["sd"] = _num(st, c1, _t(lang, "sd_mean"), _K + "cs_sd", 10.0, 0.01, 1e6, 1.0)
            p["margin"] = _num(st, c2, _t(lang, "margin_mean"), _K + "cs_md", 2.0, 0.01, 1e6, 0.5)
        if st.checkbox(_t(lang, "survey_cluster"), key=_K + "cs_clu"):
            p["cluster_size"] = int(_num(st, c1, _t(lang, "csize"), _K + "csize", 20, 2, 1000, 1, "%d"))
            p["icc"] = _num(st, c2, _t(lang, "icc"), _K + "icc", 0.05, 0.0, 0.5, 0.01, "%.3f")
    elif design == "pre_post":
        if otype == "binary":
            p["p1"] = _num(st, c1, _t(lang, "p_before"), _K + "pp_p1", 0.3, 0.01, 0.99, 0.05)
            p["p2"] = _num(st, c2, _t(lang, "p_after"), _K + "pp_p2", 0.5, 0.01, 0.99, 0.05)
        else:
            p["delta"] = _num(st, c1, _t(lang, "delta"), _K + "pp_d", 5.0, 0.001, 1e6, 0.5)
            p["sd"] = _num(st, c2, _t(lang, "sd"), _K + "pp_sd", 10.0, 0.001, 1e6, 1.0)
    else:
        if otype == "binary":
            p["p1"] = _num(st, c1, _t(lang, "p1"), _K + "g_p1", 0.3, 0.01, 0.99, 0.05)
            p["p2"] = _num(st, c2, _t(lang, "p2"), _K + "g_p2", 0.2, 0.01, 0.99, 0.05)
        else:
            p["delta"] = _num(st, c1, _t(lang, "delta"), _K + "g_d", 5.0, 0.001, 1e6, 0.5)
            p["sd"] = _num(st, c2, _t(lang, "sd"), _K + "g_sd", 10.0, 0.001, 1e6, 1.0)
        if design == "cluster_rct":
            p["cluster_size"] = int(_num(st, c1, _t(lang, "csize"), _K + "csize", 20, 2, 1000, 1, "%d"))
            p["icc"] = _num(st, c2, _t(lang, "icc"), _K + "icc", 0.05, 0.0, 0.5, 0.01, "%.3f")
    if design != "cross_sectional":
        pw = st.select_slider(_t(lang, "power"), options=[0.8, 0.85, 0.9, 0.95], key=_K + "power")
        p["power"] = pw
    p["alpha"] = 0.05
    p["confidence"] = 0.95
    st.session_state.setdefault(_K + "attr", 0.1)
    p["attrition"] = st.select_slider(_t(lang, "attr"), options=[0.0, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3],
                                      key=_K + "attr",
                                      format_func=lambda v: f"{int(v * 100)}%")
    return p


def _ref_line(r: Dict[str, Any], lang: str) -> str:
    from gap_flow_ui import md, safe_link
    status = ps.STATUS.get(r.get("status", ""), {}).get(lang, "")
    au = list(r.get("authors") or [])
    who = md(", ".join(au[:2]) + (" et al." if len(au) > 2 else "")) if au else ""
    extra = f" · {md(r['venue'])}" if r.get("venue") else ""
    line = f"{safe_link(r)} — {who}{extra} · **{status}**"
    if r.get("status") == "title_mismatch" and r.get("claimed_title"):
        line += f" (you wrote: _{md(r['claimed_title'])}_)"
    return line


def build_protocol(ss: Any, lang: str) -> Dict[str, Any]:
    g = lambda k, d="": ss.get(_K + k, d)  # noqa: E731
    refs = [r for i, r in enumerate(g("found", []) or []) if ss.get(_K + f"use_{i}", i < 3)]
    refs += list(g("checked", []) or [])
    seen, uniq = set(), []
    for r in refs:
        key = r.get("doi") or r.get("title")
        if key and key not in seen:
            seen.add(key)
            uniq.append(r)
    return {
        "question": g("question").strip(),
        "title": g("question").strip()[:160],
        "frame": {k: g("f_" + k).strip() for k in ("population", "exposure", "comparator", "outcome", "setting")},
        "design": g("design", "cross_sectional"),
        "outcome_type": g("otype", "binary"),
        "outcome_tool": g("tool"),
        "sample_size": g("ss_result", {}) or {},
        "effect_basis": g("basis").strip(),
        "sampling": (g("samp") + (": " + g("samp_more").strip() if g("samp_more").strip() else "")) if g("samp") else "",
        "confounders": [c.strip() for c in g("conf").splitlines() if c.strip()],
        "references": uniq,
        "background": g("bg").strip(),
        "ai_drafted": bool(g("ai_drafted", False)),
        "ethics_ok": all(ss.get(_K + f"eth_{i}") for i in range(len(ps.ethics_items(g("design", "cross_sectional"))))),
    }


def _ai_background(st: Any, lang: str, refs: List[Dict[str, Any]], question: str) -> None:
    from gap_flow_ui import _client
    if not st.session_state.get("user_id"):
        return                      # never spend the server's key for a signed-out visitor
    client = _client()
    if client is None or not refs:
        return
    if st.button(_t(lang, "ai_bg"), key=_K + "ai_btn", help=_t(lang, "ai_bg_note")):
        try:
            resp = client.call(system="You write careful, cautious academic prose. Never invent citations.",
                               user=ps.background_prompt(question, refs, lang), max_tokens=500, temperature=0.3)
            text = getattr(resp, "text", "") if getattr(resp, "success", False) else ""
        except Exception:  # noqa: BLE001
            text = ""
        if text:
            st.session_state[_K + "bg"] = ps.keep_only_known_citations(text, len(refs))
            st.session_state[_K + "ai_drafted"] = True
            st.rerun()
        else:
            st.warning(_t(lang, "ai_fail"))


def render_protocol_studio(st: Any, lang: str = "en") -> Dict[str, Any]:
    ss = st.session_state
    _seed(ss)
    lang = "ar" if lang == "ar" else "en"
    top1, top2 = st.columns([4, 1])
    top1.markdown(f"## {_t(lang, 'title')}")
    if top2.button(_t(lang, "back"), key=_K + "back", use_container_width=True):
        ss[SHOW] = False
        st.rerun()
    st.markdown(_t(lang, "sub"))
    st.caption(_t(lang, "vs_chat"))

    # 1 · question
    with st.container(border=True):
        st.markdown(f"#### {_t(lang, 's1')}")
        if ss.get(_K + "gap"):
            from gap_flow_ui import md
            st.caption(f"{_t(lang, 'from_gap')} “{md(ss[_K + 'gap'])}”")
        st.text_area(_t(lang, "s1"), key=_K + "question", placeholder=_t(lang, "q_ph"), height=90,
                     label_visibility="collapsed")
        if not ss.get(_K + "question"):
            st.caption(_t(lang, "examples"))
            for i, ex in enumerate(EXAMPLES[lang]):
                st.button(ex, key=_K + f"ex_{i}", use_container_width=True,
                          on_click=lambda ex=ex: ss.__setitem__(_K + "question", ex))
    q = (ss.get(_K + "question") or "").strip()
    if not q:
        return {}
    _frame_defaults(ss, q)

    # 2 · framing
    with st.container(border=True):
        st.markdown(f"#### {_t(lang, 's2')}")
        st.caption(_t(lang, "s2_note"))
        c1, c2 = st.columns(2)
        for i, k in enumerate(("population", "setting", "exposure", "comparator", "outcome")):
            (c1 if i % 2 == 0 else c2).text_input(_t(lang, k), key=_K + "f_" + k,
                                                  on_change=lambda k=k: ss.__setitem__(_K + "f_auto_" + k, False))

    # 3 · design
    with st.container(border=True):
        st.markdown(f"#### {_t(lang, 's3')}")
        sug = ss.get(_K + "suggest") or {"design": "cross_sectional", "why": ""}
        why = WHY_AR.get(sug["design"], sug["why"]) if lang == "ar" else sug["why"]
        st.info(_t(lang, "suggested", d=ps.DESIGNS[sug["design"]]["name"][lang], why=why))
        keys = list(ps.DESIGNS)
        st.radio(_t(lang, "s3"), keys, key=_K + "design", label_visibility="collapsed",
                 format_func=lambda k: f"{ps.DESIGNS[k]['name'][lang]} — {ps.DESIGNS[k]['when'][lang]}",
                 on_change=lambda: ss.__setitem__(_K + "design_touched", True))
        st.radio(_t(lang, "otype"), list(ps.OUTCOME_TYPES), key=_K + "otype", horizontal=True,
                 format_func=lambda k: _t(lang, k), on_change=lambda: ss.__setitem__(_K + "otype_touched", True))
        st.text_input(_t(lang, "tool"), key=_K + "tool")
    design, otype = ss[_K + "design"], ss[_K + "otype"]

    # 4 · sample size
    with st.container(border=True):
        st.markdown(f"#### {_t(lang, 's4')}")
        params = _sample_inputs(st, lang, design, otype)
        try:
            res = ps.sample_size(design, otype, params)
            ss[_K + "ss_result"] = res
            rec = res.get("n_recruit", res["n_total"])
            parts = [_t(lang, "analysed", n=res["n_total"])]
            if len(res.get("n_by_group") or []) == 2:
                parts.append(_t(lang, "per_group", a=res["n_by_group"][0], b=res["n_by_group"][1]))
            if res.get("clusters_by_group"):
                parts.append(_t(lang, "clusters", c=res["clusters_by_group"][0]))
            st.markdown(f'<div style="font-size:34px;font-weight:700;color:#0c4a6e">{_t(lang, "recruit")} {rec} '
                        f'<span style="font-size:18px;font-weight:500">{_t(lang, "people")}</span></div>',
                        unsafe_allow_html=True)
            st.caption(" · ".join(parts))
            with st.expander(_t(lang, "how")):
                st.code(res["formula"], language=None)
                st.markdown("\n".join([f"- {k}: **{v}**" for k, v in res["inputs"].items()]
                                      + [f"- {s}" for s in res["steps"]] + [f"- _{res['source']}_"]))
        except ValueError as e:
            ss[_K + "ss_result"] = {}
            st.error(_t(lang, "ss_err", e=e))
        st.text_input(_t(lang, "basis"), key=_K + "basis")

    # 5 · participants and confounders
    with st.container(border=True):
        st.markdown(f"#### {_t(lang, 's5')}")
        opts = _t(lang, "sampling_opts").split("|")
        st.selectbox(_t(lang, "sampling"), [""] + opts, key=_K + "samp")
        st.text_input(_t(lang, "sampling_more"), key=_K + "samp_more")
        st.text_area(_t(lang, "conf"), key=_K + "conf", placeholder=_t(lang, "conf_ph"), height=90)

    # 6 · references
    with st.container(border=True):
        st.markdown(f"#### {_t(lang, 's6')}")
        if st.button(_t(lang, "find"), key=_K + "find_btn"):
            frame = {k: ss.get(_K + "f_" + k, "") for k in ("population", "exposure", "comparator", "outcome", "setting")}
            query = q
            try:
                import gap_flow
                from gap_flow_ui import _client
                if gap_flow.needs_english(q):        # Arabic question: search in English
                    query = gap_flow.english_phrase(q, _client()) or q
                    frame = {}
            except Exception:  # noqa: BLE001
                pass
            with st.spinner("OpenAlex…"):
                ss[_K + "found"] = ps.closest_for(query, frame, limit=6)
            ss[_K + "found_q"] = q
            for k in [k for k in ss.keys() if str(k).startswith(_K + "use_")]:
                del ss[k]
            if not ss[_K + "found"]:
                st.info(_t(lang, "found_none"))
        found = ss.get(_K + "found") or []
        for i, r in enumerate(found):
            c1, c2 = st.columns([1, 9])
            ss.setdefault(_K + f"use_{i}", i < 3)
            c1.checkbox(_t(lang, "use"), key=_K + f"use_{i}")
            c2.markdown(_ref_line(r, lang))
        st.text_area(_t(lang, "dois"), key=_K + "doi_text", height=70, placeholder="10.1016/S0140-6736(20)30183-5")
        if st.button(_t(lang, "verify"), key=_K + "verify_btn"):
            dois = ps.find_dois(ss.get(_K + "doi_text", ""))
            if not dois:
                st.warning(_t(lang, "no_doi"))
            else:
                with st.spinner("OpenAlex…"):
                    ss[_K + "checked"] = ps.verify_references(dois)
        checked = ss.get(_K + "checked") or []
        if checked:
            st.markdown("\n".join(f"- {_ref_line(r, lang)}" if r.get("title") else
                                  f"- `{r['doi']}` · **{ps.STATUS.get(r['status'], {}).get(lang, '')}**" for r in checked))
        proto = build_protocol(ss, lang)
        refs = proto["references"]
        if refs:
            v = sum(1 for r in refs if r.get("status") in ("verified", "found"))
            st.caption(_t(lang, "refs_sum", v=v, n=len(refs)))
        _ai_background(st, lang, [r for r in refs if r.get("status") in ("verified", "found")], q)
        if ss.get(_K + "bg"):
            st.text_area(_t(lang, "bg"), key=_K + "bg", height=150)

    # 7 · ethics
    with st.container(border=True):
        st.markdown(f"#### {_t(lang, 's7')}")
        for i, item in enumerate(ps.ethics_items(design, lang)):
            st.checkbox(item, key=_K + f"eth_{i}")

    # readiness + export
    proto = build_protocol(ss, lang)
    rd = ps.readiness(proto, lang)
    with st.container(border=True):
        st.markdown(f"#### {_t(lang, 'score', s=rd['score'], t=rd['total'])}")
        st.progress(rd["score"] / rd["total"])
        miss = [i for i in rd["items"] if not i["ok"]]
        if not miss:
            st.success(_t(lang, "ready"))
        else:
            with st.expander(f"{_t(lang, 'missing')} ({len(miss)})", expanded=True):
                st.markdown("\n".join(f"- **{i['label']}** — {i['fix']}" for i in miss))
        with st.expander(_t(lang, "preview")):
            st.markdown(ps.to_markdown(proto, lang))
        c1, c2, c3 = st.columns(3)
        name = re.sub(r"[^a-z0-9]+", "-", proto["question"].lower())[:40].strip("-") or "protocol"
        try:
            c1.download_button(_t(lang, "word"), data=ps.to_docx(proto, lang), file_name=f"protocol-{name}.docx",
                               mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                               key=_K + "dl_docx", use_container_width=True, type="primary")
        except Exception:  # noqa: BLE001 - Word export needs python-docx
            pass
        c2.download_button(_t(lang, "md"), data=ps.to_markdown(proto, lang).encode("utf-8"),
                           file_name=f"protocol-{name}.md", mime="text/markdown", key=_K + "dl_md",
                           use_container_width=True)
        c3.download_button(_t(lang, "json"), data=json.dumps(proto, ensure_ascii=False, indent=2, default=str),
                           file_name=f"protocol-{name}.json", mime="application/json", key=_K + "dl_json",
                           use_container_width=True)
        st.caption(_t(lang, "keep"))
    return proto
