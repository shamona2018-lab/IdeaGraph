"""
i18n.py — English and Arabic for the screens a newcomer sees first.

Covers the landing and sign-in pages, the first-run card, the mode switch, and the idea cards (labels,
"why this is new", ways to do it, share buttons, idea map). Everything else
stays in English for now. Arabic turns the page right-to-left.

    LANGUAGES                 → {"en": "English", "ar": "العربية"}
    lang(st)                  → "en" | "ar" (from session_state["_ui_lang"])
    t(key, lang="en", **fmt)  → the string, falling back to English, then the key
    language_choice(st)       → the English / العربية switch for the landing and sign-in pages
    ar_count(n, noun)         → "3 أبحاث", "27 بحثاً": the noun form Arabic needs after n
    rtl_css()                 → <style> that flips the main page to right-to-left
"""
from __future__ import annotations

import re
from typing import Any, Dict

LANGUAGES: Dict[str, str] = {"en": "English", "ar": "العربية"}
LANG_KEY = "_ui_lang"
MODE_KEY = "_ui_mode"

STRINGS: Dict[str, Dict[str, str]] = {
    "l_badge": {"en": "<b>New</b> · Protocol Studio: from a gap to a study plan your supervisor can check",
                "ar": "<b>جديد</b> · استوديو البروتوكول: من الفجوة إلى خطة دراسة يراجعها مشرفك"},
    "l_proof": {"en": "<span>✓ Gaps quoted from real papers</span><span>✓ Every reference checked</span>"
                      "<span>✓ Sample size computed in code</span><span>✓ English and Arabic</span>",
                "ar": "<span>✓ فجوات مقتبسة من أبحاث حقيقية</span><span>✓ التحقق من كل مرجع</span>"
                      "<span>✓ حجم العينة محسوب بالشيفرة</span><span>✓ العربية والإنجليزية</span>"},
    "l_vs": {"en": "|IdeaGraph|A general chatbot|"
                   "References|Each one checked against a real record|Can be invented|"
                   "Research gaps|Quoted word for word, with the paper's link|Paraphrased, often unsourced|"
                   "Sample size|Computed in code, every input shown|Often guessed, rarely shown|"
                   "Supervisor-ready|12-point checklist + Word file|Free text to tidy up",
             "ar": "|IdeaGraph|روبوت محادثة عام|"
                   "المراجع|كل مرجع مُتحقق منه في سجل حقيقي|قد تُخترع|"
                   "الفجوات البحثية|مقتبسة حرفياً مع رابط البحث|بصياغة عامة غالباً بلا مصدر|"
                   "حجم العينة|محسوب بالشيفرة مع كل المدخلات|غالباً تقديري ولا يُعرض|"
                   "جاهز للمشرف|قائمة تحقق من 12 بنداً + ملف وورد|نص حر يحتاج ترتيباً"},
    "st_box": {"en": "🏆 Your progress and rewards", "ar": "🏆 تقدّمك ومكافآتك"},
    # view settings
    "language": {"en": "🌐 Language / اللغة", "ar": "🌐 اللغة / Language"},
    "mode": {"en": "How much to show", "ar": "مستوى العرض"},
    "mode_guided": {"en": "🧭 Guided: step by step", "ar": "🧭 موجَّه: خطوة بخطوة"},
    "mode_power": {"en": "⚡ Power mode: every setting", "ar": "⚡ وضع الخبراء: كل الإعدادات"},
    "guided_note": {"en": "The full pipeline runs on the topic you typed on the main page.",
                    "ar": "يعمل خط البحث الكامل على الموضوع الذي كتبته في الصفحة الرئيسية."},
    "pipe_box": {"en": "⚙️ Full pipeline settings", "ar": "⚙️ إعدادات خط البحث الكامل"},
    # first-run card
    "ask": {"en": "✨ What do you want gaps and new ideas about?",
            "ar": "✨ في أي موضوع تبحث عن فجوات وأفكار جديدة؟"},
    "ask_sub": {"en": "Type a topic and press <b>Find gaps and ideas</b>. First you get gaps that real papers "
                      "name, each quoted with a link. Then twelve AI agents write new ideas, ranked best "
                      "first, each with why it is new.",
                "ar": "اكتب موضوعًا واضغط <b>ابحث عن فجوات وأفكار</b>. تظهر أولًا فجوات تذكرها أبحاث حقيقية، "
                      "كل منها باقتباس ورابط. ثم يكتب اثنا عشر وكيلًا ذكيًا أفكارًا جديدة مرتبة من الأفضل، "
                      "مع سبب جِدّة كل منها."},
    "find_both": {"en": "🔎 Find gaps and ideas", "ar": "🔎 ابحث عن فجوات وأفكار"},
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
    "m_calls": {"en": "AI calls", "ar": "طلبات النموذج"},
    "m_time": {"en": "Time", "ar": "الوقت"},
    "m_judge": {"en": "Judge", "ar": "الحَكَم"},
    "n_ranked": {"en": "{n} ranked idea(s)", "ar": "عدد الأفكار المرتبة: {n}"},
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
    "effort_low": {"en": "low effort", "ar": "جهد منخفض"},
    "effort_medium": {"en": "medium effort", "ar": "جهد متوسط"},
    "effort_high": {"en": "high effort", "ar": "جهد عالٍ"},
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
    "gaps_title": {"en": "🕳️ {n} gap(s) found in the papers", "ar": "🕳️ {fajwa} في الأبحاث"},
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
        "en": "- **Full pipeline.** Open **Full pipeline settings** in the sidebar (on a phone, tap **»** at "
              "the top left) and press **Run Automated Scientist** for the full research pipeline: "
              "literature, gaps, ideas, reviews. A few minutes.\n"
              "- **Deeper swarm.** After the quick run, open **Options** above the results to pick "
              "Balanced or Deep effort.\n"
              "- **Keep or share.** Every result can be downloaded, copied, saved to your history or "
              "shared as a link.",
        "ar": "- **خط البحث الكامل.** افتح **إعدادات خط البحث الكامل** في الشريط الجانبي (على الهاتف اضغط "
              "**»** أعلى الصفحة) واضغط **شغّل خط البحث الكامل**: "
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
    "added_all": {"en": "Added {n} idea(s) to the session.", "ar": "أُضيفت {fikra} إلى الجلسة."},
    "searches_title": {"en": "🔎 Searches the agents ran", "ar": "🔎 عمليات البحث التي أجراها الوكلاء"},
    "searches_line": {"en": "Agents ran {n} literature search(es) ({parts}){extra}.",
                      "ar": "أجرى الوكلاء {amaliya} في الأبحاث المنشورة ({parts}){extra}."},
    "rating": {"en": "Rating", "ar": "التقييم"},
    "better_q": {"en": "What should be better? (optional)", "ar": "ما الذي يجب تحسينه؟ (اختياري)"},
    "better_ph": {"en": "e.g. ideas too similar, judge too generous, took too long",
                  "ar": "مثال: الأفكار متشابهة، الحَكَم متساهل، استغرق وقتًا طويلًا"},
    "send_fb": {"en": "Send feedback", "ar": "أرسل رأيك"},
    "thanks": {"en": "Recorded. Thank you.", "ar": "سُجّل. شكرًا لك."},
    # round ten: the rest of the home and gap screens
    "tagline": {"en": "Automated Research Scientist", "ar": "مساعدك في البحث العلمي"},
    "close": {"en": "Close", "ar": "إغلاق"},
    "home_flow": {"en": "Your topic: gaps first, then ideas", "ar": "موضوعك: الفجوات أولًا، ثم الأفكار"},
    "more_ideas": {"en": "#### 💡 More ideas on this topic", "ar": "#### 💡 أفكار أخرى في هذا الموضوع"},
    "topic": {"en": "Topic", "ar": "الموضوع"},
    "topic_ph": {"en": "e.g. few-shot learning for medical NLP", "ar": "مثال: اللدائن الدقيقة في مياه الشرب"},
    "scoreboard": {"en": "Agent scoreboard", "ar": "نتائج الوكلاء"},
    "track_record": {"en": "📈 Agent track record across runs", "ar": "📈 سجل أداء الوكلاء عبر التشغيلات"},
    "demo_only": {"en": " (demo runs only)", "ar": " (التشغيل التجريبي فقط)"},
    "swarm_done": {"en": "Swarm finished: {n} ranked ideas", "ar": "انتهى العمل. عدد الأفكار المرتبة: {n}"},
    "swarm_start": {"en": "Swarm launching…", "ar": "نشغّل الوكلاء…"},
    "searched": {"en": "searched", "ar": "بُحث في"},
    "swarm_log": {"en": "Swarm log", "ar": "سجل التشغيل"},
    "advanced": {"en": "Advanced settings", "ar": "إعدادات متقدمة"},
    "open_ws": {"en": "📂 Open these {n} ideas in the full workspace",
                "ar": "📂 افتح هذه الأفكار ({n}) في مساحة العمل الكاملة"},
    "open_ws_help": {"en": "Shows them in the results tabs: compare, chat, refine and export.",
                     "ar": "تظهر في تبويبات النتائج: قارن وناقش وحسّن وصدّر."},
    "run_pipe": {"en": "Run Automated Scientist", "ar": "شغّل خط البحث الكامل"},
    "running": {"en": "Running …", "ar": "جارٍ التشغيل…"},
    "manage": {"en": "⚙️ Manage account", "ar": "⚙️ إدارة الحساب"},
    # the sidebar: saved results, plan, runtime control
    "my_results": {"en": "My results", "ar": "نتائجي"},
    "no_results": {"en": "✨ No saved results yet.<br>Search a topic to get started!",
                   "ar": "✨ لا نتائج محفوظة بعد.<br>ابحث في موضوع لتبدأ."},
    "res_search": {"en": "🔍 Search", "ar": "🔍 بحث"},
    "res_search_ph": {"en": "e.g. attention, transformer privacy", "ar": "ابحث في نتائجك"},
    "res_search_help": {"en": "Searches topic + every idea's text. Multiple words = all must match.",
                        "ar": "يبحث في الموضوع ونص كل فكرة. إن كتبت عدة كلمات فيجب أن تظهر كلها."},
    "res_match": {"en": "🎯 {k} of {total} match `{q}`", "ar": "🎯 المطابق لـ `{q}`: {k} من {total}"},
    "res_none": {"en": "No results match <code>{q}</code>.", "ar": "لا نتائج تطابق <code>{q}</code>."},
    "gap_chip": {"en": "gap search", "ar": "بحث عن فجوات"},
    "ideas_chip": {"en": "{k} ideas", "ar": "{fikra}"},
    "cov_chip": {"en": "{pct} cov", "ar": "تغطية {pct}"},
    "demo_chip": {"en": "demo", "ar": "تجريبي"},
    "load": {"en": "📂 Load", "ar": "📂 افتح"},
    "load_failed": {"en": "Failed to load result.", "ar": "تعذّر فتح النتيجة."},
    "delete_help": {"en": "Delete this result", "ar": "احذف هذه النتيجة"},
    "show_more": {"en": "Show more ({k} left)", "ar": "عرض المزيد (بقي {k})"},
    "saved_run": {"en": "Saved as run #{rid}. Find it under My results in the sidebar.",
                  "ar": "حُفظ برقم {rid}. تجده في «نتائجي» في الشريط الجانبي."},
    "plan_billing": {"en": "💳 Plan & billing", "ar": "💳 الخطة والفوترة"},
    "plan_line": {"en": "**{plan} Plan** · `${price}/mo`", "ar": "**الخطة: {plan}** · ‎${price} شهريًا"},
    "runs_month": {"en": "{used} runs this month · unlimited", "ar": "التشغيلات هذا الشهر: {used} · بلا حد"},
    "runs_month_of": {"en": "{used}/{limit} runs this month", "ar": "التشغيلات هذا الشهر: {used} من {limit}"},
    "rc_title": {"en": "⏯️ Runtime control", "ar": "⏯️ التحكم أثناء التشغيل"},
    "rc_on": {"en": "Enable interactive pause/stop", "ar": "اسألني قبل المتابعة أو الإيقاف"},
    "rc_on_help": {"en": "When on, the pipeline pauses if budget approaches its limit or the network seems down — "
                         "and asks whether to continue (with optional top-up) or stop early.",
                   "ar": "عند التفعيل يتوقف التشغيل مؤقتًا إذا اقتربت الميزانية من حدها أو تعطلت الشبكة، ويسألك: "
                         "هل تتابع أم توقفه؟"},
    "rc_budget": {"en": "Budget pause threshold", "ar": "توقّف عند هذه النسبة من الميزانية"},
    "rc_budget_help": {"en": "Pause when this fraction of the budget is consumed.",
                       "ar": "يتوقف التشغيل مؤقتًا بعد إنفاق هذه النسبة من الميزانية."},
    "rc_net": {"en": "Pause after N consecutive LLM failures", "ar": "توقّف بعد هذا العدد من الأخطاء المتتالية"},
    "rc_net_help": {"en": "If this many LLM calls fail in a row, pause and ask the user whether to retry or stop.",
                    "ar": "إذا فشل هذا العدد من طلبات النموذج على التوالي، يتوقف التشغيل ويسألك."},
    "rc_wait": {"en": "Decision timeout (s)", "ar": "مهلة انتظار قرارك (بالثواني)"},
    "rc_wait_help": {"en": "How long the pipeline waits for your decision before defaulting to STOP "
                           "(saves the partial archive).",
                     "ar": "مدة انتظار قرارك، وبعدها يتوقف التشغيل ويُحفظ ما أُنجز."},
    "invite": {"en": "🎁 Invite Friends", "ar": "🎁 ادعُ أصدقاءك"},
    "invite_sub": {"en": "You both get XP! {k} referred so far.", "ar": "تكسبان نقاطًا معًا. عدد من دعوتهم: {k}"},
    "rec_title": {"en": "Smart Topic Recommender", "ar": "اقتراح مواضيع لك"},
    "rec_go": {"en": "Analyze Portfolio Gaps", "ar": "حلّل مواضيعي السابقة"},
    "welcome": {"en": "👋 Welcome back, {name}", "ar": "👋 أهلًا بعودتك، {name}"},
    "welcome_sub": {"en": "Enter a research topic in the sidebar and click <b>Run Automated Scientist</b> to "
                          "generate ideas.",
                    "ar": "اكتب موضوعك في الشريط الجانبي واضغط <b>شغّل خط البحث الكامل</b> لتوليد الأفكار."},
    # ideas of the page's previous topic
    "other_ideas": {"en": "Your ideas on “{topic}” are still here.", "ar": "ما زالت أفكارك في «{topic}» محفوظة هنا."},
    # the workspace of a run of the idea agents
    "ws_swarm": {"en": "{k} ideas ready, best first", "ar": "{fikra}، الأفضل أولًا"},
    "ws_swarm_demo": {"en": "Demo run: {k} placeholder ideas", "ar": "تشغيل تجريبي: {fikra} بنص مؤقت"},
    "preset_applied": {"en": "Applied: {name} · ${usd}, {k} iterations. Your AI model stays as it is.",
                       "ar": "طُبّق: {name} · الميزانية ${usd}، الدورات {k}. لم يتغير نموذج الذكاء الاصطناعي."},
    "preset_topic_kept": {"en": " Your topic stays as you typed it.", "ar": " موضوعك بقي كما كتبته."},
    "ideas_saved": {"en": "💾 Saved in My results (sidebar).", "ar": "💾 حُفظت في «نتائجي» في الشريط الجانبي."},
    "not_saved": {"en": "Not saved: download it now.", "ar": "لم تُحفظ النتيجة: نزّلها الآن."},
    "dl_unsaved": {"en": "Download the result (JSON)", "ar": "تنزيل النتيجة (JSON)"},
    "ch_claim": {"en": "Claim {xp} XP!", "ar": "احصل على {xp} XP"},
    "ch_claimed": {"en": "Claimed this week!", "ar": "حصلت على مكافأة هذا الأسبوع."},
    "ch_days": {"en": "{k}d remaining", "ar": "الأيام المتبقية: {k}"},
    "logout": {"en": "Logout", "ar": "تسجيل الخروج"},
    "extras": {"en": "Show extras: daily pick, achievements, collaborators, how it works",
               "ar": "أظهر المزيد: فكرة اليوم، الإنجازات، المتعاونون، طريقة العمل"},
    "st_level": {"en": "Level", "ar": "المستوى"},
    "st_streak": {"en": "Streak", "ar": "أيام متتالية"},
    "st_ideas": {"en": "Ideas", "ar": "الأفكار"},
    "st_runs": {"en": "Runs", "ar": "التشغيلات"},
    "swarm_plan": {"en": "{agents} agents · {per} idea(s) each · {rounds} round(s) · ≈ {calls} AI calls",
                   "ar": "الوكلاء: {agents} · أفكار كل وكيل: {per} · الجولات: {rounds} · طلبات الذكاء الاصطناعي: ≈ {calls}"},
    "demo_info": {"en": "No LLM provider is connected yet, so the swarm will run in **demo mode**: a built-in "
                        "stand-in model answers instantly with placeholder ideas (every line is tagged "
                        "`[stub]`). You see exactly how the swarm works; connect a provider in "
                        "Admin → LLM Provider (or `.env`) for real research ideas.",
                  "ar": "لا يوجد مزوّد ذكاء اصطناعي متصل بعد، لذا يعمل الوكلاء في **الوضع التجريبي**: يجيب نموذج "
                        "بديل مدمج فورًا بأفكار مؤقتة (كل سطر عليه وسم `[stub]`)."},
    # landing and sign-in
    "l_h1": {"en": "Find a real gap in your field, and titles that fill it",
             "ar": "اعثر على فجوة حقيقية في مجالك، وعناوين تسدّها"},
    "l_sub": {"en": "Type your field. IdeaGraph reads real papers, quotes the gaps their authors name with a link "
                    "to each paper, and suggests research titles for every gap, each one checked against the "
                    "literature.",
              "ar": "اكتب مجالك. يقرأ IdeaGraph أبحاثًا حقيقية، ويقتبس الفجوات التي يذكرها مؤلفوها مع رابط لكل "
                    "بحث، ويقترح لكل فجوة عناوين بحثية يقارنها بالأبحاث المنشورة."},
    "l_topic": {"en": "Your research topic", "ar": "موضوع بحثك"},
    "l_ph": {"en": "Your field, e.g. microplastics in freshwater fish",
             "ar": "مجالك، مثل: اللدائن الدقيقة في أسماك المياه العذبة"},
    "l_go": {"en": "🔎 Find gaps", "ar": "🔎 ابحث عن الفجوات"},
    "l_free": {"en": "Free account, no card. Your gaps and titles start the moment you sign up.",
               "ar": "حساب مجاني بلا بطاقة. يبدأ البحث عن الفجوات فور إنشاء الحساب."},
    "l_try": {"en": "Not sure what to type? Try one:", "ar": "لا تعرف ماذا تكتب؟ جرّب أحد هذه المواضيع:"},
    "l_surprise": {"en": "🎲 Surprise me", "ar": "🎲 فاجئني"},
    "l_empty": {"en": "Type your field first, then press Find gaps.",
                "ar": "اكتب مجالك أولًا، ثم اضغط «ابحث عن الفجوات»."},
    "l_signin": {"en": "Sign in or create an account", "ar": "سجّل الدخول أو أنشئ حسابًا"},
    "l_how": {"en": "👀 See how it works", "ar": "👀 شاهد طريقة العمل"},
    "l_how_h": {"en": "### 👀 How it works", "ar": "### 👀 طريقة العمل"},
    "l_how_body": {
        "en": "**What IdeaGraph does with your field:**\n\n"
              "1. You type a field (e.g. 'microplastics in freshwater fish')\n"
              "2. It reads real papers from arXiv, OpenAlex, Crossref, Semantic Scholar and PubMed\n"
              "3. It quotes the gaps those papers' own authors name, each with a link to the paper\n"
              "4. It suggests research titles for each gap and checks every title against the literature\n"
              "5. Supervisors can paste a gap a student claims and see what the papers say\n\n"
              "The gap search itself is free. Titles and the idea swarm use the AI model you connect.\n",
        "ar": "**ماذا يفعل IdeaGraph بمجالك:**\n\n"
              "1. تكتب مجالًا (مثل: اللدائن الدقيقة في أسماك المياه العذبة)\n"
              "2. يقرأ أبحاثًا حقيقية من arXiv وOpenAlex وCrossref وSemantic Scholar وPubMed\n"
              "3. يقتبس الفجوات التي يذكرها مؤلفو هذه الأبحاث، مع رابط لكل بحث\n"
              "4. يقترح عناوين بحثية لكل فجوة ويقارن كل عنوان بالأبحاث المنشورة\n"
              "5. يستطيع المشرف لصق فجوة يدّعيها طالب ليرى ما تقوله الأبحاث\n\n"
              "البحث عن الفجوات مجاني. أما العناوين وتوليد الأفكار فيستخدمان نموذج الذكاء الاصطناعي الذي تربطه.\n"},
    "l_why": {"en": "## ✨ Why IdeaGraph?", "ar": "## ✨ لماذا IdeaGraph؟"},
    "l_f1": {"en": "125+ Optimizations", "ar": "أكثر من 125 تحسينًا"},
    "l_f1b": {"en": "Powered by research-grade algorithms: MCTS, Thompson sampling, Pareto fronts, and more.",
              "ar": "خوارزميات بحثية مثل MCTS وThompson sampling وجبهات باريتو وغيرها."},
    "l_f2": {"en": "Literature-Grounded", "ar": "مبني على الأبحاث المنشورة"},
    "l_f2b": {"en": "Ideas start from real papers (OpenAlex, arXiv, Semantic Scholar), and a prior-art check shows "
                    "the closest existing work for each one.",
              "ar": "تنطلق الأفكار من أبحاث حقيقية (OpenAlex وarXiv وSemantic Scholar)، ويعرض فحص الأعمال السابقة "
                    "أقرب عمل موجود لكل فكرة."},
    "l_f3": {"en": "Full Pipeline", "ar": "خط بحث كامل"},
    "l_f3b": {"en": "Ideas → Experiment → Code → Execution → Paper → Review. All automated in one click.",
              "ar": "أفكار ← تجربة ← برمجة ← تنفيذ ← ورقة ← مراجعة. كل ذلك آليًا بضغطة واحدة."},
    "l_board": {"en": "## 🏆 Community Leaderboard", "ar": "## 🏆 أفضل أفكار المجتمع"},
    "l_price": {"en": "## 💰 Simple Pricing", "ar": "## 💰 أسعار واضحة"},
    "l_price_sub": {"en": "Start free. Upgrade when you need more.", "ar": "ابدأ مجانًا، وارتقِ بخطتك عند الحاجة."},
    "l_selfhost": {"en": "Prefer to run it yourself? IdeaGraph is free to self-host with your own AI key or a local "
                         "model, with no run limits. See "
                         "[SELF_HOSTING.md](https://github.com/shamona2018-lab/IdeaGraph/blob/main/SELF_HOSTING.md).",
                   "ar": "تفضّل تشغيله بنفسك؟ يمكنك استضافة IdeaGraph مجانًا بمفتاحك الخاص أو بنموذج محلي، بلا حد "
                         "لعدد مرات التشغيل. راجع "
                         "[SELF_HOSTING.md](https://github.com/shamona2018-lab/IdeaGraph/blob/main/SELF_HOSTING.md)."},
    "l_popular": {"en": "MOST POPULAR", "ar": "الأكثر اختيارًا"},
    "l_digest": {"en": "## 📧 Weekly Digest", "ar": "## 📧 النشرة الأسبوعية"},
    "l_digest_sub": {"en": "Get the best AI-generated research ideas in your inbox every Monday",
                     "ar": "أفضل الأفكار البحثية المولّدة بالذكاء الاصطناعي في بريدك كل يوم اثنين"},
    "l_email": {"en": "Your email", "ar": "بريدك الإلكتروني"},
    "l_subscribe": {"en": "Subscribe", "ar": "اشترك"},
    "l_email_empty": {"en": "Please enter an email", "ar": "اكتب بريدك الإلكتروني أولًا"},
    "l_foot1": {"en": "AI-powered research ideation platform", "ar": "منصة لتوليد الأفكار البحثية بالذكاء الاصطناعي"},
    "l_foot2": {"en": "Built with 125+ optimization techniques · Powered by state-of-the-art LLMs",
                "ar": "أكثر من 125 تقنية تحسين · نماذج لغوية حديثة"},
    "a_tag": {"en": "AI-Powered Research Ideation Platform", "ar": "منصة لتوليد الأفكار البحثية بالذكاء الاصطناعي"},
    "a_login": {"en": "Login", "ar": "تسجيل الدخول"},
    "a_register": {"en": "Register", "ar": "إنشاء حساب"},
    "a_create": {"en": "Create Account", "ar": "إنشاء حساب جديد"},
    "a_user": {"en": "Username", "ar": "اسم المستخدم"},
    "a_pass": {"en": "Password", "ar": "كلمة المرور"},
    "a_pass2": {"en": "Confirm Password", "ar": "تأكيد كلمة المرور"},
    "a_user_hint": {"en": "3 to 32 letters, digits, dots, dashes or underscores.",
                    "ar": "من 3 إلى 32 حرفًا إنجليزيًا أو رقمًا، وتُقبل النقطة والشرطة."},
    "a_pass_hint": {"en": "12 characters or more, with at least one letter and one digit.",
                    "ar": "12 خانة أو أكثر، فيها حرف إنجليزي واحد ورقم واحد على الأقل."},
    "a_remember": {"en": "Remember me", "ar": "تذكّرني"},
    "a_need_both": {"en": "Please enter both username and password.", "ar": "اكتب اسم المستخدم وكلمة المرور."},
    "a_wrong": {"en": "Invalid username or password.", "ar": "اسم المستخدم أو كلمة المرور غير صحيحة."},
    "a_pending": {"en": "Create a free account and your gaps and ideas on “{topic}” start right away.",
                  "ar": "أنشئ حسابًا مجانيًا ويبدأ فورًا البحث عن فجوات وأفكار في «{topic}»."},
    "a_mismatch": {"en": "Passwords do not match.", "ar": "كلمتا المرور غير متطابقتين."},
    "a_created": {"en": "Account created! Redirecting...", "ar": "أُنشئ الحساب. ننقلك الآن…"},
    "a_taken": {"en": "Username already taken. Please choose another.", "ar": "اسم المستخدم محجوز. اختر اسمًا آخر."},
}

# Fixed English sentences other modules return (form checks, the plan table),
# by their exact text. Anything not listed is shown as it came.
AR_TEXT: Dict[str, str] = {
    "Password must be at least 12 characters.": "كلمة المرور يجب ألا تقل عن 12 خانة.",
    "Password is too long (max 256 characters).": "كلمة المرور طويلة جدًا (الحد الأقصى 256 خانة).",
    "Password must contain at least one letter.": "كلمة المرور يجب أن تحتوي على حرف إنجليزي واحد على الأقل.",
    "Password must contain at least one digit.": "كلمة المرور يجب أن تحتوي على رقم واحد على الأقل.",
    "Password is too common. Choose a stronger one.": "كلمة المرور شائعة جدًا. اختر كلمة أقوى.",
    "Username must be at least 3 characters.": "اسم المستخدم يجب ألا يقل عن 3 أحرف.",
    "Username must be at most 32 characters.": "اسم المستخدم يجب ألا يزيد على 32 حرفًا.",
    "Username may only contain letters, digits, dot, dash, underscore.":
        "اسم المستخدم يقبل الحروف الإنجليزية والأرقام والنقطة والشرطة فقط.",
    "Please enter a valid email address.": "اكتب بريدًا إلكترونيًا صحيحًا.",
    "This email is already subscribed.": "هذا البريد مشترك من قبل.",
    # the swarm's progress headlines (novelty_swarm_ui._STAGES)
    "Starting the agents":
        "نشغّل الوكلاء",
    "Reading recent papers so the ideas go beyond them":
        "نقرأ أبحاثًا حديثة لتتجاوزها الأفكار",
    "Splitting your topic into different angles of attack":
        "نقسّم موضوعك إلى زوايا مختلفة",
    "Writing down the obvious ideas, to steer away from them":
        "نكتب الأفكار البديهية لنتجنبها",
    "Idea agents are writing, each with a different creative move":
        "يكتب الوكلاء أفكارهم، كل منهم بأسلوب مختلف",
    "Scoring every idea: how new, how useful, how solid":
        "نقيّم كل فكرة: جِدّتها وفائدتها ومتانتها",
    "Merging look-alikes and combining the best ideas":
        "ندمج الأفكار المتشابهة ونجمع بين أفضلها",
    "A reviewer is challenging the top ideas; a reviser fixes them":
        "يعترض مراجِع على أفضل الأفكار ويصلحها منقِّح",
    "Checking each top idea names a baseline to beat and a way to prove it wrong":
        "نتأكد أن كل فكرة تحدد ما يجب التفوق عليه وما يثبت خطأها",
    "The best ideas compete head to head":
        "تتنافس أفضل الأفكار وجهًا لوجه",
    "Checking each top idea against real papers and planning how to do it":
        "نقارن أفضل الأفكار بأبحاث حقيقية ونخطط لتنفيذها",
    "Ordering the list and citing nearby papers":
        "نرتب القائمة ونذكر الأبحاث القريبة",
    "Done":
        "انتهى",
    "Finished without ideas":
        "انتهى بلا أفكار",
    # novelty label notes (idea_cards.LABEL_STYLE)
    "A paper already does this. Read it before going further.": "يوجد بحث ينفّذ هذه الفكرة. اقرأه قبل المتابعة.",
    "Close work exists; the idea needs a clear difference.": "توجد أعمال قريبة؛ تحتاج الفكرة إلى فرق واضح.",
    "No close paper found in the sources searched today.": "لم نجد بحثًا قريبًا في المصادر التي بحثنا فيها اليوم.",
    "No paper source answered, so novelty is unknown.": "لم يُجب أي مصدر أبحاث، فالجِدّة غير معروفة.",
    "Not checked against papers in this run.": "لم تُقارن بالأبحاث في هذا التشغيل.",
    "Ideation": "توليد الأفكار", "Experiment": "التجربة", "Code & Run": "الشفرة والتشغيل", "Code (not run)": "الشفرة (لم تُشغَّل)",
    "Paper & Review": "الورقة والمراجعة",
    "Please enter a research topic.": "اكتب موضوع البحث أولًا.",
    # weekly challenges (growth.CHALLENGE_TEMPLATES)
    "Idea Sprint": "سباق الأفكار", "Generate at least 3 research ideas this week": "ولّد 3 أفكار بحثية على الأقل هذا الأسبوع",
    "Quality Quest": "تحدي الجودة", "Generate 1 idea with quality score above 0.7": "ولّد فكرة واحدة تتجاوز درجة جودتها 0.7",
    "Community Contributor": "مشارك مع المجتمع", "Share 2 ideas publicly this week": "شارك فكرتين علنًا هذا الأسبوع",
    "Methodology Explorer": "مستكشف المناهج", "Generate ideas using 3 different methodology types": "ولّد أفكارًا بثلاثة مناهج بحثية مختلفة",
    "Curator": "جامع الأفكار", "Bookmark 5 ideas you find promising": "ضع إشارة مرجعية على 5 أفكار تراها واعدة",
    "Cross-Domain Thinker": "مفكّر بين المجالات", "Run the pipeline on 2 different topics this week": "شغّل خط البحث على موضوعين مختلفين هذا الأسبوع",
    "Consistency Champion": "بطل المواظبة", "Log in 5 days in a row this week": "سجّل الدخول 5 أيام متتالية هذا الأسبوع",
    # home tabs (app.py)
    "🌟 Daily Pick": "🌟 فكرة اليوم", "🧬 Mutation Lab": "🧬 مختبر التحوير", "🎯 Blind Review": "🎯 تحكيم أعمى",
    "📜 Manifesto": "📜 البيان البحثي", "🎰 Roulette": "🎰 روليت الأفكار", "🔮 Prophecy": "🔮 التوقعات",
    "🏅 Olympics": "🏅 أولمبياد الأفكار", "🤝 Collaborators": "🤝 المتعاونون", "🏆 Achievements": "🏆 الإنجازات",
    "🧠 Mentor": "🧠 المرشد", "📣 Feed": "📣 آخر النشاط", "ℹ️ How it Works": "ℹ️ طريقة العمل",
    "🌟 Your Daily Research Idea": "🌟 فكرتك البحثية اليوم", "Refreshed every 24 hours": "تتجدد كل 24 ساعة",
    "Run your first pipeline to unlock personalized daily picks!": "شغّل خط البحث الكامل مرة لتظهر هنا فكرة تناسبك كل يوم.",
    "Free": "مجاني", "Pro": "احترافي", "Team": "فريق", "Enterprise": "مؤسسات",
    "Start Free": "ابدأ مجانًا", "Upgrade to Pro": "اختر الاحترافي", "Start Team Trial": "ابدأ تجربة الفريق",
    "Contact Sales": "تواصل مع المبيعات", "Unlimited runs": "تشغيل بلا حد",
    "Up to 10 ideas per run": "حتى 10 أفكار في كل تشغيل", "Up to 50 ideas per run": "حتى 50 فكرة في كل تشغيل",
    "PDF export (watermarked)": "تصدير PDF (بعلامة مائية)", "PDF export (no watermark)": "تصدير PDF (بلا علامة مائية)",
    "Bookmarks & notes": "إشارات مرجعية وملاحظات", "Community support": "دعم المجتمع",
    "Full history & export": "السجل الكامل والتصدير", "Priority support": "دعم بأولوية",
    "Share public links": "روابط مشاركة عامة", "Everything in Pro": "كل ما في الاحترافي",
    "5 seats included": "5 مقاعد", "Shared workspace": "مساحة عمل مشتركة", "API access": "وصول عبر API",
    "Team analytics": "إحصاءات الفريق", "Dedicated support": "دعم مخصص", "Everything in Team": "كل ما في خطة الفريق",
    "Unlimited seats": "مقاعد بلا حد", "White-label option": "إمكانية استخدام علامتك التجارية",
    "Custom models": "نماذج مخصصة", "SLA guarantee": "ضمان مستوى الخدمة", "24/7 phone support": "دعم هاتفي على مدار الساعة",
}

# The English phrase searched for each built-in Arabic starter topic: paper
# sites and the gap reader work on English abstracts. Every Arabic starter
# (landing page and home card) must be listed; a test checks it.
SEARCH_PHRASES: Dict[str, str] = {
    "إعادة تدوير البطاريات في المدن الصغيرة": "spent battery collection and recycling",
    "الكشف المبكر عن حرائق الغابات من صور الأقمار الصناعية": "early wildfire detection from satellite images",
    "تشخيص الأمراض من الصور الطبية بقليل من البيانات": "few-shot learning for medical image diagnosis",
    "دروس خصوصية بالذكاء الاصطناعي لطلاب المدارس": "intelligent tutoring systems for school students",
    "اللدائن الدقيقة في مياه الشرب": "microplastics in drinking water",
    "تعليم القراءة العربية للأطفال ذوي عسر القراءة": "Arabic reading in children with dyslexia",
    "تقليل هدر الطعام في المطاعم": "reducing food waste in restaurants",
    "الوحدة لدى كبار السن الذين يعيشون بمفردهم": "loneliness in older adults living alone",
    "ترشيد مياه الري في المزارع الصغيرة": "water-saving irrigation for small farms",
    "الجزر الحرارية في المدن وأشجار الشوارع": "urban heat islands and street trees",
}

# Arabic nouns after a number: one, two, 3-10 (plural), 11-99 (singular
# accusative), and 100, 200… (singular).
_AR_NOUNS: Dict[str, tuple] = {
    "bahth": ("بحث واحد", "بحثين", "أبحاث", "بحثاً", "بحث"),
    "fajwa": ("فجوة واحدة", "فجوتان", "فجوات", "فجوةً", "فجوة"),
    "waraqa": ("ورقة واحدة", "ورقتان", "أوراق", "ورقةً", "ورقة"),
    "fikra": ("فكرة واحدة", "فكرتان", "أفكار", "فكرةً", "فكرة"),
    "sana": ("سنة واحدة", "سنتين", "سنوات", "سنةً", "سنة"),
    "amaliya": ("عملية بحث واحدة", "عمليتَي بحث", "عمليات بحث", "عملية بحث", "عملية بحث"),
}


def ar_count(n: int, noun: str) -> str:
    """'3 أبحاث', '27 بحثاً', '100 بحث': the noun form Arabic needs after n."""
    one, two, few, many, hundred = _AR_NOUNS[noun]
    if n == 1:
        return one
    if n == 2:
        return two
    r = n % 100
    return f"{n} " + (few if n == 0 or 3 <= r <= 10 else many if r >= 11 else hundred)


def ar_counts(n: Any) -> Dict[str, str]:
    """Every noun counted with n, for str.format."""
    if not isinstance(n, int) or isinstance(n, bool):
        return {}
    out = {k: ar_count(n, k) for k in _AR_NOUNS}
    out["bahth_obj"] = "بحثاً واحداً" if n == 1 else out["bahth"]
    return out


def lang(st: Any) -> str:
    try:
        v = st.session_state.get(LANG_KEY, "en")
    except Exception:  # noqa: BLE001
        return "en"
    return v if v in LANGUAGES else "en"


def t(key: str, lang: str = "en", **fmt: Any) -> str:
    row = STRINGS.get(key) or {}
    s = row.get(lang) or row.get("en") or key
    if lang == "ar" and "n" in fmt:
        fmt = {**ar_counts(fmt["n"]), **fmt}
    return s.format(**fmt) if fmt else s


def tr(text: str, lang: str = "en") -> str:
    """A fixed English sentence from another module, in the viewer's language."""
    if lang != "ar":
        return text
    m = re.fullmatch(r"(\d+) runs per month", str(text))
    if m:
        return f"مرات التشغيل في الشهر: {m.group(1)}"
    return AR_TEXT.get(text, text)


def keep_view(st: Any) -> None:
    """Hold the language and the mode when their widget changes shape or is
    not on this page: Streamlit forgets a widget's value in both cases, so
    the Guided/Power switch lost its choice when the language changed."""
    for key, allowed in ((LANG_KEY, tuple(LANGUAGES)), (MODE_KEY, ("guided", "power"))):
        try:
            if st.session_state.get(key) in allowed:
                st.session_state[key] = st.session_state[key]
        except Exception:  # noqa: BLE001 - a view setting must never stop the page
            pass


def lang_in_address(st: Any) -> None:
    """Keep the language in the page address (?lang=ar), so a reload opens in
    it. English, the default, adds nothing. Call before any widget is drawn."""
    try:
        q = st.query_params
        if LANG_KEY not in st.session_state:             # a new session
            if q.get("lang") in LANGUAGES:
                st.session_state[LANG_KEY] = q["lang"]
            return
        L = lang(st)
        if L == "en":
            if "lang" in q:
                del q["lang"]
        elif q.get("lang") != L:
            q["lang"] = L
    except Exception:  # noqa: BLE001 - a view setting must never stop the page
        pass


def language_choice(st: Any) -> str:
    """The visible English / العربية switch for pages without the sidebar
    (landing, sign-in). Same state as the sidebar's; returns the language."""
    keep_view(st)
    st.radio("Language / اللغة", options=list(LANGUAGES), format_func=LANGUAGES.get, key=LANG_KEY,
             horizontal=True, label_visibility="collapsed")
    L = lang(st)
    if L == "ar":
        st.markdown(rtl_css(), unsafe_allow_html=True)
    return L


def rtl_css() -> str:
    return ("<style>"
            "section.main .block-container, [data-testid='stMain'] .block-container,"
            "[data-testid='stSidebar'] {direction: rtl; text-align: right;}"
            "[data-testid='stMain'] code, [data-testid='stMain'] pre {direction: ltr; text-align: left;}"
            # Streamlit pins text to the left; on this page it starts at the right.
            "[data-testid='stMain'] :is([data-testid='stMarkdownContainer'],[data-testid='stCaptionContainer'],"
            "[data-testid='stHeading']), [data-testid='stSidebar'] [data-testid='stMarkdownContainer']"
            " {text-align: start;}"
            ":is(.stButton,[data-testid='stFormSubmitButton'],[data-testid='stDownloadButton'],"
            "[data-testid='stPopover']) button :is([data-testid='stMarkdownContainer'],p) {text-align: center !important;}"
            # Mixed Arabic/English text: each paragraph takes the direction of
            # its own first strong letter, so an English quote inside the
            # Arabic page keeps its punctuation in place.
            "[data-testid='stMarkdownContainer'] :is(p,li,blockquote,h4,h5) {unicode-bidi: plaintext; text-align: start;}"
            "[data-testid='stMarkdownContainer'] blockquote {border-left: none; border-right: 3px solid #cbd5e1;"
            " padding-right: 12px; padding-left: 0;}"
            "[data-testid='stMarkdownContainer'] :is(.hero,.feature-card,.ig-centre) :is(h1,h3,p) {text-align: center;}"
            "</style>")
