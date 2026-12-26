"""Protocol Studio: sample sizes match published calculators, references are
never marked verified without a record, and the screen works end to end."""
from pathlib import Path

import pytest

import protocol_studio as ps

Q = ("What is the effect of a peer-led hand-washing programme on diarrhoea among children in primary "
     "schools in Idlib?")


# ── sample size: reference values from G*Power 3.1 / textbook tables ─────────

def test_one_proportion_classic_385():
    assert ps.n_one_proportion(0.5, 0.05)["n_total"] == 385


def test_finite_population_correction_shrinks_n():
    assert ps.n_one_proportion(0.5, 0.05, population=1000)["n_total"] == 278


def test_two_proportions_matches_gpower():
    # G*Power z-test, two independent proportions 0.5 vs 0.6, α .05, power .8: 388 per group
    assert ps.n_two_proportions(0.5, 0.6)["n_by_group"] == [388, 388]


def test_two_means_matches_t_test():
    # d = 0.5, α .05 two-sided, power .8: 64 per group (G*Power t-test)
    assert ps.n_two_means(5, 10)["n_by_group"] == [64, 64]
    # d = 0.8: 26 per group
    assert ps.n_two_means(8, 10)["n_by_group"] == [26, 26]


def test_paired_means_matches_t_test():
    assert ps.n_paired_means(0.5, 1)["n_total"] == 34


def test_power_90_needs_more():
    assert ps.n_two_means(5, 10, power=0.9)["n_by_group"][0] > 64


def test_cluster_design_effect_and_whole_clusters():
    r = ps.apply_cluster(ps.n_two_means(5, 10), 20, 0.05)
    assert r["design_effect"] == 1.95
    assert r["clusters_by_group"] == [7, 7]
    assert r["n_by_group"] == [140, 140]


def test_attrition_inflates():
    r = ps.apply_attrition(ps.n_one_proportion(0.5, 0.05), 0.1)
    assert r["n_recruit"] == 428 and r["n_total"] == 385


def test_mcnemar_runs_and_is_reasonable():
    r = ps.n_paired_proportions(0.3, 0.5)
    assert 50 < r["n_total"] < 200


@pytest.mark.parametrize("design", list(ps.DESIGNS))
@pytest.mark.parametrize("otype", ps.OUTCOME_TYPES)
def test_every_design_computes_with_inputs_shown(design, otype):
    r = ps.sample_size(design, otype, {"p1": 0.3, "p2": 0.2, "delta": 5, "sd": 10, "margin": 0.05 if otype == "binary" else 2,
                                       "attrition": 0.1})
    assert r["n_total"] > 0 and r["n_recruit"] >= r["n_total"]
    assert r["formula"] and r["source"] and r["inputs"] and r["steps"]


@pytest.mark.parametrize("bad", [
    lambda: ps.n_two_proportions(0.3, 0.3),
    lambda: ps.n_two_means(0, 10),
    lambda: ps.n_two_means(5, 0),
    lambda: ps.n_one_proportion(1.2, 0.05),
    lambda: ps.apply_cluster(ps.n_two_means(5, 10), 10, 1.5),
])
def test_bad_inputs_raise_value_error(bad):
    with pytest.raises(ValueError):
        bad()


# ── framing and design ───────────────────────────────────────────────────────

def test_frame_effect_question():
    f = ps.frame_question(Q)
    assert f["population"] == "children"
    assert f["setting"] == "primary schools in Idlib"
    assert f["exposure"] == "a peer-led hand-washing programme"
    assert f["outcome"] == "diarrhoea"
    assert f["comparator"].startswith("usual practice")


def test_frame_prevalence_and_association():
    f = ps.frame_question("What is the prevalence of burnout among nurses in public hospitals?")
    assert (f["outcome"], f["population"], f["setting"]) == ("burnout", "nurses", "public hospitals")
    f = ps.frame_question("Association between screen time and sleep quality in university students")
    assert f["exposure"] == "screen time" and f["outcome"] == "sleep quality"
    assert f["comparator"].startswith("low or no")


@pytest.mark.parametrize("q,design", [
    (Q, "cluster_rct"),
    ("Does a mobile reminder app improve adherence to insulin among adults with diabetes?", "rct"),
    ("What is the prevalence of anaemia among pregnant women?", "cross_sectional"),
    ("Is smoking a risk factor for developing tuberculosis over time?", "cohort"),
    ("Knowledge scores before and after a CPR workshop", "pre_post"),
    ("ما مدى انتشار الاحتراق الوظيفي بين الممرضين؟", "cross_sectional"),
    ("ما أثر برنامج تدريب على الإسهال لدى أطفال المدارس؟", "cluster_rct"),
])
def test_design_suggestion(q, design):
    assert ps.suggest_design(q)["design"] == design


def test_outcome_type_guess():
    assert ps.suggest_outcome_type("effect on blood pressure") == "continuous"
    assert ps.suggest_outcome_type("prevalence of anaemia") == "binary"


# ── references ───────────────────────────────────────────────────────────────

def _rec(doi, title, retracted=False):
    return {"doi": f"https://doi.org/{doi}", "display_name": title, "publication_year": 2020,
            "is_retracted": retracted, "authorships": [{"author": {"display_name": "A. Author"}}],
            "primary_location": {"source": {"display_name": "J"}}}


def test_find_dois_in_messy_text():
    t = "see https://doi.org/10.1016/S0140-6736(20)30183-5. and doi:10.1186/s12889-019-7.1, also 10.1016/S0140-6736(20)30183-5"
    assert ps.find_dois(t) == ["10.1016/s0140-6736(20)30183-5", "10.1186/s12889-019-7.1"]


def test_verify_statuses():
    fetch = lambda dois: [_rec("10.1/a", "Hand washing in schools"), _rec("10.1/b", "Retracted thing", True),
                          _rec("10.1/c", "Malaria vaccines in adults")]
    rows = ps.verify_references(["10.1/a", "10.1/b", "10.1/c", "10.1/zzz"],
                                claimed_titles={"10.1/c": "Hand washing in schools"}, fetch=fetch)
    assert [r["status"] for r in rows] == ["verified", "retracted", "title_mismatch", "not_found"]


def test_site_down_is_unchecked_never_verified():
    rows = ps.verify_references(["10.1/a"], fetch=lambda d: None)
    assert rows[0]["status"] == "unchecked"


def test_closest_for_drops_retracted_and_marks_verified():
    def search(q, limit=10):
        return [{"title": "Good paper", "doi": "10.1/a", "year": 2021},
                {"title": "Bad paper", "doi": "10.1/b", "year": 2019},
                {"title": "Repository item", "doi": "", "url": "https://x.org/1", "year": 2022}]
    fetch = lambda dois: [_rec("10.1/a", "Good paper"), _rec("10.1/b", "Bad paper", True)]
    out = ps.closest_for(Q, ps.frame_question(Q), search=search, fetch=fetch)
    assert [p["title"] for p in out] == ["Good paper", "Repository item"]
    assert out[0]["status"] == "verified" and out[1]["status"] == "found"


def test_search_queries_use_key_terms():
    qs = ps.search_queries(Q, ps.frame_question(Q))
    assert qs[0] == "peer-led hand-washing diarrhoea children"
    assert all("the" not in q.split() for q in qs)


def test_only_known_citations_survive():
    assert ps.keep_only_known_citations("A [1]. B [4]. C [2, 7].", 3) == "A [1]. B . C [2]."


# ── readiness and export ─────────────────────────────────────────────────────

def _full_proto():
    refs = [{"doi": f"10.1/{i}", "title": f"Paper {i}", "year": 2020, "authors": ["X"], "status": "verified"}
            for i in range(3)]
    return {"question": Q, "frame": ps.frame_question(Q), "design": "cluster_rct", "outcome_type": "binary",
            "outcome_tool": "Caregiver-reported diarrhoea (WHO definition)",
            "sample_size": ps.sample_size("cluster_rct", "binary", {"p1": 0.3, "p2": 0.2, "attrition": 0.1}),
            "effect_basis": "Baseline 30% from Paper 0", "sampling": "Cluster sampling: all public primary schools",
            "confounders": ["age", "sex", "water source"], "references": refs, "ethics_ok": True}


def test_readiness_full_and_empty():
    assert ps.readiness(_full_proto())["score"] == 12
    empty = ps.readiness({"question": "x"})
    assert empty["score"] <= 2 and all(i["fix"] for i in empty["items"])


def test_bad_reference_blocks_readiness():
    p = _full_proto()
    p["references"].append({"doi": "10.1/x", "title": "", "status": "not_found"})
    items = {i["key"]: i["ok"] for i in ps.readiness(p)["items"]}
    assert items["refs"] is False


@pytest.mark.parametrize("lang", ["en", "ar"])
def test_markdown_and_word_export(lang):
    p = _full_proto()
    md = ps.to_markdown(p, lang)
    assert str(p["sample_size"]["n_recruit"]) in md
    assert "https://doi.org/10.1/0" in md
    assert ps.HEAD["refs"][lang] in md
    data = ps.to_docx(p, lang)
    assert data[:2] == b"PK" and len(data) > 5000
    if lang == "ar":
        import io
        import zipfile
        xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode("utf-8")
        assert "w:bidi" in xml


# ── MCP tools ────────────────────────────────────────────────────────────────

def test_mcp_sample_size_tool():
    import mcp_server
    out = mcp_server.call_tool("sample_size", {"design": "rct", "outcome_type": "continuous", "delta": 5, "sd": 10})
    text = str(out)
    assert "64" in text


# ── the screen ───────────────────────────────────────────────────────────────

APP = str(Path(__file__).resolve().parent / "_protocol_app.py")


def _at(lang="en"):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["lang"] = lang
    return at.run()


def test_screen_example_fills_frame_and_computes_n():
    at = _at()
    assert not at.exception
    at.button(key="ps_ex_1").click().run()
    assert not at.exception
    assert at.text_input(key="ps_f_outcome").value == "diarrhoea"
    assert at.session_state["ps_design"] == "cluster_rct"
    assert at.session_state["ps_ss_result"]["n_total"] > 0
    assert any("Recruit" in m.value for m in at.markdown)


def test_screen_prefill_from_gap(monkeypatch):
    monkeypatch.setattr(ps, "verify_references", lambda dois, **k: [
        {"doi": d, "status": "verified", "title": "T", "authors": [], "year": 2020} for d in dois])
    from streamlit.testing.v1 import AppTest
    import protocol_studio_ui as psui
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state[psui.PREFILL] = {"question": "Prevalence of burnout among nurses in public hospitals",
                                      "gap": "No study has measured burnout in Syrian nurses.",
                                      "papers": [{"title": "Burnout in nurses", "doi": "10.1/n", "year": 2021}]}
    at.run()
    assert not at.exception
    assert at.text_area(key="ps_question").value.startswith("Prevalence")
    assert at.session_state["ps_design"] == "cross_sectional"
    assert at.session_state["ps_found"][0]["doi"] == "10.1/n"


def test_screen_arabic_renders():
    at = _at("ar")
    assert not at.exception
    at.button(key="ps_ex_0").click().run()
    assert not at.exception
    assert any("جنّد" in m.value for m in at.markdown)
