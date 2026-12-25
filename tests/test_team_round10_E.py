"""Round 10, from gap to supervisor: the proposal, saved gap searches, the
downloads, real citations, the Word file, the title draft and the MCP tool.
No test touches the network or a real model."""
import io
import json

import docx
import pytest
from docx.oxml.ns import qn

import db
import engagement
import export
import gap_flow
import gap_flow_ui as ui
import gap_mining
import gap_report as gr
import growth
import mcp_server

CLOSE = {"title": "A close study & more", "year": 2024, "doi": "10.1/close", "authors": ["Ana Silva"], "via": "live"}
IDEA = {"title": "Mindfulness for nurses", "motivation": "M", "method": "Interviews", "hypothesis": "H",
        "expected_outcome": "E", "quality_score": 0.6}


def _res(topic="nurse burnout"):
    return {"topic": topic, "papers": [{"title": "Source one", "authors": ["B One", "C Two", "D Three"], "venue": "J Nurs"}],
            "gaps": [
                {"kind": "stated", "statement": "Little is known about night shifts.", "status": "open",
                 "sources": [{"title": "Source one", "year": 2023, "doi": "10.1/one", "section": "Limitations section",
                              "section_kind": "limitations"}],
                 "later_work": {"title": "A later paper", "year": 2025, "url": "https://x.org/later"},
                 "judge": {"grade": 3, "why": "It names a group."}},
                {"kind": "stated", "statement": "More research is needed.", "fold": True,
                 "sources": [{"title": "Source two", "url": "https://x.org/two"}]}],
            "titles": [{"title": "Night shifts and burnout in rural clinics", "gap_index": 0, "label": "adjacent",
                        "closest": CLOSE}], "title_source": "model"}


def _doc(data):
    return docx.Document(io.BytesIO(data))


# ── 1. the proposal ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("label,words", [
    ("known", "already does this"), ("adjacent", "Close work exists"), ("new", "not proof that nobody"),
    ("unchecked", "has not been checked"), (None, "has not been checked")])
def test_the_proposal_says_what_the_check_found(label, words):
    idea = dict(IDEA, novelty_check={"label": label, "closest": [CLOSE]}) if label else IDEA
    text = growth.generate_proposal_markdown(idea)
    assert words in text and "not been previously explored" not in text and "critical gap" not in text
    assert ("A close study" in text) == bool(label)


def test_the_proposal_invents_no_money_or_hardware():
    text = growth.generate_proposal_markdown(IDEA)
    assert "$" not in text and "GPU" not in text and "A100" not in text and "Weeks" not in text
    assert "| **Total** | [To fill in] |" in text


def test_the_word_proposal_has_tables_bold_and_real_references():
    idea = dict(IDEA, novelty_check={"label": "adjacent", "closest": [CLOSE]})
    papers = [{"title": "Real paper", "year": 2022, "authors": ["A B"]}, {"title": "Other", "authors": "C D"},
              {"title": "Third", "authors": [{"name": "E F"}], "year": 0, "id": "a" * 40}]
    d = _doc(growth.export_proposal_docx(idea, papers, "nursing"))
    text = "\n".join(p.text for p in d.paragraphs)
    assert len(d.tables) == 2 and d.tables[1].cell(0, 1).text == "Cost"
    assert "**" not in text and "| " not in text
    assert any(r.bold and r.text == "Hypothesis:" for p in d.paragraphs for r in p.runs)
    for s in ("A B (2022). Real paper.", "C D. Other.", "Ana Silva (2024)", "10.1/close"):
        assert s in text or s in "".join(t.text or "" for t in d.element.iter(qn("w:t")))
    assert "(0)" not in text


def test_an_offline_neighbour_is_not_evidence():
    idea = dict(IDEA, novelty_check={"label": "known", "closest": [dict(CLOSE, via="offline_index")]})
    assert "has not been checked" in growth.generate_proposal_markdown(idea)


# ── 2. saved gap searches ────────────────────────────────────────────────────

class _St:
    def __init__(self, uid=None):
        self.session_state = {"user_id": uid} if uid else {}


@pytest.fixture
def uid():
    import uuid
    return db.register_user("e" + uuid.uuid4().hex[:10], "Passw0rd!x")


def test_a_gap_search_is_saved_once_and_uses_no_quota(uid):
    before = db.get_user_subscription(uid)["runs_this_month"]
    a = ui.save_run(_St(uid), _res())
    assert a and ui.save_run(_St(uid), dict(_res(), from_cache=True)) == a
    changed = _res()
    changed["gaps"][0]["statement"] = "Another gap is open."
    assert ui.save_run(_St(uid), changed) not in (None, a)
    rows = db.get_user_results(uid)
    assert len(rows) == 2 and all(r["ideas_count"] == 0 and gap_flow.is_gap_run(r) for r in rows)
    assert db.get_user_subscription(uid)["runs_this_month"] == before


def test_nothing_is_saved_for_a_visitor_or_an_empty_answer(uid):
    assert ui.save_run(_St(), _res()) is None
    assert ui.save_run(_St(uid), dict(_res(), gaps=[])) is None
    assert ui.save_run(_St(uid), dict(_res(), degraded=True)) is None
    assert db.get_user_results(uid) == []


def test_a_loaded_gap_search_is_what_the_panel_shows(uid):
    rid = ui.save_run(_St(uid), _res("nurse  burnout"))
    saved = db.load_result(rid, uid)
    assert saved["mode"] == "gap_finder" and saved["ideas"] == [] and saved["saved_on"]
    ss = {ui._OVERRIDE: ("x", "y")}
    assert ui.open_saved(ss, saved) == "nurse burnout"
    assert ss[ui._STATE]["topic"] == "nurse burnout" and ss[ui._STATE]["gaps"] == saved["gaps"]
    assert ui._OVERRIDE not in ss


def test_lists_and_counts_cope_with_a_run_without_ideas(uid):
    import analytics
    import idea_evolution
    for i in range(6):
        ui.save_run(_St(uid), _res(f"topic {i}"))
    assert analytics.compute_analytics(uid)["total_runs"] == 0
    assert idea_evolution.compute_quality_trajectory(uid)["dates"] == []
    assert growth.get_challenge_progress(uid)["progress"] == 0
    db.save_result(uid, "real run", 0.4, 1, {"ideas": [dict(IDEA, quality_score=0.9)]})
    with db._lock:                                       # older than the six gap searches
        conn = db._get_conn()
        conn.execute("UPDATE results SET created_at = '2020-01-01' WHERE user_id = ? AND topic = 'real run'", (uid,))
        conn.commit()
        conn.close()
    assert engagement.generate_daily_pick(uid)["title"] == IDEA["title"]
    assert analytics.compute_analytics(uid)["total_runs"] == 1


# ── 3 and 4. downloads and citations ─────────────────────────────────────────

@pytest.mark.parametrize("lang", ["en", "ar"])
def test_the_download_has_titles_and_links(lang):
    text = ui.result_markdown(_res(), lang)
    for s in ("Night shifts and burnout in rural clinics", "https://doi.org/10.1/close", "https://x.org/later",
              "It names a group.", ui._tx(lang, "md_ai"), ui.LABEL_TEXT[lang]["adjacent"]):
        assert s in text
    assert "https://doi.org/10.1/close" in ui.result_text(_res())


def test_sources_keep_their_authors():
    p = {"title": "T", "authors": ["A B"], "type": "article"}
    assert gap_mining._citation(p)["authors"] == ["A B"] and gap_flow._cite(p)["authors"] == ["A B"]
    assert "authors" not in gap_flow._cite({"title": "T", "authors": []})


def test_bibtex_holds_only_what_the_record_says():
    bib = gr.bibtex(gr.papers_behind(_res()), "t")
    assert bib.count("\n@") == 4
    assert "author = {B One and C Two and D Three and others}" in bib          # from the papers read, list cut at 3
    assert "author = {Ana Silva}" in bib and "A close study \\& more" in bib
    two = bib[bib.index("{Source two}"):].split("\n}")[0]
    assert "author" not in two and "year" not in two and "IdeaGraph AI" not in bib
    keys = [ln.split("{")[1] for ln in bib.splitlines() if ln.startswith("@")]
    assert len(set(keys)) == 4


def test_hostile_or_odd_records_do_not_break_the_citation_files():
    p = {"title": "X } @article{evil, \\input{a}\nTY  - JOUR", "authors": "World Health Organization", "doi": "10.1/a}b",
         "url": "javascript:alert(1)", "year": "n.d."}
    bib, r = gr.bibtex([p, None, {"title": ""}]), gr.ris([p])
    body = bib[bib.index("@"):]
    assert body.count("{") == body.count("}") and "javascript" not in bib + r and "doi =" not in bib
    assert "{World Health Organization}" in bib
    assert [ln[:2] for ln in r.split("\r\n") if ln] == ["TY", "TI", "AU", "ER"]


def test_the_ideas_are_never_exported_as_references():
    assert "@" not in export.export_ideas_bibtex([IDEA], "t")
    out = export.export_ideas_bibtex([dict(IDEA, novelty_check={"label": "adjacent", "closest": [CLOSE]})], "t")
    assert "A close study" in out and "IdeaGraph AI" not in out and IDEA["title"] not in out


# ── 5 and 6. the Word file and the draft ─────────────────────────────────────

def test_the_word_file_has_quotes_links_titles_and_references():
    d = _doc(gr.report_docx(_res(), "en"))
    text = "".join(t.text or "" for t in d.element.iter(qn("w:t")))
    links = [r.target_ref for r in d.part.rels.values() if r.is_external]
    for s in ("Little is known about night shifts.", "Night shifts and burnout in rural clinics", "References",
              "B One, C Two, D Three et al. (2023). Source one. J Nurs."):
        assert s in text
    assert {"https://doi.org/10.1/one", "https://x.org/later", "https://doi.org/10.1/close"} <= set(links)


def test_arabic_headings_run_right_to_left_and_quotes_do_not():
    d = _doc(gr.report_docx(_res(), "ar"))
    assert d.sections[0]._sectPr.find(qn("w:bidi")) is not None
    for p in d.paragraphs:
        bidi = p._p.pPr is not None and p._p.pPr.find(qn("w:bidi")) is not None
        if p.style.name == "Heading 1":
            assert bidi and all(r.font.rtl for r in p.runs)
        if p.style.name == "Intense Quote":
            assert not bidi


@pytest.mark.parametrize("lang", ["en", "ar"])
def test_the_draft_leaves_method_and_hypothesis_blank(lang):
    res = _res()
    text = gr.blocks_markdown(gr.draft_blocks(res, res["titles"][0], lang))
    assert res["titles"][0]["title"] in text and "Little is known about night shifts." in text
    assert "10.1/one" in text and "10.1/close" in text
    for k in ("b_question", "b_design", "b_population", "b_cost"):
        assert f"**[{gr.tx(lang, 'blank', what=gr.tx(lang, k))}]**" in text


def test_the_draft_on_screen_escapes_paper_text():
    res = _res()
    res["gaps"][0]["sources"][0]["title"] = "<b>x</b> [y](http://evil)"
    shown = gr.blocks_markdown(gr.draft_blocks(res, res["titles"][0]), ui.md, top=4)
    assert "<b>" not in shown and "](http://evil)" not in shown


@pytest.mark.parametrize("table", [gr.TEXT, ui.TEXT])
def test_every_new_text_is_in_both_languages(table):
    skip = set(table["en"]) - set(table["ar"])
    assert not skip & (set(gr.TEXT["en"]) | {"use_title", "word", "bib", "ris", "take", "loaded", "saved_note", "again"})


# ── 7. MCP ───────────────────────────────────────────────────────────────────

def test_the_mcp_tool_answers_with_the_apps_gaps_and_the_promised_kinds(monkeypatch):
    base = {"title": "RAG in clinics", "via": "live", "authors": ["A B"]}
    papers = [dict(base, year=2023, abstract="We show that retrieval augmentation reduces hallucination in clinical answers."),
              dict(base, title="RAG again", year=2024,
                   abstract="Our results show retrieval augmentation does not reduce hallucination in clinical answers.")]
    seen = {}

    def fake(topic, **kw):
        seen.update(kw)
        return dict(_res(topic), papers=papers, notes=[], reason="", degraded=False, extractor="heuristic")
    monkeypatch.setattr(gap_flow, "find_gaps_and_titles", fake)
    out = mcp_server.tool_find_gaps({"topic": "rag"})
    assert {"topic", "gaps", "papers_read", "extractor", "notes"} <= set(out) and out["papers_read"] == 2
    assert [g["kind"] for g in out["gaps"]] == ["stated", "contradiction", "stated"]
    first = out["gaps"][0]
    assert {"kind", "statement", "question", "score", "sources", "caveat"} <= set(first)
    assert first["status"] == "open" and first["later_work"]["title"] == "A later paper"
    assert first["titles"][0]["novelty_label"] == "Adjacent" and out["gaps"][2]["less_certain"]
    assert seen["max_gaps"] == 5
    assert len(mcp_server.tool_find_gaps({"topic": "rag", "max_gaps": 1})["gaps"]) == 1
    json.dumps(out)
