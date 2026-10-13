"""Tests for the `local` provider (Ollama / LM Studio / llama.cpp server)
and its preflight check. The end-to-end test talks to tools/stub_llm,
which serves the same OpenAI-compatible API on localhost."""
from __future__ import annotations

import importlib
import json
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_local_is_a_supported_free_provider():
    import config
    assert "local" in config.SUPPORTED_PROVIDERS
    assert config.COST_RATES["local"] == {"input": 0.0, "output": 0.0}
    assert config._DEFAULT_MODELS["local"]


def test_local_credentials_need_no_key(monkeypatch):
    monkeypatch.delenv("LOCAL_LLM_API_KEY", raising=False)
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:1234/v1")
    from claude_provider import _provider_credentials
    key, base, model = _provider_credentials("local")
    assert key  # placeholder, so the client counts as configured
    assert base == "http://127.0.0.1:1234/v1"
    assert model


def test_agent_client_points_at_local_server(monkeypatch):
    import config
    from agents.base_agent import BaseAgent
    monkeypatch.setattr(config, "LOCAL_LLM_BASE_URL", "http://127.0.0.1:1234/v1", raising=False)
    client = BaseAgent._build_client_for_provider("local")
    assert str(client.base_url).rstrip("/") == "http://127.0.0.1:1234/v1"


def test_admin_dashboard_knows_local():
    import admin_dashboard
    assert "local" in admin_dashboard._PROVIDER_META
    assert "local" in admin_dashboard._PROVIDER_KEY_NAMES


def test_local_provider_end_to_end_against_stub_server(monkeypatch):
    """A real HTTP round trip through the dispatcher to a local server."""
    from tools import stub_llm
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = stub_llm.serve(port)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", f"http://127.0.0.1:{port}/v1")
    try:
        from claude_provider import OpenAICompatClient, _provider_credentials
        key, base, model = _provider_credentials("local")
        client = OpenAICompatClient(
            api_key=key, model=model, base_url=base, provider_name="local",
        )
        resp = client.call(
            system="Topic: offline ideation\nReturn JSON:\n{\n \"title\": \"<t>\"\n}",
            user="go", json_mode=True,
        )
        assert resp.success, resp.error
        assert json.loads(resp.text)["title"].startswith("[stub]")
    finally:
        srv.shutdown()


# ── preflight ───────────────────────────────────────────────────────────────

def test_preflight_local_server_reachable():
    import preflight
    chk = preflight.check_local_server(
        {"LOCAL_LLM_BASE_URL": "http://h:1/v1/"},
        get=lambda url, timeout: SimpleNamespace(status_code=200),
    )
    assert chk.status == preflight.PASS


def test_preflight_local_server_down_is_a_warning_with_a_fix():
    import preflight

    def boom(url, timeout):
        raise ConnectionError("refused")

    chk = preflight.check_local_server({}, get=boom)
    assert chk.status == preflight.WARN
    assert "ollama serve" in chk.fix


def test_preflight_provider_local_needs_no_key(monkeypatch):
    import preflight
    monkeypatch.setattr(
        preflight, "check_local_server",
        lambda env: preflight.Check("provider", preflight.PASS, "ok"),
    )
    checks = preflight.check_provider({"IDEAGRAPH_PROVIDER": "local", "IDEAGRAPH_MODEL": "llama3.1"})
    assert [c.status for c in checks] == [preflight.PASS]
