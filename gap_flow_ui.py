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
    "en": {"new": "🟢 No paper asking the same question among those compared", "adjacent": "🟡 Close work exists",
           "near": "🔎 Closest paper found. Compare it with this title before you choose",
           "known": "🔴 A paper already does this", "unchecked": "⚪ Not checked (no paper site answered)",
           "checking": "⏳ Checking papers…"},
    "ar": {"new": "🟢 لا يوجد بين الأبحاث التي قورنت بحث يطرح السؤال نفسه", "adjacent": "🟡 توجد أعمال قريبة",
           "near": "🔎 وجدنا أقرب بحث. قارنه بهذا العنوان قبل أن تختار",
           "known": "🔴 يوجد بحث ينفّذ هذا", "unchecked": "⚪ لم يُفحص (لم يُجب أي موقع أبحاث)",
           "checking": "⏳ جارٍ فحص الأبحاث…"},
}

TEXT = {
    "en": {
        "head": "#### 🔎 Gaps authors state in the literature",
        "searching": "Searching real papers on “{topic}”…",
        "found_papers": "Read {n} papers. Looking for gaps their authors name…",
        "no_papers": "No paper site answered for this topic right now. Try again in a minute, or use different words.",
        "no_gaps": "None of the {n} papers read names a gap. Try the topic in other or broader words.",
        "gap": "Gap {i}",
        "said_by": "Stated in",
        "based_on": "Based on",
        "inferred": "Pattern IdeaGraph inferred from these papers. Not a quote: check the papers.",
        "later": "May already be addressed by",
        "titles": "Titles that would fill this gap",
        "closest": "closest paper",
        "also_close": "Also close",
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
        "cited_zero": "Later work: no paper citing this one was found yet.",
        "later_unchecked": "Later work: not checked (no citation record for this paper).",
        "missing_word": "⚠️ The part of the source paper that was read does not mention {words}, so it may be off "
                        "your topic.",
        "review": "review",
        "model_none": "Titles need a real AI model. The built-in demo model cannot write them; connect Claude, "
                      "DeepSeek or a local model in the sidebar settings to get titles, each checked against the "
                      "literature. The gaps and their papers above are real.",
        "other_script": "Gap finding reads English abstracts, so it needs the English name of your topic. Write its "
                        "usual English term in the box below; everything else stays in your language.",
        "en_term": "The topic in English",
        "en_term_ph": "e.g. microplastics in freshwater fish",
        "check_empty": "Write the claimed gap in the box first.",
        "check_english": "The check reads English papers. Paste the gap in English.",
        "off_topic": "The paper sites returned nothing that matches “{topic}”. Check the spelling, or use the "
                     "field's usual words.",
        "few_papers": "Only {n} matched this topic, and no gap is named there. Try a broader topic.",
        "one_paper": "1 paper",
        "n_papers": "{n} papers",
        "degraded": "⚠️ No paper site answered just now. These papers come from the small built-in index and may be "
                    "off topic; try again in a minute.",
        "sent_to": "Your topic is sent as a search query to OpenAlex, PubMed, arXiv, Crossref and Semantic Scholar"
                   "{model}; open-access full texts are fetched from PubMed Central. Nothing else about you is sent.",
        # Round 5 card
        "w_limitations": "Limitations section", "w_future": "Future-work section", "w_conclusion": "Conclusion",
        "w_discussion": "Discussion", "w_abstract": "Abstract",
        "t_open": "Stated as open", "t_background": "Paper's own starting point", "t_review": "Named by a review",
        "t_old": "Old gap: {year}", "t_many": "Stated by {n} papers", "t_inferred": "Inferred, not quoted",
        "fulltext": "full text, {lic}", "fulltext_nolic": "full text",
        "age_this": "Stated this year", "age_one": "Stated last year", "age_n": "Stated {n} years ago",
        "cite_n": "{n} citing papers found", "cite_one": "1 citing paper found",
        "cite_zero": "no citing paper found yet", "cite_unknown": "later papers not checked",
        "s_read": "🟠 Read first: {link}, a later paper that cites this one.",
        "s_read_kw": "🟠 Read first: {link}, a newer paper with similar wording.",
        "s_none": "⚪ Citing papers checked: {n}. None matches this gap by its wording; only titles and abstracts "
                  "were compared.",
        "s_zero": "⚪ No paper citing this one was found yet, so it is too early to tell whether someone works on this.",
        "s_background": "🟡 This paper itself may fill part of it.",
        "s_old": "🟠 Old and much cited: look for newer work before building on it.",
        "s_timeout": "⚪ Later work not checked: the paper site was slow. Search again in a minute.",
        "s_norecord": "⚪ Later work not checked: no citation record for this paper.",
        "why": "Why this status",
        "why_shared": "The later paper shares these words with the gap: {words}.",
        "why_section": "Found in the paper's full text, section “{title}”.",
        "why_rank": "Order: {reasons}.",
        # Round 6: plain reasons, counts that add up, a quote check, a download
        "r_close": "Close to your topic.", "r_partly": "Only partly about your topic: read the paper's title before you rely on it.",
        "r_far": "May be off your topic.",
        "r_boilerplate": "A general call for more research; it names little.",
        "r_restates_topic": "Adds little beyond the topic itself.",
        "r_advice": "Reads as advice for policy or practice, not a research question.",
        "r_own_limit": "A limit of that paper's own study, not a gap in the field.",
        "r_filled": "The paper seems to say that it fills this gap itself; read it first.",
        "r_finding": "Reads as a result, not a gap.",
        "r_own_next": "Reads like the authors' own next step or limit, not a gap for someone else.",
        "r_own_aim": "This paper probably works on this gap itself; read its results first.",
        "r_dangling": "Points at something an earlier sentence named; read it in the paper.",
        "r_stale": "Old and much cited, so probably worked on since.",
        "r_off_topic_facet": "The part of the paper that was read does not mention part of your topic.",
        "r_abbr": "Short forms in the quote: {pairs}.",
        "summary_fold": " · {n} broader ones folded below",
        "searched_as": "Searched as: **{q}**",
        "check_quote": "find the quote in the paper",
        "download": "⬇️ Download the gaps with their sources (.md)",
        "copy_gaps": "📋 Copy the gaps with their sources",
        "stored": " Searches are kept on this server for up to 7 days to answer repeats faster.",
        "summary": "{g} shown{f} · from {p} · most specific first",
        "summary_ft": " · {n} from full texts",
        "one_gap": "1 gap", "n_gaps": "{n} gaps",
        "more_gaps": "{n} broader or less certain gaps",
        "one_more_gap": "1 broader or less certain gap",
        "fold_why_vague": "broad", "fold_why_topic": "source may be off your topic",
        "reading_ft": "Reading the Limitations and Future-work sections of open-access full texts…",
        "sent_model": ", and to the connected AI model to write titles",
        "phrase_sent": "Your topic was sent to the connected AI model to put it into English, and it gave no usable "
                       "answer.",
        "sent_phrase": ", and to the connected AI model to put it into English",
        "sent_both": ", and to the connected AI model to put it into English and to write titles",
        "sent_judge": ". The connected AI model also read the quoted sentences and chose their order",
        "judge_says": "🤖 **AI reader:** {why}",
        "judge_note": "The connected AI model chose this order after reading the quotes. Its reasons are its opinion; "
                      "the quotes are the evidence.",
        "judge_weak": "The AI reader found it weaker for this topic.",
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
        "use_title": "📝 Use this title",
        "close_draft": "Close the draft",
        "draft_word": "⬇️ Draft (Word)",
        "draft_md": "⬇️ Draft (.md)",
        "take": "Take it with you: a Word file for your supervisor, citations for Zotero, Mendeley or EndNote",
        "word": "⬇️ Word file for a supervisor",
        "bib": "📚 Citations (BibTeX)",
        "ris": "📚 Citations (RIS)",
        "saved_note": "💾 Saved in My results (sidebar).",
        "kept": " Because you are signed in, this result also stays in My results until you delete it.",
        "loaded": "📂 Opened from My results, searched on {date}. Newer papers may have appeared since.",
        "md_read_first": "Read first (a later paper that may work on it)",
        "md_ai": "AI reader (a model's opinion, not evidence)",
        "md_broader": "Broader or less certain",
        "md_gaps": "Gaps",
        "md_head": "Research gaps: {topic}",
        "md_as": "Searched as: {q}",
        "md_intro": "Each gap is a sentence quoted word for word from the paper named under it. "
                    "Check the paper before you build on it; later work may have filled the gap.",
        "md_abstract": "abstract",
    },
    "ar": {
        "head": "#### 🔎 فجوات في الأدبيات، وعناوين تسدّها",
        "searching": "نبحث في أبحاث حقيقية عن «{topic}»…",
        "found_papers": "قرأنا {bahth_obj}. نبحث عن فجوات يذكرها مؤلفوها…",
        "no_papers": "لم يُجب أي موقع أبحاث لهذا الموضوع الآن. حاول بعد دقيقة أو بكلمات أخرى.",
        "no_gaps": "لا يذكر أيٌّ من الأبحاث المقروءة ({n}) فجوةً. جرّب كلمات أخرى أو موضوعاً أوسع.",
        "gap": "الفجوة {i}",
        "said_by": "مذكورة في",
        "based_on": "استناداً إلى",
        "inferred": "نمط استنتجه IdeaGraph من هذه الأبحاث، وليس اقتباساً: راجع الأبحاث.",
        "later": "ربما عالجها",
        "titles": "عناوين تسدّ هذه الفجوة",
        "closest": "أقرب بحث",
        "template": "لا يوجد نموذج ذكاء اصطناعي متصل، لذا بُنيت العناوين من كلمات الفجوة نفسها.",
        "copy": "📋 نسخ كل العناوين",
        "trust": "كل فجوة تقتبس جملة من بحث حقيقي؛ افتح الرابط للتحقق. وعبارة «لم نجد بحثاً قريباً» تعني أننا لم "
                 "نجده في المصادر التي بحثنا فيها اليوم، لا أن أحداً لم ينفّذه.",
        "again": "ابحث مجدداً",
        "about": "عن",
        "w_limitations": "قسم القيود", "w_future": "قسم العمل المستقبلي", "w_conclusion": "الخاتمة",
        "w_discussion": "المناقشة", "w_abstract": "الملخّص",
        "t_open": "مذكورة كفجوة مفتوحة", "t_background": "نقطة انطلاق الورقة نفسها", "t_review": "ذكرتها مراجعة",
        "t_old": "فجوة قديمة: {year}", "t_many": "ذكرتها {waraqa}", "t_inferred": "مستنتجة، ليست اقتباساً",
        "fulltext": "النص الكامل، {lic}", "fulltext_nolic": "النص الكامل",
        "age_this": "ذُكرت هذا العام", "age_one": "ذُكرت العام الماضي", "age_n": "ذُكرت قبل {sana}",
        "cite_n": "الأوراق المستشهِدة بها التي وُجدت: {n}", "cite_one": "وُجدت ورقة واحدة تستشهد بها",
        "cite_zero": "لم نجد بعد ورقة تستشهد بها", "cite_unknown": "لم تُفحص الأوراق اللاحقة",
        "s_read": "🟠 اقرأ أولاً: {link}، ورقة لاحقة تستشهد بهذه الورقة.",
        "s_read_kw": "🟠 اقرأ أولاً: {link}، ورقة أحدث بصياغة مشابهة.",
        "s_none": "⚪ عدد الأوراق المستشهِدة التي فُحصت: {n}. لا تطابق أيٌّ منها صياغة هذه الفجوة؛ قارنّا العناوين والملخصات فقط.",
        "s_zero": "⚪ لم نجد بعد ورقة تستشهد بهذه الورقة، فمن المبكر معرفة ما إذا كان أحد يعمل على هذه الفجوة.",
        "s_background": "🟡 قد تسدّ هذه الورقة نفسها جزءاً منها.",
        "s_old": "🟠 قديمة وكثيرة الاستشهاد: ابحث عن أعمال أحدث قبل البناء عليها.",
        "s_timeout": "⚪ لم تُفحص الأعمال اللاحقة: موقع الأبحاث كان بطيئاً. أعد البحث بعد دقيقة.",
        "s_norecord": "⚪ لم تُفحص الأعمال اللاحقة: لا يوجد سجل استشهادات لهذه الورقة.",
        "why": "لماذا هذه الحالة",
        "why_shared": "تشترك الورقة اللاحقة مع الفجوة في هذه الكلمات: {words}.",
        "why_section": "وُجدت في النص الكامل للورقة، قسم «{title}».",
        "why_rank": "الترتيب: {reasons}.",
        "r_close": "قريبة من موضوعك.", "r_partly": "تخصّ موضوعك جزئياً فقط: اقرأ عنوان الورقة قبل الاعتماد عليها.",
        "r_far": "قد تكون خارج موضوعك.",
        "r_boilerplate": "دعوة عامة إلى مزيد من البحث؛ لا تسمّي شيئاً محدداً.",
        "r_restates_topic": "لا تضيف كثيراً على الموضوع نفسه.",
        "r_advice": "تبدو نصيحة للسياسات أو الممارسة، لا سؤالاً بحثياً.",
        "r_own_limit": "قيد في دراسة تلك الورقة نفسها، لا فجوة في المجال.",
        "r_filled": "يبدو أن الورقة تقول إنها تسدّ هذه الفجوة بنفسها؛ اقرأها أولاً.",
        "r_finding": "تبدو نتيجة لا فجوة.",
        "r_own_next": "تبدو خطوة المؤلفين التالية أو قيداً في عملهم، لا فجوة لغيرهم.",
        "r_own_aim": "الأرجح أن هذه الورقة نفسها تعمل على هذه الفجوة؛ اقرأ نتائجها أولاً.",
        "r_dangling": "تشير إلى شيء ذكرته جملة سابقة؛ اقرأها في الورقة.",
        "r_stale": "قديمة وكثيرة الاستشهاد، فالأرجح أنها بُحثت بعد ذلك.",
        "r_off_topic_facet": "الجزء المقروء من الورقة لا يذكر جزءاً من موضوعك.",
        "r_abbr": "اختصارات في الاقتباس: {pairs}.",
        "summary_fold": " · {fajwa} أعمّ في القائمة المطوية",
        "searched_as": "بحثنا عن: **{q}**",
        "check_quote": "اعثر على الاقتباس في الورقة",
        "download": "⬇️ نزّل الفجوات مع مصادرها (.md)",
        "copy_gaps": "📋 انسخ الفجوات مع مصادرها",
        "stored": " تُحفظ عمليات البحث على هذا الخادم حتى 7 أيام للإجابة عن التكرار أسرع.",
        "summary": "المعروض: {g}{f} · من {p} · الأكثر تحديداً أولاً",
        "summary_ft": " · {n} من النصوص الكاملة",
        "one_gap": "فجوة واحدة", "n_gaps": "{fajwa}",
        "more_gaps": "فجوات أعمّ أو أقل يقيناً ({n})",
        "one_more_gap": "فجوة واحدة أعمّ أو أقل يقيناً",
        "fold_why_vague": "عامة", "fold_why_topic": "قد يكون المصدر خارج موضوعك",
        "reading_ft": "نقرأ قسمَي القيود والعمل المستقبلي في النصوص الكاملة المفتوحة…",
        "review": "مراجعة",
        "st_open": "🟢 يصفها المؤلفون بأنها ما زالت مفتوحة",
        "st_background": "🟡 ذُكرت كنقطة انطلاق للبحث؛ قد يعالج البحث جزءاً منها",
        "st_later": "🟠 ربما عالجها بحث أحدث",
        "repo": "⚠️ ملف غير محكَّم",
        "need_model": "لا يوجد عنوان مقترح: تحتاج هذه الفجوة إلى نموذج ذكاء اصطناعي لصياغة عنوان جيد.",
        "draft": "مسودة",
        "also_close": "قريبة أيضاً",
        "pool_only": "قورن بأبحاث هذا الموضوع فقط",
        "papers_read": "📚 الأبحاث التي قُرئت ({n})",
        "limit": "بلغت الحد الأقصى لعمليات البحث عن الفجوات في الساعة الواحدة ({n}). نتيجتك الأخيرة في الأسفل.",
        "st_review": "🟢 مراجعة علمية تذكر أن هذا ناقص في الأدبيات",
        "st_later_full": "🟠 ربما يعالجها بحث أحدث: {link}، وهو يستشهد بهذا البحث ويشاركه الكلمات {words}. اقرأه قبل البناء على هذه الفجوة.",
        "st_later_kw": "🟠 بحث أحدث بصياغة مشابهة: {link} (كلمات مشتركة: {words}). ربما يعالج هذه الفجوة.",
        "cited_none": "أعمال لاحقة: عدد الأبحاث اللاحقة التي تستشهد به {n}؛ لا يشارك أيٌّ من أكثرها استشهاداً صياغة هذه الفجوة.",
        "cited_zero": "أعمال لاحقة: لم نجد بعد بحثاً يستشهد بهذا البحث.",
        "later_unchecked": "أعمال لاحقة: لم تُفحص (لا يوجد سجل استشهادات لهذا البحث).",
        "missing_word": "⚠️ الجزء المقروء من البحث المصدر لا يذكر {words}، فقد يكون خارج موضوعك.",
        "review": "مراجعة",
        "no_title": "لم يعطِ النموذج عنواناً صالحاً لهذه الفجوة.",
        "model_none": "لا عناوين بعد: النموذج المتصل لم يُرجع شيئاً صالحاً. النموذج التجريبي لا يكتب عناوين؛ صِل نموذجاً حقيقياً من الإعدادات للحصول على عناوين مفحوصة. الفجوات وأبحاثها أعلاه حقيقية.",
        "other_script": "يقرأ البحث عن الفجوات ملخصات إنجليزية، لذا يحتاج إلى اسم موضوعك بالإنجليزية. اكتب المصطلح الإنجليزي المعتاد في المربع أدناه، وتبقى الواجهة بالعربية.",
        "en_term": "الموضوع بالإنجليزية",
        "en_term_ph": "مثال: microplastics in freshwater fish",
        "check_empty": "اكتب الفجوة المدّعاة في المربع أولاً.",
        "check_english": "يعتمد التحقق على أبحاث بالإنجليزية. الصق الفجوة بالإنجليزية.",
        "off_topic": "لم تُرجع مواقع الأبحاث شيئاً يطابق «{topic}». راجع الإملاء أو استخدم المصطلحات المعتادة في المجال.",
        "few_papers": "لم نجد لهذا الموضوع سوى {n}، بلا فجوة مذكورة. جرّب موضوعاً أوسع.",
        "one_paper": "بحث واحد",
        "n_papers": "{bahth}",
        "degraded": "⚠️ لم يُجب أي موقع أبحاث الآن. هذه الأبحاث من الفهرس الصغير المدمج وقد تكون خارج الموضوع؛ حاول بعد دقيقة.",
        "sent_to": "يُرسل موضوعك كاستعلام بحث إلى OpenAlex وPubMed وarXiv وCrossref وSemantic Scholar{model}؛ وتُجلب النصوص الكاملة المفتوحة من PubMed Central. لا يُرسل شيء آخر عنك.",
        "sent_model": "، وإلى نموذج الذكاء الاصطناعي المتصل لكتابة العناوين",
        "phrase_sent": "أُرسل موضوعك إلى نموذج الذكاء الاصطناعي المتصل لصياغته بالإنجليزية، فلم يُعطِ إجابة صالحة.",
        "sent_phrase": "، وإلى نموذج الذكاء الاصطناعي المتصل لصياغته بالإنجليزية",
        "sent_both": "، وإلى نموذج الذكاء الاصطناعي المتصل لصياغته بالإنجليزية ولكتابة العناوين",
        "sent_judge": ". كما قرأ نموذج الذكاء الاصطناعي المتصل الجمل المقتبسة واختار ترتيبها",
        "judge_says": "🤖 **قارئ الذكاء الاصطناعي:** {why}",
        "judge_note": "اختار نموذج الذكاء الاصطناعي المتصل هذا الترتيب بعد قراءة الاقتباسات. أسبابه رأيه هو؛ والاقتباسات هي الدليل.",
        "judge_weak": "رآها قارئ الذكاء الاصطناعي أضعف لهذا الموضوع.",
        "another": "ابحث عن فجوات موضوع آخر",
        "another_go": "🔎 ابحث عن الفجوات",
        "check_head": "🧑‍🏫 تحقّق من فجوة لديك",
        "check_help": "الصق الفجوة التي يدّعيها الطالب (جملة أو جملتان). يبحث IdeaGraph في أبحاث حقيقية ويعرض ما وجده.",
        "check_box": "الفجوة المدّعاة",
        "check_field": "المجال (اختياري)",
        "check_go": "تحقّق من هذه الفجوة",
        "v_addressed": "🔴 يوجد بحث قريب جداً من هذا الادعاء في صياغته. اقرأه قبل قبول الفجوة؛ فقد يدرس فئة أو بيئة مختلفة.",
        "v_still_stated": "🟢 مؤلفو الأبحاث أدناه يذكرون فجوة مشابهة، ولم نجد بحثاً قريباً جداً. راجع سنة كل اقتباس.",
        "v_no_close_work": "🟡 لا يوجد بحث قريب ولا أحد يذكر هذه الفجوة فيما وجدناه. قد تكون مفتوحة أو تختلف صياغتها؛ جرّب كلمات أخرى.",
        "v_unchecked": "⚪ لم يُجب أي موقع أبحاث، فلا يمكن الحكم الآن. حاول بعد دقيقة.",
        "closest_papers": "أقرب الأبحاث",
        "also_stated": "مؤلفون يذكرون فجوة مشابهة",
        "use_title": "📝 استخدم هذا العنوان",
        "close_draft": "أغلق المسودة",
        "draft_word": "⬇️ المسودة (Word)",
        "draft_md": "⬇️ المسودة (.md)",
        "take": "خذها معك: ملف Word لمشرفك، ومراجع لبرامج Zotero أو Mendeley أو EndNote",
        "word": "⬇️ ملف Word للمشرف",
        "bib": "📚 المراجع (BibTeX)",
        "ris": "📚 المراجع (RIS)",
        "saved_note": "💾 حُفظت في «نتائجي» في الشريط الجانبي.",
        "kept": " ولأنك سجّلت الدخول، تبقى هذه النتيجة أيضاً في «نتائجي» حتى تحذفها.",
        "loaded": "📂 فُتحت من نتائجك المحفوظة، وتاريخ البحث {date}. ربما ظهرت أبحاث أحدث منذ ذلك الحين.",
        "md_read_first": "اقرأ أولاً (بحث لاحق ربما يعمل عليها)",
        "md_ai": "قارئ الذكاء الاصطناعي (رأي نموذج، لا دليل)",
        "md_broader": "أعمّ أو أقل يقيناً",
        "md_gaps": "الفجوات",
        "md_head": "فجوات بحثية: {topic}",
        "md_as": "بحثنا عن: {q}",
        "md_intro": "كل فجوة جملة مقتبسة حرفياً من البحث المذكور تحتها. راجع البحث قبل البناء عليها؛ فقد تكون أعمال لاحقة قد سدّت الفجوة.",
        "md_abstract": "الملخّص",
    },
}


def _tx(lang: str, key: str, **fmt: Any) -> str:
    s = TEXT.get(lang, TEXT["en"]).get(key) or TEXT["en"][key]
    if lang == "ar" and "n" in fmt:
        import i18n
        fmt = {**i18n.ar_counts(fmt["n"]), **fmt}
    return s.format(**fmt) if fmt else s


_MD = re.compile(r"([\\`*_{}\[\]()#+\-!|>~<$:&@])")
_BIDI = re.compile("[\u202a-\u202e\u2066-\u2069\u200e\u200f\u061c\u200b-\u200d\ufeff\u00ad\u180e\U000e0000-\U000e007f]")
_WJ = "\u2060"        # word joiner: invisible, and it stops Markdown reading "a@b.c" or ":icon:" as markup


def md(text: Any) -> str:
    """Escape Markdown and HTML control characters in external text."""
    text = re.sub(r"\s+", " ", _BIDI.sub("", str(text or ""))).strip()
    # Break bare web addresses and emails so Markdown does not turn text
    # from a paper record into a live link ("www.x", "http://x", "a@b.c":
    # the last two still rendered as links in Round 3).
    text = re.sub(r"(?i)\bwww\.", "www\u200b.", text)
    text = text.replace("://", ":\u200b//")
    out = _MD.sub(r"\\\1", text)
    # Escaping alone left emails as live mailto: links and ":material/x:"
    # as icons in the browser (Round 5 security audit).
    out = out.replace("\\@", "\\@" + _WJ)
    return re.sub(r"\\:(?=[A-Za-z])", "\\:" + _WJ, out)


_RISKY = re.compile(r"[<\[\]`*_\\@$]|~~|://|\bwww\.|&#?\w+;|^\s*(?:[#>=+-]|\d+[.)]\s)", re.I)


def md_file(text: Any) -> str:
    """md() for a file people also read as plain text: words without any
    markup in them are left as they are, and marks that do nothing in the
    middle of a line keep their look."""
    t = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", " ", _BIDI.sub("", str(text or "")))
    t = re.sub(r"\s+", " ", t).strip()
    return re.sub(r"(?<=.)\\([-()+>|#]|[:&](?=\s|$))", r"\1", md(t)) if _RISKY.search(t) else t


def _short(title: Any, n: int = 90) -> str:
    t = re.sub(r"\s+", " ", str(title or "")).strip()
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def safe_link(p: Dict[str, Any], cap: int = 0) -> str:
    url = str(p.get("url") or "")
    if not url and p.get("doi"):
        url = "https://doi.org/" + str(p["doi"]).split("doi.org/")[-1]
    title = md(_short(p.get("title"), cap) if cap else (p.get("title") or "untitled")) or "untitled"
    try:
        yr = f" ({int(p['year'])})" if p.get("year") else ""
    except (TypeError, ValueError):
        yr = ""
    # brackets in a DOI ("10.1016/S0140-6736(05)67670-9") would end the Markdown link
    url = url.replace("(", "%28").replace(")", "%29")
    if _BIDI.search(url) or re.search(r"[\x00-\x1f\x7f]", url):
        url = ""
    # http(s) only, no spaces or brackets, and no "user:password@host" part
    if re.match(r"^https?://[^\s()<>@]+$", url.split("?")[0].split("#")[0]) and re.match(r"^https?://[^\s()<>]+$", url):
        return f"[{title}]({url}){yr}"
    return f"{title}{yr}"


def quote_link(sx: Dict[str, Any], quote: str) -> str:
    """A link that opens the paper on PubMed Central at the quoted sentence
    (a browser "text fragment": the first and last words of the quote). A
    browser that cannot find the words simply opens the paper."""
    from urllib.parse import quote as _q
    pm = re.sub(r"\D", "", str(sx.get("pmcid") or ""))
    words = re.findall(r"[^\W_]+(?:['’-][^\W_]+)*", str(quote or ""))
    if not pm or len(pm) > 12 or len(words) < 8:
        return ""
    enc = lambda ws: _q(" ".join(ws), safe="").replace("-", "%2D")   # noqa: E731
    return f"https://pmc.ncbi.nlm.nih.gov/articles/PMC{pm}/#:~:text={enc(words[:4])},{enc(words[-3:])}"


def _src(sx: Dict[str, Any], lang: str, cap: int = 0, quote: str = "") -> str:
    out = safe_link(sx, cap)
    if sx.get("fulltext"):
        lic = md(sx.get("licence_name") or "")
        lic_url = str(sx.get("licence_url") or "")
        if lic and re.match(r"^https://creativecommons\.org/[a-z0-9./-]{1,60}$", lic_url):
            lic = f"[{lic}]({lic_url})"
        out += " · " + (_tx(lang, "fulltext", lic=lic) if lic else _tx(lang, "fulltext_nolic"))
        link = quote_link(sx, quote)
        if link:
            out += f" · [{_tx(lang, 'check_quote')}]({link})"
    if sx.get("trust") == "repository":
        out += f" · {_tx(lang, 'repo')}"
    return out


def _badges_ok() -> bool:
    try:
        import streamlit
        v = tuple(int(x) for x in str(streamlit.__version__).split(".")[:2])
        return v >= (1, 46)
    except Exception:  # noqa: BLE001
        return False


def _tag(text: str, colour: str) -> str:
    """A small coloured label. `text` is our own wording, never a paper's."""
    return f":{colour}-badge[{text}]" if _badges_ok() else f":{colour}[{text}]"


def _gap_year(g: Dict[str, Any]) -> Optional[int]:
    yrs = [sx.get("year") for sx in g.get("sources") or [] if isinstance(sx.get("year"), int)]
    return max(yrs) if yrs else None


def gap_tags(g: Dict[str, Any], lang: str = "en") -> str:
    """Where the sentence was found, how the paper states it, and warnings."""
    srcs = g.get("sources") or []
    first = srcs[0] if srcs else {}
    kind = str(first.get("section_kind") or "")
    if not is_quote(g):
        return _tag(_tx(lang, "t_inferred"), "orange")
    out = [_tag(_tx(lang, "w_" + kind), "blue") if kind in ("limitations", "future", "conclusion", "discussion")
           else _tag(_tx(lang, "w_abstract"), "gray")]
    review = any(sx.get("review") for sx in srcs)
    if g.get("status") == "background":
        out.append(_tag(_tx(lang, "t_background"), "orange"))
    elif g.get("status") == "open":
        out.append(_tag(_tx(lang, "t_review" if review and "review" in str(g.get("caveat") or "").lower()
                            else "t_open"), "gray"))   # colour is kept for the status line (Round 6 design audit)
    if len(srcs) > 1:
        out.append(_tag(_tx(lang, "t_many", n=len(srcs)), "violet"))
    if g.get("stale") and _gap_year(g):
        out.append(_tag(_tx(lang, "t_old", year=_gap_year(g)), "red"))
    return " ".join(out)


def gap_age(g: Dict[str, Any], lang: str = "en") -> str:
    """"Stated 3 years ago · 41 later papers cite it"."""
    yr = _gap_year(g)
    parts = []
    if yr:
        age = max(0, time.gmtime().tm_year - yr)
        parts.append(_tx(lang, "age_this") if age == 0 else _tx(lang, "age_one") if age == 1
                     else _tx(lang, "age_n", n=age))
    n = g.get("citing_count")
    if isinstance(n, int) and not isinstance(n, bool):
        parts.append(_tx(lang, "cite_zero") if n == 0 else _tx(lang, "cite_one") if n == 1
                     else _tx(lang, "cite_n", n=n))
    elif "later_checked" in g and g.get("later_state") != "pending":
        parts.append(_tx(lang, "cite_unknown"))
    return " · ".join(parts)


def gap_status(g: Dict[str, Any], lang: str = "en") -> str:
    """One short verdict line per gap: what to do before building on it."""
    lw = g.get("later_work")
    if lw:
        return _tx(lang, "s_read" if lw.get("cites_source") else "s_read_kw", link=safe_link(lw, 90))
    if g.get("stale"):
        return _tx(lang, "s_old")
    if g.get("status") == "background":
        return _tx(lang, "s_background")
    state = str(g.get("later_state") or "")
    if state == "timeout":
        return _tx(lang, "s_timeout")
    n = g.get("citing_count")
    if g.get("later_checked") and isinstance(n, int):
        return _tx(lang, "s_zero") if n == 0 else _tx(lang, "s_none", n=min(n, 50))
    if state == "no_record" or ("later_checked" in g and not g.get("later_checked") and not state):
        return _tx(lang, "s_norecord")
    return ""


def later_note(g: Dict[str, Any], lang: str = "en") -> str:
    """Kept for callers of the Round 4 card: the age and citing line."""
    return gap_age(g, lang)


_REASON_FLAGS = ("off_topic_facet", "advice", "own_limit", "filled", "finding", "boilerplate", "restates_topic",
                 "dangling", "stale")


def _reads_as_own(g: Dict[str, Any]) -> bool:
    """The trained reader folded it as no gap in the field (gap_reader)."""
    import gap_flow
    real = (g.get("reader") or {}).get("real")
    return isinstance(real, (int, float)) and real < gap_flow.READ_REAL


def _reads_as_answered(g: Dict[str, Any]) -> bool:
    """The trained reader expects the paper itself to work on this gap."""
    opened = (g.get("reader") or {}).get("open")
    return isinstance(opened, (int, float)) and opened < 0.5


def plain_reasons(g: Dict[str, Any], lang: str = "en") -> List[str]:
    """Why a gap sits where it does, in a reader's words (the Round 5 card
    showed the ranking's own notes, "names 13 things beyond the topic")."""
    out: List[str] = []
    rel = g.get("relevance")
    if isinstance(rel, (int, float)) and not isinstance(rel, bool):
        out.append(_tx(lang, "r_close" if rel >= 0.75 else "r_partly" if rel >= 0.55 else "r_far"))
    flags = g.get("flags") or []
    out.extend(_tx(lang, "r_" + f) for f in _REASON_FLAGS if f in flags)
    if _reads_as_own(g) and not {"own_limit", "advice", "finding", "filled"} & set(flags):
        out.append(_tx(lang, "r_own_next"))
    if _reads_as_answered(g) and "filled" not in flags:
        out.append(_tx(lang, "r_own_aim"))
    abbr = ((g.get("sources") or [{}])[0]).get("abbr") or {}
    if isinstance(abbr, dict) and abbr:
        out.append(_tx(lang, "r_abbr", pairs=", ".join(f"{md(a)} = {md(l)}" for a, l in list(abbr.items())[:4])))
    return out


_CAVEAT_AR = (
    (r"Stated in the background of this paper( \(\d{4}\))?; the paper itself may address part of it\.",
     r"وردت في مقدمة هذه الورقة\1؛ وقد تعالج الورقة نفسها جزءاً منها."),
    (r"Named by a review( \(\d{4}\))? as missing from the literature\.", r"ذكرت مراجعة\1 أن هذا ناقص في الأدبيات."),
    (r"Stated by the authors as still open( \(\d{4}\))?\.", r"وصفها المؤلفون بأنها ما زالت مفتوحة\1."),
    (r"Stated in the .{1,60}? of this paper's full text( \(\d{4}\))?\.", r"وردت في النص الكامل لهذه الورقة\1."),
    (r"Later work may have filled it\.", "ربما سدّتها أعمال لاحقة."),
    (r"Source is an unreviewed repository upload\.", "المصدر ملف غير محكَّم."),
)


def _caveat(text: str, lang: str) -> str:
    """The search's own English note on a gap, in the viewer's language."""
    if lang == "ar":
        for en, ar in _CAVEAT_AR:
            text = re.sub(en, ar, text)
    return text


def gap_details(g: Dict[str, Any], lang: str = "en") -> str:
    """What sits behind the status: shared words, section, order, warnings."""
    lines = []
    lw = g.get("later_work") or {}
    words = ", ".join(md(w) for w in (lw.get("shared") or [])[:5])
    if words:
        lines.append(_tx(lang, "why_shared", words=words))
    first = (g.get("sources") or [{}])[0]
    if first.get("fulltext") and first.get("section_title"):
        lines.append(_tx(lang, "why_section", title=md(first["section_title"])))
    miss = re.search(r"does not mention (.+?)\.(?:\s|$)", str(g.get("caveat") or ""))
    if miss:
        lines.append(_tx(lang, "missing_word", words=md(miss.group(1))))
    lines.extend(plain_reasons(g, lang))
    if g.get("caveat"):
        lines.append(f"_{md(_caveat(re.sub(r' The source paper does not mention .*$', '', str(g['caveat'])), lang))}_")
    return "\n\n".join(lines)


def is_quote(g: Dict[str, Any]) -> bool:
    """True when the gap's sentence is an author's own words (shown in quote
    marks with "Stated in"). Contradictions and empty cells are sentences the
    app wrote from a model's reading: they are labelled, never quoted."""
    return bool(g.get("verbatim", g.get("kind", "stated") == "stated"))


def gap_markdown(g: Dict[str, Any], i: int, lang: str = "en") -> str:
    """A card to scan: labels, the quoted sentence as the headline (word
    for word, in bold: it is the evidence), one source line, how old it is,
    and one short line on what to do before building on it. The Round 4
    card took a whole phone screen per gap, mostly its 40-word status
    sentence (Round 5 design audit); the detail now sits in an expander."""
    quote = is_quote(g)
    head = f"**“{md(g.get('statement'))}”**" if quote else f"**{md(g.get('statement'))}**"
    lines = [f"{_tx(lang, 'gap', i=i)} {gap_tags(g, lang)}", head]
    if not quote:
        lines.append(f"_{_tx(lang, 'inferred')}_")
    srcs = "; ".join(_src(sx, lang, 90, str(g.get("statement") or "") if n == 0 and quote else "")
                     for n, sx in enumerate((g.get("sources") or [])[:3]))
    if srcs:
        lines.append(f"{_tx(lang, 'said_by' if quote else 'based_on')}: {srcs}")
    reason = (g.get("judge") or {}).get("why")
    if reason:
        lines.append(_tx(lang, "judge_says", why=md(reason)))
    age = gap_age(g, lang)
    if age:
        lines.append(f"_{age}_")
    status = gap_status(g, lang)
    if status:
        lines.append(status)
    elif g.get("caveat") and not g.get("status"):
        lines.append(f"_{md(_caveat(str(g['caveat']), lang))}_")
    return "\n\n".join(lines)


def folded_line(g: Dict[str, Any], lang: str = "en") -> str:
    """A broader gap, in one compact entry."""
    flags = g.get("flags") or []
    rel = g.get("relevance")
    named = next((f for f in ("advice", "own_limit", "filled", "finding") if f in flags), "")
    if named:
        why = _tx(lang, "r_" + named).rstrip(".")
    elif (isinstance(rel, (int, float)) and rel < 0.55) or "off_topic_facet" in flags \
            or (rel is None and "does not mention" in str(g.get("caveat") or "")):
        why = _tx(lang, "fold_why_topic")
    elif _reads_as_own(g):
        why = _tx(lang, "r_own_next").rstrip(".")
    elif _reads_as_answered(g):
        why = _tx(lang, "r_own_aim").rstrip(".")
    elif g.get("judge"):
        why = _tx(lang, "judge_weak").rstrip(".")
    else:
        why = _tx(lang, "fold_why_vague")
    srcs = "; ".join(_src(sx, lang, 70) for sx in (g.get("sources") or [])[:1])
    said = f"“{md(g.get('statement'))}”" if is_quote(g) else f"{md(g.get('statement'))} _({_tx(lang, 'inferred')})_"
    return f"- **{why[:1].upper() + why[1:]}:** {said} · {srcs}"


def title_markdown(t: Dict[str, Any], lang: str = "en", draft: bool = False) -> str:
    lab = LABEL_TEXT.get(lang, LABEL_TEXT["en"]).get(str(t.get("label") or "checking"), "")
    tag = f" _({_tx(lang, 'draft')})_" if draft else ""
    if lang == "ar" and t.get("title_ar"):
        line = f"- **{md(t['title_ar'])}**{tag}  \n  _{md(t.get('title'))}_  \n  {lab}"
    else:
        line = f"- **{md(t.get('title'))}**{tag}  \n  {lab}"
    c = t.get("closest") or {}
    if c.get("title") and t.get("label") in ("known", "adjacent", "new", "near"):
        short = dict(c, title=(str(c["title"])[:70] + "…") if len(str(c["title"])) > 70 else c["title"])
        line += f" · {_tx(lang, 'closest')}: {safe_link(short)}"
        more = [dict(p, title=(str(p["title"])[:70] + "…") if len(str(p["title"])) > 70 else p["title"])
                for p in t.get("also") or [] if isinstance(p, dict) and p.get("title")][:2]
        if more and t.get("label") == "near":
            line += f"  \n  {_tx(lang, 'also_close')}: " + " · ".join(safe_link(p) for p in more)
    if t.get("live_search") is False and t.get("label") in ("known", "adjacent", "new", "near"):
        line += f" · _{_tx(lang, 'pool_only')}_"
    if t.get("differs"):
        line += "  \n  " + _tx(lang, "judge_says").format(why=md(t["differs"]))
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


def _sent_model(res: Dict[str, Any], lang: str) -> str:
    """What the connected AI model was given besides the paper sites: the
    topic to put into English, the topic to write titles for, both or none."""
    phrase = False
    try:
        import gap_flow
        import i18n
        topic = str(res.get("topic") or "")
        stored = {gap_flow.norm_topic(k) for k in i18n.SEARCH_PHRASES}
        phrase = bool((res.get("searched_as") or res.get("phrase_failed")) and gap_flow.needs_english(topic)
                      and gap_flow.norm_topic(topic) not in stored)
    except Exception:  # noqa: BLE001
        pass
    titles = res.get("title_source") == "model"
    key = "sent_both" if phrase and titles else "sent_phrase" if phrase else "sent_model" if titles else ""
    return _tx(lang, key) if key else ""


def _render_result(st: Any, res: Dict[str, Any], lang: str, final: bool = True) -> None:
    gaps: List[Dict[str, Any]] = res.get("gaps") or []
    titles: List[Dict[str, Any]] = res.get("titles") or []
    papers = res.get("papers") or []
    reason = str(res.get("reason") or "")
    if reason == "other_script":
        st.info(_tx(lang, "other_script"))
        if res.get("phrase_failed"):
            st.caption(_tx(lang, "phrase_sent"))
        return
    if res.get("searched_as"):
        st.markdown(_tx(lang, "searched_as", q=md(res["searched_as"])))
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
    main = [(i, g) for i, g in enumerate(gaps) if not g.get("fold")]
    folded = [g for g in gaps if g.get("fold")]
    n_ft = sum(1 for _, g in main if any(sx.get("fulltext") for sx in g.get("sources") or []))
    summary = _tx(lang, "summary", g=_tx(lang, "one_gap") if len(main) == 1 else _tx(lang, "n_gaps", n=len(main)),
                  f=_tx(lang, "summary_fold", n=len(folded)) if folded else "", p=_count(lang, len(papers)))
    if n_ft:
        summary += _tx(lang, "summary_ft", n=n_ft)
    st.caption(summary)
    judged = any(g.get("judge") for g in gaps)
    if judged:
        st.caption(_tx(lang, "judge_note"))
    for shown_i, (i, g) in enumerate(main, 1):
        with st.container(border=True):
            st.markdown(gap_markdown(g, shown_i, lang))
            detail = gap_details(g, lang)
            if detail:
                try:
                    with st.expander(_tx(lang, "why"), expanded=False):
                        st.markdown(detail)
                except Exception:  # noqa: BLE001 — an expander inside an expander is refused by Streamlit
                    st.caption(detail)
            mine = [t for t in titles if t.get("gap_index") == i]
            if mine:
                st.caption(_tx(lang, "titles"))
                if final:
                    _titles_with_drafts(st, res, mine, lang, draft)
                else:
                    st.markdown("\n".join(title_markdown(t, lang, draft) for t in mine))
            elif by_model and titles:
                st.caption(_tx(lang, "no_title"))
    if folded:
        label = _tx(lang, "one_more_gap") if len(folded) == 1 else _tx(lang, "more_gaps", n=len(folded))
        with st.expander(label, expanded=False):
            st.markdown("\n".join(folded_line(g, lang) for g in folded))
    # One notice for the whole list, not one per card.
    if by_model and not titles:
        st.info(_tx(lang, "model_none"))
    if draft and not titles:
        st.info(_tx(lang, "need_model"))
    if draft and titles:
        st.caption(_tx(lang, "template"))
    if final and (titles or main):
        with st.expander(_tx(lang, "copy") if titles else _tx(lang, "copy_gaps"), expanded=False):
            st.code(result_text(res), language=None)
        _downloads(st, res, lang)
    _papers_expander(st, papers, lang)
    st.caption(_tx(lang, "trust") + " " + _tx(lang, "sent_to", model=_sent_model(res, lang))
               + (" " + _tx(lang, "sent_judge").lstrip(". ") + "." if judged else "") + _tx(lang, "stored")
               + (_tx(lang, "kept") if st.session_state.get("user_id") else ""))


def _built(st: Any, res: Dict[str, Any], kind: str, build: Any) -> Any:
    """A file built once per result and reused on every redraw."""
    import download_cache
    return download_cache.cached(st.session_state, download_cache.fingerprint("gaps", run_signature(res)), kind, build)


DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _downloads(st: Any, res: Dict[str, Any], lang: str) -> None:
    import gap_report as gr
    key = "gapflow_download_" + str(abs(hash(str(res.get("topic")))) % 10 ** 8)
    try:
        st.caption(_tx(lang, "take"))
        cols = list(st.columns(2)) + list(st.columns(2))
        word = _built(st, res, "docx_" + lang, lambda: gr.report_docx(res, lang))
        cites = gr.papers_behind(res)
        files = [("word", word, "research-gaps.docx", DOCX_MIME), ("download", result_markdown(res, lang), "research-gaps.md", "text/markdown"),
                 ("bib", gr.bibtex(cites, str(res.get("topic") or "")), "research-gaps.bib", "application/x-bibtex"),
                 ("ris", gr.ris(cites), "research-gaps.ris", "application/x-research-info-systems")]
        for col, (label, data, name, mime) in zip(cols, files):
            if data:
                col.download_button(_tx(lang, label), data=data if isinstance(data, bytes) else data.encode("utf-8"),
                                    file_name=name, mime=mime, use_container_width=True,
                                    key=key + ("" if label == "download" else "_" + label))
    except Exception as e:  # noqa: BLE001 - an older Streamlit or a second copy on the page: the copy box remains
        if type(e).__name__ in ("RerunException", "StopException"):
            raise


_DRAFT = "_gapflow_draft"


def _titles_with_drafts(st: Any, res: Dict[str, Any], mine: List[Dict[str, Any]], lang: str, draft: bool) -> None:
    """Each title with "Use this title": it opens a proposal draft made only
    from the title, the quoted gap and the papers found (gap_report)."""
    import hashlib
    for t in mine:
        st.markdown(title_markdown(t, lang, draft))
        name = str(t.get("title") or "")
        key = hashlib.sha1((str(res.get("topic")) + "\x00" + name).encode("utf-8", "replace")).hexdigest()[:12]
        try:
            if st.button(_tx(lang, "use_title"), key="gapflow_use_" + key):
                st.session_state[_DRAFT] = key
            if st.session_state.get(_DRAFT) != key:
                continue
            import gap_report as gr
            blocks = gr.draft_blocks(res, t, lang)
            with st.container(border=True):
                st.markdown(gr.blocks_markdown(blocks, md, top=4))
                c1, c2, c3 = st.columns(3)
                word = _built(st, res, f"draft_{key}_{lang}", lambda: gr.blocks_docx(blocks, lang))
                if word:
                    c1.download_button(_tx(lang, "draft_word"), data=word, file_name="proposal-draft.docx", mime=DOCX_MIME,
                                       key="gapflow_draft_word", use_container_width=True)
                c2.download_button(_tx(lang, "draft_md"), data=gr.blocks_markdown(blocks, md_file).encode("utf-8"),
                                   file_name="proposal-draft.md", mime="text/markdown", key="gapflow_draft_md",
                                   use_container_width=True)
                if c3.button(_tx(lang, "close_draft"), key="gapflow_draft_close", use_container_width=True):
                    st.session_state.pop(_DRAFT, None)
                    st.rerun()
        except Exception as e:  # noqa: BLE001 - the title itself is already on screen
            if type(e).__name__ in ("RerunException", "StopException"):
                raise


def result_markdown(res: Dict[str, Any], lang: str = "en") -> str:
    """The shown and folded gaps as a Markdown file a student can keep:
    each quote word for word, its paper, year, section and link, the later
    paper to read first, and its titles with their closest papers."""
    import gap_report as gr
    out: List[str] = ["# " + _tx(lang, "md_head", topic=md_file(res.get("topic"))), ""]
    if res.get("searched_as"):
        out += [_tx(lang, "md_as", q=md_file(res["searched_as"])), ""]
    out += [_tx(lang, "md_intro"), ""]
    gaps = res.get("gaps") or []

    def paper(p: Dict[str, Any], where: str = "") -> str:
        link = gr.link_of(p)
        yr = gr.year_of(p)
        return (md_file(p.get("title")) + (f" ({yr})" if yr else "") + where
                + (f". {link}" if link else ""))
    for head, rows in ((_tx(lang, "md_gaps"), [(i, g) for i, g in enumerate(gaps) if not g.get("fold")]),
                       (_tx(lang, "md_broader"), [(i, g) for i, g in enumerate(gaps) if g.get("fold")])):
        if not rows:
            continue
        out += [f"## {head}", ""]
        for i, (gi, g) in enumerate(rows, 1):
            out.append(f"{i}. > {md_file(g.get('statement'))}")
            for sx in g.get("sources") or []:
                out.append("   - " + paper(sx, ", " + md_file(gr._where(sx, lang))))
            lw = g.get("later_work") or {}
            if lw.get("title"):
                out.append(f"   - {_tx(lang, 'md_read_first')}: {paper(lw)}")
            why = md_file((g.get("judge") or {}).get("why"))
            if why:
                out.append(f"   - {_tx(lang, 'md_ai')}: {why}")
            mine = [t for t in res.get("titles") or [] if t.get("gap_index") == gi]
            if mine:
                out.append(f"   - {_tx(lang, 'titles')}:")
            for t in mine:
                label = LABEL_TEXT.get(lang, LABEL_TEXT["en"]).get(str(t.get("label") or "unchecked"), "")
                close = gr.shown_closest(t)
                out.append(f"     - {md_file(t.get('title'))} · {label}"
                           + (f" · {_tx(lang, 'closest')}: {paper(close)}" if close else ""))
            out.append("")
    return "\n".join(out).strip() + "\n"


def result_text(res: Dict[str, Any]) -> str:
    """Plain text of the whole result: each gap's quote and source link
    with its titles, so what is copied keeps its evidence."""
    import gap_report as gr
    out: List[str] = [f"Topic: {res.get('topic', '')}", ""]
    titles = res.get("titles") or []
    for i, g in enumerate(res.get("gaps") or [], 1):
        out.append(f"Gap {i}: \"{g.get('statement', '')}\"")
        for sx in g.get("sources") or []:
            link = sx.get("url") or (f"https://doi.org/{sx['doi']}" if sx.get("doi") else "")
            out.append(f"  Source: {sx.get('title', '')}" + (f" ({sx['year']})" if sx.get("year") else "")
                       + (f" {link}" if link else ""))
        lw = g.get("later_work") or {}
        if lw.get("title"):
            out.append(f"  Read first: {lw['title']}" + (f" {gr.link_of(lw)}" if gr.link_of(lw) else ""))
        for t in [t for t in titles if t.get("gap_index") == i - 1]:
            out.append(f"  Title: {t.get('title', '')} [{t.get('label', 'unchecked')}]")
            close = gr.shown_closest(t)
            if close:
                out.append(f"    Closest paper: {close['title']}" + (f" {gr.link_of(close)}" if gr.link_of(close) else ""))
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
            # drop only users with no run in the last hour (a full wipe let a blocked user run again)
            for k in [k for k, v in _RUNS.items() if not v or now - v[-1] >= 3600.0]:
                _RUNS.pop(k, None)
            if len(_RUNS) > 50_000:
                for k in sorted(_RUNS, key=lambda k: _RUNS[k][-1] if _RUNS[k] else 0)[: len(_RUNS) // 2]:
                    _RUNS.pop(k, None)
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
    """The session's own allowance is checked first; only a run that is
    allowed counts against the pool all signed-out sessions share. Round 4
    counted every attempt, so one blocked visitor who kept clicking filled
    the pool and locked out every signed-out visitor (Round 5 audit)."""
    key = _user_key(st)
    if not key.startswith("anon"):
        return allow_run(key)
    now = time.time()
    with _RUNS_LOCK:
        pool = [t for t in _RUNS.get("anon:*", []) if now - t < 3600.0]
        _RUNS["anon:*"] = pool
        if len(pool) >= ANON_RUNS_PER_HOUR:
            return False
    if not allow_run(key):
        return False
    with _RUNS_LOCK:
        _RUNS.setdefault("anon:*", []).append(now)
    return True


_OVERRIDE = "_gapflow_topic_run"
_ENGLISH_OF = "_gapflow_english_of"      # (topic, its English term as the user gave it)
_SEARCHED = "_gapflow_searched"          # the last topic whose search moved the page here


def shown_topic(ss: Any, base_topic: str, res: Optional[Dict[str, Any]]) -> str:
    """The topic of the gaps on screen: a second topic typed under the
    result replaces the page's topic."""
    if isinstance(res, dict) and res.get("topic"):
        return str(res["topic"])
    ov = ss.get(_OVERRIDE)
    base = re.sub(r"\s+", " ", str(base_topic or "")).strip()[:MAX_TOPIC_CHARS]
    return str(ov[1]) if isinstance(ov, (tuple, list)) and len(ov) == 2 and ov[0] == base and ov[1] else base


def ideas_topic(ss: Any, topic: str) -> str:
    """The topic for more ideas: an English term given for a topic in
    another script is still that topic, in the user's own words."""
    pair = ss.get(_ENGLISH_OF)
    return str(pair[0]) if isinstance(pair, (tuple, list)) and len(pair) == 2 and pair[1] == topic else topic


# ── kept in "My results" ─────────────────────────────────────────────────────

def run_signature(res: Dict[str, Any]) -> str:
    """What the reader sees of a result: same signature, same saved run."""
    import hashlib
    import json
    import gap_flow
    seen = [gap_flow.norm_topic(res.get("topic", "")),
            [[g.get("statement"), bool(g.get("fold")), (g.get("later_work") or {}).get("title"),
              (g.get("judge") or {}).get("why")] for g in res.get("gaps") or []],
            [[t.get("title"), t.get("label"), (t.get("closest") or {}).get("title")] for t in res.get("titles") or []]]
    return hashlib.sha1(json.dumps(seen, ensure_ascii=False).encode("utf-8", "replace")).hexdigest()


def save_run(st: Any, res: Dict[str, Any]) -> Optional[int]:
    """Keep a signed-in user's gap search in "My results" (once per topic
    and result). It has no ideas and never touches the run quota. Returns
    the row id, or None when there is nothing to keep."""
    try:
        uid = st.session_state.get("user_id")
        if not uid or not res.get("gaps") or res.get("degraded"):
            return None
        import json
        import db
        import gap_flow
        name = (gap_flow.SAVED_PREFIX + str(res.get("topic") or "")).strip()
        sig = run_signature(res)
        for row in [r for r in db.get_user_results(int(uid)) if r["topic"] == name][:5]:
            if run_signature(db.load_result(row["id"], int(uid)) or {}) == sig:
                return row["id"]
        keep = {k: v for k, v in res.items() if k not in ("from_cache", "timings", "notes")}
        keep.update(mode="gap_finder", ideas=[], saved_on=time.strftime("%Y-%m-%d"))
        rid = db.save_result(int(uid), name, 0.0, 0, json.loads(json.dumps(keep, ensure_ascii=False, default=str)))
        try:
            import db_cache
            db_cache.invalidate_user_results()
        except Exception:  # noqa: BLE001
            pass
        return rid
    except Exception:  # noqa: BLE001 - a full disk or a locked file must not hide the result
        return None


def open_saved(ss: Any, saved: Dict[str, Any]) -> str:
    """Put a saved gap search back in the gap panel; no new search is run.
    Returns its topic, which the caller sets as the page's topic."""
    topic = re.sub(r"\s+", " ", str(saved.get("topic") or "")).strip()[:MAX_TOPIC_CHARS]
    ss[_STATE] = dict(saved, topic=topic, loaded=True)
    ss.pop(_OVERRIDE, None)
    ss.pop(_DRAFT, None)
    import page_jump
    page_jump.ask(ss, close_sidebar=True)
    return topic


def _another_topic(st: Any, base_topic: str, lang: str, english: bool = False, asked: str = "") -> None:
    """A topic box under the result, so a second topic does not need the
    page closed and retyped (Round 4 new-user test). With english=True it
    asks for the English term of a topic typed in another script."""
    try:
        with st.form("_gapflow_english" if english else "_gapflow_again", border=False):
            c1, c2 = st.columns([3, 1.3], vertical_alignment="bottom")
            new = c1.text_input(_tx(lang, "en_term" if english else "another"),
                                key="_gapflow_english_topic" if english else "_gapflow_again_topic",
                                max_chars=MAX_TOPIC_CHARS, placeholder=_tx(lang, "en_term_ph") if english else None)
            go = c2.form_submit_button(_tx(lang, "another_go"), use_container_width=True)
        if go and str(new or "").strip():
            new = re.sub(r"\s+", " ", str(new)).strip()[:MAX_TOPIC_CHARS]
            st.session_state[_OVERRIDE] = (base_topic, new)
            if english:
                st.session_state[_ENGLISH_OF] = (asked or base_topic, new)
            elif (st.session_state.get(_ENGLISH_OF) or ("", ""))[1] == new:
                st.session_state[_ENGLISH_OF] = None
            import page_jump
            page_jump.ask(st.session_state)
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
    try:
        import relevance
        relevance.warm()              # background load of the local model; never waits
    except Exception:  # noqa: BLE001
        pass
    base_topic = topic
    ov = st.session_state.get(_OVERRIDE)
    if isinstance(ov, (tuple, list)) and len(ov) == 2 and ov[0] == base_topic and ov[1]:
        topic = str(ov[1])            # a second topic typed under the result
    cached = st.session_state.get(_STATE)
    import page_jump
    if not (isinstance(cached, dict) and cached.get("topic") == topic) and st.session_state.get(_SEARCHED) != topic:
        page_jump.ask(st.session_state)      # a new search: once, not on each redraw while it runs
    st.session_state[_SEARCHED] = topic
    page_jump.land(st, topic)
    st.markdown(_tx(lang, "head"))
    if topic != base_topic:
        st.caption(f"{_tx(lang, 'about')}: {md(topic)}")
    if isinstance(cached, dict) and cached.get("topic") == topic:
        if cached.get("loaded"):
            st.caption(_tx(lang, "loaded", date=cached.get("saved_on") or "?"))
            if st.button(_tx(lang, "again"), key="_gapflow_refresh"):
                st.session_state.pop(_STATE, None)
                page_jump.ask(st.session_state)
                st.rerun()
        _render_result(st, cached, lang)
        _another_topic(st, base_topic, lang, english=cached.get("reason") == "other_script", asked=topic)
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
            _render_result(st, {"topic": topic, **shown}, lang, final=False)

    def on_event(kind: str, payload: Any) -> None:
        # All events arrive on this script's thread (gap_flow collects its
        # workers' results before emitting), so each one can redraw.
        if kind == "papers":
            shown["papers"] = payload or []
            if not shown["gaps"]:         # once gaps are on screen the caption says what is being read now
                status.caption(_tx(lang, "found_papers", n=len(payload or [])))
        elif kind == "gaps":
            first = not shown["gaps"]
            shown["gaps"] = payload or []
            if payload:
                redraw()
            if first and gap_flow.fulltext_on():
                status.caption(_tx(lang, "reading_ft"))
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
    if save_run(st, res):
        st.caption(_tx(lang, "saved_note"))
    _render_result(st, res, lang)
    _another_topic(st, base_topic, lang, english=res.get("reason") == "other_script", asked=topic)
    return res


def render_gap_check(st: Any, lang: str = "en", tool: Any = None, field: str = "") -> Optional[Dict[str, Any]]:
    """"Check a gap you already have": paste a claimed gap, get a verdict
    and the papers it rests on."""
    opened = bool(str(st.session_state.get("_gapcheck_claim") or "").strip()
                  or st.session_state.get("_gapcheck_result")
                  or st.session_state.get("_gapcheck_go") or st.session_state.get("_gapcheck_open"))
    # The papers are in English: suggest the English phrase the gap finder used.
    found = st.session_state.get(_STATE)
    if not re.search(r"[A-Za-z]", field) and isinstance(found, dict):
        field = str(found.get("searched_as") or "")
    # The field follows the page's topic until the user writes their own.
    ss = st.session_state
    if ss.get("_gapcheck_field") is None or ss.get("_gapcheck_field") == ss.get("_gapcheck_field_seed"):
        ss["_gapcheck_field"] = field[:200]
    ss["_gapcheck_field_seed"] = field[:200]
    with st.expander(_tx(lang, "check_head"), expanded=opened):
        st.caption(_tx(lang, "check_help") + " " + _tx(lang, "sent_to", model=""))
        claim = st.text_area(_tx(lang, "check_box"), key="_gapcheck_claim", max_chars=600, height=90)
        fld = st.text_input(_tx(lang, "check_field"), key="_gapcheck_field", max_chars=200)
        go = st.button(_tx(lang, "check_go"), key="_gapcheck_go")
        res = st.session_state.get("_gapcheck_result")
        if go:
            st.session_state["_gapcheck_open"] = True        # a press never folds the panel away
        if go and not re.search(r"[A-Za-z]{3}", str(claim or "")):
            st.warning(_tx(lang, "check_english" if str(claim or "").strip() else "check_empty"))
        elif go:
            if not _allow(st):
                st.warning(_tx(lang, "limit", n=runs_per_hour()))
            else:
                import gap_flow
                import literature
                if tool is None:
                    tool = literature.LiteratureTool(None, web_budget=0, per_source=8)
                with st.spinner(_tx(lang, "searching", topic=md(str(claim)[:80]))):
                    try:
                        res = gap_flow.check_gap(tool, claim, fld if re.search(r"[A-Za-z]", str(fld or "")) else "")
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
