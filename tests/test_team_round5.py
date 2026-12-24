"""Round 5 of the specialist-team work: closing sections of open-access full
texts, the usefulness ranking with its fold, per-source search lanes, and the
fixes from the Round 5 audit. No test touches the network."""
import threading
import time

import pytest

import gap_flow
import gap_flow_ui as ui
import gap_mining
import gap_rank
from tools import lanes, pmc

TOPIC = "microplastics in freshwater fish"

_XML = b"""<?xml version="1.0"?><!DOCTYPE pmc-articleset PUBLIC "-//NLM//DTD ARTICLE SET 2.0//EN" "x.dtd">
<pmc-articleset><article article-type="research-article"><front><article-meta>
<article-id pub-id-type="pmcid">PMC1234567</article-id><article-id pub-id-type="doi">10.1/FISH</article-id>
<title-group><article-title>Microplastics in freshwater fish of a lowland river</article-title></title-group>
<pub-date><year>2023</year></pub-date>
<permissions><license xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href="https://creativecommons.org/licenses/by/4.0/">
<license-p>CC BY</license-p></license></permissions></article-meta></front>
<body>
<sec><title>Introduction</title><p>Little is known about microplastics in freshwater fish of small rivers.</p></sec>
<sec><title>2. Related work and research gaps</title><p>Future research should compare freshwater fish across rivers.</p></sec>
<sec><title>Discussion</title><p>Fibres dominated the gut content of every fish sampled<xref>[3]</xref>,<xref>[4]</xref>,<xref>[5]</xref>.</p>
<sec><title>Limitations</title><p>Our sample covered one season only.</p><list><list-item><p>Small sample</p></list-item>
<list-item><p>Future studies should test whether microplastics of different shapes damage the gills of freshwater fish under chronic exposure.</p></list-item></list></sec></sec>
<sec><title>Conclusions</title><p>Future work will extend our proposed model to freshwater fish in other rivers and lakes of the region.</p>
<p>The effect of O<sub>3</sub> ageing on microplastics eaten by freshwater fish remains unclear and needs long-term field data.</p></sec>
</body></article></pmc-articleset>"""


@pytest.fixture(autouse=True)
def _clean():
    gap_flow._RESULTS.clear()
    gap_flow._INFLIGHT.clear()
    ui._RUNS.clear()
    pmc.clear_cache()
    yield


# ── full texts ───────────────────────────────────────────────────────────────

def test_closing_sections_are_read_and_named_and_others_are_not():
    doc = pmc.parse_articles(_XML)[0]
    assert doc["pmcid"] == "1234567" and doc["doi"] == "10.1/fish" and doc["year"] == 2023
    assert doc["licence"] == "cc" and doc["licence_name"] == "CC BY 4.0"
    kinds = [s["kind"] for s in doc["sections"]]
    assert kinds == ["limitations", "conclusion", "discussion"]          # no Introduction, no "Related work … gaps"
    lim = doc["sections"][0]["text"]
    assert "Small sample. Future studies should" in lim                  # list items end as sentences
    assert "O3 ageing" in doc["sections"][1]["text"]                     # subscripts stay (O3, CO2)
    assert ",,," not in doc["sections"][2]["text"] and "[3]" not in doc["sections"][2]["text"]


def test_xml_with_an_entity_declaration_is_refused():
    bomb = b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x "y">]><article><front/></article>'
    assert pmc.parse_articles(bomb) == [] and pmc.parse_articles(b"not xml") == []


def test_licence_decides_what_may_be_quoted():
    assert pmc.licence_class("https://creativecommons.org/licenses/by/4.0/") == "cc"
    assert pmc.licence_class("http://creativecommons.org/licenses/by-nc-nd/4.0/") == "cc-nc"
    assert pmc.licence_class("https://creativecommons.org/publicdomain/zero/1.0/") == "cc"
    assert pmc.licence_class("", "All rights reserved by the publisher.") == ""
    assert pmc.clean_id("PMC7029158") == "7029158" and pmc.clean_id("7029158; rm -rf") == ""


def _doc():
    d = pmc.parse_articles(_XML)[0]
    return {"title": d["title"], "year": 2023, "doi": "10.1/fish", "url": "https://doi.org/10.1/fish",
            "abstract_long": "We sampled microplastics in freshwater fish of a lowland river.", "source": "openalex",
            "via": "live", "pmcid": d["pmcid"], "sections": d["sections"], "licence": d["licence"],
            "licence_name": d["licence_name"], "licence_url": d["licence_url"]}


def test_full_text_gaps_quote_a_whole_sentence_and_name_the_section():
    gaps = gap_mining.fulltext_gaps([_doc()], TOPIC)
    texts = [g.statement for g in gaps]
    assert any(t.startswith("Future studies should test whether microplastics of different shapes") for t in texts)
    assert not any("our proposed model" in t for t in texts)             # the authors' own next step
    assert not any("one season only" in t for t in texts)                # a limit of this study, not a gap
    g = next(g for g in gaps if g.statement.startswith("Future studies"))
    src = g.sources[0]
    assert src["section"] == "Limitations section" and src["fulltext"] is True and src["licence_name"] == "CC BY 4.0"
    assert g.status == "open" and "Limitations section" in g.caveat


def test_nothing_is_quoted_from_a_text_without_a_licence():
    d = dict(_doc(), licence="")
    assert gap_mining.fulltext_gaps([d], TOPIC) == []


class _Tool:
    """Search plus the two full-text calls, all in memory."""
    def __init__(self, papers, slow_s=0.0):
        self.papers, self.slow_s, self.calls = papers, slow_s, []

    def search(self, q, limit=6, **kw):
        return [dict(p) for p in self.papers]

    def fulltext_candidates(self, topic, limit=10, since_year=None):
        self.calls.append("candidates")
        return []

    def fulltext_sections(self, ids):
        self.calls.append(("sections", tuple(ids)))
        time.sleep(self.slow_s)
        d = pmc.parse_articles(_XML)[0]
        return {"1234567": d} if "1234567" in ids else {}


def _paper(**kw):
    return dict({"title": "Microplastics in freshwater fish of a lowland river", "year": 2023, "doi": "10.1/fish",
                 "url": "https://doi.org/10.1/fish", "source": "openalex", "via": "live", "pmcid": "1234567",
                 "abstract": "We sampled microplastics in freshwater fish.",
                 "abstract_long": "We sampled microplastics in freshwater fish of a lowland river in two seasons."}, **kw)


def test_the_flow_adds_full_text_gaps_after_the_abstract_gaps():
    tool = _Tool([_paper()])
    events = []
    res = gap_flow.find_gaps_and_titles(TOPIC, tool=tool, on_event=lambda k, p: events.append(k))
    ft = [g for g in res["gaps"] if any(s.get("fulltext") for s in g["sources"])]
    assert ft and res["fulltext"]["read"] == 1 and ("sections", ("1234567",)) in tool.calls
    assert events.index("papers") < events.index("gaps") and events.count("gaps") >= 2
    text = ui.gap_markdown(ft[0], 1)
    assert "Limitations section" in text or "Conclusion" in text
    assert "full text, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)" in text


def test_slow_full_texts_do_not_hold_the_answer(monkeypatch):
    monkeypatch.setattr(gap_flow, "FULLTEXT_BUDGET_S", 0.3)
    tool = _Tool([_paper()], slow_s=3.0)
    t0 = time.time()
    res = gap_flow.find_gaps_and_titles(TOPIC, tool=tool)
    assert time.time() - t0 < 2.5 and res["fulltext"].get("cut") is True


def test_full_text_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_FULLTEXT", "0")
    tool = _Tool([_paper()])
    gap_flow.find_gaps_and_titles(TOPIC, tool=tool)
    assert tool.calls == []


# ── ranking and the fold ─────────────────────────────────────────────────────

def _g(statement, **kw):
    return dict({"kind": "stated", "statement": statement, "status": "open", "caveat": "",
                 "sources": [{"title": "Microplastics in freshwater fish: a field study", "year": 2024}]}, **kw)


@pytest.mark.parametrize("reader", ["on", "off"])
def test_specific_gaps_come_first_and_broad_ones_are_folded(monkeypatch, reader):
    monkeypatch.setenv("IDEAGRAPH_GAP_READER", reader)          # the order holds with the trained reader and without
    vague = _g("More research on microplastics in freshwater fish is needed.")
    sharp = _g("No study has compared fibre and fragment microplastics in the gills of freshwater fish such as carp "
               "and roach under chronic exposure.",
               sources=[{"title": "Gill damage from microplastics in freshwater fish", "year": 2024}])
    out = gap_flow.rank_and_fold([vague, sharp], TOPIC, 5)
    assert out[0]["statement"].startswith("No study has compared") and not out[0]["fold"]
    assert out[1]["fold"] and out[1]["rank"] < out[0]["rank"]


def test_the_best_gap_of_a_topic_is_never_folded():
    out = gap_flow.rank_and_fold([_g("More research on microplastics in freshwater fish is needed.")], TOPIC, 5)
    assert len(out) == 1 and out[0]["fold"] is False


def test_a_sentence_about_something_else_does_not_lead():
    off = _g("Experimental designs are necessary to determine the long-term impact of gamified physical education "
             "and automated coaching on cognitive function in adolescents.",
             sources=[{"title": "Gamified physical education and cognition", "year": 2026, "fulltext": True}])
    on = _g("The effect of microplastics on gill function in freshwater fish such as carp remains unclear.")
    out = gap_flow.rank_and_fold([off, on], TOPIC, 5)
    assert out[0]["statement"].startswith("The effect of microplastics") and out[-1]["fold"]


def test_old_and_much_cited_is_marked_not_deleted():
    assert gap_rank.is_stale(2010, 400, now_year=2026) and not gap_rank.is_stale(2024, 400, now_year=2026)
    assert not gap_rank.is_stale(2010, 20, now_year=2026)
    g = _g("The effect of particle shape on gill function in freshwater fish remains unclear.", stale=True,
           later_checked=True, citing_count=400, sources=[{"title": "T", "year": 2010}])
    text = ui.gap_markdown(g, 1)
    assert "Old gap: 2010" in text and "Old and much cited" in text


# ── gap rules wrongly dropping sentences (audit D10–D14) ─────────────────────

@pytest.mark.parametrize("sentence", [
    "The lack of scalable chemical synthesis routes limits the clinical use of peptide macrocycles.",
    "We identified a lack of longitudinal studies on peptide macrocycles in children.",
])
def test_real_gaps_are_no_longer_dropped(sentence):
    m = gap_mining.gap_cue(sentence)
    assert m is not None and gap_mining.not_a_gap(sentence, m) == ""


def test_more_studies_now_report_is_not_a_call_for_future_work():
    assert not gap_mining.calls_for_future("Although more studies now report gill damage, little is known about shape.")
    assert gap_mining.calls_for_future("More studies are needed on particle shape.")


# ── lanes ────────────────────────────────────────────────────────────────────

def test_a_full_lane_refuses_at_once_and_a_free_one_always_admits():
    ln = lanes.Lane("slowsite", workers=1, service_s=3.0)
    gate = threading.Event()
    f1 = ln.submit(gate.wait, 5, budget_s=0.2)           # a free worker takes it whatever the budget
    assert f1 is not None
    f2 = ln.submit(lambda: 1, budget_s=8.0)              # (1 + 1) * 3 s fits in 8 s
    assert f2 is not None
    t0 = time.time()
    assert ln.submit(lambda: 1, budget_s=8.0) is None    # (2 + 1) * 3 s does not
    assert time.time() - t0 < 0.1 and ln.refused == 1
    assert f2.cancel()                                   # a queued call that is cancelled frees its place
    time.sleep(0.05)
    assert ln.pending == 1
    gate.set()
    f1.result(timeout=2)


def test_a_slow_source_does_not_take_threads_from_the_others():
    import prior_art
    gate = threading.Event()

    def slow(q, n):
        gate.wait(5)
        return []

    def fast(q, n):
        return ["paper"]

    try:
        outs = []
        for _ in range(12):
            outs.append(dict(prior_art._run_sources([("slow", slow), ("fast", fast)], "q", 5, deadline_s=0.4, soft_s=0.1)))
        assert all(o["fast"] == ["paper"] for o in outs)
        assert any(isinstance(o["slow"], prior_art.SourceBusy) for o in outs[2:])
        assert sum(1 for t in threading.enumerate() if t.name.startswith("lane-slow")) <= 1
    finally:
        gate.set()


# ── limits, shared runs, text safety ─────────────────────────────────────────

class _SS(dict):
    pass


class _St:
    def __init__(self):
        self.session_state = _SS()


def test_a_blocked_visitor_cannot_lock_out_the_others(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_GAP_RUNS_PER_HOUR", "2")
    a, b = _St(), _St()
    assert ui._allow(a) and ui._allow(a) and not ui._allow(a)
    for _ in range(300):
        assert not ui._allow(a)                          # refused attempts are not counted against the shared pool
    assert len(ui._RUNS["anon:*"]) == 2 and ui._allow(b)


def test_one_waiter_takes_over_when_the_runner_fails(monkeypatch):
    monkeypatch.setattr(gap_flow, "FLIGHT_WAIT_S", 2.0)
    runs = []
    first = threading.Event()

    def fake_find(topic, **kw):
        runs.append(1)
        if len(runs) == 1:
            first.set()
            time.sleep(0.3)
            raise KeyboardInterrupt()                    # what a user clicking away does to the first run
        time.sleep(0.2)
        return {"topic": topic, "papers": [{"title": "p"}], "gaps": [], "titles": [], "notes": []}

    monkeypatch.setattr(gap_flow, "_find", fake_find)
    out = []

    def ask():
        try:
            out.append(gap_flow.find_gaps_and_titles("same topic", tool=None, use_cache=True))
        except BaseException:  # noqa: BLE001
            out.append(None)

    t1 = threading.Thread(target=ask)
    t1.start()
    first.wait(2)
    rest = [threading.Thread(target=ask) for _ in range(10)]
    for t in rest:
        t.start()
    for t in [t1] + rest:
        t.join(10)
    assert len(runs) == 2 and sum(1 for o in out if o) == 10      # was 11 runs: every waiter started its own


def test_emails_and_icon_codes_stay_text():
    out = ui.md("write to a@evil.example or see :material/skull: now")
    assert "\\@\u2060" in out and "\\:\u2060material" in out
    assert "\u061c" not in ui.md("x\u061cy") and "\u200b" not in ui.md("a\u200bb")
    link = ui.safe_link({"title": "T", "url": "https://doi.org/10.1016/S0140-6736(05)67670-9", "year": "2020"})
    assert link == "[T](https://doi.org/10.1016/S0140-6736%2805%2967670-9) (2020)"
    assert ui.safe_link({"title": "T", "url": "https://a.org/x", "year": "](https://evil.example)"}) == "[T](https://a.org/x)"
