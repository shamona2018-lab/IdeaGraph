"""Day passes: spend extra runs to unlock one Pro feature for 24 hours."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import billing  # noqa: E402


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
    monkeypatch.delenv("IDEAGRAPH_ENFORCE_PLANS", raising=False)
    _drop_cached_conn(_db)
    _db.init_db()
    with _db._lock:
        conn = _db._get_conn()
        conn.execute("INSERT INTO users (id, username, password_hash, salt) "
                     "VALUES (42, 'u42', 'x', 'x')")
        conn.commit()
    yield _db
    _drop_cached_conn(_db)


def test_only_pro_features_are_sold_as_passes():
    assert billing.pass_eligible("grant_proposal")
    assert billing.pass_eligible("export_paper")
    assert not billing.pass_eligible("api_access")      # Team
    assert not billing.pass_eligible("shared_archive")  # Team
    assert not billing.pass_eligible("nonsense")


def test_pass_needs_credits_then_unlocks(tmp_db):
    assert not billing.has_feature(42, "grant_proposal")
    assert "error" in billing.buy_day_pass(42, "grant_proposal")
    tmp_db.add_run_credits(42, 3, "test")
    r = billing.buy_day_pass(42, "grant_proposal")
    assert "expires_at" in r and tmp_db.get_run_credits(42) == 1
    assert billing.has_feature(42, "grant_proposal")
    assert not billing.has_feature(42, "mock_review")   # one feature only
    assert "error" in billing.buy_day_pass(42, "mock_review")  # 1 run left
    assert tmp_db.get_run_credits(42) == 1               # nothing spent on failure
    assert "error" in billing.buy_day_pass(42, "api_access")


def test_second_pass_extends_and_expiry_ends_access(tmp_db):
    tmp_db.add_run_credits(42, 4, "test")
    first = billing.buy_day_pass(42, "export_paper")["expires_at"]
    second = billing.buy_day_pass(42, "export_paper")["expires_at"]
    assert second > first
    assert [p["feature"] for p in tmp_db.list_feature_passes(42)] == ["export_paper"]
    with tmp_db._lock:
        conn = tmp_db._get_conn()
        conn.execute("UPDATE feature_passes SET expires_at = datetime('now', '-1 minute')")
        conn.commit()
    assert not billing.has_feature(42, "export_paper")
    assert tmp_db.list_feature_passes(42) == []


class FakeSt:
    def __init__(self, click=False):
        self.click, self.buttons, self.captions, self.reruns = click, [], [], 0

    def button(self, label, key=None):
        self.buttons.append((label, key))
        return self.click

    def caption(self, text):
        self.captions.append(text)

    def warning(self, text):
        self.captions.append(text)

    def rerun(self):
        self.reruns += 1


def test_offer_shows_button_or_hint(tmp_db):
    st = FakeSt()
    billing.render_pass_offer(st, 42, "grant_proposal", key="k")
    assert not st.buttons and "extra runs" in st.captions[0]
    tmp_db.add_run_credits(42, 2, "test")
    st = FakeSt(click=True)
    billing.render_pass_offer(st, 42, "grant_proposal", key="k")
    assert st.buttons and st.reruns == 1 and billing.has_feature(42, "grant_proposal")
    st = FakeSt()
    billing.render_pass_offer(st, None, "grant_proposal", key="k")
    billing.render_pass_offer(st, 42, "api_access", key="k")
    assert not st.buttons and not st.captions
