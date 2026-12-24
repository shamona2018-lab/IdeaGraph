"""
workspace_ar.py — Arabic for the results workspace (the tabs under a run).

    ws(text, lang, *args)   the text in the viewer's language

`text` is the English sentence itself, with {} where a value goes, so app.py
stays readable and a sentence without Arabic simply shows in English. What a
model wrote (titles, methods, reviews) is never passed through here. Values
kept in session state and tab identity stay English; only labels change.
"""
from __future__ import annotations

from typing import Any, Dict

TABS: Dict[str, str] = {
    "Scientist": "الباحث الآلي", "Analytics": "الإحصاءات", "Archive": "خريطة الجودة", "Ideas": "الأفكار",
    "💬 Chat": "💬 محادثة", "Regenerate": "توليد من جديد", "Novelty Lab": "مختبر الجِدّة", "Simulate": "محاكاة",
    "Exec Loop": "تنقيح بالتنفيذ", "Reviewer Lens": "رأي المحكّمين", "Provenance": "مصدر الأفكار",
    "Compare": "مقارنة", "Mashup": "دمج فكرتين", "Trends": "الاتجاهات", "Collab": "عمل مشترك", "Debate": "مناظرة",
    "Papers": "الأوراق", "History": "السجل", "Recommend": "مواضيع مقترحة", "Cross-Domain": "بين المجالات",
    "DAG": "شبكة المعرفة", "Proposal": "مقترح بحثي", "Evolution": "تطور الأفكار", "Community": "المجتمع",
    "Log": "سجل التشغيل",
}

AR: Dict[str, str] = {
    # ── top of the page ──────────────────────────────────────────────────
    "No ideas generated": "لم تُولَّد أفكار", "Paper Accepted!": "قَبِل المراجع الآلي الورقة",
    "Pipeline Complete": "اكتمل خط البحث", "Partial Results": "نتائج جزئية",
    "Coverage": "التغطية", "Ideas": "الأفكار", "DAG Papers": "أوراق الشبكة", "Avg Quality": "متوسط الجودة", "Cost": "التكلفة",
    "Top {} ideas": "أفضل الأفكار ({})", "strategy {}": "أسلوب {}",
    "…and {} more in the **Ideas** tab below.": "…وأفكار أخرى في تبويب **الأفكار** أدناه: {}",
    "📋 Copy these {} titles": "📋 انسخ هذه العناوين ({})",
    # ── values shown as labels ───────────────────────────────────────────
    "All": "الكل", "Incremental": "تحسين بسيط", "Moderate": "متوسطة", "Substantial": "جديدة بوضوح",
    "Empirical Study": "دراسة تجريبية", "Theoretical Analysis": "تحليل نظري", "System Design": "تصميم نظام",
    "Dataset Creation": "إنشاء بيانات", "Survey Meta Analysis": "مراجعة وتحليل تجميعي", "Tool Library": "أداة أو مكتبة",
    "Interdisciplinary Bridge": "جسر بين تخصصات",
    "Frontier": "حدود المعرفة", "Bridge": "ربط", "Gap-Fill": "سدّ فجوة",
    # ── Ideas: controls ──────────────────────────────────────────────────
    "📍 **Jumped from chat:** {} — the matching idea is auto-expanded below.": "📍 **من المحادثة:** {}. الفكرة مفتوحة أدناه.",
    "✕ Clear": "✕ مسح", "Generated Ideas ({})": "الأفكار ({})",
    "No ideas yet — let's generate some": "لا أفكار بعد",
    "📖 Glossary — what do these terms mean?": "📖 معاني المصطلحات",
    """
- **Quality score** (0–1) — composite probe score from the LLM judge
  across feasibility, novelty, significance, clarity, and specificity.
  ≥0.7 = strong; 0.4–0.7 = decent; <0.4 = weak.
- **Methodology type** — one of 7 paper-shape categories: empirical
  study, theoretical analysis, system design, dataset creation,
  survey/meta-analysis, tool/library, interdisciplinary bridge.
- **Novelty level** — `substantial` (genuinely new direction),
  `moderate` (new combination of existing ideas), `incremental`
  (modest improvement on existing work).
- **Source strategy code** — single-letter origin tag. `A`/`B`/`C` =
  baseline strategies; `R` = Regenerated; `N` = Novelty-revision;
  `E`/`K`/`U`/`X`/`G`/`H`/`P`/`L`/`M`/`Y`/`T`/`I`/`Z`/`W`/`D`/`S`/`Q` =
  the 19 Novelty Lab modes; `V` = chat-revised.
- **QD grid** — the methodology (rows) × novelty (cols) Quality-
  Diversity archive that keeps the best idea per cell.
- **Pareto front** — non-dominated subset on Quality × Novelty —
  every idea where no other idea is *strictly better on both axes*.
- **Generation** — refinement depth. Generation 0 = original; +1 for
  each chat-revise / regenerate / novelty-critic pass.
                    """: """
- **درجة الجودة** (من 0 إلى 1): تقدير النموذج لإمكان التنفيذ والجِدّة والأهمية والوضوح والتحديد. 0.7 فأكثر قوية، ومن 0.4 إلى 0.7 مقبولة، وأقل من 0.4 ضعيفة.
- **نوع المنهج**: واحد من سبعة: دراسة تجريبية، تحليل نظري، تصميم نظام، إنشاء بيانات، مراجعة وتحليل تجميعي، أداة أو مكتبة، جسر بين تخصصات.
- **مستوى الجِدّة**: جديدة بوضوح (اتجاه جديد)، متوسطة (جمع جديد بين أفكار معروفة)، تحسين بسيط على عمل موجود. هذا تقدير النموذج، لا نتيجة بحث في الأوراق.
- **رمز الأسلوب**: حرف يدل على الطريقة التي وُلدت بها الفكرة. `A` و`B` و`C` أساليب أساسية، و`R` توليد من جديد، و`N` تنقيح للجِدّة، و`V` تعديل من المحادثة، وبقية الحروف لمختبر الجِدّة.
- **خريطة الجودة**: جدول صفوفه المناهج وأعمدته مستويات الجِدّة، ويحتفظ بأفضل فكرة في كل خانة.
- **جبهة باريتو**: الأفكار التي لا تتفوق عليها فكرة أخرى في الجودة والجِدّة معًا.
- **الجيل**: عدد مرات التنقيح. الجيل 0 هو الأصل، ويزيد واحدًا مع كل تعديل.
""",
    "Sort by": "ترتيب حسب", "↓ descending": "↓ تنازلي", "Group by": "تجميع حسب",
    "Flip the order.": "اعكس الترتيب.", "This sort has a fixed natural order.": "لهذا الترتيب اتجاه ثابت.",
    "Pick a sort mode. Some modes (Pareto, diversity, lineage, …) have a fixed natural order and ignore the direction toggle.":
        "اختر طريقة الترتيب. لبعض الطرق اتجاه ثابت لا يغيّره زر «تنازلي».",
    "Break the list into sections.": "قسّم القائمة إلى مجموعات.",
    "🔎 Search ideas (matches title + method)": "🔎 ابحث في العناوين والمنهج",
    'e.g. "attention", "protein", "dialect" — case-insensitive': "اكتب كلمة من العنوان أو المنهج",
    "Substring match against title + method text. Combines with the filters below (AND).":
        "يبحث عن النص في العنوان والمنهج، ويعمل مع عوامل التصفية أدناه معًا.",
    "Methodology filter": "تصفية حسب المنهج", "Novelty filter": "تصفية حسب الجِدّة", "Min quality": "أدنى جودة",
    "Quick filters": "تصفية سريعة",
    "🟢 High quality": "🟢 جودة عالية", "🌟 Substantial": "🌟 جديدة بوضوح", "♻️ Regenerated": "♻️ مُعادة",
    "🧪 Lab-novel": "🧪 من المختبر", "💎 Pareto": "💎 باريتو", "🧹 Clear all": "🧹 مسح الكل",
    "Filter to ideas with quality ≥ 0.7.": "الأفكار التي جودتها 0.7 فأكثر.",
    "Filter to ideas marked substantial novelty.": "الأفكار المصنّفة جديدة بوضوح.",
    "Show only ideas derived via Regenerate (any strategy).": "الأفكار الناتجة عن «توليد من جديد» فقط.",
    "Ideas from Novelty Lab modes (M, H, P, etc.).": "الأفكار الناتجة عن مختبر الجِدّة.",
    "Switch sort to Pareto front (Q × N).": "رتّب حسب جبهة باريتو (الجودة والجِدّة).",
    "Reset all filters + search + chips.": "ألغِ البحث وكل عوامل التصفية.",
    "Showing {} of {} ideas": "المعروض: {} من {}",
    "No ideas match your filters": "لا توجد أفكار تطابق التصفية",
    "None of the {} ideas here passes the current search and filters. Press <b>🧹 Clear all</b> above, or lower the minimum quality.":
        "عدد الأفكار هنا {}، ولا يجتاز أيٌّ منها البحث والتصفية الحاليين. اضغط <b>🧹 مسح الكل</b> أعلاه أو اخفض أدنى جودة.",
    "Max Quality": "أعلى جودة", "High Quality (≥0.6)": "جودة عالية (0.6 فأكثر)", "Strategies Used": "الأساليب المستخدمة",
    "Quality Distribution": "توزيع الجودة", "By Methodology": "حسب المنهج",
    "📋 Copy titles ({} ideas)": "📋 انسخ العناوين ({})",
    "Click the **📋 icon** at the top-right of the box above to copy all titles. Or copy a single title from the same icon inside each idea below.":
        "اضغط أيقونة **📋** أعلى يمين المربع لنسخ كل العناوين. وتجد الأيقونة نفسها داخل كل فكرة لنسخ عنوانها.",
    # sort modes (idea_sorting.SORT_MODES): label, description
    "📊 Quality score": "📊 درجة الجودة", "Probe quality score (the default).": "درجة الجودة (الترتيب المعتاد).",
    "🌟 Novelty level": "🌟 مستوى الجِدّة", "substantial → moderate → incremental.": "جديدة بوضوح، ثم متوسطة، ثم تحسين بسيط.",
    "⭐ Composite (Quality × Novelty)": "⭐ الجودة مع الجِدّة", "Quality scaled by novelty rank — balances both.": "الجودة مضروبة في رتبة الجِدّة.",
    "🎯 Originality (critic score)": "🎯 الأصالة (درجة الناقد)", "🛰️ Corpus novelty score": "🛰️ البعد عن الأعمال السابقة",
    "⚖️ Pareto front (Quality × Novelty)": "⚖️ جبهة باريتو (الجودة والجِدّة)",
    "⚖️ Pareto front ONLY (drops dominated)": "⚖️ جبهة باريتو فقط",
    "🎲 Diversity-interleaved (MMR)": "🎲 الأكثر تنوعًا", "🔀 Strategy round-robin": "🔀 بالتناوب بين الأساليب",
    "🏆 Top per methodology": "🏆 الأفضل في كل منهج", "One idea per methodology_type — the highest-quality one.": "فكرة واحدة لكل منهج: الأعلى جودة.",
    "🏅 Top per strategy": "🏅 الأفضل في كل أسلوب", "One idea per source_strategy code — the highest-quality one.": "فكرة واحدة لكل أسلوب: الأعلى جودة.",
    "🌳 Lineage-grouped (parents → children)": "🌳 حسب النسب (الأصل ثم ما تفرّع عنه)", "🧬 Generation depth": "🧬 عدد مرات التنقيح",
    "📐 Methodology (alphabetical)": "📐 المنهج (أبجديًا)", "Group ideas by methodology_type.": "الأفكار مرتبة حسب نوع المنهج.",
    "🔤 Strategy code (A–Z)": "🔤 رمز الأسلوب (أبجديًا)", "Sort by single-letter source_strategy code.": "حسب حرف الأسلوب.",
    "📛 Title (A–Z)": "📛 العنوان (أبجديًا)", "Alphabetical by title — for appendix tables.": "أبجديًا حسب العنوان.",
    "🆕 Recently added": "🆕 الأحدث إضافة", "🎰 Random (seeded)": "🎰 عشوائي ثابت",
    "🧠 Smart blend (Q + N + critic + corpus)": "🧠 مزيج من كل الدرجات", "📐 Probe stability (most consistent first)": "📐 الأكثر اتساقًا في الدرجات",
    "📏 Title length": "📏 طول العنوان", "🕸️ Cross-pollination (hub ideas)": "🕸️ الأفكار المشتركة مع غيرها",
    "💥 Surprise (anomaly vs peer cell)": "💥 المفاجأة مقارنة بمثيلاتها",
    "🔮 Bayesian Surprise (epistemic shift × plausibility)": "🔮 المفاجأة البايزية",
    "🌊 Epistemic Shift (raw surprise, no plausibility weight)": "🌊 تغيّر الاعتقاد (بلا وزن للمعقولية)",
    "⚔️ Debate Fitness (σ of proposer−critic margin)": "⚔️ الصمود في المناظرة", "🏹 Debate Margin (raw Σ proposer − Σ critic)": "🏹 فارق المناظرة",
    "🗺️ QD grid coordinate (methodology × novelty)": "🗺️ الموقع في خريطة الجودة", "🔗 Refinement chains only (no orphans)": "🔗 سلاسل التنقيح فقط",
    "— No grouping —": "بلا تجميع", "📐 By methodology": "📐 حسب المنهج", "🔤 By source strategy": "🔤 حسب الأسلوب",
    "🌟 By novelty level": "🌟 حسب مستوى الجِدّة", "🧬 By generation depth": "🧬 حسب الجيل",
    "📊 By quality band (≥0.7 / 0.4–0.7 / <0.4)": "📊 حسب فئة الجودة",
    "🟢 High (q ≥ 0.7)": "🟢 عالية (0.7 فأكثر)", "🟡 Mid (0.4 ≤ q < 0.7)": "🟡 متوسطة (0.4 إلى 0.7)", "🔴 Low (q < 0.4)": "🔴 منخفضة (أقل من 0.4)",
    "{} idea(s)": "عدد الأفكار: {}",
    # ── Ideas: extra scoring ─────────────────────────────────────────────
    "🔮 Bayesian Surprise (Extension 3 — epistemic novelty)": "🔮 المفاجأة البايزية: كم تغيّر الفكرة رأي النموذج",
    "Measures how much the LLM's belief about the field shifts when conditioned on each idea — a principled alternative to LLM-as-judge novelty scores that overvalue exotic-sounding ideas. **Cost: ~7 LLM calls per idea**, results cached to disk by hypothesis hash.":
        "تقيس كم يتغيّر تقدير النموذج للمجال بعد قراءة كل فكرة. **التكلفة: نحو 7 طلبات للنموذج لكل فكرة**، وتُحفظ النتائج.",
    "Samples per direction (N)": "عدد العينات (N)", "Rate plausibility": "قيّم المعقولية",
    "Limit to top N ideas (by quality)": "أفضل الأفكار فقط (حسب الجودة)",
    "Higher N = more reliable distribution estimate but more LLM calls.": "العدد الأكبر أدق، لكنه يطلب النموذج أكثر.",
    "+1 LLM call per idea. Off = pure epistemic shift, no feasibility weighting.": "طلب إضافي للنموذج لكل فكرة.",
    "Restrict compute cost. Use 50 to score all.": "يحدّ من التكلفة. اختر 50 لتقييم الكل.",
    "🚀 Compute Bayesian Surprise ({} ideas · ~{} LLM calls)": "🚀 احسب المفاجأة البايزية (الأفكار: {}، طلبات النموذج: نحو {})",
    "✅ Computed for {} idea(s); {} failed. Sort by **🔮 Bayesian Surprise** above to rank.":
        "✅ حُسبت: {}، وتعذّرت: {}. اختر الترتيب حسب **🔮 المفاجأة البايزية** أعلاه.",
    "Scored ideas": "الأفكار المقيّمة", "Mean epistemic shift": "متوسط تغيّر الاعتقاد", "Mean plausibility": "متوسط المعقولية",
    "⚔️ Debate Fitness (Extension 1 — adversarial survival)": "⚔️ الصمود في المناظرة: هل تثبت الفكرة أمام ناقد",
    "Run T rounds of Proposer-vs-Critic dialogue per idea; fitness = σ(τ · (Σ proposer − Σ critic)). Surfaces ideas that survive direct attack on assumptions, baselines, and scaling. **Cost: ~3T LLM calls per idea.** Disk-cached.":
        "يدافع نموذج عن كل فكرة وينقدها آخر عدة جولات، فتظهر الأفكار التي تصمد. **التكلفة: نحو 3 طلبات للنموذج في كل جولة لكل فكرة.** تُحفظ النتائج.",
    "Rounds (T)": "الجولات (T)", "Sigmoid temp (τ)": "حدّة الدرجة (τ)", "Higher τ = sharper fitness; lower = softer.": "القيمة الأعلى تفرّق بين الأفكار أكثر.",
    "Top N by quality": "الأفضل جودة", "Est. LLM calls": "طلبات النموذج (تقدير)",
    "⚔️ Run Debate Fitness on top {} ideas": "⚔️ ابدأ المناظرة لأفضل الأفكار ({})",
    "✅ Computed for {} idea(s); {} failed. Sort by **⚔️ Debate Fitness** above to rank by adversarial survival.":
        "✅ حُسبت: {}، وتعذّرت: {}. اختر الترتيب حسب **⚔️ الصمود في المناظرة** أعلاه.",
    "Mean fitness": "متوسط الصمود", "Mean margin": "متوسط الفارق",
    # ── Ideas: one idea ──────────────────────────────────────────────────
    "Quality": "الجودة", "Type": "النوع", "Novelty": "الجِدّة", "Strategy": "الأسلوب",
    "sketch": "فكرة أولية", "concept": "تصور", "proposal": "مقترح", "validated": "اجتازت التقييم",
    "experiment-ready": "جاهزة للتجربة", "publication-ready": "جاهزة للنشر", "Next: {}": "التالي: {}",
    "Add motivation (why this matters)": "أضف الدافع: لماذا تهم الفكرة", "Add detailed method (>50 chars)": "أضف منهجًا مفصلًا",
    "Add falsifiable hypothesis": "أضف فرضية يمكن اختبارها", "Specify compute/data needs": "حدّد الموارد والبيانات",
    "Describe expected results": "صِف النتائج المتوقعة", "Pass probe evaluation": "اجتياز التقييم",
    "Generate experiment design and code": "ولّد تصميم التجربة", "Generate paper draft": "ولّد مسودة الورقة", "Ready to publish!": "جاهزة للنشر",
    "Strength Radar": "نقاط القوة",
    "Code": "الشفرة", "Dataset": "البيانات", "Compute": "الموارد الحاسوبية", "Constraint": "القيود", "Specificity": "التحديد",
    "Significance": "الأهمية", "Clarity": "الوضوح", "Testability": "قابلية الاختبار", "Scalability": "قابلية التوسع", "Risk Balance": "توازن المخاطر",
    "**Quality Analysis**": "**تحليل الجودة**", "**Claim Verification**": "**فحص الادعاءات**", "**Motivation**": "**الدافع**",
    "**Method**": "**المنهج**", "**Hypothesis**": "**الفرضية**", "**Resources**": "**الموارد**",
    "**Expected Outcome**": "**النتيجة المتوقعة**", "**Risk Assessment**": "**المخاطر**",
    "🔖 Bookmark": "🔖 المفضلة", "🔗 Share": "🔗 شارك", "Bookmarked!": "أُضيفت إلى المفضلة.", "Log in to bookmark": "سجّل الدخول للحفظ في المفضلة",
    "Mark as useful": "مفيدة", "Mark as not useful": "غير مفيدة", "Thanks!": "شكرًا!", "Noted": "سُجّل رأيك",
    "Note": "ملاحظة", "Add a note...": "أضف ملاحظة…", "Save note": "احفظ الملاحظة", "Saved!": "حُفظت.",
    "Reproducibility": "قابلية التكرار", "{} specs missing": "تفاصيل ناقصة: {}", "Failure Modes": "أنماط الفشل", "{} high-risk": "عالية الخطر: {}",
    "Domain": "المجال", "expert persona": "خبير افتراضي",
    "⚠️ {} Failure Modes & Mitigations": "⚠️ أنماط الفشل وطرق تفاديها ({})",
    "🔧 Missing Reproducibility Specs ({})": "🔧 تفاصيل ناقصة لتكرار التجربة ({})", "🔄 Adversarial Twin (contrary version)": "🔄 النسخة المعاكسة",
    "**Similar ideas you might like:**": "**أفكار مشابهة:**",
    "(q={:.2f}, match={:.0%})": "(الجودة {:.2f}، التشابه {:.0%})", "Shares concepts:": "كلمات مشتركة:",
    "🎨 Visual abstract": "🎨 ملخص مرئي",
    "Generate a paper-figure-style illustration for this idea. Cached on disk per (idea, style).": "ولّد رسمًا توضيحيًا لهذه الفكرة. يُحفظ لكل فكرة وأسلوب.",
    "Style": "الأسلوب", "Pick a visual style. Each produces a different look. Cache key includes style, so styles are independently cached.": "اختر أسلوب الرسم.",
    "N samples": "عدد النسخ", "Generate N variants in a row — pick the best. Each sample is a separate API call (cost scales with N).": "ولّد عدة نسخ واختر أفضلها. لكل نسخة طلب مستقل بتكلفته.",
    "🎨 Generate ({} sample{})": "🎨 ولّد (النسخ: {0})", "✓ Use #{}": "✓ استخدم رقم {}", "↻ Re-roll": "↻ أعد التوليد", "🗑️ Clear": "🗑️ مسح",
    "Bypass the cache and call the API again.": "تجاهل المحفوظ واطلب من جديد.", "Re-rendering…": "نعيد الرسم…", "📥 Download this visual": "📥 نزّل هذا الرسم",
    "Panels to generate": "الأجزاء المطلوبة", "📊 Generate {} panel(s)": "📊 ولّد الأجزاء ({})", "📦 Download all {} panels as ZIP": "📦 نزّل كل الأجزاء ({}) في ملف ZIP",
    "Each panel uses its own focused prompt. Independently cached.": "لكل جزء طلب خاص به، ويُحفظ وحده.",
    "🔎 Prior-art report": "🔎 تقرير الأعمال السابقة",
    "Finds the closest already-published works to this idea and links to them, so you can verify the novelty claim yourself.":
        "يجد أقرب الأعمال المنشورة إلى هذه الفكرة مع روابطها، لتتحقق من الجِدّة بنفسك.",
    "Prior-art reports are not included in your plan. Upgrade under Account → Plan.": "تقارير الأعمال السابقة ليست ضمن خطتك. يمكنك الترقية من صفحة الحساب.",
    "Searching the literature…": "نبحث في الأوراق…", "🤝 Who's working next to this": "🤝 من يعمل على مواضيع قريبة",
    "Ranked by how close and how recent their papers are. Names are matched by initial and surname, so check the profile before reaching out.":
        "مرتبون حسب قرب أوراقهم وحداثتها. تُطابق الأسماء بالحرف الأول واللقب، فراجع الملف الشخصي قبل التواصل.",
    "⭐ Pro adds Semantic Scholar + OpenAlex (250M works across all fields), 10 results and Markdown export.":
        "⭐ تضيف الخطة الاحترافية Semantic Scholar وOpenAlex و10 نتائج وتصدير Markdown.",
    "🔗 Share this novelty check": "🔗 شارك فحص الجِدّة", "Creates a public page for this idea with the report and the date it was run.": "ينشئ صفحة عامة للفكرة فيها التقرير وتاريخه.",
    "🔔 Watch for new papers like this": "🔔 نبّهني إلى الأوراق الجديدة المشابهة",
    "Searches again every day and alerts you in the sidebar when a new close paper appears.": "يعيد البحث يوميًا وينبّهك في الشريط الجانبي عند ظهور ورقة قريبة.",
    "Recording what's published now…": "نسجّل المنشور حاليًا…",
    "Watching. {} existing papers recorded; you'll be alerted to new ones.": "بدأت المتابعة. الأوراق المسجّلة الآن: {}، وسننبّهك إلى الجديد.",
    "💬 Chat to optimize this idea": "💬 حسّن هذه الفكرة بالمحادثة",
    "Talk to the LLM about THIS specific idea. Switch **mode** to change the assistant's stance. Click **Crystallize** to save a refined version (strategy `V`).":
        "تحدث مع النموذج عن هذه الفكرة. غيّر **الوضع** لتغيير موقفه، ثم احفظ النسخة المحسّنة (الأسلوب `V`).",
    "🤝 Collaborator": "🤝 متعاون", "Friendly refinement — agrees, pushes back, suggests.": "يناقشك ويقترح.",
    "🎯 Critic": "🎯 ناقد", "Adversarial — attacks weaknesses, no validation.": "يهاجم نقاط الضعف.",
    "🤔 Skeptic": "🤔 متشكك", "Questions every load-bearing assumption.": "يسأل عن كل افتراض مهم.",
    "📣 Advocate": "📣 مدافع", "Defends the idea, finds reasons it could work.": "يدافع عن الفكرة ويبحث عن أسباب نجاحها.",
    "Mode": "الوضع", "Quick prompts": "أسئلة سريعة", "You:": "أنت:", "Assistant:": "المساعد:",
    "~{} input tokens queued · system {} · context {} · history {}": "الرموز المرسلة نحو {} · النظام {} · السياق {} · المحادثة {}",
    "Your message": "رسالتك", "e.g. The method is too expensive — suggest a cheaper variant that still tests the hypothesis.": "مثال: المنهج مكلف، اقترح طريقة أرخص تختبر الفرضية نفسها.",
    "Thinking ({})…": "يفكر ({})…", "Re-rolling last reply…": "نعيد كتابة الرد الأخير…", "Dismiss diff": "إخفاء التغييرات",
    "🔍 What changed in the last crystallize ({} field(s))": "🔍 ما تغيّر في آخر حفظ (الحقول: {})", "📥 Download chat as Markdown": "📥 نزّل المحادثة (Markdown)",
    "### My Bookmarks": "### المفضلة", "Collection": "المجموعة", "Search bookmarks": "ابحث في المفضلة", "Search by title, note, or tag...": "عنوان أو ملاحظة أو وسم…",
    "{} bookmarks": "عدد الأفكار المحفوظة: {}", "Note: {}": "ملاحظة: {}", "Tags: {}": "الوسوم: {}", "Collection: {}": "المجموعة: {}", "Remove": "إزالة",
    "No bookmarks yet. Click 'Bookmark' on any idea above.": "لا شيء في المفضلة بعد. اضغط «المفضلة» في أي فكرة أعلاه.",
    # ── Export ───────────────────────────────────────────────────────────
    "Export & Save": "التصدير والحفظ", "Save to My results": "احفظ في «نتائجي»", "Download JSON": "نزّل ملف JSON", "Export Report (.docx)": "التقرير (Word)",
    "Install python-docx for DOCX export": "التصدير إلى Word يحتاج إلى python-docx على الخادم",
    "📄 PDF Downloads": "📄 ملفات PDF", "Ideas Report (.pdf)": "تقرير الأفكار (PDF)", "Paper (.pdf)": "الورقة (PDF)", "No paper to export": "لا توجد ورقة للتصدير",
    "📋 Other Formats": "📋 صيغ أخرى", "Ideas (.html)": "الأفكار (HTML)", "Ideas (.md)": "الأفكار (Markdown)", "Full Export (.zip)": "كل الملفات (ZIP)",
    "Paper (.html)": "الورقة (HTML)", "JSON (raw)": "الأرقام (JSON)", "🔬 Research Tools": "🔬 أدوات البحث", "📚 Closest papers (.bib)": "📚 أقرب الأوراق (BibTeX)",
    "The real papers closest to these ideas, for Zotero or Mendeley. The ideas themselves are not papers and are not included.":
        "الأوراق الحقيقية الأقرب إلى هذه الأفكار، لبرنامج Zotero أو Mendeley. الأفكار نفسها ليست أوراقًا ولا تُدرج.",
    "📚 No citations yet: these ideas have not been checked against papers.": "📚 لا مراجع بعد: لم تُقارن هذه الأفكار بالأوراق.",
    "📝 Notion (.md)": "📝 Notion (Markdown)", "Import into Notion as a formatted page": "يُستورد إلى Notion كصفحة منسقة",
    "🎓 Academic Exports": "🎓 ملفات أكاديمية", "LaTeX (.tex)": "LaTeX", "Compilable LaTeX — import directly into Overleaf": "ملف LaTeX جاهز لـ Overleaf",
    "Proposal (.md)": "مقترح بحثي (Markdown)", "2-page research proposal for your best idea": "مقترح من صفحتين لأفضل فكرة",
    "Want to explore further? Adjust settings in the sidebar and run again.": "تريد المزيد؟ عدّل الإعدادات في الشريط الجانبي وشغّل من جديد.",
    "🔄 Run Again": "🔄 تشغيل جديد", "🏠 Home": "🏠 الرئيسية",
    # ── headings and buttons of the other tabs ───────────────────────────
    "Chat with this result": "تحدث عن هذه النتيجة",
    "Regenerate Ideas": "توليد أفكار من جديد",
    "Novelty Lab": "مختبر الجِدّة",
    "Visual Simulation": "محاكاة مرئية",
    "Execution-Aware Revision Loop": "تنقيح الأفكار بتجربة مصغرة",
    "Reviewer Lens — venue-aware acceptance prediction": "رأي المحكّمين: تقدير القبول في كل جهة نشر",
    "Idea Provenance & Trust-Calibration Study": "مصدر الأفكار ودراسة الثقة",
    "📋 Simulation Summary": "📋 ملخص المحاكاة",
    "🔬 Advanced Analytics": "🔬 تحليلات متقدمة",
    "🎬 Pro Analytics": "🎬 تحليلات إضافية",
    "💎 Elite Analytics": "💎 تحليلات معمّقة",
    "✨ Novelty Analytics": "✨ تحليلات الجِدّة",
    "🃏 Mythic Analytics": "🃏 عروض طريفة",
    "🎬 Cinematic Analytics": "🎬 عروض سينمائية",
    "Overall Winner": "الأفضل إجمالًا",
    "🌳 From a parent — derive new ideas from one existing idea": "🌳 من فكرة موجودة: اشتق منها أفكارًا",
    "🔀 Fresh take — same topic, different sources": "🔀 بداية جديدة: الموضوع نفسه ومصادر مختلفة",
    "Automated Scientist Results": "نتائج الباحث الآلي", "Iterations": "الدورات", "Time": "الوقت", "Review": "المراجعة", "Decision": "القرار",
    "##### Pipeline Stages": "##### مراحل العمل", "No stage data yet.": "لا بيانات عن المراحل بعد.", "##### Best Idea": "##### أفضل فكرة", "Method details": "تفاصيل المنهج",
    "##### Performance": "##### الأداء", "##### Iteration Details": "##### تفاصيل الدورات", "{} Iteration {} — {:.0f}s": "{} الدورة {}: {:.0f} ثانية",
    "##### Generated Paper": "##### الورقة المولّدة", "Read Paper": "اقرأ الورقة", "No paper generated": "لم تُولَّد ورقة", "##### Peer Review": "##### المراجعة الآلية",
    "**Strengths:**": "**نقاط القوة:**", "**Weaknesses:**": "**نقاط الضعف:**", "No review available": "لا توجد مراجعة",
    "Analytics Dashboard": "إحصاءاتك", "Total Ideas": "كل الأفكار", "Total Runs": "كل التشغيلات", "Best Quality": "أفضل جودة",
    "### Advanced Analytics": "### إحصاءات متقدمة", "### Top 15 Ideas": "### أفضل 15 فكرة",
    "No ideas saved yet. Run pipelines and save results to see analytics.": "لا أفكار محفوظة بعد. تظهر الإحصاءات بعد أول نتيجة محفوظة.",
    "Quality-Diversity Archive": "خريطة الجودة والتنوع",
    "7 methodology types × 3 novelty levels. Each cell shows quality score (0–1). Hover for idea title.":
        "سبعة مناهج في ثلاثة مستويات للجِدّة. تعرض كل خانة درجة الجودة (من 0 إلى 1)، ويظهر عنوان الفكرة عند المرور عليها.",
    "No archive data available.": "لا توجد خريطة لهذه النتيجة.", "🎛️ Interactive iQD — sculpt the archive (Extension 5)": "🎛️ عدّل الخريطة بنفسك",
    "Knowledge DAG & Idea Explorer": "شبكة المعرفة والأفكار", "Papers": "الأوراق", "Edges": "الروابط", "Clusters": "المجموعات",
    "##### Idea Connection Graph": "##### الروابط بين الأفكار", "##### Quality Evolution Over Time": "##### تغيّر الجودة مع الوقت",
    "Run 2+ pipelines and save results to see quality evolution.": "يظهر الرسم بعد حفظ نتيجتين على الأقل.",
    "##### Idea Version History": "##### نسخ الأفكار", "📜 {} ({} versions)": "📜 {} (النسخ: {})", "**Changes (v1 → latest):**": "**التغييرات منذ النسخة الأولى:**",
    "Run the same topic multiple times to track idea evolution.": "شغّل الموضوع نفسه عدة مرات لتتابع تطور الأفكار.",
    "### Interactive Knowledge Graph": "### شبكة المعرفة التفاعلية", "Stars = frontier papers, size = citation count, colors = clusters": "النجوم أوراق حديثة رائدة، والحجم عدد الاستشهادات، والألوان مجموعات",
    "### Research Clusters": "### مجموعات البحث", "Cluster {}: {} ({} papers, {})": "المجموعة {}: {} (الأوراق: {}، {})", "**Open Questions**": "**أسئلة مفتوحة**",
    "No open questions annotated.": "لا أسئلة مفتوحة مسجّلة.", "### Frontier Papers": "### أحدث الأوراق",
    "Operation": "العملية", "Topic": "الموضوع", "How many fresh ideas": "عدد الأفكار الجديدة", "📋 The {} existing ideas the LLM will avoid": "📋 الأفكار الحالية التي سيتجنبها النموذج ({})",
    "🔀 Generate {} fresh idea{}": "🔀 ولّد أفكارًا جديدة ({0})", "methodology": "المنهج", "novelty": "الجِدّة", "strategy": "الأسلوب", "generation": "الجيل",
    "➕ Add to current session": "➕ أضف إلى الجلسة الحالية", "💾 Save as new run": "💾 احفظ كنتيجة جديدة", "📥 Download JSON": "📥 نزّل JSON", "📄 Download Markdown": "📄 نزّل Markdown",
    "🔄 Generate {} variant{}": "🔄 ولّد نسخًا جديدة ({0})",
    "Parent idea": "الفكرة الأصلية", "Variants": "عدد النسخ",
    "Idea to attack": "الفكرة المطلوب نقدها", "🔁 Also revise the idea after critique": "🔁 نقّح الفكرة بعد النقد", "🎯 Attack originality": "🎯 انقد الأصالة", "↻ Re-run": "↻ أعد التشغيل",
    "**🎯 Specific critiques**": "**🎯 نقد محدد**", "**📚 Similar prior work**": "**📚 أعمال سابقة مشابهة**", "**💡 Suggested pivots toward novelty**": "**💡 تعديلات مقترحة لزيادة الجِدّة**",
    "**Pivots applied:**": "**التعديلات المطبقة:**", "➕ Add revised idea to session": "➕ أضف الفكرة المنقحة", "Number of contradictions to extract": "عدد التناقضات المطلوبة",
    "🔍 Extract contradictions only": "🔍 استخرج التناقضات فقط", "⚔️ Extract + generate ideas": "⚔️ استخرجها وولّد أفكارًا", "➕ Add all contradiction-driven ideas to session": "➕ أضف كل الأفكار إلى الجلسة",
    "Providers to use": "مزودو النماذج", "Ideas per provider": "أفكار لكل مزود", "Similarity threshold": "حد التشابه", "Optional framing hint": "توجيه اختياري",
    "🧪 Generate via {} provider(s)": "🧪 ولّد (المزودون: {})", "Kept": "المقبول", "Generated": "المولّد", "Filtered out": "المستبعد", "📊 Per-provider stats": "📊 إحصاءات كل مزود",
    "🚫 Filtered duplicates ({})": "🚫 المكرر المستبعد ({})", "➕ Add kept ideas to session": "➕ أضف المقبول إلى الجلسة",
    "Custom constraints (one per line)": "قيود خاصة (واحد في كل سطر)", "💡 Suggest constraints for me": "💡 اقترح لي قيودًا", "🔒 Generate under {} constraint(s)": "🔒 ولّد ضمن القيود ({})",
    "**Suggested constraints** (copy into custom):": "**قيود مقترحة** (انسخها أعلاه):", "**How each constraint is satisfied:**": "**كيف يتحقق كل قيد:**", "➕ Add to session": "➕ أضف إلى الجلسة",
    "Year to imagine": "السنة المتخيَّلة", "Scenarios": "السيناريوهات", "Visions / ideas to generate": "عدد الأفكار", "🔮 Imagine {} → generate {} idea(s)": "🔮 تخيّل سنة {} وولّد أفكارًا ({})",
    "➕ Add all to session": "➕ أضف الكل إلى الجلسة", "Frontier ideas to generate": "عدد الأفكار", "🔍 Analyze frontier only": "🔍 حلّل حدود المعرفة فقط", "📐 Analyze + generate {} idea(s)": "📐 حلّل وولّد أفكارًا ({})",
    "**🆕 Under-explored concepts** (LLM-identified blind spots):": "**🆕 مفاهيم يرى النموذج أنها قليلة الدراسة:**", "**Frontier seeds (what-if):**": "**أسئلة «ماذا لو»:**",
    "Generations": "الأجيال", "Random seed": "البذرة العشوائية", "Crossover rate": "نسبة التزاوج", "Elite to keep": "عدد الأفضل المحتفظ به", "Mutation rate": "نسبة الطفرات", "Initial pool (top-N ideas)": "المجموعة الأولى (أفضل الأفكار)",
    "🧬 Evolve {} ideas × {} generations": "🧬 طوّر الأفكار ({}) عبر الأجيال ({})", "Crossovers": "التزاوجات", "Mutations": "الطفرات", "➕ Add top survivors to session": "➕ أضف أفضل الباقين",
    "Number of canonical beliefs to attack": "عدد المسلّمات المطلوب نقدها", "🔍 Extract dominant beliefs only": "🔍 استخرج المسلّمات فقط", "🪖 Extract + falsify {} belief(s)": "🪖 استخرج المسلّمات واختبرها ({})", "➕ Add all heretic ideas to session": "➕ أضف كل الأفكار إلى الجلسة",
    "Personas to generate under": "الشخصيات", "Ideas per persona": "أفكار لكل شخصية", "Similarity threshold (diversity filter)": "حد التشابه", "🎭 Generate via {} persona(s)": "🎭 ولّد (الشخصيات: {})", "📊 Per-persona stats": "📊 إحصاءات كل شخصية",
    "Counterfactual literature kinds": "أنواع الأوراق المتخيَّلة", "🔍 Imagine {} entries → generate ideas": "🔍 تخيّل أوراقًا وولّد أفكارًا ({})", "➕ Add all counterfactual ideas to session": "➕ أضف كل الأفكار إلى الجلسة",
    "Source domains": "المجالات المصدر", "🌉 Bridge {} domain(s) → ideas": "🌉 اربط المجالات وولّد أفكارًا ({})", "➕ Add all analogy ideas to session": "➕ أضف كل الأفكار إلى الجلسة",
    "How many failure modes to attack?": "عدد أنماط الفشل", "Reference failure-mode catalog": "قائمة أنماط الفشل", "🛡️ Enumerate {} failure mode(s) → immune ideas": "🛡️ احصر أنماط الفشل وولّد أفكارًا تتفاداها ({})", "➕ Add all immune ideas to session": "➕ أضف كل الأفكار إلى الجلسة",
    "Axis / direction pairs": "المحاور والاتجاهات", "🚀 Push {} axis/regime(s) → ideas": "🚀 ادفع المحاور إلى أقصاها ({})", "➕ Add all extremum ideas to session": "➕ أضف كل الأفكار إلى الجلسة",
    "Answer tones": "نبرة الإجابات", "🔄 Imagine {} answer(s) → derive questions": "🔄 تخيّل الإجابات واستخرج الأسئلة ({})", "➕ Add all inversion ideas to session": "➕ أضف كل الأفكار إلى الجلسة",
    "Null target categories": "أنواع النتائج السلبية", "🅾️ Test {} null target(s) → designs": "🅾️ صمّم اختبارات لنتائج سلبية ({})", "➕ Add all null-result designs to session": "➕ أضف كل التصاميم إلى الجلسة",
    "Cohort dimensions": "أبعاد الفئات", "🤝 Identify {} cohort(s) → cohort-anchored ideas": "🤝 حدّد الفئات وولّد أفكارًا لها ({})", "➕ Add all cohort-anchored ideas to session": "➕ أضف كل الأفكار إلى الجلسة",
    "Primitive kinds": "أنواع اللبنات", "🧩 Spec {} primitive(s) → designs": "🧩 صف اللبنات وولّد تصاميم ({})", "➕ Add all primitive designs to session": "➕ أضف كل التصاميم إلى الجلسة",
    "How many Pareto designs?": "عدد التصاميم", "Stakeholders per design": "الأطراف في كل تصميم", "Roles pool to sample from": "الأدوار المتاحة", "🤹 Generate {} Pareto design(s)": "🤹 ولّد تصاميم متوازنة ({})", "➕ Add all Pareto designs to session": "➕ أضف كل التصاميم إلى الجلسة",
    "Reference corpus source": "مصدر الأعمال السابقة", "Seed entries (one per line: 'Title. Abstract' or just 'Title')": "مدخلات أولية (واحد في كل سطر: العنوان، أو العنوان ثم الملخص)",
    "Generators (each contributes candidates to score)": "طرق التوليد", "Candidates per generator": "أفكار لكل طريقة", "Keep top N (after scoring)": "احتفظ بالأفضل بعد التقييم", "Min novelty floor (0=keep all)": "أدنى جِدّة (0 = الكل)",
    "MAP-Elites cell dedup": "فكرة واحدة لكل خانة", "🛰️ Generate + score against corpus": "🛰️ ولّد وقارن بالأعمال السابقة", "➕ Add all corpus-anchored ideas to session": "➕ أضف كل الأفكار إلى الجلسة",
    "Pick an idea to simulate:": "اختر فكرة للمحاكاة:", "🎬 Run Visual Simulation": "🎬 شغّل المحاكاة", "Click **Run Visual Simulation** to generate the visualizations.": "اضغط **شغّل المحاكاة** لإنشاء الرسوم.",
    "🎥 Animated explainer (Veo) — generate a short MP4 clip": "🎥 شرح متحرك قصير (Veo)", "Animation style": "أسلوب الحركة", "Veo model": "نموذج Veo", "Duration (seconds)": "المدة (بالثواني)", "Aspect ratio": "أبعاد الصورة",
    "🎥 Generate animated explainer (Veo)": "🎥 ولّد الشرح المتحرك", "Prompt being sent": "النص المرسل", "📥 Fetch & save this video": "📥 أحضر الفيديو واحفظه", "💾 Save .mp4 to your computer": "💾 احفظ الفيديو على جهازك",
    "📈 Median Outcome": "📈 النتيجة الوسطى", "✅ Success Rate": "✅ نسبة النجاح", "💰 Est. Cost": "💰 التكلفة التقديرية", "⏱️ Duration": "⏱️ المدة", "🎥 Convert idea to video (narrated pitch)": "🎥 حوّل الفكرة إلى فيديو مع تعليق صوتي",
    "🎨 Video style": "🎨 أسلوب الفيديو", "🎞️ Slides": "🎞️ الشرائح", "⚡ Default Rate": "⚡ السرعة", "🎙️ Voice": "🎙️ الصوت", "📥 Download {} as standalone HTML": "📥 نزّل {} كملف HTML", "📜 View narration script": "📜 نص التعليق",
    "🎚️ What-If Analysis (interactive sliders)": "🎚️ ماذا لو (غيّر القيم بنفسك)", "Data Quality": "جودة البيانات", "Novelty Bet": "المجازفة بالجِدّة", "🌀 Sensitivity Analysis (which factor matters most)": "🌀 أي عامل يؤثر أكثر",
    "⛓️ Risk Waterfall (FMEA → success rate)": "⛓️ أثر المخاطر في نسبة النجاح", "📊 Compare With Other Ideas (overlay 2-5)": "📊 قارن بأفكار أخرى (2 إلى 5)", "Pick up to 5 ideas to overlay": "اختر حتى 5 أفكار",
    "⭐ Pareto Frontier (cost vs quality across all ideas)": "⭐ التكلفة مقابل الجودة لكل الأفكار", "▶️ Execution Replay (CI/CD-style stage progress)": "▶️ عرض مراحل التنفيذ",
    "🌡️ Confidence Cone (uncertainty narrows over time)": "🌡️ كيف يقل عدم اليقين مع الوقت", "💰 Budget Burn-Down (cumulative spend over weeks)": "💰 الإنفاق عبر الأسابيع", "🌐 3D Idea Space (cost × quality × novelty)": "🌐 الأفكار في ثلاثة أبعاد: التكلفة والجودة والجِدّة",
    "🎯 Probe Score Sunburst (10-D radial breakdown)": "🎯 تفصيل درجات التقييم", "🌍 Carbon Footprint (CO₂, energy, equivalents)": "🌍 البصمة الكربونية", "📈 Citation Forecast (5-year projection)": "📈 تقدير الاستشهادات لخمس سنوات",
    "🕸️ Idea Similarity Network (graph of all ideas)": "🕸️ شبكة تشابه الأفكار", "🎯 Success Funnel (P-success at each stage)": "🎯 احتمال النجاح في كل مرحلة", "🎚️ Stage Criticality (which failure hurts most?)": "🎚️ أي مرحلة يضر فشلها أكثر",
    "🌟 Novelty Constellation (where your idea lives in concept space)": "🌟 موقع فكرتك بين المفاهيم", "🧬 Idea DNA (unique fingerprint)": "🧬 بصمة الفكرة", "⏳ Time Machine (recency of method components)": "⏳ حداثة مكونات المنهج",
    "💬 Reviewer Chat (predicted feedback from 3 reviewers)": "💬 آراء متوقعة من ثلاثة محكّمين", "🔮 Idea Tarot (Past · Present · Future)": "🔮 الفكرة بين الماضي والحاضر والمستقبل", "🃏 Idea Card (collectible stat block)": "🃏 بطاقة الفكرة",
    "☀️ Project Weather Forecast (7-week outlook)": "☀️ توقعات المشروع لسبعة أسابيع", "🌌 Twin Universe (parallel paths)": "🌌 مسارات بديلة", "📖 Origin Story (3-paragraph myth)": "📖 قصة الفكرة", "🌫️ Probability Cloud (compute × data → success)": "🌫️ احتمال النجاح حسب الموارد والبيانات",
    "🎬 Movie Trailer (Hollywood pitch deck)": "🎬 عرض ترويجي للفكرة", "🏆 Quest Log (RPG-style next steps)": "🏆 الخطوات التالية", "📅 Conference Match (target venue ranker)": "📅 المؤتمرات المناسبة", "🎨 Idea Mosaic (stained-glass signature art)": "🎨 لوحة الفكرة", "🎤 Acceptance Speech (best-paper preview)": "🎤 كلمة تخيلية لأفضل ورقة",
    "Proxy sample size": "حجم العينة التجريبية", "Seeds": "عدد البذور", "Trust weight": "وزن الثقة", "🔁 Run execution-aware revision": "🔁 نقّح الأفكار بتجربة مصغرة", "📈 Boosted": "📈 ارتفعت", "📉 Demoted": "📉 انخفضت", "➖ Unchanged": "➖ لم تتغير", "💰 Cost": "💰 التكلفة",
    "### Probe vs. Execution Signal": "### التقييم مقابل التجربة", "### Per-idea revision details": "### تفاصيل كل فكرة", "Probe quality": "درجة التقييم", "Execution signal": "إشارة التجربة", "Blended (posterior)": "الدرجة المجمّعة", "**Likely failure modes:**": "**أنماط الفشل المحتملة:**",
    "Target venue": "المجلة أو المؤتمر", "Scoring mode": "طريقة التقييم", "Max ideas": "أقصى عدد للأفكار", "📜 Score {} ideas at {}": "📜 قيّم الأفكار ({}) لـ {}", "✅ Predicted accept": "✅ قبول متوقع", "⚖️ Borderline": "⚖️ على الحد", "❌ Predicted reject": "❌ رفض متوقع",
    "Mean p(accept)": "متوسط احتمال القبول", "LLM-scored": "قيّمها النموذج", "Accept prob": "احتمال القبول", "Confidence": "الثقة", "**What reviewers will likely praise**": "**ما قد يمدحه المحكّمون**", "**What reviewers will likely push back on**": "**ما قد يعترض عليه المحكّمون**",
    "### Multi-venue comparison": "### مقارنة بين جهات النشر", "🔬 Compare top 5 ideas across all venues": "🔬 قارن أفضل 5 أفكار في كل الجهات", "📋 How the score is computed": "📋 كيف تُحسب الدرجة", "### 🧑‍⚖️ Mock review and rebuttal coach": "### 🧑‍⚖️ تحكيم تجريبي وتدريب على الرد",
    "Pick an idea to trace": "اختر فكرة لتتبع مصدرها", "**Strategy distribution across all ideas**": "**توزيع الأساليب على الأفكار**", "📋 Sources used to construct this trace": "📋 المصادر المستخدمة في هذا التتبع", "No sources recorded.": "لا مصادر مسجّلة.",
    "Number of ideas to rate": "عدد الأفكار المطلوب تقييمها", "Randomization seed": "البذرة العشوائية", "▶ Start study": "▶ ابدأ الدراسة", "How much do you trust this idea?": "كم تثق بهذه الفكرة؟", "Save rating": "احفظ التقييم", "### 📊 Study results": "### 📊 نتائج الدراسة",
    "Trust (with provenance)": "الثقة (مع المصدر)", "Trust (without provenance)": "الثقة (بلا مصدر)", "Δ trust": "فرق الثقة", "Δ calibration": "فرق المعايرة", "Raw data": "البيانات الأصلية", "🔄 Restart study": "🔄 أعد الدراسة",
    "Idea Comparison": "مقارنة الأفكار", "Select 2-5 ideas to compare:": "اختر من 2 إلى 5 أفكار:", "**Wins per idea:**": "**مرات الفوز لكل فكرة:**", "**Probe Scores:**": "**درجات التقييم:**", "### Quality Rankings": "### الترتيب حسب الجودة", "### Detailed Comparison": "### مقارنة مفصلة",
    "Idea Mashup Generator": "دمج فكرتين", "Idea A": "الفكرة الأولى", "Idea B": "الفكرة الثانية", "🧬 Generate Mashup": "🧬 ادمج الفكرتين", "📊 Download Visual Abstract": "📊 نزّل الملخص المرئي",
    "Research Trend Predictor": "اتجاهات البحث", "Score": "الدرجة", "Collaborative Workspace": "مساحة عمل مشتركة", "Create New Workspace": "أنشئ مساحة عمل", "Workspace name": "اسم المساحة", "Research topic": "موضوع البحث", "Create": "إنشاء", "Join Workspace": "انضم إلى مساحة", "Invite code": "رمز الدعوة", "Join": "انضمام",
    "### Your Workspaces": "### مساحاتك", "**Shared Ideas:**": "**الأفكار المشتركة:**", "Add idea to workspace": "أضف فكرة إلى المساحة", "Comment": "تعليق", "Share to Workspace": "شارك في المساحة", "**Team Chat:**": "**محادثة الفريق:**", "Message": "رسالة", "Send": "إرسال",
    "Tournament Debate Arena": "مناظرات الأفكار", "Match {}: {} vs {} — Winner: {}": "المباراة {}: {} ضد {}، والفائز: {}", "**Debate Exchanges:**": "**مجريات المناظرة:**", "**Judge Verdict:**": "**حكم المحكّم:**", "Score A": "درجة الأولى", "Score B": "درجة الثانية", "Synthesize Consensus": "اجمع نقاط الاتفاق", "Refine Losing Ideas (Gen 1)": "حسّن الأفكار الخاسرة",
    "Paper Generator": "كتابة مسودة ورقة", "Generate a full academic paper draft from any idea.": "ولّد مسودة ورقة أكاديمية من أي فكرة.", "Select an idea to generate a paper:": "اختر فكرة:", "### Batch Generation": "### عدة أوراق معًا", "Generate papers for top N ideas:": "عدد أفضل الأفكار:", "Batch Generate Top {} Papers": "ولّد مسودات لأفضل الأفكار ({})", "Generate Paper Draft": "ولّد المسودة", "Download Paper (.md)": "نزّل المسودة (Markdown)", "### Saved Papers": "### المسودات المحفوظة", "Download": "تنزيل",
    "Smart Topic Recommender": "مواضيع مقترحة", "Get Recommendations": "اقترح مواضيع", "Use this topic": "استخدم هذا الموضوع", "Cross-Domain Synthesis": "الجمع بين مجالات", "Select 2-3 saved runs to cross-pollinate:": "اختر نتيجتين أو ثلاثًا من المحفوظ:", "Run Cross-Domain Synthesis": "اجمع بين المجالات", "### Hybrid Ideas": "### أفكار هجينة", "### Cross-Domain Challenges": "### اعتراضات بين المجالات", "**Challenge:**": "**الاعتراض:**", "**Defense:**": "**الدفاع:**",
    "Pipeline Run History": "سجل النتائج", "Compare quality across runs and track improvement over time.": "قارن الجودة بين النتائج وتابع التحسن.", "### Compare Past Runs": "### قارن نتائج سابقة", "Select 2 runs to compare:": "اختر نتيجتين:",
    "Research Proposal Export": "مقترح بحثي", "Select idea for proposal": "اختر فكرة للمقترح", "Generate Proposal": "أنشئ المقترح", "Download Markdown": "نزّل Markdown", "Download DOCX": "نزّل Word", "### 🏛️ Grant proposal for a funder": "### 🏛️ مقترح تمويل لجهة مانحة", "Funder": "الجهة المانحة", "Years": "السنوات", "Total budget ($, 0 = leave blank)": "الميزانية بالدولار (0 = اتركها فارغة)", "Your institution's overhead rate (%, 0 = leave blank)": "نسبة المصاريف الإدارية لمؤسستك (٪، 0 = اتركها فارغة)",
    "Polish the wording with the AI model (1 call)": "حسّن الصياغة بالنموذج (طلب واحد)", "Draft grant proposal": "اكتب مسودة التمويل", "Preview": "معاينة", "📥 Markdown": "📥 Markdown", "📥 Word (.docx)": "📥 Word",
    "Idea Evolution Tree": "شجرة تطور الأفكار", "Root Ideas": "الأفكار الأصلية", "**Idea Lineage:**": "**نسب الأفكار:**", "Community Trending Feed": "الأكثر تداولًا في المجتمع", "Progress Log": "سجل التشغيل", "Pipeline progress log": "سجل التشغيل",
}

MIXED_NOTE = "بعض الشروح والأدوات المتقدمة ما زالت بالإنجليزية، وتبقى الأفكار باللغة التي كتبها بها النموذج."


def ws(text: str, lang: str = "en", *args: Any) -> str:
    """`text` in the viewer's language; `args` fill its {} places."""
    s = AR.get(text, text) if lang == "ar" else text
    return s.format(*args) if args else s


def tab_label(name: str, lang: str = "en") -> str:
    return TABS.get(name, name) if lang == "ar" else name
