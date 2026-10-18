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
            "</style>")
