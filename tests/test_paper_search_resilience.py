"""
Paper-search resilience: per-source circuit breaker, sane timeouts,
thread-local last_error, and prior-art reports that say "offline" instead
of "no results". All HTTP is mocked; nothing touches the network.
"""
from __future__ import annotations

import threading
import time

import pytest
import requests

import prior_art as pa
from prior_art import PriorArtHit
from tools import arxiv as ax
from tools import circuit_breaker as cb
from tools import crossref as cr
from tools import openalex as oa
from tools import semantic_scholar as s2


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    cb.reset_all()
    ax.clear_cache()
    oa.clear_cache()
    s2.clear_cache()
    cr.clear_cache()
    for mod in (ax, oa, s2, cr):
        monkeypatch.setattr(mod, "_MIN_GAP", 0.0)
        monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    monkeypatch.setattr(pa, "_dense_similarities", lambda t, c: None)
    yield
    cb.reset_all()


class _Resp:
    def __init__(self, status, payload=None, text=""):
        self.status_code = status
        self._payload = payload
        self.text = text

    def json(self):
        return self._payload


class _Counter:
    def __init__(self, fn):
        self.fn, self.calls = fn, 0

    def __call__(self, *a, **k):
        self.calls += 1
        return self.fn(*a, **k)


def _conn_error(*a, **k):
    raise requests.ConnectionError("proxy refused")


_FEED = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>http://arxiv.org/abs/2401.00001v1</id><title>A paper</title>
<summary>abs</summary><published>2024-01-01T00:00:00Z</published></entry></feed>"""


# ── CircuitBreaker ───────────────────────────────────────────────────────────

class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_breaker_opens_after_threshold_and_recovers():
    clock = _Clock()
    br = cb.CircuitBreaker("x", threshold=3, cooldown_s=300, clock=clock, label="X")
    for _ in range(2):
        br.record_failure("network error")
        assert br.allow()
    br.record_failure("network error")
    assert not br.allow() and br.is_open()
    assert "X skipped: offline" in br.skip_message()
    clock.t += 299
    assert not br.allow()
    clock.t += 2
    assert br.allow()           # one half-open probe
    assert not br.allow()       # ...and only one
    br.record_failure("still down")
    assert not br.allow()       # failed probe re-opens for a full cooldown
    clock.t += 301
    assert br.allow()
    br.record_success()
    assert br.allow() and not br.is_open() and not br.has_recent_failure()


def test_success_resets_failure_count():
    br = cb.CircuitBreaker("y", threshold=3)
    br.record_failure()
    br.record_failure()
    br.record_success()
    br.record_failure()
    br.record_failure()
    assert br.allow()


def test_breaker_is_thread_safe():
    br = cb.CircuitBreaker("z", threshold=1000)
    ts = [threading.Thread(target=lambda: [br.record_failure() for _ in range(100)])
          for _ in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert br.status()["consecutive_failures"] == 800


# ── arXiv wrapper ────────────────────────────────────────────────────────────

def test_arxiv_timeouts_are_bounded(monkeypatch):
    seen = {}

    def fake_get(url, timeout=None):
        seen["timeout"] = timeout
        return _Resp(200, text=_FEED)

    monkeypatch.setattr(ax._SESSION, "get", fake_get)
    assert [p.arxiv_id for p in ax.search("bounded", use_disk_cache=False)] == ["2401.00001"]
    connect, read = seen["timeout"]
    assert connect <= 5 and read <= 30


def test_arxiv_breaker_trips_and_skips_network(monkeypatch):
    get = _Counter(_conn_error)
    monkeypatch.setattr(ax._SESSION, "get", get)
    assert ax.search("q1", use_disk_cache=False) == []
    assert get.calls == 2                          # first failure: one retry
    assert ax.last_error()["kind"] == "network"
    ax.search("q2", use_disk_cache=False)
    ax.search("q3", use_disk_cache=False)
    assert get.calls == 4                          # then no retry
    t0 = time.time()
    assert ax.search("q4", use_disk_cache=False) == []
    assert get.calls == 4                          # breaker open: no HTTP at all
    assert time.time() - t0 < 0.5
    le = ax.last_error()
    assert le["kind"] == "circuit_open" and "arXiv skipped: offline" in le["message"]


def test_arxiv_success_resets_breaker(monkeypatch):
    monkeypatch.setattr(ax._SESSION, "get", _conn_error)
    ax.search("a", use_disk_cache=False)
    ax.search("b", use_disk_cache=False)
    monkeypatch.setattr(ax._SESSION, "get", lambda url, timeout=None: _Resp(200, text=_FEED))
    assert ax.search("c", use_disk_cache=False)
    assert ax.last_error() is None
    assert not ax._BREAKER.has_recent_failure()


def test_arxiv_last_error_is_thread_local(monkeypatch):
    def fake_get(url, timeout=None):
        if "bad" in url:
            return _Resp(400)
        return _Resp(200, text=_FEED)

    monkeypatch.setattr(ax._SESSION, "get", fake_get)
    out = {}
    barrier = threading.Barrier(2)

    def run(q):
        ax.search(q, use_disk_cache=False)
        barrier.wait()          # both requests done before either reads
        out[q] = ax.last_error()

    ts = [threading.Thread(target=run, args=(q,)) for q in ("bad", "good")]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert out["bad"]["kind"] == "http" and out["bad"]["status_code"] == 400
    assert out["good"] is None


# ── OpenAlex wrapper ─────────────────────────────────────────────────────────

def test_openalex_last_error_is_thread_local_and_breaker(monkeypatch):
    def fake_get(url, params=None, timeout=None):
        if params["search"] == "bad":
            raise requests.Timeout("slow")
        return _Resp(200, {"results": [{"id": "W1", "display_name": "T"}]})

    monkeypatch.setattr(oa._SESSION, "get", fake_get)
    out = {}
    barrier = threading.Barrier(2)

    def run(q):
        oa.search_works(q)
        barrier.wait()
        out[q] = oa.last_error()

    ts = [threading.Thread(target=run, args=(q,)) for q in ("bad", "good")]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert out["bad"]["kind"] == "timeout"
    assert out["good"] is None


def test_openalex_breaker_opens(monkeypatch):
    get = _Counter(lambda *a, **k: _Resp(502))
    monkeypatch.setattr(oa._SESSION, "get", get)
    for q in ("a", "b", "c"):
        assert oa.search_works(q) == []
    n = get.calls
    assert oa.search_works("d") == [] and get.calls == n
    assert oa.last_error()["kind"] == "circuit_open"


# ── Semantic Scholar wrapper ─────────────────────────────────────────────────

@pytest.mark.parametrize("fake,kind,status", [
    (_conn_error, "network", None),
    (lambda *a, **k: (_ for _ in ()).throw(requests.Timeout("t")), "timeout", None),
    (lambda *a, **k: _Resp(429), "rate_limited", 429),
    (lambda *a, **k: _Resp(500), "http", 500),
    (lambda *a, **k: _Resp(404), "http", 404),
])
def test_s2_get_records_last_error(monkeypatch, fake, kind, status):
    monkeypatch.setattr(s2._SESSION, "get", fake)
    assert s2.search_papers_rich("anything") == []
    le = s2.last_error()
    assert le["kind"] == kind and le["status_code"] == status and le["message"]


def test_s2_success_clears_error_and_breaker_skips(monkeypatch):
    monkeypatch.setattr(s2._SESSION, "get", lambda *a, **k: _Resp(
        200, {"data": [{"paperId": "p", "title": "T"}]}))
    assert s2.search_papers_rich("ok") and s2.last_error() is None
    get = _Counter(_conn_error)
    monkeypatch.setattr(s2._SESSION, "get", get)
    for q in ("a", "b", "c"):
        s2.search_papers_rich(q)
    n = get.calls
    assert s2.search_papers_rich("d") == [] and get.calls == n
    assert s2.last_error()["kind"] == "circuit_open"


def test_s2_timeout_is_bounded(monkeypatch):
    seen = {}

    def fake_get(url, params=None, headers=None, timeout=None):
        seen["timeout"] = timeout
        return _Resp(200, {"data": []})

    monkeypatch.setattr(s2._SESSION, "get", fake_get)
    s2.search_papers_rich("t")
    assert seen["timeout"][0] <= 5 and seen["timeout"][1] <= 20


# ── generate_prior_art_report ────────────────────────────────────────────────

IDEA = {"title": "Contrastive pretraining for tabular anomaly detection systems"}


def _down(q, n):
    raise pa.SourceDown("network error: proxy refused")


def test_report_says_offline_when_every_source_is_down(monkeypatch):
    for src in pa.ALL_SOURCES:
        monkeypatch.setitem(pa._ADAPTERS, src, _down)
    r = pa.generate_prior_art_report(IDEA, stamp=False)
    assert r.offline is True
    assert set(r.sources_down) == set(pa.ALL_SOURCES)
    assert r.sources_answered == []
    assert "offline" in r.error
    assert r.verdict == "unchecked"
    assert "offline" in pa.render_prior_art_html(r).lower()
    assert "offline" in pa.report_to_markdown(r).lower()


def test_report_with_real_wrappers_and_open_breakers_is_instant(monkeypatch):
    monkeypatch.setattr(ax._SESSION, "get", _conn_error)
    monkeypatch.setattr(oa._SESSION, "get", _conn_error)
    monkeypatch.setattr(s2._SESSION, "get", _conn_error)
    monkeypatch.setattr(cr._SESSION, "get", _conn_error)
    monkeypatch.setattr(ax, "_disk_cache_get", lambda k: None)
    for i in range(3):     # trip all three breakers
        pa.generate_prior_art_report({"title": f"{IDEA['title']} {i}"}, stamp=False)
    t0 = time.time()
    r = pa.generate_prior_art_report({"title": IDEA["title"] + " later"}, stamp=False)
    assert time.time() - t0 < 0.5
    assert r.offline and set(r.sources_down) == set(pa.ALL_SOURCES)
    assert all("skipped: offline" in v for v in r.sources_down.values())
    st = pa.source_status()
    assert all(st[s]["state"] == "open" for s in pa.ALL_SOURCES)


def test_partial_outage_is_reported_but_not_offline(monkeypatch):
    monkeypatch.setitem(pa._ADAPTERS, "arxiv", _down)
    monkeypatch.setitem(pa._ADAPTERS, "semantic_scholar", lambda q, n: [])
    monkeypatch.setitem(pa._ADAPTERS, "crossref", lambda q, n: [])
    monkeypatch.setitem(pa._ADAPTERS, "pubmed", lambda q, n: [])
    monkeypatch.setitem(pa._ADAPTERS, "openalex", lambda q, n: [PriorArtHit(
        source="openalex", id="W1", title="Contrastive tabular anomaly detection",
        doi="10.1/x")])
    r = pa.generate_prior_art_report(IDEA, stamp=False)
    assert r.offline is False
    assert r.sources_answered == ["semantic_scholar", "openalex", "crossref", "pubmed"]
    assert list(r.sources_down) == ["arxiv"]
    assert r.sources_failed["arxiv"].startswith("offline:")
    assert r.hits and r.error is None
    assert r.candidate_index["doi:10.1/x"] == ["openalex"]


def test_empty_answers_are_not_offline(monkeypatch):
    for src in pa.ALL_SOURCES:
        monkeypatch.setitem(pa._ADAPTERS, src, lambda q, n: [])
    r = pa.generate_prior_art_report(IDEA, stamp=False)
    assert r.offline is False and r.sources_down == {}
    assert r.error == "no candidates returned by any source"


def test_sources_run_concurrently(monkeypatch):
    def slow(q, n):
        time.sleep(0.3)
        return []
    for src in pa.ALL_SOURCES:
        monkeypatch.setitem(pa._ADAPTERS, src, slow)
    t0 = time.time()
    pa.generate_prior_art_report(IDEA, stamp=False)
    assert time.time() - t0 < 0.75


def test_unexpected_adapter_crash_never_raises(monkeypatch):
    def boom(q, n):
        raise ValueError("bug")
    for src in pa.ALL_SOURCES:
        monkeypatch.setitem(pa._ADAPTERS, src, boom)
    r = pa.generate_prior_art_report(IDEA, stamp=False)
    assert r.offline is False and "ValueError" in r.sources_failed["arxiv"]


def test_stamp_omits_candidate_index_and_round_trips(monkeypatch):
    monkeypatch.setitem(pa._ADAPTERS, "arxiv", lambda q, n: [PriorArtHit(
        source="arxiv", id="2401.1", title="Contrastive anomaly detection",
        url="https://arxiv.org/abs/2401.1")])
    idea = dict(IDEA)
    r = pa.generate_prior_art_report(idea, sources=["arxiv"])
    assert r.candidate_index
    stamped = idea["execution_meta"]["prior_art"]
    assert "candidate_index" not in stamped
    back = pa.report_from_dict(stamped)
    assert back and back.sources_answered == ["arxiv"]
    # Old stamped dicts (no new fields) still load.
    for k in ("sources_answered", "sources_down", "offline"):
        stamped.pop(k)
    assert pa.report_from_dict(stamped) is not None


def test_hit_keys_cover_every_identifier():
    h = PriorArtHit(source="semantic_scholar", id="s2x", title="A  Paper: Title!",
                    doi="10.1/ABC", url="https://arxiv.org/abs/2401.00001v2")
    assert pa.hit_keys(h) == ["doi:10.1/abc", "semantic_scholar:s2x",
                              "arxiv:2401.00001", "title:a paper title"]
