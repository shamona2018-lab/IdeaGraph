"""Tests for run credit packs, the monthly run-counter reset, and the
landing-page checkout buttons. All Stripe calls are mocked."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import billing


def _drop_cached_conn(_db):
    if hasattr(_db, "_conn_local") and hasattr(_db._conn_local, "wrapped"):
        try:
            _db._conn_local.wrapped.raw.close()
        except Exception:
            pass
        del _db._conn_local.wrapped


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    """A fresh SQLite DB per test (same approach as test_account.py)."""
    import db as _db
    monkeypatch.setattr(_db, "_DB_DIR", str(tmp_path), raising=False)
    monkeypatch.setattr(_db, "_DB_PATH", str(tmp_path / "t.db"), raising=False)
    monkeypatch.delenv("IDEAGRAPH_ENFORCE_PLANS", raising=False)
    monkeypatch.delenv("ADMIN_USER_IDS", raising=False)
    _drop_cached_conn(_db)
    _db.init_db()
    # run_credits references users(id): create the admin (1) and a
    # regular user (42) that the tests use.
    with _db._lock:
        conn = _db._get_conn()
        for uid in (1, 42):
            conn.execute(
                "INSERT INTO users (id, username, password_hash, salt) "
                "VALUES (?, ?, 'x', 'x')", (uid, f"user{uid}"),
            )
        conn.commit()
    yield _db
    _drop_cached_conn(_db)


# ── DB: balance, idempotent purchases, spending ─────────────────────────────

def test_credits_start_at_zero(tmp_db):
    assert tmp_db.get_run_credits(42) == 0
    assert tmp_db.consume_run_credit(42) is False


def test_add_credits_is_idempotent_per_source(tmp_db):
    assert tmp_db.add_run_credits(42, 20, source="cs_test_1") is True
    assert tmp_db.add_run_credits(42, 20, source="cs_test_1") is False
    assert tmp_db.get_run_credits(42) == 20
    assert tmp_db.add_run_credits(42, 60, source="cs_test_2") is True
    assert tmp_db.get_run_credits(42) == 80


def test_add_credits_rejects_non_positive(tmp_db):
    with pytest.raises(ValueError):
        tmp_db.add_run_credits(42, 0, source="x")


def test_consume_credit_stops_at_zero(tmp_db):
    tmp_db.add_run_credits(42, 1, source="grant")
    assert tmp_db.consume_run_credit(42) is True
    assert tmp_db.consume_run_credit(42) is False
    assert tmp_db.get_run_credits(42) == 0


# ── Monthly reset ───────────────────────────────────────────────────────────

def test_run_counter_resets_in_a_new_month(tmp_db):
    with patch.object(tmp_db, "_current_period", return_value="2026-09"):
        for _ in range(4):
            tmp_db.increment_run_count(42)
        assert tmp_db.get_user_subscription(42)["runs_this_month"] == 4
    with patch.object(tmp_db, "_current_period", return_value="2026-10"):
        assert tmp_db.get_user_subscription(42)["runs_this_month"] == 0
        assert tmp_db.increment_run_count(42) == 1


# ── Quota: credits extend the plan, and are spent only past it ──────────────

def _run_once(q, uid):
    ok, msg = q.try_acquire_run(uid)
    if ok:
        q.release_run(uid, success=True)
    return ok, msg


def test_quota_uses_credits_after_plan_runs(tmp_db):
    from production_optimization import QuotaEnforcer
    q = QuotaEnforcer()
    free_limit = billing.PLANS["free"].monthly_run_limit
    for _ in range(free_limit):
        assert _run_once(q, 42)[0] is True
    assert tmp_db.get_run_credits(42) == 0
    ok, msg = q.try_acquire_run(42)
    assert ok is False and "extra runs" in msg

    tmp_db.add_run_credits(42, 2, source="cs_test_pack")
    assert _run_once(q, 42)[0] is True
    assert tmp_db.get_run_credits(42) == 1
    assert _run_once(q, 42)[0] is True
    assert tmp_db.get_run_credits(42) == 0
    assert q.try_acquire_run(42)[0] is False


def test_credits_untouched_while_plan_runs_remain(tmp_db):
    from production_optimization import QuotaEnforcer
    tmp_db.add_run_credits(42, 5, source="grant")
    _run_once(QuotaEnforcer(), 42)
    assert tmp_db.get_run_credits(42) == 5


def test_admin_runs_never_spend_credits(tmp_db, monkeypatch):
    monkeypatch.setenv("ADMIN_USER_IDS", "1")
    from production_optimization import QuotaEnforcer
    tmp_db.add_run_credits(1, 3, source="grant")
    q = QuotaEnforcer()
    for _ in range(billing.PLANS["free"].monthly_run_limit + 2):
        assert _run_once(q, 1)[0] is True
    assert tmp_db.get_run_credits(1) == 3


# ── Stripe: credit checkout + return flow ───────────────────────────────────

def _session(metadata, payment_status="paid", status="complete"):
    s = MagicMock()
    data = {
        "payment_status": payment_status, "status": status,
        "metadata": metadata, "customer": "cus_1", "subscription": None,
        "client_reference_id": metadata.get("user_id"),
    }
    s.get = lambda k, default=None: data.get(k, default)
    s.payment_status = payment_status
    s.status = status
    return s


def test_credit_checkout_session_is_one_time_payment():
    import stripe_integration as si
    fake = MagicMock()
    fake.checkout.Session.create.return_value = MagicMock(url="https://pay/x")
    with patch.object(si, "HAS_STRIPE", True), \
         patch.object(si, "STRIPE_SECRET_KEY", "sk_test_x"), \
         patch.object(si, "stripe", fake, create=True), \
         patch.dict(si.CREDIT_PRICE_IDS, {"runs_20": "price_c20"}):
        url = si.create_credit_checkout_session(42, "runs_20")
    assert url == "https://pay/x"
    kwargs = fake.checkout.Session.create.call_args.kwargs
    assert kwargs["mode"] == "payment"
    assert kwargs["line_items"] == [{"price": "price_c20", "quantity": 1}]
    assert kwargs["metadata"]["kind"] == "credits"
    assert kwargs["metadata"]["pack_id"] == "runs_20"


def test_credit_checkout_needs_price_id():
    import stripe_integration as si
    with patch.object(si, "HAS_STRIPE", True), \
         patch.object(si, "STRIPE_SECRET_KEY", "sk_test_x"), \
         patch.dict(si.CREDIT_PRICE_IDS, {"runs_20": ""}):
        assert si.create_credit_checkout_session(42, "runs_20") is None
        msg = billing.start_credit_purchase(42, "runs_20")["message"]
    assert "STRIPE_PRICE_CREDITS_20" in msg


def test_return_flow_credits_once_and_keeps_tier(tmp_db):
    import stripe_integration as si
    fake = MagicMock()
    fake.checkout.Session.retrieve.return_value = _session(
        {"user_id": "42", "kind": "credits", "pack_id": "runs_60", "runs": "9999"},
    )
    with patch.object(si, "HAS_STRIPE", True), \
         patch.object(si, "STRIPE_SECRET_KEY", "sk_test_x"), \
         patch.object(si, "stripe", fake, create=True):
        first = si.verify_and_apply_checkout("cs_test_abc")
        again = si.verify_and_apply_checkout("cs_test_abc")
    assert first["ok"] and first["credits"] == 60 and not first["already_applied"]
    assert again["ok"] and again["already_applied"]
    # Run count comes from our catalog, not the session's metadata.
    assert tmp_db.get_run_credits(42) == 60
    assert tmp_db.get_user_subscription(42)["tier"] == "free"


def test_return_flow_rejects_unknown_pack(tmp_db):
    import stripe_integration as si
    fake = MagicMock()
    fake.checkout.Session.retrieve.return_value = _session(
        {"user_id": "42", "kind": "credits", "pack_id": "runs_1000"},
    )
    with patch.object(si, "HAS_STRIPE", True), \
         patch.object(si, "STRIPE_SECRET_KEY", "sk_test_x"), \
         patch.object(si, "stripe", fake, create=True):
        res = si.verify_and_apply_checkout("cs_test_zzz")
    assert res["ok"] is False
    assert tmp_db.get_run_credits(42) == 0


# ── Landing-page pricing buttons ────────────────────────────────────────────

class _FakeSt:
    def __init__(self, user_id=None):
        self.session_state = {"user_id": user_id} if user_id else {}
        self.calls = []

    def rerun(self):
        self.calls.append(("rerun",))

    def __getattr__(self, name):
        return lambda *a, **k: self.calls.append((name, a))


def test_landing_paid_tier_signed_out_goes_to_sign_in_first():
    import landing
    fake = _FakeSt()
    with patch.object(landing, "st", fake):
        landing._start_tier_checkout("pro")
    assert fake.session_state["_pending_upgrade_tier"] == "pro"
    assert fake.session_state["_show_auth"] is True


def test_landing_paid_tier_signed_in_starts_checkout():
    import landing
    fake = _FakeSt(user_id=42)
    action = {"checkout_url": "https://pay/pro", "message": ""}
    with patch.object(landing, "st", fake), \
         patch.object(billing, "start_upgrade_flow", return_value=action) as up:
        landing._start_tier_checkout("pro")
    up.assert_called_once_with(42, "pro")
    assert any("https://pay/pro" in str(c) for c in fake.calls)


def test_pending_upgrade_resumes_after_sign_in():
    import landing
    fake = _FakeSt(user_id=42)
    fake.session_state["_pending_upgrade_tier"] = "team"
    with patch.object(billing, "start_upgrade_flow",
                      return_value={"checkout_url": None, "message": "no stripe"}) as up:
        landing.resume_pending_upgrade(fake, 42)
        landing.resume_pending_upgrade(fake, 42)
    up.assert_called_once_with(42, "team")
    assert "_pending_upgrade_tier" not in fake.session_state


def test_credit_is_held_at_reservation_so_it_cannot_be_spent_twice(tmp_db):
    """A run that needs a credit takes it when it starts: spending the same
    credit on a day pass mid-run is refused, and a failed run refunds it."""
    from production_optimization import QuotaEnforcer
    q = QuotaEnforcer()
    for _ in range(billing.PLANS["free"].monthly_run_limit):
        assert _run_once(q, 42)[0] is True
    tmp_db.add_run_credits(42, 2, source="grant-race")
    ok, _ = q.try_acquire_run(42)
    assert ok is True
    assert tmp_db.get_run_credits(42) == 1
    assert tmp_db.buy_feature_pass(42, "mock_review", 2, 24) is None
    q.release_run(42, success=True)
    assert tmp_db.get_run_credits(42) == 1
    ok, _ = q.try_acquire_run(42)
    assert ok is True and tmp_db.get_run_credits(42) == 0
    q.release_run(42, success=False)
    assert tmp_db.get_run_credits(42) == 1
