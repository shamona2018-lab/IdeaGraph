"""Part B steps, with stand-in search, citing lists, embedder and judge."""
import math

import pytest

from novelty_check import blank, embed, judge, routes, shape, text


def _bow(texts):
    vocab = sorted({w for t in texts for w in text.content(t)} | {"zz"})
    out = []
    for t in texts:
        c = text.content(t)
        v = [float(c.count(w)) for w in vocab] or [1.0]
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        out.append([x / n for x in v])
    return out


@pytest.fixture(autouse=True)
def _emb():
    # one shared vocabulary per call is enough: scores() embeds the query with the titles
    embed.set_embedder(_bow)
    yield
    embed.set_embedder(None)


def W(i, title, refs=(), year=2024, abstract=""):
    return {"id": f"W{i}", "title": title, "year": year, "date": f"{year}-01-01", "abstract": abstract,
            "referenced_works": [f"W{r}" for r in refs], "doi": "", "cited_by_count": 50}


# ── B1 / B2 ──────────────────────────────────────────────────────────────────

def test_cut_keeps_only_words_that_changed():
    c = text.cut_change("Memory agents for long-horizon web tasks", "Memory agents for long-horizon robot tasks")
    assert c == {"left": ["web"], "came": ["robot"]}


def test_shape_requires_exact_old_part():
    i = shape.Idea(title="x", parent={"title": "LLM agents in classrooms"}, old_part="in schools", new_part="in labs")
    assert "copied exactly" in shape.check_shape(i)


def test_must_cite_drops_unknown_names_and_asks_again():
    answers = iter(["Attention Is All You Need\nA Made Up Paper About Nothing Here\n",
                    "Chain of Thought Prompting Elicits Reasoning\n"])
    db = {"Attention Is All You Need": W(1, "Attention Is All You Need"),
          "Chain of Thought Prompting Elicits Reasoning": W(2, "Chain-of-Thought Prompting Elicits Reasoning in Large Language Models")}

    def search(q, n, **k):
        return {"status": "ok", "works": [db[q]] if q in db else [W(9, "Something else entirely different")]}
    found, st = shape.name_must_cite("idea", lambda s, u: next(answers), search)
    assert st == "ok" and [w["id"] for w in found] == ["W1", "W2"]


def test_must_cite_failed_search_is_failed_not_missing():
    found, st = shape.name_must_cite("idea", lambda s, u: "A B C D\nE F G H\n",
                                     lambda q, n, **k: {"status": "failed", "works": []})
    assert st == "failed" and found == []


def test_same_thing_rejects():
    i = shape.cut(shape.Idea(title="t", parent={"title": "p"}, old_part="pupils", new_part="students"))
    assert shape.same_thing(i, lambda s, u: "YES") and i.rejected


# ── B3 ───────────────────────────────────────────────────────────────────────

def test_blank_search_passes_fails_and_short():
    parent = {"id": "W5", "title": "Graph memory for tool-using language model agents"}
    ok = lambda q, n, **k: {"status": "ok", "works": [W(5, parent["title"])]}
    assert blank.blank_search(parent, ["graph"], search=ok)["passed"]
    miss = lambda q, n, **k: {"status": "ok", "works": [W(6, "other")]}
    assert "did not bring back" in blank.blank_search(parent, ["graph"], search=miss)["reason"]
    short = blank.blank_search({"id": "W5", "title": "Graph memory agents"}, ["graph"], search=ok)
    assert short["reason"] == "title too short for the blank search"


# ── B4 ───────────────────────────────────────────────────────────────────────

def _world():
    top = [W(100 + i, f"agent memory paper {i}", refs=(1, 2, 3) if i < 5 else (1,)) for i in range(20)]
    cites = {"W1": [W(200, "graph memory agents for web tasks"), W(201, "unrelated chemistry")],
             "W2": [W(202, "memory agents benchmark")], "W3": [], "P": [W(300, "trainable graph memory for agents")],
             "M": [W(301, "agents with memory")]}

    def search(q, n, before=None, **k):
        return {"status": "ok", "works": top[:n], "count": 20}

    def citing(i, before=None, **k):
        return {"status": "ok", "works": cites.get(i, []), "count": len(cites.get(i, []))}
    return search, citing


def test_routes_run_all_lists_and_sight_score():
    search, citing = _world()
    r = routes.run("trainable graph memory for agents", parent_id="P", must_cite_ids=["M"],
                   search=search, citing=citing, title_word=lambda w, **k: {"status": "ok", "works": [W(400, "GraphX names")] if w == "GraphX" else [W(401, "x")],
                                                "count": 1 if w == "GraphX" else 9999}, rare=["GraphX", "memory"])
    assert r.status == {"route1": "ok", "route1b": "ok", "listA": "ok", "listB": "ok", "listC": "ok"}
    assert r.hubs[0] == "W1" and r.sight_score == 20
    assert "W300" in {p["id"] for p in r.read()}
    assert r.rare == ["GraphX"] and "W400" in {p["id"] for p in r.read()} and "W401" not in {p["id"] for p in r.read()}


def test_failed_route_is_failed_and_drop_removes_papers():
    search, citing = _world()
    bad = lambda i, before=None, **k: {"status": "failed", "works": [], "count": None}
    r = routes.run("x memory", parent_id="P", must_cite_ids=[], search=search, citing=bad)
    assert r.status["listA"] == "failed" and not r.ran_to_end()
    r2 = routes.run("trainable graph memory for agents", parent_id="P", must_cite_ids=[], search=search,
                    citing=citing, drop=lambda w: w["id"] == "W300")
    assert "W300" not in {p["id"] for p in r2.read()}


def test_big_papers_are_skipped():
    search, _ = _world()
    big = lambda i, before=None, **k: {"status": "skipped", "works": [], "count": 5000}
    r = routes.run("x memory", parent_id="P", must_cite_ids=["M"], search=search, citing=big)
    assert r.status["listA"] == "skipped" and r.ran_to_end()


def test_readset_keeps_every_paper_above_the_cut():
    ranked = [{"id": f"W{i}", "title": "t", "cos": 0.9 - i * 0.01} for i in range(30)]
    kept, n = routes.keep(ranked, routes.Cuts(readset=0.75))
    assert n == 16 and len(kept) == 16
    kept2, _ = routes.keep(ranked, routes.Cuts(depth=0.95))
    assert len(kept2) == 20


# ── B5 ───────────────────────────────────────────────────────────────────────

def _asker(q1, parts=None, **extra):
    parts = parts or {}

    def ask(system, user):
        if "same study, a close study" in user:
            return q1
        for p, label in judge.PARTS:
            if f"Look only at {label}" in user:
                return parts.get(p, "SAME")
        for k, v in extra.items():
            if k in user:
                return v
        return "NONE"
    return ask


def test_two_questions_agree_means_taken():
    v = judge.compare("idea", W(1, "paper"), _asker("SAME"))
    assert v.outcome == "taken"


def test_disagreement_is_cannot_tell():
    v = judge.compare("idea", W(1, "paper"), _asker("SAME", {"method": "DIFFERENT"}))
    assert v.outcome == "cannot tell" and "disagree" in v.reason


def test_not_stated_does_not_count_as_different():
    v = judge.compare("idea", W(1, "paper"), _asker("SAME", {"third": "NOT STATED"}))
    assert v.outcome == "taken"


def test_broader_study_needs_a_sentence_that_code_finds():
    paper = W(1, "LLM tutors in schools", abstract="We test LLM tutors in 12 countries. In Syria, pass rates rose by 9%.")
    ask = _asker("CLOSE", {"third": "DIFFERENT"}, **{"Copy, word for word": "in Syria",
                                                      "reports a result for": "In Syria, pass rates rose by 9%."})
    v = judge.compare("LLM tutors in Syria", paper, ask, df=text.doc_freq(["schools", "tutors"]))
    assert v.outcome == "taken" and "Syria" in v.sentence
    fake = _asker("CLOSE", {"third": "DIFFERENT"}, **{"Copy, word for word": "in Syria",
                                                       "reports a result for": "In Syria, tutors were loved by all.",
                                                       "include the idea's": "YES"})
    v2 = judge.compare("LLM tutors in Syria", paper, fake)
    assert v2.outcome == "cannot tell" and "broader study" in v2.reason


def test_grade_from_the_change():
    assert judge.grade(["web"], ["robot"], lambda s, u: "C") == ("third", "small change")
    assert judge.grade(["accuracy"], ["cost"], lambda s, u: "D") == ("outcome", "one part new")


# ── B6 - B13 ─────────────────────────────────────────────────────────────────

@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_NC_DB", str(tmp_path / "nc.sqlite"))


def test_catch_memory_covers_the_whole_line(db):
    from novelty_check import memory
    memory.remember("gap-1", "first idea", W(7, "The catching paper"))
    hit = memory.check("gap-1", "a later idea with another parent", lambda s, u: "YES")
    assert hit["id"] == "W7"
    assert memory.check("gap-2", "other line", lambda s, u: "YES") is None
    assert memory.next_parent("gap-1")["id"] == "W7"


def test_clopper_pearson_and_chance():
    from novelty_check import stats
    assert round(stats.cp_upper(0, 30), 3) == 0.095          # one-sided 95%
    assert stats.cp_lower(0, 30) == 0.0
    lo, hi = stats.wilson(40, 50)
    assert round(lo, 2) == 0.67 and round(hi, 2) == 0.89
    assert stats.chance(0, 0, 0.5) == 1.0
    assert abs(stats.chance(10, 90, 0.05) - (15 / 95) * (0.05 / 0.95)) < 1e-12


def test_overlap_estimate_needs_five_in_both():
    from novelty_check import stats
    assert stats.overlap_estimate(3, 3, 4) is None
    total, miss = stats.overlap_estimate(10, 10, 10)
    assert total == pytest.approx(21 * 21 / 11 - 1) and 0 <= miss < 1


def test_learned_cuts_come_from_the_train_folds():
    from novelty_check import controls
    rows = []
    for i in range(100):
        own = 0.6 + (i % 10) * 0.03
        rows.append({"pid": f"P{i}", "sight": i % 12, "judge_taken": True, "own_in_route1": False,
                     "lists": {"listB": {"cos": sorted([own] + [0.5 - j * 0.001 for j in range(40)], reverse=True),
                                         "own": own}}})
    cuts, notes = controls.learn_cuts(rows)
    assert cuts.readset is not None and 0.6 <= cuts.readset <= 0.64
    seen = []
    res = controls.score(rows, lambda r, c: seen.append(c) or "caught")
    assert res.caught == 100 and res.enough() and len({id(c) for c in seen}) >= 1


def test_label_new_needs_every_condition_and_prints_numbers():
    from novelty_check import label
    f = {"blank_passed": True, "must_cite_found": 3, "routes_ran": True, "sight_strong": True, "readset_size": 8,
         "controls_enough": True, "chance": 0.03, "chance_low": 0.01, "chance_high": 0.08, "overlap_alarm": False,
         "final_look": "ok", "ctrl_missed": 4, "ctrl_scored": 70, "ctrl_high": 0.12, "ruler_kept": 24, "ruler_n": 30,
         "papers_read": 31, "grade": "one part new", "closest": {"title": "X", "year": 2025}, "others": 0,
         "parent": {"title": "P"}, "sizes": {"listA": 40}}
    assert label.decide(f)["label"] == "New"
    txt = label.layout_new(f)
    assert "Missed 4 of 70" in txt and "highest 8%" in txt and "kept 24 of 30 reworded papers" in txt
    assert label.decide(dict(f, chance_high=0.2))["label"] == "Cannot tell"
    assert label.decide(dict(f, sight_strong=False))["reasons"][0].startswith("weak sight")
    assert label.decide(dict(f, taken_by={"title": "T"}))["label"] == "Taken"


def test_records_are_never_deleted(db):
    from novelty_check import record
    record.save("k", "New", {"date": "2026-01-01"})
    record.save("k", "Taken", {"date": "2026-06-01"}, reason="monthly job: overtaken")
    h = record.history("k")
    assert [x["label"] for x in h] == ["New", "Taken"] and h[1]["reason"].startswith("monthly")


def test_monthly_sorts_missed_and_overtaken(db):
    from novelty_check import monthly, record
    record.save("a", "New", {"date": "2026-01-01"})
    record.save("b", "New", {"date": "2026-01-01"})
    found = iter([{"title": "old", "date": "2025-05-01"}, {"title": "new", "date": "2026-04-01"}])
    out = monthly.run(lambda rec: next(found))
    assert len(out["missed"]) == 1 and len(out["overtaken"]) == 1
    assert record.current("a")["label"] == "Taken"
    assert monthly.stale("2026-01-01", "2026-08-01") and not monthly.stale("2026-06-01", "2026-08-01")


def test_seats_count_saved_users_and_redraw(db):
    from novelty_check import seats
    s = seats.seat("W1", ["web"], ["robots"])
    seats.save(s, "u1")
    assert seats.others(seats.seat("W1", ["web"], ["robot"]), "u2", None) == 1   # endings removed
    draws = iter([seats.seat("W1", ["web"], ["robot"]), seats.seat("W1", ["web"], ["drone"])])
    d = seats.draw(lambda k: next(draws), "u2", None)
    assert d["free"] and d["redraws"] == 1 and d["seat"]["came"] == ["drone"]


def test_gap_dropped_only_with_a_named_paper_and_proof_checked():
    from novelty_check import gaps
    later = W(50, "Agents that audit other agents", year=2025, abstract="We build agents that audit other agents in code review.")
    gap = {"sentence": "No work has tested agents auditing other agents.", "paper_id": "W1", "year": 2024}
    cit = lambda i, before=None, **k: {"status": "ok", "works": [later]}
    srch = lambda q, n, before=None, **k: {"status": "ok", "works": []}
    ask = lambda s, u: "YES" if "do the missing work" in u else "We build agents that audit other agents in code review."
    r = gaps.check_gap(gap, ask, search=srch, citing=cit)
    assert r["status"] == "filled" and r["paper"]["id"] == "W50" and r["proof"]
    ask2 = lambda s, u: "YES" if "do the missing work" in u else "A sentence not in the abstract at all."
    r2 = gaps.check_gap(gap, ask2, search=srch, citing=cit)
    assert r2["status"] == "filled" and r2["note"] == "dropped without a proof sentence"
    r3 = gaps.check_gap(gap, ask, search=srch, citing=cit, drop=lambda w: w["id"] == "W50")
    assert r3["status"] == "open"
    assert gaps.gap_miss_rate(14, 36)[0] == pytest.approx(15 / 37)
    assert 0 < gaps.gap_chance(2, 0.405) < 0.31


def test_whole_check_for_a_planted_title(db, monkeypatch):
    from novelty_check import check, controls, label as lab, routes as rt, shape as sh
    rr = rt.RouteResult(status={"route1": "ok", "listA": "not run", "listB": "ok", "listC": "ok"},
                        kept={"route1": [dict(W(9, "The planted paper"), cos=0.9)]}, sight_score=9)
    monkeypatch.setattr(rt, "run", lambda *a, **k: rr)
    monkeypatch.setattr(sh, "name_must_cite", lambda *a, **k: ([W(1, "m1"), W(2, "m2")], "ok"))
    ctx = check.Context(cuts=rt.Cuts(sight=5), controls=controls.TopicControls(caught=60, missed=3), not_found=40)
    out = check.run(sh.Idea(title="A reworded planted title"), lambda s, u: "SAME", ctx, enter_at_b4=True)
    assert out["label"] == "Taken" and out["catching"]["id"] == "W9" and out["catching_routes"] == ["route1"]
    monkeypatch.setattr(lab, "final_look", lambda *a, **k: {"status": "ok", "taken_by": None})
    out2 = check.run(sh.Idea(title="A reworded planted title"), lambda s, u: "DIFFERENT", ctx, enter_at_b4=True)
    assert out2["label"] == "New" and "Missed 3 of 63" in out2["text"]
