"""novelty_check.sources and the planted-set builder, with no network."""
import json

import pytest

from novelty_check import sources
from benchmarks.planted import build_set


@pytest.fixture(autouse=True)
def _cache(tmp_path, monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_NC_CACHE", str(tmp_path / "cache"))
    yield
    sources.set_http(None)


def _work(i, title="A study of things", cites=50, refs=()):
    return {"id": f"https://openalex.org/W{i}", "title": title, "publication_year": 2024,
            "publication_date": "2024-03-01", "cited_by_count": cites,
            "referenced_works": [f"https://openalex.org/W{r}" for r in refs]}


def test_saved_copy_is_used_again():
    calls = []

    def get(url, params):
        calls.append(params)
        return 200, {"meta": {"count": 1}, "results": [_work(11)]}, 0.0
    sources.set_http(get, sleep=lambda s: None)
    a = sources.search("agents", 5)
    b = sources.search("agents", 5)
    assert a["status"] == b["status"] == "ok" and a["works"][0]["id"] == "W11"
    assert len(calls) == 1


def test_refusal_retried_three_times_then_failed_not_empty():
    calls = []

    def get(url, params):
        calls.append(1)
        return 429, None, 1.0
    sources.set_http(get, sleep=lambda s: None)
    r = sources.search("agents", 5)
    assert r["status"] == "failed" and r["works"] == [] and r["count"] is None
    assert len(calls) == 1 + sources.RETRIES


def test_date_limit_goes_into_the_filter():
    seen = {}

    def get(url, params):
        seen.update(params)
        return 200, {"meta": {"count": 0}, "results": []}, 0.0
    sources.set_http(get, sleep=lambda s: None)
    sources.search("agents", 5, before="2025-07-01")
    assert "to_publication_date:2025-07-01" in seen["filter"]
    sources.crossref_search("agents", 5, before="2025-07-01")
    assert seen["filter"] == "until-pub-date:2025-07-01"


def test_citing_pages_and_skips_big_papers():
    def get(url, params):
        if params["cursor"] == "*":
            return 200, {"meta": {"count": 3, "next_cursor": "c2"}, "results": [_work(1), _work(2)]}, 0.0
        return 200, {"meta": {"count": 3, "next_cursor": None}, "results": [_work(3)]}, 0.0
    sources.set_http(get, sleep=lambda s: None)
    r = sources.citing("W9")
    assert r["status"] == "ok" and [w["id"] for w in r["works"]] == ["W1", "W2", "W3"]

    sources.set_http(lambda u, p: (200, {"meta": {"count": 5000}, "results": [_work(1)]}, 0.0), sleep=lambda s: None)
    big = sources.citing("W8")
    assert big["status"] == "skipped" and big["count"] == 5000 and big["works"] == []


def test_references_returns_the_reference_list():
    def get(url, params):
        ids = params["filter"].split(":", 1)[1].split("|")
        if ids == ["W5"]:
            return 200, {"results": [_work(5, refs=(6, 7))]}, 0.0
        return 200, {"results": [_work(int(i[1:]), title=f"Ref {i}") for i in ids]}, 0.0
    sources.set_http(get, sleep=lambda s: None)
    r = sources.references("W5")
    assert r["status"] == "ok" and [w["id"] for w in r["works"]] == ["W6", "W7"]


def test_split_is_fixed_and_half():
    rows = [{"pid": f"P{i:03d}"} for i in range(100)]
    a = build_set.split([dict(r) for r in rows])
    b = build_set.split([dict(r) for r in rows])
    assert [r["half"] for r in a] == [r["half"] for r in b]
    assert sum(r["half"] == "open" for r in a) == 50


def test_reword_keeps_cap_and_rejects_copies():
    class R:
        def __init__(self, text):
            self.text, self.success, self.cost_usd, self.model = text, True, 1.5, "m"

    class C:
        def __init__(self):
            self.n = 0

        def call(self, **kw):
            self.n += 1
            return R(json.dumps({"close": "Same title" if self.n == 1 else "New words", "everyday": "Plain words"}))
    rows = [{"title": "Same title"}, {"title": "Other"}, {"title": "Third"}]
    c = C()
    build_set.reword(rows, c, cap_usd=2.0)
    assert "close" not in rows[0] and rows[1]["close"] == "New words"
    assert c.n == 2 and "close" not in rows[2]      # cap reached after two calls


def test_off_by_default(monkeypatch):
    import novelty_check
    monkeypatch.delenv("IDEAGRAPH_NOVELTY_CHECK", raising=False)
    assert novelty_check.enabled() is False


def test_part_a_loop_keeps_a_rewrite_only_when_it_moves_away(monkeypatch):
    import idea_cards
    from benchmarks.planted import part_a
    labels = iter([{"label": "known", "max_similarity": 0.9}, {"label": "new", "max_similarity": 0.3}])
    monkeypatch.setattr(idea_cards, "search_idea", lambda *a, **k: ([{"title": "P"}], {"answered": ["openalex"]}))
    monkeypatch.setattr(idea_cards, "check_novelty", lambda *a, **k: next(labels))
    monkeypatch.setattr(idea_cards, "sharpen_idea", lambda idea, *a, **k: {"title": "Rewritten"})
    row = part_a.today_loop("Old title", "t", object(), object())
    assert row["first_label"] == "known" and row["sharpened"] and row["final_title"] == "Rewritten"
    assert row["passed_as_new"]


def test_capped_client_stops():
    from benchmarks.planted import part_a

    class R:
        cost_usd = 1.0

    class C:
        def call(self, **kw):
            return R()
    c = part_a.CappedClient(C(), 1.5)
    c.call()
    c.call()
    with pytest.raises(RuntimeError):
        c.call()


def test_remark_parse_and_wilson():
    from benchmarks.planted import remark
    assert remark.parse("SAME STUDY") == "same study"
    assert remark.parse("really changed.") == "really changed"
    assert remark.parse("CANNOT TELL") == "cannot tell"
    lo, hi = remark.wilson(40, 50)
    assert round(lo, 2) == 0.67 and round(hi, 2) == 0.89      # the brief's own example
