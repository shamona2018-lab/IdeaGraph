"""Tests for scoop_watch.py. The literature search is faked, so nothing
goes to the network."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import billing  # noqa: E402
import scoop_watch  # noqa: E402
from prior_art import PriorArtHit  # noqa: E402


def _drop_cached_conn(_db):
    if hasattr(_db, "_conn_local") and hasattr(_db._conn_local, "wrapped"):
        try:
            _db._conn_local.wrapped.raw.close()
        except Exception:
            pass
        del _db._conn_local.wrapped


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    import db as _db
    monkeypatch.setattr(_db, "_DB_DIR", str(tmp_path), raising=False)
    monkeypatch.setattr(_db, "_DB_PATH", str(tmp_path / "t.db"), raising=False)
    _drop_cached_conn(_db)
    _db.init_db()
    with _db._lock:
        conn = _db._get_conn()
        for uid in (42, 43):
            conn.execute(
                "INSERT INTO users (id, username, password_hash, salt) "
                "VALUES (?, ?, 'x', 'x')", (uid, f"user{uid}"),
            )
        conn.commit()
    yield _db
    _drop_cached_conn(_db)


def _hit(i, sim, doi=""):
    return PriorArtHit(source="arxiv", id=f"2610.{i:05d}", title=f"Paper {i}",
                       similarity=sim, doi=doi, url=f"https://arxiv.org/abs/2610.{i:05d}")


class FakeSearch:
    """Returns whatever hit list it is currently set to."""
    def __init__(self, hits, error=None):
        self.hits, self.error, self.calls = hits, error, 0

    def __call__(self, idea, topic=""):
        self.calls += 1
        return SimpleNamespace(hits=list(self.hits), error=self.error)


IDEA = {"title": "Contrastive pretraining for tabular anomaly detection",
        "method": "..."}


def _make_due(db_mod):
    with db_mod._lock:
        conn = db_mod._get_conn()
        conn.execute("UPDATE scoop_watches SET last_checked_at = datetime('now', '-2 days')")
        conn.commit()


def test_existing_papers_never_alert(tmp_db):
    search = FakeSearch([_hit(1, 0.9), _hit(2, 0.6)])
    res = scoop_watch.watch_idea(42, IDEA, search=search)
    assert res["baseline"] == 2
    w = tmp_db.list_scoop_watches(42)[0]
    assert scoop_watch.check_watch(w, search=search) == []
    assert tmp_db.list_scoop_alerts(42) == []


def test_new_close_paper_alerts_once(tmp_db):
    search = FakeSearch([_hit(1, 0.9)])
    scoop_watch.watch_idea(42, IDEA, search=search)
    search.hits = [_hit(1, 0.9), _hit(3, 0.75), _hit(4, 0.2)]
    w = tmp_db.list_scoop_watches(42)[0]
    alerts = scoop_watch.check_watch(w, search=search)
    assert [a["paper"]["title"] for a in alerts] == ["Paper 3"]  # 4 is too far
    w = tmp_db.list_scoop_watches(42)[0]
    assert scoop_watch.check_watch(w, search=search) == []  # no repeat
    stored = tmp_db.list_scoop_alerts(42)
    assert len(stored) == 1 and stored[0]["idea_title"] == IDEA["title"]


def test_same_paper_from_another_source_is_matched_by_doi(tmp_db):
    search = FakeSearch([_hit(1, 0.9, doi="10.1/abc")])
    scoop_watch.watch_idea(42, IDEA, search=search)
    other = PriorArtHit(source="openalex", id="W123", title="Paper 1 (OA)",
                        similarity=0.9, doi="10.1/ABC")
    search.hits = [other]
    w = tmp_db.list_scoop_watches(42)[0]
    assert scoop_watch.check_watch(w, search=search) == []


def test_watch_refused_when_no_source_answers(tmp_db):
    res = scoop_watch.watch_idea(42, IDEA, search=FakeSearch([], error="offline"))
    assert "error" in res
    assert tmp_db.list_scoop_watches(42) == []


def test_failed_recheck_leaves_watch_due(tmp_db):
    search = FakeSearch([_hit(1, 0.9)])
    scoop_watch.watch_idea(42, IDEA, search=search)
    _make_due(tmp_db)
    failing = FakeSearch([], error="offline")
    assert scoop_watch.run_all(search=failing)["checked"] == 1
    assert len(tmp_db.due_scoop_watches(24)) == 1  # still due: not a real check


def test_run_all_checks_only_due_watches(tmp_db):
    search = FakeSearch([_hit(1, 0.9)])
    scoop_watch.watch_idea(42, IDEA, search=search)
    assert scoop_watch.run_all(search=search)["checked"] == 0  # just created
    _make_due(tmp_db)
    search.hits = [_hit(1, 0.9), _hit(5, 0.8)]
    summary = scoop_watch.run_all(search=search)
    assert summary == {"checked": 1, "alerts": 1, "errors": 0}
    assert scoop_watch.run_all(search=search)["checked"] == 0  # now fresh
    assert scoop_watch.run_all(force=True, search=search)["checked"] == 1


def test_alerts_and_watches_are_per_user(tmp_db):
    search = FakeSearch([_hit(1, 0.9)])
    scoop_watch.watch_idea(42, IDEA, search=search)
    search.hits = [_hit(1, 0.9), _hit(6, 0.8)]
    scoop_watch.check_watch(tmp_db.list_scoop_watches(42)[0], search=search)
    assert tmp_db.list_scoop_alerts(43) == []
    assert tmp_db.stop_scoop_watch(43, tmp_db.list_scoop_watches(42)[0]["id"]) is False
    assert tmp_db.mark_scoop_alerts_seen(42) == 1
    assert tmp_db.list_scoop_alerts(42) == []
    assert len(tmp_db.list_scoop_alerts(42, unseen_only=False)) == 1


def test_stopped_watch_is_not_checked(tmp_db):
    scoop_watch.watch_idea(42, IDEA, search=FakeSearch([_hit(1, 0.9)]))
    wid = tmp_db.list_scoop_watches(42)[0]["id"]
    assert tmp_db.stop_scoop_watch(42, wid) is True
    _make_due(tmp_db)
    assert scoop_watch.run_all(search=FakeSearch([_hit(9, 0.9)]))["checked"] == 0


def test_scoop_watch_is_a_pro_feature():
    assert billing.required_tier("scoop_watch") == "pro"
