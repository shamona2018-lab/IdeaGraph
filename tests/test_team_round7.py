"""Round 7 of the specialist-team work: gap_reader, a small trained reader
that tells a gap in the field from the authors' own next step. No test
touches the network or loads an embedding model."""
import json
import os
import time

import pytest

import gap_flow
import gap_flow_ui as ui
import gap_mining
import gap_reader

TOPIC = "microplastics in freshwater fish"
REAL = ("The effect of microplastic size on gill function in juvenile freshwater fish remains unclear, "
        "and long-term studies are needed.")
OWN = "Future work will extend our proposed detection framework to larger datasets and improve its accuracy."


@pytest.fixture(autouse=True)
def _clean():
    gap_flow._RESULTS.clear()
    gap_flow._INFLIGHT.clear()
    yield


def _rec(sent, **kw):
    return dict({"sent": sent, "title": "Microplastics in freshwater fish of a lowland river", "kind": "discussion",
                 "pos": 0.9, "year": 2024}, **kw)


def _g(statement, title="Microplastics in freshwater fish of a lowland river", **src):
    return {"kind": "stated", "statement": statement, "status": "open", "caveat": "",
            "sources": [dict({"title": title, "year": 2024, "place": {"kind": "discussion", "pos": 0.9}}, **src)]}


def test_the_shipped_weights_fit_the_features_the_code_computes():
    with open(gap_reader.WEIGHTS_FILE, encoding="utf-8") as fh:
        w = json.load(fh)
    assert os.path.getsize(gap_reader.WEIGHTS_FILE) < 2_000_000
    for mode, sims in (("words", None), ("meaning", {"sent": 0.5, "title": 0.5, "both": 0.5})):
        part = w[mode]
        assert part["names"] == sorted(gap_reader.features(_rec(REAL), TOPIC, sims))
        assert set(part["heads"]) == set(gap_reader.HEADS)
        assert len(part["mean"]) == len(part["scale"]) == len(part["names"])
        assert all(s > 0 for s in part["scale"])


def test_the_weights_file_holds_no_quoted_sentence():
    with open(gap_reader.WEIGHTS_FILE, encoding="utf-8") as fh:
        w = json.load(fh)
    assert max(len(g.split()) for g in w["idf"]) <= 3


@pytest.mark.parametrize("sims", [None, [{"sent": 0.6, "title": 0.7, "both": 0.7}] * 2])
def test_a_field_gap_reads_as_more_real_than_an_own_next_step(sims):
    real, own = gap_reader.read([_rec(REAL), _rec(OWN)], TOPIC, sims)
    assert real["real"] > 0.7 > 0.4 > own["real"]
    assert real["value"] > own["value"]
    assert all(0.0 <= real[k] <= 1.0 for k in gap_reader.HEADS + ("value",))


def test_switch_and_missing_weights_leave_the_word_rules(monkeypatch, tmp_path):
    monkeypatch.setenv("IDEAGRAPH_GAP_READER", "off")
    assert not gap_reader.ready() and gap_reader.read([_rec(REAL)], TOPIC) is None
    assert "reader" not in gap_flow.rank_and_fold([_g(REAL)], TOPIC, 5)[0]
    monkeypatch.delenv("IDEAGRAPH_GAP_READER")
    monkeypatch.setattr(gap_reader, "WEIGHTS_FILE", str(tmp_path / "none.json"))
    monkeypatch.setattr(gap_reader, "_weights", None)
    monkeypatch.setattr(gap_reader, "_failed", False)
    assert not gap_reader.ready()
    assert gap_flow.rank_and_fold([_g(REAL)], TOPIC, 5)[0]["fold"] is False


def test_odd_input_does_not_break_the_reader():
    out = gap_reader.read([{}, {"sent": "؟ ما أثر البلاستيك", "title": None, "pos": None}], "البلاستيك في الأسماك")
    assert len(out) == 2 and all(0 <= r["value"] <= 1 for r in out)
    assert gap_reader.read([], TOPIC) == []


def test_ranking_puts_the_field_gap_first_and_folds_the_own_next_step():
    out = gap_flow.rank_and_fold([_g(OWN, title="A detection framework"), _g(REAL)], TOPIC, 5)
    assert out[0]["statement"] == REAL and out[0]["fold"] is False
    own = next(g for g in out if g["statement"] == OWN)
    assert own["fold"] is True and own["reader"]["real"] < gap_flow.READ_REAL
    line = ui.folded_line(own)
    assert "next step" in line or "own study" in line


def test_many_candidates_are_cut_before_the_embedding_model(monkeypatch):
    import relevance
    seen = []

    def fake(texts):
        seen.append(len(texts))
        return [[1.0, 0.0] for _ in texts]
    relevance._set_backend(fake)
    many = [_g(f"The effect of plastic type {i} on organ {i * 7} in freshwater fish species {i} remains unclear.",
               title=f"Fish study {i}") for i in range(60)]
    out = gap_flow.rank_and_fold(many, TOPIC, 5)
    assert out and all(n <= relevance.MAX_TEXTS for n in seen)
    assert sum(seen) <= gap_flow.READER_CLOSE_LOOK * 4 + 8


def test_the_place_of_a_sentence_travels_but_its_neighbour_does_not():
    nxt = "This study aims to measure microplastics in carp gills across seasons."
    p = {"title": "Microplastics in freshwater fish", "year": 2024, "url": "https://doi.org/10.1/x",
         "abstract": "Plastic pollution is widespread in rivers and lakes. However, the effect of microplastics on gill "
                     f"function in freshwater fish remains unclear. {nxt} We sampled forty fish in two rivers."}
    g = gap_mining.stated_gaps([p], TOPIC)[0]
    place = g.sources[0]["place"]
    assert place["kind"] == "abstract" and place["next_is_aim"] is True and 0 < place["pos"] < 1
    assert nxt not in json.dumps(place)


def test_reading_thirty_candidates_is_quick():
    gap_reader.read([_rec(REAL)], TOPIC)
    t0 = time.time()
    gap_reader.read([_rec(REAL)] * 30, TOPIC)
    assert time.time() - t0 < 1.0


def test_a_gap_its_own_paper_answers_is_ranked_below_an_open_one():
    sent = "Little is known about the effect of polyester fibres on gut tissue in farmed freshwater fish such as carp."
    aim, last = gap_reader.read([_rec(sent, kind="abstract", pos=0.3, next_is_aim=True),
                                 _rec(sent, kind="discussion", pos=0.95)], TOPIC)
    assert aim["open"] < 0.5 < last["open"] and aim["value"] < last["value"]
    g = dict(_g(sent), reader=aim, flags=[], relevance=0.9)
    assert "works on this gap itself" in " ".join(ui.plain_reasons(g))
    assert ui.plain_reasons(g, "ar") != ui.plain_reasons(g, "en")


def test_labels_become_training_targets():
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "benchmarks"))
    import train_gap_reader as T
    assert [T.target("Sfx", h) for h in gap_reader.HEADS] == [True, True, True, False, False]
    assert [T.target("Od", h) for h in gap_reader.HEADS] == [False, False, False, True, True]
