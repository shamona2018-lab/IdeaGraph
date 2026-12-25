"""Safe defaults: direct Anthropic URL, no shared semantic cache, share links
that expire and can be turned off, constant-time password checks."""
from __future__ import annotations

import importlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _config_value(name: str, env: dict) -> str:
    """Read a config value in a fresh interpreter with exactly this env
    (config reads .env, so point it at an empty directory)."""
    clean = {k: v for k, v in os.environ.items()
             if k not in ("ANTHROPIC_BASE_URL", "ENABLE_SEMANTIC_CACHE")}
    clean.update(env)
    out = subprocess.run(
        [sys.executable, "-c", f"import config; print(config.{name})"],
        cwd=str(ROOT), env=clean, capture_output=True, text=True, timeout=120,
    )
    assert out.returncode == 0, out.stderr
    return out.stdout.strip().splitlines()[-1]


# ── 1. Anthropic base URL ───────────────────────────────────────────────────

def test_claude_provider_default_is_direct_anthropic():
    import claude_provider
    assert claude_provider.DEFAULT_BASE_URL == "https://api.anthropic.com"
    c = claude_provider.ClaudeClient(api_key="sk-ant-test")
    assert c.base_url == "https://api.anthropic.com"
    assert c._is_direct_api


@pytest.mark.parametrize("value", [None, "", "   "])
def test_global_client_without_base_url_goes_direct(monkeypatch, value):
    import claude_provider
    import config
    monkeypatch.setattr(config, "PROVIDER", "anthropic", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    if value is None:
        monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    else:
        monkeypatch.setenv("ANTHROPIC_BASE_URL", value)
    try:
        client = claude_provider.get_claude_client(reload=True)
        assert client.base_url == "https://api.anthropic.com"
    finally:
        monkeypatch.undo()
        claude_provider.get_claude_client(reload=True)


def test_explicit_base_url_is_still_honoured(monkeypatch):
    """Existing setups that name a proxy (or Anthropic) keep working."""
    import claude_provider
    import config
    monkeypatch.setattr(config, "PROVIDER", "anthropic", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://aiprimetech.io/")
    try:
        client = claude_provider.get_claude_client(reload=True)
        assert client.base_url == "https://aiprimetech.io"
        assert not client._is_direct_api
    finally:
        monkeypatch.undo()
        claude_provider.get_claude_client(reload=True)


def test_config_base_url_default_and_override(tmp_path):
    assert _config_value("ANTHROPIC_BASE_URL", {}) == "https://api.anthropic.com"
    assert _config_value("ANTHROPIC_BASE_URL", {"ANTHROPIC_BASE_URL": ""}) == "https://api.anthropic.com"
    assert _config_value("ANTHROPIC_BASE_URL",
                         {"ANTHROPIC_BASE_URL": "https://api.anthropic.com"}) == "https://api.anthropic.com"
    assert _config_value("ANTHROPIC_BASE_URL",
                         {"ANTHROPIC_BASE_URL": "https://aiprimetech.io"}) == "https://aiprimetech.io"


def test_no_code_defaults_to_the_proxy():
    for name in ("config.py", "claude_provider.py", "agents/base_agent.py"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert '"https://aiprimetech.io")' not in text
        assert 'DEFAULT_BASE_URL = "https://aiprimetech.io"' not in text


# ── 2. Semantic cache ───────────────────────────────────────────────────────

def test_semantic_cache_off_by_default():
    assert _config_value("ENABLE_SEMANTIC_CACHE", {}) == "False"
    assert _config_value("ENABLE_SEMANTIC_CACHE", {"ENABLE_SEMANTIC_CACHE": "true"}) == "True"


# ── 3. Share links ──────────────────────────────────────────────────────────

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
    monkeypatch.delenv("SHARE_LINK_TTL_DAYS", raising=False)
    _drop_cached_conn(_db)
    _db.init_db()
    with _db._lock:
        conn = _db._get_conn()
        for uid in (42, 43):
            conn.execute("INSERT INTO users (id, username, password_hash, salt) "
                         "VALUES (?, ?, 'x', 'x')", (uid, f"user{uid}"))
        conn.commit()
    yield _db
    _drop_cached_conn(_db)


def _age(db, token, days):
    with db._lock:
        conn = db._get_conn()
        conn.execute(
            "UPDATE share_tokens SET created_at = datetime('now', ?), "
            "expires_at = CASE WHEN expires_at IS NULL THEN NULL "
            "ELSE datetime(expires_at, ?) END WHERE token = ?",
            (f"-{days} days", f"-{days} days", token),
        )
        conn.commit()


IDEA = {"title": "Secret idea", "method": "m"}


def test_new_share_link_has_expiry_and_works(tmp_db):
    tok = tmp_db.create_share_token(42, IDEA, "topic")
    got = tmp_db.get_shared_idea(tok)
    assert got and got["idea"]["title"] == "Secret idea"
    links = tmp_db.list_share_links(42)
    assert [l["token"] for l in links] == [tok]
    assert links[0]["expires_at"]


def test_share_link_expires(tmp_db):
    tok = tmp_db.create_share_token(42, IDEA, "topic")
    _age(tmp_db, tok, 91)
    assert tmp_db.get_shared_idea(tok) is None
    assert tmp_db.like_shared_idea(tok) == 0 or tmp_db.get_shared_idea(tok) is None
    assert tok not in [r["token"] for r in tmp_db.get_top_shared_ideas(50)]
    assert tok not in [r["token"] for r in tmp_db.get_top_shared_metadata(50)]
    assert tmp_db.list_share_links(42) == []


def test_old_links_without_expiry_follow_ttl(tmp_db):
    tok = tmp_db.create_share_token(42, IDEA, "topic")
    with tmp_db._lock:
        conn = tmp_db._get_conn()
        conn.execute("UPDATE share_tokens SET expires_at = NULL, "
                     "created_at = datetime('now', '-10 days') WHERE token = ?", (tok,))
        conn.commit()
    assert tmp_db.get_shared_idea(tok) is not None
    _age(tmp_db, tok, 100)
    assert tmp_db.get_shared_idea(tok) is None


def test_ttl_zero_means_never_expire(tmp_db, monkeypatch):
    monkeypatch.setenv("SHARE_LINK_TTL_DAYS", "0")
    tok = tmp_db.create_share_token(42, IDEA, "topic")
    _age(tmp_db, tok, 5000)
    assert tmp_db.get_shared_idea(tok) is not None


def test_owner_can_revoke_others_cannot(tmp_db):
    tok = tmp_db.create_share_token(42, IDEA, "topic")
    assert tmp_db.revoke_share_token(43, tok) is False
    assert tmp_db.get_shared_idea(tok) is not None
    assert tmp_db.revoke_share_token(42, tok) is True
    assert tmp_db.get_shared_idea(tok) is None
    assert tok not in [r["token"] for r in tmp_db.get_top_shared_ideas(50)]


def test_revoke_all(tmp_db):
    a = tmp_db.create_share_token(42, IDEA, "a")
    b = tmp_db.create_share_token(42, IDEA, "b")
    c = tmp_db.create_share_token(43, IDEA, "c")
    assert tmp_db.revoke_all_share_tokens(42) == 2
    assert tmp_db.get_shared_idea(a) is None and tmp_db.get_shared_idea(b) is None
    assert tmp_db.get_shared_idea(c) is not None


def test_trending_skips_revoked(tmp_db, monkeypatch):
    import growth
    monkeypatch.setattr(growth, "db", tmp_db, raising=False)
    live = tmp_db.create_share_token(42, IDEA, "live")
    dead = tmp_db.create_share_token(42, IDEA, "dead")
    tmp_db.revoke_share_token(42, dead)
    tokens = [r.get("token") for r in growth.get_trending_ideas(50)]
    assert live in tokens and dead not in tokens


# ── 4. Password checks ──────────────────────────────────────────────────────

def test_password_check_is_constant_time(tmp_db, monkeypatch):
    import hmac
    calls = []
    real = hmac.compare_digest

    def spy(a, b):
        calls.append(1)
        return real(a, b)
    monkeypatch.setattr(tmp_db.hmac, "compare_digest", spy)
    uid = tmp_db.register_user("alice", "pw123456")
    assert tmp_db.login_user("alice", "pw123456") == uid
    assert tmp_db.login_user("alice", "wrong") is None
    assert calls
    assert tmp_db.change_password(uid, "wrong", "new-password-123")["ok"] is False
    assert tmp_db.change_password(uid, "pw123456", "new-password-123")["ok"] is True
    assert tmp_db.login_user("alice", "new-password-123") == uid
