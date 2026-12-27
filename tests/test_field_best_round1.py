"""Field-best round 1: honest quotes, the trial's hidden options, sharper
title prompts, Arabic titles, and gaps that miss a whole side of the topic."""
from __future__ import annotations

import json

import gap_flow
import gap_flow_ui as ui
import gap_rank
import gap_report
import open_tabs
import ui_flags

TOPIC = "microplastics in freshwater fish"


def _stated(text, title="Microplastics in freshwater fish of Brazil"):
    return {"kind": "stated", "statement": text, "status": "open", "caveat": "",
            "sources": [{"title": title, "year": 2025, "doi": "10.1/x"}]}


def _cell():
    return {"kind": "empty_cell", "statement": "Reinforcement learning is reported for software engineering but "
            "not for scientific literature in these papers.", "sources": [{"title": "A paper", "year": 2024}]}


def test_app_written_gaps_go_behind_author_quotes():
    good = _stated("The effect of microplastics on gill function in freshwater fish such as carp remains unknown.")
    out = gap_flow.rank_and_fold([_cell(), good], TOPIC, 5)
    assert out[0]["kind"] == "stated" and out[0]["verbatim"] is True and not out[0]["fold"]
    cell = next(g for g in out if g["kind"] == "empty_cell")
    assert cell["fold"] is True and cell["verbatim"] is False


def test_app_written_gaps_alone_are_shown_but_never_quoted():
    out = gap_flow.rank_and_fold([_cell()], TOPIC, 5)
    assert len(out) == 1 and not out[0]["fold"]
    card = ui.gap_markdown(out[0], 1)
    assert "“" not in card and "Not a quote" in card and "Stated in" not in card and "Based on" in card
    assert "Stated by" not in ui.gap_tags(out[0])
    md = gap_report.blocks_markdown(gap_report.report_blocks({"topic": TOPIC, "gaps": out, "titles": [], "papers": []}))
    assert "> " not in md.split("References")[0] and "not a quote" in md


def test_author_quote_keeps_quote_marks():
    g = dict(_stated("Little is known about microplastic uptake in freshwater fish larvae."), verbatim=True)
    assert "**“Little is known" in ui.gap_markdown(g, 1)


def test_gap_missing_a_whole_side_of_the_topic_is_folded():
    assert gap_rank.missing_side(TOPIC, "Microplastic exposure and human toxicology remain unclear.") == "freshwater fish"
    assert gap_rank.missing_side(TOPIC, "Uptake of microplastics by fish gills remains unclear.") is None
    off = _stated("The toxicology of microplastics in humans remains poorly understood.",
                  title="Microplastics and human health: a review")
    on = _stated("The effect of microplastics on gill function in freshwater fish such as carp remains unknown.")
    out = gap_flow.rank_and_fold([off, on], TOPIC, 5)
    assert out[0]["statement"] == on["statement"]
    assert next(g for g in out if g["statement"] == off["statement"])["fold"] is True


def test_title_prompt_asks_for_problem_method_data_and_variety():
    sysp = gap_flow._TITLE_SYSTEM
    assert "the problem" in sysp and "the method" in sysp and "data or setting" in sysp
    assert "differ in approach" in sysp and "combine X with Y" in sysp
    p = gap_flow._title_prompt({"statement": "s", "sources": []}, TOPIC, 2, "Arabic")
    assert "in Arabic" in p and '"translated"' in p


class _Client:
    is_configured = True

    def call(self, **kw):
        class R:
            success = True
            text = json.dumps({"titles": ["Gill uptake of microplastics in Nile tilapia from Lake Victoria: a field survey",
                                          "Microplastic load in carp from urban rivers measured by FTIR spectroscopy"],
                               "translated": ["امتصاص الخياشيم", "حمولة الأسماك"]})
        return R()


def test_translated_titles_pair_english_with_arabic():
    pairs = gap_flow.model_titles_translated({"statement": "s", "sources": []}, TOPIC, _Client(), 2, "Arabic")
    assert pairs[0][0].startswith("Gill uptake") and pairs[0][1] == "امتصاص الخياشيم"
    line = ui.title_markdown({"title": pairs[0][0], "title_ar": pairs[0][1], "label": "new"}, "ar")
    assert line.index("امتصاص") < line.index("Gill uptake")


def test_hidden_options_come_back_with_show_all(monkeypatch):
    names = ["Scientist", "Analytics", "Ideas", "💬 Chat", "Proposal", "Mashup"]
    assert ui_flags.hidden(names, ui_flags.KEPT_RESULT_TABS) == {"Analytics", "Mashup"}
    monkeypatch.setenv("IDEAGRAPH_SHOW_ALL", "1")
    assert ui_flags.hidden(names, ui_flags.KEPT_RESULT_TABS) == set()


def test_a_hidden_tab_is_never_entered():
    assert list(open_tabs.open_tab(open_tabs.HiddenTab())) == []


def test_report_a_bug_points_to_this_app():
    src = open("app.py", encoding="utf-8").read()
    assert "anthropics/claude-code/issues" not in src and "shamona2018-lab/IdeaGraph/issues" in src


def test_round2_title_prompt_asks_for_an_unobvious_angle_and_no_invented_data():
    import gap_flow
    s = gap_flow._TITLE_SYSTEM
    assert "most obvious next step" in s and "Never invent dataset names" in s


def test_round2_off_topic_check_ignores_the_abstract_opening():
    import inspect
    import gap_flow
    import gap_rank
    src = inspect.getsource(gap_flow)
    assert 'missing_side(topic, f"{sent} {title}")' in src
    topic = "teacher feedback and student motivation in secondary school"
    gap = ("Future research should explore the impacts of these strategies on vocabulary learning. "
           "AI-assisted instructional strategies employed by English teachers in public secondary schools")
    assert gap_rank.missing_side(topic, gap)


def test_jais_gets_low_reasoning_instead_of_enable_thinking():
    from claude_provider import local_request_fields
    assert local_request_fields("local", True, 400, "jais") == {
        "reasoning_effort": "low", "chat_template_kwargs": {"reasoning_effort": "low"}}
    assert local_request_fields("local", True, 400, "qwen")["chat_template_kwargs"] == {"enable_thinking": False}


def test_mixed_models_are_off_by_default_and_judge_drafts_when_listed(monkeypatch):
    import json as _j
    import gap_flow

    class R:
        def __init__(s, t): s.success, s.text = True, t

    class C:
        is_configured = True
        def __init__(s, titles): s.titles, s.users = titles, []
        def call(s, system="", user="", **kw):
            s.users.append((system, user))
            return R(_j.dumps({"titles": s.titles}))

    gap = {"statement": "Future work should test X in Y.", "sources": []}
    main = C(["Testing X in Y with survey data from Cairo"])
    monkeypatch.delenv("IDEAGRAPH_DRAFT_MODELS", raising=False)
    assert gap_flow.model_titles(gap, "X and Y", main, 1) == ["Testing X in Y with survey data from Cairo"]
    assert "Draft titles" not in main.users[-1][1]
    drafter = C(["Draft one about X in Y using census data", "Draft two about X in Y via a field trial"])
    monkeypatch.setattr(gap_flow, "draft_clients", lambda: [drafter])
    gap_flow.model_titles(gap, "X and Y", main, 1)
    assert "Draft one about X" in main.users[-1][1] and "judge" in main.users[-1][0]


def test_titles_naming_unsupported_standard_codes_are_dropped():
    import gap_flow
    gap = {"statement": "Test lead sequestration under accelerated stability protocols such as ISO 9001-like damp heat.",
           "sources": [{"title": "Encapsulation and stability testing", "abstract_head": "IEC 61215 damp heat test"}]}
    assert gap_flow.unsupported_standard("Model degradation under ISO 14812 aging data", gap)
    assert not gap_flow.unsupported_standard("Damp heat tests per IEC 61215 on encapsulated cells", gap)
    assert not gap_flow.unsupported_standard("Outdoor tests of encapsulated cells in Riyadh", gap)
