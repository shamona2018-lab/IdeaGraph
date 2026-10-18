"""Tests for preflight.py — all env-driven, no network."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import preflight as pf


def test_python_and_required_modules_pass_here():
    assert pf.check_python().status == pf.PASS
    assert pf.check_required_modules().status == pf.PASS


@pytest.mark.parametrize("env,status,needle", [
    ({}, pf.FAIL, "no usable API key"),                       # defaults to deepseek, no key
    ({"DEEPSEEK_API_KEY": "sk-realkey123"}, pf.WARN, "by default"),
    ({"IDEAGRAPH_PROVIDER": "nope"}, pf.FAIL, "Unknown provider"),
    ({"IDEAGRAPH_PROVIDER": "deepseek", "DEEPSEEK_API_KEY": "sk-xxxxxxxx"}, pf.FAIL, "no usable API key"),
    ({"IDEAGRAPH_PROVIDER": "deepseek", "DEEPSEEK_API_KEY": "sk-realkey123", "IDEAGRAPH_MODEL": "deepseek-chat"},
     pf.PASS, "configured"),
    # Names the app actually reads (claude_provider._provider_credentials).
    ({"IDEAGRAPH_PROVIDER": "azure", "AZURE_API_KEY": "az-realkey123"}, pf.PASS, "configured"),
    ({"IDEAGRAPH_PROVIDER": "kimi", "MOONSHOT_API_KEY": "mk-realkey123"}, pf.PASS, "configured"),
    ({"IDEAGRAPH_PROVIDER": "xai", "GROK_API_KEY": "xai-realkey123"}, pf.PASS, "configured"),
    ({"IDEAGRAPH_PROVIDER": "claude", "ANTHROPIC_API_KEY": "sk-ant-realkey123"}, pf.PASS, "configured"),
])
def test_provider_check(env, status, needle, monkeypatch):
    monkeypatch.setattr(pf, "_app_resolved_key", lambda provider: "")   # hermetic
    checks = pf.check_provider(env)
    assert checks[0].status == status
    assert needle in checks[0].title
    # Secrets never leak into the output.
    for c in checks:
        assert "realkey" not in c.title + c.detail + c.fix


def test_provider_uses_app_resolver_when_env_mapping_lacks_key(monkeypatch):
    monkeypatch.setattr(pf, "_app_resolved_key", lambda provider: "sk-fromapp123")
    checks = pf.check_provider({"IDEAGRAPH_PROVIDER": "groq"})
    assert checks[0].status == pf.PASS


def test_provider_model_warning():
    checks = pf.check_provider({"IDEAGRAPH_PROVIDER": "openai", "OPENAI_API_KEY": "sk-abc123"})
    assert any(c.id == "model" and c.status == pf.WARN for c in checks)


def test_public_url_rules():
    assert pf.check_public_url({}, production=False).status == pf.PASS
    assert pf.check_public_url({"APP_BASE_URL": "http://localhost:8510"}, True).status == pf.FAIL
    assert pf.check_public_url({"APP_BASE_URL": "http://example.com"}, True).status == pf.WARN
    assert pf.check_public_url({"APP_BASE_URL": "https://ideagraph.app"}, True).status == pf.PASS


def test_admin_and_billing():
    assert pf.check_admin({}, production=False).status == pf.PASS
    assert pf.check_admin({}, production=True).status == pf.WARN
    assert pf.check_admin({"ADMIN_USER_IDS": "1"}, True).status == pf.PASS
    assert pf.check_billing({}).status == pf.PASS
    assert pf.check_billing({"STRIPE_SECRET_KEY": "sk_test_1"}).status == pf.WARN
    ok = pf.check_billing({"STRIPE_SECRET_KEY": "sk_live_1", "STRIPE_PRICE_PRO": "p", "STRIPE_PRICE_TEAM": "t",
                           "STRIPE_PRICE_ENTERPRISE": "e"})
    assert ok.status == pf.PASS and "live" in ok.title


def test_secret_hygiene_in_this_repo():
    root = Path(pf.__file__).resolve().parent
    checks = pf.check_secret_hygiene(root)
    bad = [c for c in checks if c.status == pf.FAIL]
    assert not bad, [c.title for c in bad]


def test_writable_tmp(tmp_path):
    checks = pf.check_writable(tmp_path)
    assert all(c.status == pf.PASS for c in checks)
    assert (tmp_path / "data").is_dir() and (tmp_path / "output").is_dir()


def test_run_checks_and_summary(tmp_path, monkeypatch):
    env = {"IDEAGRAPH_PROVIDER": "deepseek", "DEEPSEEK_API_KEY": "sk-good", "IDEAGRAPH_MODEL": "m",
           "APP_BASE_URL": "https://x.app", "ADMIN_USER_IDS": "1"}
    monkeypatch.setattr(pf, "check_database", lambda root: pf.Check("db", pf.PASS, "stub"))
    monkeypatch.setattr(pf, "check_secret_hygiene", lambda root: [])
    (tmp_path / ".streamlit").mkdir()
    (tmp_path / ".streamlit" / "config.toml").write_text('[client]\nshowErrorDetails = "none"\n')
    checks = pf.run_checks(production=True, env=env, root=tmp_path)
    s = pf.summarize(checks)
    assert s["fail"] == 0 and s["ready"] is True
    assert {c.id for c in checks} >= {"python", "deps", "provider", "db", "url", "admin", "billing",
                                      "st:errors", "st:xsrf", "ratelimit", "dockerignore"}
    assert not any(c.id.startswith("net:") for c in checks)


def test_main_exit_codes(monkeypatch, capsys, tmp_path):
    good = [pf.Check("a", pf.PASS, "ok")]
    warn = [pf.Check("a", pf.WARN, "hmm", fix="do x")]
    bad = [pf.Check("a", pf.FAIL, "broken", "why", "fix it")]
    monkeypatch.setattr(pf, "run_checks", lambda **kw: good)
    assert pf.main([]) == 0
    monkeypatch.setattr(pf, "run_checks", lambda **kw: warn)
    assert pf.main([]) == 0
    assert pf.main(["--strict"]) == 2
    monkeypatch.setattr(pf, "run_checks", lambda **kw: bad)
    assert pf.main([]) == 1
    out = capsys.readouterr().out
    assert "fix: fix it" in out and "NOT READY" in out
    assert pf.main(["--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["fail"] == 1 and payload["checks"][0]["id"] == "a"


# ── Production hardening ────────────────────────────────────────────────────

REPO = Path(pf.__file__).resolve().parent


def _write_cfg(root, body):
    (root / ".streamlit").mkdir(exist_ok=True)
    (root / ".streamlit" / "config.toml").write_text(body)


def _by_id(checks):
    return {c.id: c for c in checks}


def test_repo_streamlit_config_hides_errors_and_keeps_xsrf():
    checks = _by_id(pf.check_streamlit_config(REPO, {}, production=True))
    assert checks["st:errors"].status == pf.PASS
    assert checks["st:xsrf"].status == pf.PASS


def test_streamlit_config_missing_means_full_details(tmp_path):
    checks = _by_id(pf.check_streamlit_config(tmp_path, {}, production=True))
    assert checks["st:errors"].status == pf.FAIL
    assert _by_id(pf.check_streamlit_config(tmp_path, {}, production=False))["st:errors"].status == pf.WARN


@pytest.mark.parametrize("value,status", [("none", pf.PASS), ("type", pf.PASS), ("full", pf.FAIL),
                                          ("stacktrace", pf.FAIL)])
def test_streamlit_config_values(tmp_path, value, status):
    _write_cfg(tmp_path, f'[client]\nshowErrorDetails = "{value}"\n')
    assert _by_id(pf.check_streamlit_config(tmp_path, {}, True))["st:errors"].status == status


def test_streamlit_env_override_wins(tmp_path):
    _write_cfg(tmp_path, '[client]\nshowErrorDetails = "none"\n')
    env = {"STREAMLIT_CLIENT_SHOW_ERROR_DETAILS": "full"}
    c = _by_id(pf.check_streamlit_config(tmp_path, env, True))["st:errors"]
    assert c.status == pf.FAIL and "STREAMLIT_CLIENT_SHOW_ERROR_DETAILS" in c.detail


def test_streamlit_xsrf_off_and_bad_toml(tmp_path):
    _write_cfg(tmp_path, '[client]\nshowErrorDetails = "none"\n[server]\nenableXsrfProtection = false\n')
    assert _by_id(pf.check_streamlit_config(tmp_path, {}, True))["st:xsrf"].status == pf.FAIL
    _write_cfg(tmp_path, "[client\nbroken")
    assert pf.check_streamlit_config(tmp_path, {}, True)[0].status == pf.FAIL


@pytest.mark.parametrize("env,prod,status", [
    ({}, True, pf.PASS),
    ({"IDEAGRAPH_RUNS_PER_HOUR": "10"}, True, pf.PASS),
    ({"IDEAGRAPH_RUNS_PER_HOUR": "0"}, True, pf.WARN),
    ({"IDEAGRAPH_RUNS_PER_HOUR": "0"}, False, pf.PASS),
    ({"IDEAGRAPH_SWARM_RUNS_PER_HOUR": "-1"}, True, pf.WARN),
    ({"IDEAGRAPH_RUNS_PER_HOUR": "0", "IDEAGRAPH_SWARM_RUNS_PER_HOUR": "5",
      "IDEAGRAPH_PIPELINE_RUNS_PER_HOUR": "5"}, True, pf.PASS),
])
def test_rate_limit_check(env, prod, status):
    assert pf.check_rate_limit(env, prod).status == status


def test_repo_dockerignore_is_safe():
    assert pf.check_dockerignore(REPO, production=True).status == pf.PASS
    rules = (REPO / ".dockerignore").read_text().splitlines()
    # Reference data the app ships with must still be copied.
    assert not pf.dockerignore_excludes(rules, "data/crossval/crossval100.jsonl")
    assert not pf.dockerignore_excludes(rules, ".env.example")
    assert not pf.dockerignore_excludes(rules, "app.py")


@pytest.mark.parametrize("rules,rel,excluded", [
    (["*.db"], "data/ideagraph.db", False),          # root-anchored like Docker
    (["**/*.db"], "data/ideagraph.db", True),
    (["data/*.db"], "data/ideagraph.db", True),
    (["data/"], "data/.session_recovery.json", True),
    ([".env*", "!.env.example"], ".env.example", False),
    ([".env*", "!.env.example"], ".env", True),
    (["# .env", ""], ".env", False),
])
def test_dockerignore_matcher(rules, rel, excluded):
    assert pf.dockerignore_excludes(rules, rel) is excluded


def test_dockerignore_missing_or_leaky(tmp_path):
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim\n")
    assert pf.check_dockerignore(tmp_path, production=True).status == pf.FAIL
    (tmp_path / ".dockerignore").write_text(".env\n")
    c = pf.check_dockerignore(tmp_path, production=False)
    assert c.status == pf.WARN and "data/ideagraph.db" in c.detail
    (tmp_path / ".dockerignore").write_text(".env\n**/*.db\ndata/.session_recovery.json\ndata/.remember_token.json\n")
    assert pf.check_dockerignore(tmp_path, production=True).status == pf.PASS
