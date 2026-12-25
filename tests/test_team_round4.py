"""Round 4 of the specialist-team work: rules written from the audit of
unseen topics, the citing-paper later-work check, the safe shared cache, the
honest card and the earlier return of a paper search."""
import threading
import time

import pytest

import gap_flow
import gap_flow_ui as ui
import gap_mining
import prior_art


def _p(title, abstract, year=2024, doi="10.1/x", **kw):
    return dict({"title": title, "abstract": abstract, "abstract_long": abstract, "year": year, "doi": doi,
                 "url": f"https://doi.org/{doi}", "source": "openalex", "via": "live"}, **kw)


@pytest.fixture(autouse=True)
def _clean():
    gap_flow._RESULTS.clear()
    gap_flow._INFLIGHT.clear()
    ui._RUNS.clear()
    yield


# ── where the gap sits ───────────────────────────────────────────────────────

def test_position_follows_what_comes_after_not_the_sentence_index():
    opening = ["Microplastics are found in rivers across the world.",
               "Fish in lakes ingest them through food and water.",
               "Many species have now been sampled in the field.",
               "Their effect on gill function remains unclear in freshwater fish.",
               "Here we expose carp to three particle sizes for ninety days."]
    assert gap_mining.gap_position(opening, 3)[0] == "opening"      # index 3 of 5 used to read as "open"
    closing = ["We exposed carp to three particle sizes for ninety days.",
               "Gill function fell at the highest dose in every group.",
               "The effect of particle shape remains unclear in freshwater fish."]
    assert gap_mining.gap_position(closing, 2)[0] == "closing"
    labelled = ["BACKGROUND: Little is known about app use among older adults with diabetes.",
                "METHODS: We surveyed four hundred adults in three clinics.",
                "CONCLUSIONS: Evidence on long-term adherence remains limited in this group."]
    assert gap_mining.gap_position(labelled, 0)[0] == "opening"
    assert gap_mining.gap_position(labelled, 2)[0] == "closing"
    assert gap_mining.gap_position(["Further research is needed on dosing in children under five."], 0)[0] == "closing"


def test_a_review_that_opens_with_a_gap_leaves_it_open():
    text = ("The interaction of microplastics with freshwater fish remains a mystery to researchers. "
            "This review detailed the status of microplastic toxicity in freshwater fish species.")
    primary = _p("Microplastics in freshwater fish from a lowland river", text.replace("This review", "This study"))
    review = _p("Microplastics in freshwater fish: a review", text, doi="10.1/r")
    g1 = gap_mining.stated_gaps([primary], "microplastics in freshwater fish")[0]
    g2 = gap_mining.stated_gaps([review], "microplastics in freshwater fish")[0]
    assert g1.status == "background" and g2.status == "open" and g2.sources[0]["review"] is True


# ── what is not a gap ────────────────────────────────────────────────────────

@pytest.mark.parametrize("sentence", [
    "LLM effectiveness in music applications remains limited due to the small share of music data.",
    "This study expands our knowledge of resistance in aquaculture farms, which is very limited in Cambodia.",
    "Motivated by the lack of studies on housing blocks, this article adopts a case study approach.",
    "Although many studies exist, there is a need for comprehensive reviews of fusion approaches.",
    "Despite a considerable body of research on social media and sleep, significant gaps exist in the literature.",
    "Therefore, knowledge of these occurrences in young adults is limited.",
    "The main challenges we identify are the lack of data and effective methods for transfer.",
])
def test_sentences_with_a_gap_word_that_name_no_gap_are_dropped(sentence):
    m = gap_mining.gap_cue(sentence)
    assert m is None or gap_mining.is_meta(sentence) or gap_mining.not_a_gap(sentence, m)


@pytest.mark.parametrize("sentence", [
    "Notably, long-term impact assessments and comprehensive evaluations of mitigation strategies are scarce.",
    "Further research into green-roof technology should assess the efficacy of substrates in arid climates.",
    "However, the lack of design principles for composite sulfur cathodes limits their further application.",
    "Significant research gaps remain, including the need for standardized methods and trophic transfer studies.",
])
def test_gap_wording_missed_on_unseen_topics_is_now_caught(sentence):
    m = gap_mining.gap_cue(sentence)
    assert m is not None and not gap_mining.is_meta(sentence) and not gap_mining.not_a_gap(sentence, m)


def test_a_sentence_that_only_restates_the_topic_is_not_a_gap():
    p = _p("The gut microbiome and depression: a review",
           "Relatively little is known regarding the relationship of gut microbiome and depression. "
           "Evidence on probiotic dosing in adolescents with depression remains limited and inconsistent.")
    gaps = gap_mining.stated_gaps([p], "gut microbiome and depression")
    assert [g.statement for g in gaps] == ["Evidence on probiotic dosing in adolescents with depression remains "
                                           "limited and inconsistent."]


def test_off_topic_papers_and_cut_off_sentences_give_no_gap():
    on = [_p(f"Antibiotic resistance in aquaculture farms {i}",
             "Antibiotic resistance genes spread in aquaculture ponds through sediment and feed residues every year.",
             doi=f"10.1/a{i}") for i in range(4)]
    hospital = _p("Resistance of bacteria in two city hospitals",
                  "There is an urgent need for a surveillance system for resistant hospital bacteria in the region.",
                  doi="10.1/h")
    cut = _p("Antibiotic resistance in aquaculture: farm survey",
             "We sampled forty aquaculture farms for antibiotic resistance genes over one year. "
             "Finally, future studies should include minimum reporting of antibiotic", doi="10.1/c")
    assert gap_mining.stated_gaps(on + [hospital, cut], "antibiotic resistance in aquaculture") == []
    keep, missing = gap_mining.paper_topic_fit(hospital, "antibiotic resistance in aquaculture",
                                               gap_mining._topic_weights("antibiotic resistance in aquaculture",
                                                                         on + [hospital]), 5)
    assert not keep or "aquaculture" in missing


def test_a_malformed_record_does_not_remove_every_gap():
    good = _p("Microplastics in freshwater fish gills",
              "The effect of particle shape on gill function in freshwater fish remains unclear after exposure.")
    bad = dict(good, title="Microplastics in freshwater fish liver", similarity="high", doi="10.1/b")
    assert len(gap_mining.stated_gaps([bad, good], "microplastics in freshwater fish")) >= 1


# ── the flow: topic screen ───────────────────────────────────────────────────

class _Tool:
    def __init__(self, papers, citing=None, ids=None):
        self.papers, self.citing, self.ids, self.searches = papers, citing, ids or {}, 0

    def search(self, q, limit=6, **kw):
        self.searches += 1
        return [dict(p) for p in self.papers][:limit]

    def search_with_status(self, q, limit=6, **kw):
        return self.search(q, limit), {"via": "live", "answered": ["openalex"]}


class _CitingTool(_Tool):
    def resolve_openalex(self, dois):
        return self.ids

    def citing_works(self, oid, limit=50):
        return self.citing


_FISH = [_p("Microplastics in freshwater fish gills",
            "We exposed carp to particles for ninety days. The effect of particle shape on gill function in "
            "freshwater fish remains unclear after chronic exposure.", year=2023, doi="10.1/fish")]


def test_a_topic_in_another_script_says_so_instead_of_showing_unrelated_gaps():
    res = gap_flow.find_gaps_and_titles("النوم والتحصيل الأكاديمي", tool=_Tool(_FISH))
    assert res["reason"] == "other_script" and res["gaps"] == [] and res["papers"] == []
    assert "English" in _text(res)


def test_a_nonsense_topic_reports_no_matching_paper():
    res = gap_flow.find_gaps_and_titles("asdf qwer zxcv", tool=_Tool(_FISH))
    assert res["reason"] == "off_topic" and res["papers"] == [] and res["gaps"] == []


def test_offline_index_papers_mark_the_result_degraded_and_it_is_not_kept_for_hours():
    offline = [dict(p, via="offline_index") for p in _FISH]
    tool = _Tool(offline)
    res = gap_flow.find_gaps_and_titles("microplastics in freshwater fish", tool=tool, use_cache=True)
    assert res["degraded"] is True
    key = gap_flow._key_for("microplastics in freshwater fish", None, 5, 2)
    assert gap_flow._RESULTS[key][1] == gap_flow.DEGRADED_TTL_S


# ── later work ───────────────────────────────────────────────────────────────

_GAP = {"kind": "stated", "outcome": "",
        "statement": "The effect of particle shape on gill function in freshwater fish remains unclear after chronic exposure.",
        "sources": [{"title": _FISH[0]["title"], "year": 2023, "doi": "10.1/fish"}]}


def test_later_work_names_a_citing_paper_that_shares_the_gaps_own_words():
    close = _p("Particle shape drives gill damage in carp under chronic exposure", "Fibres harmed gill function most in freshwater fish.",
               year=2025, doi="10.1/close")
    far = _p("Microplastics in freshwater fish of two rivers", "We counted particles in fish guts.", year=2025,
             doi="10.1/far")
    tool = _CitingTool([], citing={"count": 12, "papers": [far, close]},
                       ids={"10.1/fish": {"id": "https://openalex.org/W1", "type": "article"}})
    lw = gap_flow.later_work(tool, _GAP, "microplastics in freshwater fish", tool.ids)
    assert lw["checked"] and lw["citing_count"] == 12
    assert lw["paper"]["title"] == close["title"] and lw["paper"]["cites_source"] is True
    assert "shape" in lw["paper"]["shared"]


def test_later_work_names_nothing_when_citing_papers_only_share_the_topic():
    far = _p("Microplastics in freshwater fish of two rivers", "We counted particles in fish guts.", year=2025)
    tool = _CitingTool([], citing={"count": 3, "papers": [far]},
                       ids={"10.1/fish": {"id": "https://openalex.org/W1"}})
    lw = gap_flow.later_work(tool, _GAP, "microplastics in freshwater fish", tool.ids)
    assert lw == {"checked": True, "citing_count": 3, "paper": None}
    g = dict(_GAP, later_checked=True, citing_count=3, status="open")
    assert "3 citing papers" in ui.gap_markdown(g, 1)


def test_later_work_without_a_phrase_or_a_citation_record_is_marked_unchecked():
    lw = gap_flow.later_work(_Tool([dict(_FISH[0], year=2026, title="Another fish paper")]), _GAP,
                             "microplastics in freshwater fish")
    assert lw["checked"] is False and lw["paper"] is None          # Round 3 searched the topic alone here
    assert "not checked" in ui.gap_markdown(dict(_GAP, later_checked=False, status="open"), 1)


# ── shared results ───────────────────────────────────────────────────────────

def test_two_topics_in_arabic_never_share_a_result():
    a, b = "تلوث المياه الجوفية", "النوم والتحصيل الأكاديمي"
    assert gap_flow._key_for(a, None, 5, 2) != gap_flow._key_for(b, None, 5, 2)
    assert gap_flow._key_for("C++ memory safety", None, 5, 2) != gap_flow._key_for("C memory safety", None, 5, 2)
    assert gap_flow._key_for("Microplastics  IN fish", None, 5, 2) == gap_flow._key_for("microplastics in fish", None, 5, 2)
    gap_flow.find_gaps_and_titles(a, tool=_Tool(_FISH), use_cache=True)
    res = gap_flow.find_gaps_and_titles(b, tool=_Tool(_FISH), use_cache=True)
    assert res["topic"] == b and not res.get("from_cache")


def test_people_asking_the_same_topic_at_once_share_one_run_even_when_nothing_is_found():
    class Slow(_Tool):
        def search(self, q, limit=6, **kw):
            self.searches += 1
            time.sleep(0.15)
            return []
    tool = Slow([])
    out = []
    ts = [threading.Thread(target=lambda: out.append(
        gap_flow.find_gaps_and_titles("microplastics in freshwater fish", tool=tool, use_cache=True)))
        for _ in range(12)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(out) == 12 and tool.searches == 2          # one run's two searches, not 24
    assert gap_flow._INFLIGHT == {}


def test_expired_results_are_removed():
    gap_flow._RESULTS["k"] = (time.time() - 100, 60.0, "{}")
    assert gap_flow.cached_result("k") is None and "k" not in gap_flow._RESULTS


def test_a_cached_topic_does_not_use_up_a_run(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_GAP_RUNS_PER_HOUR", "1")
    st = _FakeSt()
    ui.render_gap_finder(st, "microplastics in freshwater fish", tool=_Tool(_FISH), client=None)
    st2 = _FakeSt()
    st2.session_state["user_id"] = st.session_state["user_id"] = 7
    ui._RUNS["7"] = [time.time()]                        # user 7 has used the hour's one run
    res = ui.render_gap_finder(st2, "microplastics in freshwater fish", tool=_Tool(_FISH), client=None)
    assert res and res.get("from_cache") and not any("limit" in w for w in st2.warnings)


def test_signed_out_sessions_each_get_their_own_allowance():
    a, b = _FakeSt(), _FakeSt()
    assert ui._user_key(a) != ui._user_key(b) and ui._user_key(a) == ui._user_key(a)


# ── the card ─────────────────────────────────────────────────────────────────

class _Box:
    def __init__(self, st):
        self.st = st

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __getattr__(self, name):
        return getattr(self.st, name)

    def container(self, **kw):
        return _Box(self.st)

    def empty(self):
        return None


class _FakeSt:
    def __init__(self):
        self.session_state, self.out, self.warnings = {}, [], []

    def markdown(self, t, **kw):
        self.out.append(str(t))

    caption = info = code = markdown

    def warning(self, t, **kw):
        self.warnings.append(str(t))
        self.out.append(str(t))

    def container(self, **kw):
        return _Box(self)

    expander = lambda self, *a, **kw: _Box(self)   # noqa: E731

    def empty(self):
        return _Box(self)


def _text(res):
    st = _FakeSt()
    ui._render_result(st, res, "en")
    return "\n".join(st.out)


def test_the_quote_is_bold_text_and_the_later_paper_is_one_line():
    g = dict(_GAP, status="open", later_checked=True, citing_count=12,
             later_work={"title": "Particle shape drives gill damage", "year": 2025, "url": "https://doi.org/10.1/c",
                         "cites_source": True, "shared": ["shape", "gill"]})
    text = ui.gap_markdown(g, 1)
    assert "**“The effect of particle shape" in text and "\n> " not in text
    assert text.count("Particle shape drives gill damage") == 1 and "cites this one" in text


def test_one_notice_when_the_model_gives_no_titles_not_one_per_gap():
    res = {"topic": "t", "papers": _FISH, "gaps": [dict(_GAP, status="open"), dict(_GAP, status="open")],
           "titles": [], "title_source": "model"}
    text = _text(res)
    assert text.count("Titles need a real AI model") == 1 and "gave no usable title" not in text


def test_paper_text_cannot_become_a_link_and_userinfo_urls_are_not_linked():
    out = ui.md("see http://evil.example/login or mail attacker@evil.example \u202Enow")
    assert "http://" not in out and "\\@" in out and "\u202e" not in out
    assert "](" not in ui.safe_link({"title": "T", "url": "https://user:pw@evil.example/"})
    assert "](https://doi.org/10.1/x)" in ui.safe_link({"title": "T", "url": "https://doi.org/10.1/x"})
    long = ui.safe_link({"title": "word " * 60, "url": "https://doi.org/10.1/x"}, 90)
    assert "…" in long and len(long) < 200


def test_empty_states_say_what_happened():
    assert "Only 1 paper matched" in _text({"topic": "t", "papers": _FISH[:1], "gaps": [], "reason": "no_gap_named"})
    assert "nothing that matches" in _text({"topic": "asdf", "papers": [], "gaps": [], "reason": "off_topic"})
    assert "built-in index" in _text({"topic": "t", "papers": _FISH, "gaps": [dict(_GAP, status="open")],
                                      "degraded": True, "titles": [], "title_source": "template"})
    assert "sent as a search query" in _text({"topic": "t", "papers": _FISH, "gaps": [dict(_GAP, status="open")],
                                              "titles": [], "title_source": "template"})


# ── search returns as soon as two sources have papers ────────────────────────

def test_search_returns_once_two_sources_have_papers(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_SEARCH_GRACE_S", "0.05")
    release = threading.Event()

    def slow(q, n):
        release.wait(5)
        return ["late"]
    t0 = time.monotonic()
    out = dict(prior_art._run_sources([("a", lambda q, n: ["p1"]), ("b", lambda q, n: ["p2"]), ("slow", slow)],
                                      "q", 5, deadline_s=3.0, soft_s=2.0))
    took = time.monotonic() - t0
    release.set()
    assert out["a"] == ["p1"] and out["b"] == ["p2"] and isinstance(out["slow"], prior_art.SourceTooSlow)
    assert took < 1.0                                       # not the 2.0 s soft deadline
