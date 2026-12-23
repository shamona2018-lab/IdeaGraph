"""
i18n.py — English and Arabic for the screens a newcomer sees first.

Covers the first-run card, the mode switch, and the idea cards (labels,
"why this is new", ways to do it, share buttons, idea map). Everything else
stays in English for now. Arabic turns the page right-to-left.

    LANGUAGES                 → {"en": "English", "ar": "العربية"}
    lang(st)                  → "en" | "ar" (from session_state["_ui_lang"])
    t(key, lang="en", **fmt)  → the string, falling back to English, then the key
    rtl_css()                 → <style> that flips the main page to right-to-left
"""
from __future__ import annotations

from typing import Any, Dict

LANGUAGES: Dict[str, str] = {"en": "English", "ar": "العربية"}
LANG_KEY = "_ui_lang"
MODE_KEY = "_ui_mode"

STRINGS: Dict[str, Dict[str, str]] = {
    # view settings
    "language": {"en": "🌐 Language / اللغة", "ar": "🌐 اللغة / Language"},
    "mode": {"en": "How much to show", "ar": "مستوى العرض"},
    "mode_guided": {"en": "🧭 Guided: step by step", "ar": "🧭 موجَّه: خطوة بخطوة"},
    "mode_power": {"en": "⚡ Power mode: every setting", "ar": "⚡ وضع الخبراء: كل الإعدادات"},
    "guided_note": {"en": "The topic box is on the main page. Switch to Power mode to run the full "
                          "research pipeline from here.",
                    "ar": "مربع الموضوع في الصفحة الرئيسية. اختر وضع الخبراء لتشغيل خط البحث الكامل من هنا."},
    # first-run card
    "ask": {"en": "✨ What do you want new ideas about?", "ar": "✨ عن أي موضوع تريد أفكارًا جديدة؟"},
    "ask_sub": {"en": "Type a topic and press <b>Generate ideas</b>. Twelve AI agents work on it at once "
                      "and hand back a ranked list, best idea first, each with why it is new and ways "
                      "to carry it out.",
                "ar": "اكتب موضوعًا واضغط <b>ولّد أفكارًا</b>. يعمل عليه اثنا عشر وكيلًا ذكيًا في وقت واحد "
                      "ويعيدون قائمة مرتبة، أفضل فكرة أولًا، مع سبب جِدّتها وطرق تنفيذها."},
    "your_topic": {"en": "Your topic", "ar": "موضوعك"},
    "generate": {"en": "✨ Generate ideas", "ar": "✨ ولّد أفكارًا"},
    "generate_demo": {"en": " (demo: placeholder ideas)", "ar": " (تجربة: أفكار مؤقتة)"},
    "type_first": {"en": "Type a topic first, or tap an example below.",
                   "ar": "اكتب موضوعًا أولًا، أو اختر مثالًا من الأسفل."},
    "or_example": {"en": "Or tap an example to start right away:", "ar": "أو اختر مثالًا للبدء فورًا:"},
    "more_ways": {"en": "More ways to work", "ar": "طرق أخرى للعمل"},
    "hide_guide": {"en": "Hide this guide", "ar": "إخفاء هذا الدليل"},
    "eg": {"en": "e.g. ", "ar": "مثال: "},
    "no_provider": {"en": "<b>No AI provider is connected yet</b>, so ideas come from a stand-in model as "
                          "<b>placeholder text</b>. Add an API key in <b>Admin Dashboard → AI Provider</b> or "
                          "<code>.env</code> for real ideas.",
                    "ar": "<b>لا يوجد مزوّد ذكاء اصطناعي متصل بعد</b>، لذا تأتي الأفكار من نموذج بديل "
                          "<b>كنص مؤقت</b>. أضف مفتاح API في <b>لوحة الإدارة ← مزوّد الذكاء الاصطناعي</b> "
                          "أو ملف <code>.env</code> للحصول على أفكار حقيقية."},
    "swarm_intro": {"en": "Twelve idea agents work on your topic at once, a judge ranks what they write, "
                          "and you get the best ideas first, each with why it is new.",
                    "ar": "يعمل اثنا عشر وكيلًا على موضوعك في وقت واحد، ويرتب حَكَم ما يكتبونه، "
                          "فتحصل على أفضل الأفكار أولًا مع سبب جِدّة كل منها."},
    # cards
    "why_new": {"en": "Why this is new.", "ar": "لماذا هي جديدة."},
    "sharpened": {"en": "Sharpened after the novelty check.", "ar": "حُسّنت بعد فحص الجدّة."},
    "sharpened_from": {"en": "Sharpened: moved away from “{paper}”.", "ar": "حُسّنت لتبتعد عن «{paper}»."},
    "sharpen_toggle": {"en": "Sharpen Known or Adjacent ideas past their closest paper", "ar": "حسّن الأفكار المعروفة أو القريبة لتبتعد عن أقرب ورقة"},
    "the_idea": {"en": "The idea.", "ar": "الفكرة."},
    "ways": {"en": "Ways to do it", "ar": "طرق التنفيذ"},
    "download": {"en": "📥 Download", "ar": "📥 تنزيل"},
    "copy": {"en": "📋 Copy", "ar": "📋 نسخ"},
    "share": {"en": "🔗 Share link", "ar": "🔗 رابط مشاركة"},
    "best_idea": {"en": "🏅 BEST IDEA", "ar": "🏅 أفضل فكرة"},
    "map_title": {"en": "🗺️ Idea map: what kind of idea each one is", "ar": "🗺️ خريطة الأفكار: نوع كل فكرة"},
    "label_known": {"en": "Known", "ar": "معروفة"},
    "label_adjacent": {"en": "Adjacent", "ar": "قريبة من أعمال سابقة"},
    "label_new": {"en": "New", "ar": "جديدة"},
    "label_unchecked": {"en": "Unchecked", "ar": "لم تُفحص"},
    "closest": {"en": "Closest paper", "ar": "أقرب بحث"},
    # results page
    "demo_run": {"en": "**Demo run.** These ideas came from the built-in stand-in model, so the text is "
                       "placeholder prose. Everything else (12 agents, judge, dedupe, combining ideas, "
                       "ranking) ran for real. Connect an AI provider and run again for research-grade ideas.",
                 "ar": "**تشغيل تجريبي.** جاءت هذه الأفكار من النموذج البديل المدمج، لذا النص مؤقت. "
                       "كل ما عدا ذلك (12 وكيلًا، الحَكَم، إزالة التكرار، التهجين، الترتيب) عمل فعليًا. "
                       "اربط مزوّد ذكاء اصطناعي وأعد التشغيل للحصول على أفكار بحثية حقيقية."},
    "m_ideas": {"en": "Ranked ideas", "ar": "أفكار مرتبة"},
    "m_agents": {"en": "Agents", "ar": "الوكلاء"},
    "m_calls": {"en": "AI calls", "ar": "طلبات الذكاء الاصطناعي"},
    "m_time": {"en": "Time", "ar": "الوقت"},
    "m_judge": {"en": "Judge", "ar": "الحَكَم"},
    "n_ranked": {"en": "{n} ranked idea(s)", "ar": "{n} فكرة مرتبة"},
    "details": {"en": "Details: scores, papers, how it was made", "ar": "التفاصيل: الدرجات، الأبحاث، كيف صُنعت"},
    "add_one": {"en": "➕ Add this idea to the session", "ar": "➕ أضف هذه الفكرة إلى الجلسة"},
    "add_all": {"en": "➕ Add all to session", "ar": "➕ أضف الكل إلى الجلسة"},
    "save_run": {"en": "💾 Save as a run", "ar": "💾 احفظ كتشغيل"},
    "useful": {"en": "Useful", "ar": "مفيدة"},
    "not_useful": {"en": "Not useful", "ar": "غير مفيدة"},
    "hypothesis": {"en": "Hypothesis", "ar": "الفرضية"},
    "baseline": {"en": "Baseline to beat", "ar": "ما يجب التفوق عليه"},
    "why_matters": {"en": "Why it matters", "ar": "لماذا تهم"},
    "prove_wrong": {"en": "What would prove it wrong", "ar": "ما الذي يثبت خطأها"},
    "why_it_new": {"en": "Why it is new.", "ar": "لماذا هي جديدة."},
    "download_best": {"en": "📥 Download this idea", "ar": "📥 نزّل هذه الفكرة"},
    "copy_share": {"en": "📋 Copy to share", "ar": "📋 انسخ للمشاركة"},
    "copy_hint": {"en": "Copy with the button at the top right of the box.", "ar": "انسخ بالزر أعلى يمين المربع."},
    "trade_off": {"en": "Trade-off:", "ar": "المقايضة:"},
    "needs": {"en": "Needs:", "ar": "يحتاج:"},
    "risk": {"en": "Risk:", "ar": "الخطر:"},
    "first_step": {"en": "First step:", "ar": "الخطوة الأولى:"},
    "effort": {"en": "effort", "ar": "جهد"},
    "options": {"en": "⚙️ Options: effort, agents, demo mode", "ar": "⚙️ الخيارات: الجهد، الوكلاء، الوضع التجريبي"},
    "effort_label": {"en": "Effort", "ar": "الجهد"},
    "demo_toggle": {"en": "Demo mode (no API key, placeholder ideas)", "ar": "الوضع التجريبي (بلا مفتاح، أفكار مؤقتة)"},
    "clear": {"en": "Clear", "ar": "مسح"},
    "map_note": {"en": "{filled} of {size} kinds of idea covered. Open cells are directions nobody took in "
                       "this run; run again or ask for one of them.",
                 "ar": "غُطّي {filled} من {size} نوعًا من الأفكار. الخانات المفتوحة اتجاهات لم يسلكها أحد "
                       "في هذا التشغيل؛ أعد التشغيل أو اطلب أحدها."},
    "open": {"en": "open", "ar": "مفتوحة"},
    "small_step": {"en": "Small step", "ar": "خطوة صغيرة"},
    "clear_step": {"en": "Clear step", "ar": "خطوة واضحة"},
    "big_leap": {"en": "Big leap", "ar": "قفزة كبيرة"},
    "row_empirical_study": {"en": "Test it with an experiment", "ar": "اختبرها بتجربة"},
    "row_theoretical_analysis": {"en": "Explain it with theory", "ar": "فسّرها نظريًا"},
    "row_system_design": {"en": "Build a system", "ar": "ابنِ نظامًا"},
    "row_dataset_creation": {"en": "Make a new dataset", "ar": "أنشئ مجموعة بيانات"},
    "row_survey_meta_analysis": {"en": "Review what is known", "ar": "راجِع المعروف"},
    "row_tool_library": {"en": "Make a tool others use", "ar": "اصنع أداة للآخرين"},
    "row_interdisciplinary_bridge": {"en": "Bridge two fields", "ar": "اربط مجالين"},
    "gaps_title": {"en": "🕳️ {n} gap(s) found in the papers", "ar": "🕳️ {n} فجوة في الأبحاث"},
    "gap_found": {"en": "Backed by papers", "ar": "تدعمها أبحاث"},
    "gap_guess": {"en": "Hypothesised", "ar": "افتراضية"},
    "gap_test": {"en": "Test that would settle it:", "ar": "التجربة التي تحسمها:"},
    "rate_run": {"en": "How was this swarm run?", "ar": "كيف كان هذا التشغيل؟"},
    # round nine: the rest of the first-run card and the idea details
    "go_help": {"en": "About a minute. Uses one run of your plan.",
                "ar": "نحو دقيقة. يستهلك تشغيلًا واحدًا من خطتك."},
    "go_help_demo": {"en": "No AI provider is connected, so a built-in stand-in model answers with placeholder "
                           "text. Free and instant; shows exactly how it works.",
                     "ar": "لا يوجد مزوّد ذكاء اصطناعي متصل، لذا يجيب نموذج بديل مدمج بنص مؤقت. "
                           "مجاني وفوري، ويريك طريقة العمل كما هي."},
    "more_ways_body": {
        "en": "- **Full pipeline.** The *Research topic* box in the sidebar (on a phone, tap **»** at the "
              "top left) and **Run Automated Scientist** run the full research pipeline: literature, "
              "gaps, ideas, reviews. A few minutes.\n"
              "- **Deeper swarm.** After the quick run, open **Options** above the results to pick "
              "Balanced or Deep effort.\n"
              "- **Keep or share.** Every result can be downloaded, copied, saved to your history or "
              "shared as a link.",
        "ar": "- **خط البحث الكامل.** اختر **وضع الخبراء** في الشريط الجانبي (على الهاتف اضغط **»** أعلى "
              "اليسار)، ثم اكتب الموضوع في مربع *Research topic* واضغط **Run Automated Scientist**: "
              "أدبيات، فجوات، أفكار، مراجعات. بضع دقائق.\n"
              "- **بحث أعمق.** بعد التشغيل السريع افتح **الخيارات** فوق النتائج واختر جهدًا متوازنًا أو عميقًا.\n"
              "- **احفظ أو شارك.** كل نتيجة يمكن تنزيلها أو نسخها أو حفظها في سجلك أو مشاركتها برابط."},
    "how_made": {"en": "How this idea was made.", "ar": "كيف صُنعت هذه الفكرة."},
    "parents": {"en": "Parents: ", "ar": "الفكرتان الأصليتان: "},
    "near_real": {"en": "🔎 Nearest real papers ({n})", "ar": "🔎 أقرب الأبحاث المنشورة ({n})"},
    "via_offline": {"en": " · offline index", "ar": " · من الفهرس المحلي"},
    "via_search": {"en": " · from a literature search", "ar": " · من بحث في الأبحاث المنشورة"},
    "found_by": {"en": "Found by searching arXiv, Semantic Scholar, OpenAlex, Crossref and PubMed for this idea. "
                       "Closest first; read the top one before investing.",
                 "ar": "وُجدت بالبحث عن هذه الفكرة في arXiv وSemantic Scholar وOpenAlex وCrossref وPubMed. "
                       "الأقرب أولًا؛ اقرأ الأول قبل أن تستثمر وقتك."},
    "apis_down": {"en": "The paper APIs were unreachable, so these come from the offline index.",
                  "ar": "تعذّر الوصول إلى قواعد الأبحاث، لذا جاءت هذه من الفهرس المحلي."},
    "near_offline": {"en": "📚 Nearest papers ({n}) from the offline index of {size} papers",
                     "ar": "📚 أقرب الأبحاث ({n}) من فهرس محلي فيه {size} بحثًا"},
    "lexical_note": {"en": "Closest by shared words, not a novelty verdict: the offline index is small. "
                           "Turn on Check existing papers for a live search.",
                     "ar": "الأقرب بالكلمات المشتركة فقط، وليس حكمًا على الجِدّة: الفهرس المحلي صغير. "
                           "فعّل فحص الأبحاث الموجودة لبحث مباشر."},
    "similarity": {"en": "similarity", "ar": "التشابه"},
    "f_motivation": {"en": "Motivation", "ar": "الدافع"},
    "f_method": {"en": "Method", "ar": "الطريقة"},
    "f_expected": {"en": "Expected outcome", "ar": "النتيجة المتوقعة"},
    "f_risks": {"en": "Risks", "ar": "المخاطر"},
    "baseline_paper": {"en": "📄 Baseline paper: ", "ar": "📄 البحث المرجعي: "},
    "review_title": {"en": "Novelty review: {badge}", "ar": "مراجعة الجِدّة: {badge}"},
    "revised": {"en": " · revised", "ar": " · نُقّحت"},
    "v_proceed": {"en": "🟢 proceed", "ar": "🟢 تابِع"},
    "v_revise": {"en": "🟡 revise", "ar": "🟡 نقِّح"},
    "v_stop": {"en": "🔴 stop", "ar": "🔴 توقّف"},
    "nearest_comp": {"en": "Nearest competitor.", "ar": "أقرب منافس."},
    "novelty_lives": {"en": "Where the novelty lives.", "ar": "أين تكمن الجِدّة."},
    "threat": {"en": "Threat:", "ar": "تهديد:"},
    "fix": {"en": "Fix:", "ar": "الحل:"},
    "revision": {"en": "Revision: ", "ar": "التنقيح: "},
    "c_overall": {"en": "overall", "ar": "الإجمالي"},
    "c_novelty": {"en": "new", "ar": "جديدة"},
    "c_feasibility": {"en": "doable", "ar": "قابلة للتنفيذ"},
    "c_impact": {"en": "impact", "ar": "الأثر"},
    "c_clarity": {"en": "clear", "ar": "الوضوح"},
    "c_rigor": {"en": "how solid", "ar": "المتانة"},
    "c_prior_art": {"en": "new vs papers", "ar": "جديدة مقارنة بالأبحاث"},
    "c_beyond_obvious": {"en": "beyond obvious", "ar": "أبعد من البديهي"},
    "c_problem_novelty": {"en": "new problem", "ar": "مشكلة جديدة"},
    "c_method_novelty": {"en": "new method", "ar": "طريقة جديدة"},
    "c_artifact_novelty": {"en": "new result", "ar": "ناتج جديد"},
    "c_feasibility_risk": {"en": "risk it won't work", "ar": "خطر ألا تنجح"},
    "added_one": {"en": "Added. It now shows in the Ideas tab with its swarm metadata.",
                  "ar": "أُضيفت. تظهر الآن في تبويب الأفكار مع بياناتها."},
    "added_all": {"en": "Added {n} idea(s) to the session.", "ar": "أُضيفت {n} فكرة إلى الجلسة."},
    "searches_title": {"en": "🔎 Searches the agents ran", "ar": "🔎 عمليات البحث التي أجراها الوكلاء"},
    "searches_line": {"en": "Agents ran {n} literature search(es) ({parts}){extra}.",
                      "ar": "أجرى الوكلاء {n} عملية بحث في الأبحاث المنشورة ({parts}){extra}."},
    "rating": {"en": "Rating", "ar": "التقييم"},
    "better_q": {"en": "What should be better? (optional)", "ar": "ما الذي يجب تحسينه؟ (اختياري)"},
    "better_ph": {"en": "e.g. ideas too similar, judge too generous, took too long",
                  "ar": "مثال: الأفكار متشابهة، الحَكَم متساهل، استغرق وقتًا طويلًا"},
    "send_fb": {"en": "Send feedback", "ar": "أرسل رأيك"},
    "thanks": {"en": "Recorded. Thank you.", "ar": "سُجّل. شكرًا لك."},
}


def lang(st: Any) -> str:
    try:
        v = st.session_state.get(LANG_KEY, "en")
    except Exception:  # noqa: BLE001
        return "en"
    return v if v in LANGUAGES else "en"


def t(key: str, lang: str = "en", **fmt: Any) -> str:
    row = STRINGS.get(key) or {}
    s = row.get(lang) or row.get("en") or key
    return s.format(**fmt) if fmt else s


def rtl_css() -> str:
    return ("<style>"
            "section.main .block-container, [data-testid='stMain'] .block-container,"
            "[data-testid='stSidebar'] {direction: rtl; text-align: right;}"
            "[data-testid='stMain'] code, [data-testid='stMain'] pre {direction: ltr; text-align: left;}"
            # Mixed Arabic/English text: each paragraph takes the direction of
            # its own first strong letter, so an English quote inside the
            # Arabic page keeps its punctuation in place.
            "[data-testid='stMarkdownContainer'] :is(p,li,blockquote,h4,h5) {unicode-bidi: plaintext; text-align: start;}"
            "[data-testid='stMarkdownContainer'] blockquote {border-left: none; border-right: 3px solid #cbd5e1;"
            " padding-right: 12px; padding-left: 0;}"
            "</style>")
