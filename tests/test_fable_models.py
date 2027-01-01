"""Fable 5 / Fable 5.1 handling in the native Claude provider."""
from unittest.mock import MagicMock, patch

import config
import intelligence
from claude_provider import (
    AVAILABLE_MODELS, CLAUDE_MODEL_LABELS, CLAUDE_PRICING, FALLBACK_BETA,
    RECOMMENDED_MODEL, THINKING_MIN_MAX_TOKENS, ClaudeClient,
)

DIRECT = "https://api.anthropic.com"


def _ok(text="hi", model="claude-fable-5-1", stop="end_turn", **extra):
    r = MagicMock()
    r.status_code = 200
    r.json.return_value = {
        "model": model, "stop_reason": stop,
        "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": text}],
        "usage": {"input_tokens": 1000, "output_tokens": 1000}, **extra,
    }
    return r


def _call(model, base_url=DIRECT, resp=None, **kw):
    c = ClaudeClient(api_key="sk-ant-x", model=model, base_url=base_url)
    with patch.object(c._session, "post", return_value=resp or _ok(model=model)) as post:
        out = c.call(system="s", user="u", **kw)
    return out, post.call_args.kwargs


def test_both_fable_models_listed_and_priced():
    for m in ("claude-fable-5-1", "claude-fable-5"):
        assert m in AVAILABLE_MODELS
        assert CLAUDE_PRICING[m]["input"] == 10.0
        assert CLAUDE_PRICING[m]["output"] == 50.0
        assert m in CLAUDE_MODEL_LABELS
    assert CLAUDE_PRICING["claude-fable-5-1"]["cache_read"] == 0.25
    assert CLAUDE_PRICING["claude-fable-5"]["cache_read"] == 1.00
    assert RECOMMENDED_MODEL == "claude-fable-5-2"
    assert "recommended" in CLAUDE_MODEL_LABELS[RECOMMENDED_MODEL].lower()


def test_fable_request_omits_temperature_and_sets_effort():
    for m in ("claude-fable-5-1", "claude-fable-5"):
        _, kw = _call(m, max_tokens=700, temperature=0.4)
        body = kw["json"]
        assert "temperature" not in body
        assert "thinking" not in body
        assert body["output_config"] == {"effort": "medium"}
        assert body["max_tokens"] >= THINKING_MIN_MAX_TOKENS
        assert kw["timeout"] >= 600


def test_effort_env_override(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_CLAUDE_EFFORT", "high")
    _, kw = _call("claude-fable-5-1")
    assert kw["json"]["output_config"]["effort"] == "high"
    monkeypatch.setenv("IDEAGRAPH_CLAUDE_EFFORT", "bogus")
    _, kw = _call("claude-fable-5-1")
    assert kw["json"]["output_config"]["effort"] == "medium"


def test_fable_5_1_asks_for_fallbacks_only_on_direct_api():
    _, kw = _call("claude-fable-5-1")
    assert kw["json"]["fallbacks"] == "default"
    assert FALLBACK_BETA in kw["headers"]["anthropic-beta"]
    _, kw = _call("claude-fable-5-1", base_url="https://aiprimetech.io")
    assert "fallbacks" not in kw["json"]
    _, kw = _call("claude-fable-5")
    assert "fallbacks" not in kw["json"]


def test_other_models_unchanged():
    _, kw = _call("claude-sonnet-4-6", max_tokens=700, temperature=0.4)
    body = kw["json"]
    assert body["temperature"] == 0.4
    assert body["max_tokens"] == 700
    assert "output_config" not in body and "fallbacks" not in body


def test_text_extracted_past_thinking_block_and_priced():
    r, _ = _call("claude-fable-5-1")
    assert r.success and r.text == "hi"
    assert abs(r.cost_usd - (1000 * 10 + 1000 * 50) / 1e6) < 1e-9


def test_reply_served_by_fallback_priced_as_fallback():
    r, _ = _call("claude-fable-5-1", resp=_ok(model="claude-opus-4-8"))
    assert abs(r.cost_usd - (1000 * 5 + 1000 * 25) / 1e6) < 1e-9


def test_refusal_without_text_is_a_failure():
    resp = _ok(text="", stop="refusal", stop_details={"category": "cyber"})
    r, _ = _call("claude-fable-5-1", resp=resp)
    assert not r.success
    assert "refusal" in r.error and "cyber" in r.error


def test_cost_rates_per_claude_model(monkeypatch):
    assert config.cost_rates("anthropic", "claude-fable-5-1") == {"input": 10.0, "output": 50.0}
    assert config.cost_rates("anthropic", "claude-haiku-4-5") == {"input": 1.0, "output": 5.0}
    assert config.cost_rates("anthropic", "unknown") == config.COST_RATES["anthropic"]
    monkeypatch.setattr(config, "PROVIDER", "anthropic")
    monkeypatch.setattr(config, "MODEL", "claude-fable-5")
    assert config.cost_rates()["output"] == 50.0


def test_run_estimate_uses_fable_price():
    kw = dict(budget_usd=1000, iterations=3, provider="anthropic")
    sonnet = intelligence.predict_run_cost(**kw, model="claude-sonnet-4-6")["estimated_cost_usd"]
    fable = intelligence.predict_run_cost(**kw, model="claude-fable-5-1")["estimated_cost_usd"]
    assert fable > 3 * sonnet


def test_fable_5_2_and_opus_5_6_listed_and_priced():
    assert CLAUDE_PRICING["claude-fable-5-2"] == {
        "input": 8.0, "output": 40.0, "cache_read": 0.20, "cache_write": 10.00}
    assert CLAUDE_PRICING["claude-opus-5-6"] == {
        "input": 4.0, "output": 20.0, "cache_read": 0.20, "cache_write": 5.00}
    for m in ("claude-fable-5-2", "claude-opus-5-6"):
        assert m in AVAILABLE_MODELS and m in CLAUDE_MODEL_LABELS
    assert AVAILABLE_MODELS[0] == "claude-fable-5-2"
    assert config.cost_rates("anthropic", "claude-opus-5-6") == {"input": 4.0, "output": 20.0}


def test_new_models_always_think_and_ask_for_fallbacks():
    for m in ("claude-fable-5-2", "claude-opus-5-6"):
        _, kw = _call(m, max_tokens=700, temperature=0.4)
        body = kw["json"]
        assert "temperature" not in body and "thinking" not in body
        assert body["output_config"] == {"effort": "medium"}
        assert body["max_tokens"] >= THINKING_MIN_MAX_TOKENS
        assert kw["timeout"] >= 600
        assert body["fallbacks"] == "default"
        assert FALLBACK_BETA in kw["headers"]["anthropic-beta"]
        _, kw = _call(m, base_url="https://aiprimetech.io")
        assert "fallbacks" not in kw["json"]


def test_opus_5_6_priced_and_fallback_to_opus_5_5_priced():
    r, _ = _call("claude-opus-5-6")
    assert abs(r.cost_usd - (1000 * 4 + 1000 * 20) / 1e6) < 1e-9
    r, _ = _call("claude-fable-5-2", resp=_ok(model="claude-opus-5-5"))
    assert abs(r.cost_usd - (1000 * 4 + 1000 * 20) / 1e6) < 1e-9
