"""Tests for personal API keys and metered REST API runs (api.py).
The pipeline itself is replaced by a stub, so no LLM is called."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

import api  # noqa: E402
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
    monkeypatch.delenv("ADMIN_USER_IDS", raising=False)
    _drop_cached_conn(_db)
    _db.init_db()
    with _db._lock:
        conn = _db._get_conn()
        for uid in (1, 42, 43):
            conn.execute(
                "INSERT INTO users (id, username, password_hash, salt) "
                "VALUES (?, ?, 'x', 'x')", (uid, f"user{uid}"),
            )
        conn.commit()
    yield _db
    _drop_cached_conn(_db)


@pytest.fixture()
def client(tmp_db, monkeypatch):
    """API with a stub pipeline, an operator token, and no anonymous access."""
    def fake_pipeline(run_id, params):
        with api._RUNS_LOCK:
            api._RUNS[run_id]["status"] = "completed"
            api._RUNS[run_id]["results"] = {"ideas": [{"title": "[stub] idea"}]}
            api._RUNS[run_id]["completed_at"] = time.time()

    monkeypatch.setattr(api, "_run_pipeline_bg", fake_pipeline)
    monkeypatch.setattr(api, "_API_BEARER_TOKEN", "op-secret")
    with api._RUNS_LOCK:
        api._RUNS.clear()
    from production_optimization import get_quota_enforcer, get_rate_limiter
    get_quota_enforcer().clear()
    try:
        get_rate_limiter().reset()
    except Exception:
        pass
    yield TestClient(api.app)
    with api._RUNS_LOCK:
        api._RUNS.clear()


def _set_team(db, uid):
    db.get_user_subscription(uid)  # creates the free-tier row
    db.update_subscription(uid, tier="team")


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _wait_done(client, run_id, token):
    for _ in range(100):
        r = client.get(f"/api/status/{run_id}", headers=_auth(token))
        if r.json()["status"] in ("completed", "error"):
            return r.json()
        time.sleep(0.02)
    raise AssertionError("run never finished")


def _start(client, token, **extra):
    return client.post("/api/run", json={"topic": "graph neural nets", **extra},
                       headers=_auth(token))


# ── keys ────────────────────────────────────────────────────────────────────

def test_api_keys_are_hashed_listed_and_revocable(tmp_db):
    key = tmp_db.create_api_key(42, "laptop")
    assert key.startswith("ig_")
    assert tmp_db.user_for_api_key(key) == 42
    listed = tmp_db.list_api_keys(42)
    assert len(listed) == 1 and listed[0]["label"] == "laptop"
    assert key not in str(listed)  # only the prefix is ever returned
    with tmp_db._lock:
        stored = tmp_db._get_conn().execute("SELECT key_hash FROM api_keys").fetchone()[0]
    assert stored != key
    assert tmp_db.revoke_api_key(43, listed[0]["id"]) is False  # not theirs
    assert tmp_db.revoke_api_key(42, listed[0]["id"]) is True
    assert tmp_db.user_for_api_key(key) is None


def test_api_access_is_a_team_feature():
    assert billing.required_tier("api_access") == "team"


# ── auth ────────────────────────────────────────────────────────────────────

def test_no_token_is_rejected_when_operator_token_set(client):
    assert client.post("/api/run", json={"topic": "x y z"}).status_code == 401
    assert client.get("/api/runs").status_code == 401
    assert client.get("/api/results/abc").status_code == 401


def test_bad_token_is_rejected(client):
    assert _start(client, "ig_not-a-real-key").status_code == 401


def test_anonymous_allowed_only_in_dev_mode(monkeypatch):
    monkeypatch.setattr(api, "_API_BEARER_TOKEN", "")
    monkeypatch.delenv("API_ALLOW_ANONYMOUS", raising=False)
    assert api._allow_anonymous() is True
    monkeypatch.setenv("API_ALLOW_ANONYMOUS", "0")
    assert api._allow_anonymous() is False


# ── metering ────────────────────────────────────────────────────────────────

def test_free_plan_key_gets_upgrade_message(client, tmp_db):
    key = tmp_db.create_api_key(42)
    r = _start(client, key)
    assert r.status_code == 403
    assert "Team" in r.json()["detail"]


def test_team_key_run_counts_against_monthly_runs(client, tmp_db):
    _set_team(tmp_db, 42)
    key = tmp_db.create_api_key(42)
    r = _start(client, key)
    assert r.status_code == 200, r.text
    run_id = r.json()["run_id"]
    assert _wait_done(client, run_id, key)["status"] == "completed"
    for _ in range(50):
        if tmp_db.get_user_subscription(42)["runs_this_month"] == 1:
            break
        time.sleep(0.02)
    assert tmp_db.get_user_subscription(42)["runs_this_month"] == 1
    ideas = client.get(f"/api/ideas/{run_id}", headers=_auth(key)).json()
    assert ideas["ideas_count"] == 1


def test_key_over_quota_gets_402(client, tmp_db):
    _set_team(tmp_db, 42)
    with tmp_db._lock:
        conn = tmp_db._get_conn()
        conn.execute(
            "UPDATE subscriptions SET runs_this_month = 500, runs_period = ? "
            "WHERE user_id = 42", (tmp_db._current_period(),),
        )
        conn.commit()
    key = tmp_db.create_api_key(42)
    r = _start(client, key)
    assert r.status_code == 402
    assert "extra runs" in r.json()["detail"]


def test_key_cannot_switch_server_provider(client, tmp_db):
    _set_team(tmp_db, 42)
    key = tmp_db.create_api_key(42)
    assert _start(client, key, provider="openai").status_code == 400
    assert tmp_db.get_user_subscription(42)["runs_this_month"] == 0


def test_operator_runs_are_unmetered_and_see_everything(client, tmp_db):
    _set_team(tmp_db, 42)
    user_key = tmp_db.create_api_key(42)
    user_run = _start(client, user_key).json()["run_id"]
    op_run = _start(client, "op-secret").json()["run_id"]
    _wait_done(client, op_run, "op-secret")
    listed = {r["run_id"] for r in client.get("/api/runs", headers=_auth("op-secret")).json()}
    assert {user_run, op_run} <= listed


# ── isolation ───────────────────────────────────────────────────────────────

def test_keys_only_see_their_own_runs(client, tmp_db):
    for uid in (42, 43):
        _set_team(tmp_db, uid)
    k42, k43 = tmp_db.create_api_key(42), tmp_db.create_api_key(43)
    run42 = _start(client, k42).json()["run_id"]
    _wait_done(client, run42, k42)
    assert client.get(f"/api/status/{run42}", headers=_auth(k43)).status_code == 404
    assert client.get(f"/api/results/{run42}", headers=_auth(k43)).status_code == 404
    assert client.get(f"/api/ideas/{run42}", headers=_auth(k43)).status_code == 404
    assert client.get("/api/runs", headers=_auth(k43)).json() == []
    assert [r["run_id"] for r in client.get("/api/runs", headers=_auth(k42)).json()] == [run42]


def test_anonymous_only_from_this_machine(monkeypatch):
    """With no operator token, tokenless calls work locally but not from
    another host or through a reverse proxy."""
    monkeypatch.setattr(api, "_API_BEARER_TOKEN", "")
    monkeypatch.delenv("API_ALLOW_ANONYMOUS", raising=False)
    assert api._allow_anonymous("127.0.0.1") is True
    assert api._allow_anonymous("203.0.113.9") is False
    assert api._allow_anonymous("127.0.0.1", forwarded=True) is False
