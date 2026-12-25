"""Round nine: plain words on the cards and Arabic on the idea details
(docs/idea-engine/round9.md)."""
from __future__ import annotations

from pathlib import Path

import i18n
import novelty_swarm as ns
import novelty_swarm_ui as ui
from benchmarks import persona_run


def test_agent_descriptions_avoid_the_jargon_list():
    for s in ns.SKILLS.values():
        assert not persona_run.jargon_hits(f"Produced by the {s.label} agent, which {s.operator}."), s.id


def test_combined_ideas_say_so_in_plain_words():
    c = ns.SwarmCandidate(idea={"title": "x"}, skill=ns.CROSSOVER_SKILL_ID, parents=["A", "B"])
    why = ns._why_novel(c, None, None)
    assert why.startswith("Combined from two top ideas") and not persona_run.jargon_hits(why)


def test_new_strings_have_both_languages():
    for k in ("how_made", "near_real", "found_by", "more_ways_body", "c_rigor", "c_feasibility_risk",
              "review_title", "better_q", "searches_line"):
        assert i18n.STRINGS[k]["en"] and i18n.STRINGS[k]["ar"], k
    assert "{n}" in i18n.STRINGS["near_real"]["ar"]


def test_axis_labels_follow_the_language():
    class S:
        session_state = {i18n.LANG_KEY: "ar"}
    assert ui._axis_label(S, "rigor") == "المتانة"
    S.session_state = {}
    assert ui._axis_label(S, "rigor") == "how solid"
    assert ui._axis_label(S, "made_up_axis") == "made_up_axis"


def test_search_summary_in_arabic():
    d = {"lit_searches": [{"via": "live"}, {"via": "cache"}]}
    assert ui.lit_searches_summary(d).startswith("Agents ran 2 literature search(es)")
    assert "أجرى الوكلاء عمليتَي بحث" in ui.lit_searches_summary(d, "ar")


def test_english_lines_counter():
    assert persona_run.english_lines("Found by searching the papers for this idea.\nلماذا هي جديدة") == [
        "Found by searching the papers for this idea."]
    assert persona_run.english_lines("Short line\nأقرب بحث: Some English Paper Title Here") == []


def test_idea_details_in_arabic():
    import novelty_swarm
    from streamlit.testing.v1 import AppTest
    app = str(Path(__file__).resolve().parent / "_swarm_app.py")
    orig = novelty_swarm._resolve_client
    novelty_swarm._resolve_client = lambda c: None if c is novelty_swarm._AUTOLOAD else c
    try:
        at = AppTest.from_file(app, default_timeout=300)
        at.session_state[i18n.LANG_KEY] = "ar"
        at.run()
        at.radio(key="_swarm_preset").set_value("quick")
        at.button(key="_swarm_run").click()
        at.run()
    finally:
        novelty_swarm._resolve_client = orig
    assert not at.exception, [e.value for e in at.exception]
    text = " ".join(str(m.value) for m in at.markdown)
    assert "كيف صُنعت هذه الفكرة" in text and "How this idea was made" not in text
    assert "الإجمالي" in text
    assert any(str(w.label) == "ما الذي يجب تحسينه؟ (اختياري)" for w in at.text_input)
