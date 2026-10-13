"""Tests for lab_portfolio.py: labs, invites, seats and the 7×3 map."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import lab_portfolio as lp  # noqa: E402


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
        for uid in range(40, 50):
            conn.execute(
                "INSERT INTO users (id, username, password_hash, salt) "
                "VALUES (?, ?, 'x', 'x')", (uid, f"user{uid}"),
            )
        conn.commit()
    yield _db
    _drop_cached_conn(_db)


def _tier(db, uid, tier):
    db.get_user_subscription(uid)
    db.update_subscription(uid, tier=tier)


def _idea(title, m="empirical_study", n="moderate"):
    return {"title": title, "methodology_type": m, "novelty_level": n}


def test_classify_and_unlabelled():
    assert lp.classify(_idea("a", "system_design", "substantial")) == (2, 2)
    assert lp.classify({"methodology_type": "System design", "novelty_level": "Incremental"}) == (2, 0)
    assert lp.classify({"title": "x"}) is None
    assert lp.classify({"methodology_type": "nonsense", "novelty_level": "moderate"}) is None


def test_build_map_counts_gaps_and_crowding():
    rows = [{"id": i, "user_id": 40 + i % 2, "username": f"u{i % 2}",
             "idea_title": f"t{i}", "idea": _idea(f"t{i}")} for i in range(3)]
    rows.append({"id": 9, "user_id": 40, "username": "u0", "idea_title": "loose", "idea": {}})
    m = lp.build_map(rows)
    cell = m["grid"][0][1]
    assert cell["count"] == 3 and sorted(cell["contributors"]) == ["u0", "u1"]
    assert m["filled"] == 1 and m["cells"] == 21 and len(m["gaps"]) == 20
    assert m["crowded"] == [("empirical_study", "moderate")]
    assert [u["title"] for u in m["unplaced"]] == ["loose"]
    assert m["ideas"] == 4
    assert "gap" in lp.map_html(m)


def test_map_html_escapes_titles():
    m = lp.build_map([{"id": 1, "user_id": 40, "username": "<b>",
                       "idea_title": "<script>x</script>", "idea": _idea("x")}])
    out = lp.map_html(m)
    assert "<script>" not in out and "&lt;b&gt;" in out


def test_free_user_cannot_create_lab(tmp_db):
    _tier(tmp_db, 42, "free")
    assert "error" in lp.create_lab(42, "Lab")


def test_team_owner_creates_one_lab_and_members_join(tmp_db):
    _tier(tmp_db, 42, "team")
    lab = lp.create_lab(42, "Vision group")
    assert "invite_code" in lab
    assert "error" in lp.create_lab(42, "Second")  # Team includes one lab
    r = lp.join_lab(43, lab["invite_code"])  # a free user can join
    assert r == {"lab_id": lab["id"], "name": "Vision group"}
    assert lp.join_lab(43, lab["invite_code"])["lab_id"] == lab["id"]  # idempotent
    assert {m["user_id"] for m in tmp_db.list_lab_members(lab["id"])} == {42, 43}
    assert "error" in lp.join_lab(44, "wrong-code")


def test_team_seats_cap_at_five(tmp_db):
    _tier(tmp_db, 42, "team")
    lab = lp.create_lab(42, "L")
    for uid in (43, 44, 45, 46):
        assert "lab_id" in lp.join_lab(uid, lab["invite_code"])
    r = lp.join_lab(47, lab["invite_code"])
    assert "full" in r["error"]


def test_enterprise_has_no_seat_or_lab_cap(tmp_db):
    _tier(tmp_db, 42, "enterprise")
    assert lp.seat_limit(42) == -1
    assert "id" in lp.create_lab(42, "A") and "id" in lp.create_lab(42, "B")


def test_lapsed_owner_blocks_joining(tmp_db):
    _tier(tmp_db, 42, "team")
    lab = lp.create_lab(42, "L")
    tmp_db.update_subscription(42, tier="free")
    assert "lapsed" in lp.join_lab(43, lab["invite_code"])["error"]
    assert not lp.lab_licensed(tmp_db.get_lab(lab["id"]))


def test_rotating_invite_kills_old_code(tmp_db):
    _tier(tmp_db, 42, "team")
    lab = lp.create_lab(42, "L")
    assert tmp_db.rotate_lab_invite(43, lab["id"]) is None  # not the owner
    new = tmp_db.rotate_lab_invite(42, lab["id"])
    assert "error" in lp.join_lab(43, lab["invite_code"])
    assert "lab_id" in lp.join_lab(43, new)


def test_sharing_is_members_only_and_deduped(tmp_db):
    _tier(tmp_db, 42, "team")
    lab = lp.create_lab(42, "L")
    assert not tmp_db.add_lab_idea(lab["id"], 43, "x", _idea("x"))  # not a member
    lp.join_lab(43, lab["invite_code"])
    n = lp.share_ideas(lab["id"], 43, [("x", _idea("x")), ("x", _idea("x")), ("y", _idea("y"))])
    assert n == 2
    rows = tmp_db.list_lab_ideas(lab["id"])
    assert {r["idea_title"] for r in rows} == {"x", "y"}
    assert rows[0]["username"] == "user43" and rows[0]["idea"]["methodology_type"]


def test_remove_idea_by_sharer_or_owner_only(tmp_db):
    _tier(tmp_db, 42, "team")
    lab = lp.create_lab(42, "L")
    lp.join_lab(43, lab["invite_code"])
    lp.join_lab(44, lab["invite_code"])
    tmp_db.add_lab_idea(lab["id"], 43, "x", _idea("x"))
    tmp_db.add_lab_idea(lab["id"], 43, "y", _idea("y"))
    ids = {r["idea_title"]: r["id"] for r in tmp_db.list_lab_ideas(lab["id"])}
    assert not tmp_db.remove_lab_idea(lab["id"], 44, ids["x"])  # another member
    assert tmp_db.remove_lab_idea(lab["id"], 43, ids["x"])      # the sharer
    assert tmp_db.remove_lab_idea(lab["id"], 42, ids["y"])      # the owner


def test_leaving_removes_shared_ideas_and_owner_stays(tmp_db):
    _tier(tmp_db, 42, "team")
    lab = lp.create_lab(42, "L")
    lp.join_lab(43, lab["invite_code"])
    tmp_db.add_lab_idea(lab["id"], 43, "x", _idea("x"))
    assert tmp_db.remove_lab_member(lab["id"], 43)
    assert tmp_db.list_lab_ideas(lab["id"]) == []
    assert not tmp_db.remove_lab_member(lab["id"], 42)
    assert tmp_db.delete_lab(43, lab["id"]) is False
    assert tmp_db.delete_lab(42, lab["id"]) is True
    assert tmp_db.list_user_labs(42) == []
