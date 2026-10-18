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
    checks = pf.run_checks(production=True, env=env, root=tmp_path)
    s = pf.summarize(checks)
    assert s["fail"] == 0 and s["ready"] is True
    assert {c.id for c in checks} >= {"python", "deps", "provider", "db", "url", "admin", "billing"}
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
