"""Round 10, open-weight models: a model on the user's own computer (Ollama,
LM Studio, llama.cpp) thinks before it answers, refuses some request fields
and is slow. A small stand-in server on this machine plays those parts."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

import claude_provider as cp
import config
import gap_judge
import novelty_swarm as ns
import preflight
import speed_optimizer
from agents import base_agent

THINK = "<think>\nA draft: {\"title\": \"wrong\"}\n</think>\n\n"
GOOD = '{"title": "right"}'


class Server:
    """answer(body) -> (status, message dict or error text)"""

    def __init__(self):
        self.seen, self.answer, self.delay = [], lambda body: (200, {"content": GOOD}), 0.0
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.seen.append(body)
                time.sleep(outer.delay)
                code, msg = outer.answer(body)
                out = {"error": msg} if code != 200 else {
                    "choices": [{"index": 0, "message": {"role": "assistant", **msg}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
                raw = json.dumps(out).encode()
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except OSError:
                    pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.http.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.http.server_port}/v1"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    s = Server()
    yield s
    s.http.shutdown()


def _client(server, provider="local", **kw):
    return cp.OpenAICompatClient(api_key="k", model="qwen3.5:9b", base_url=server.url, provider_name=provider, **kw)


@pytest.fixture
def agent(server, monkeypatch):
    monkeypatch.setattr(config, "PROVIDER", "local")
    monkeypatch.setattr(config, "MODEL", "qwen3.5:9b")
    monkeypatch.setattr(config, "LOCAL_LLM_BASE_URL", server.url)
    monkeypatch.setattr(base_agent, "_DISK_CACHE", None)
    monkeypatch.setattr(base_agent, "_REFUSED_FIELDS", {})
    base_agent.reset_caches()
    yield base_agent.BaseAgent()
    base_agent.reset_caches()


# ── 1. thinking ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,want", [
    (THINK + GOOD, GOOD),
    ("<think>it never ends {\"title\": \"wrong\"}", ""),
    ("Opened in the prompt.\n</think>\n\n" + GOOD, GOOD),
    (GOOD, GOOD),
    ('{"title": "What a </think>\\n tag does"}', '{"title": "What a </think>\\n tag does"}'),
    ("The tag <think> opens it and </think>\n closes it.", "The tag <think> opens it and </think>\n closes it."),
    (None, ""),
])
def test_the_thinking_block_is_removed(raw, want):
    assert cp.strip_thinking(raw) == want


def test_a_thinking_model_gives_its_answer_and_room_to_write_it(server):
    server.answer = lambda b: (200, {"content": THINK + GOOD})
    r = _client(server).call(system="s", user="u", max_tokens=400, json_mode=True)
    assert r.success and r.text == GOOD
    assert server.seen[0]["max_tokens"] == 8192
    assert server.seen[0]["reasoning_effort"] == "none"
    assert server.seen[0]["chat_template_kwargs"] == {"enable_thinking": False}


@pytest.mark.parametrize("message,word", [
    ({"content": "<think>on and on"}, "thinking"),
    ({"content": "", "reasoning_content": "on and on"}, "thinking"),
    ({"content": ""}, "empty"),
])
def test_no_answer_is_a_failure_with_a_reason(server, message, word):
    server.answer = lambda b: (200, message)
    r = _client(server).call(system="s", user="u")
    assert r.success is False and r.text == "" and word in r.error


def test_hosted_requests_are_unchanged(server):
    _client(server, provider="deepseek").call(system="s", user="u", max_tokens=400, json_mode=True)
    body = server.seen[0]
    assert body["max_tokens"] == 400
    assert "reasoning_effort" not in body and "chat_template_kwargs" not in body


def test_a_long_free_answer_may_think(server):
    _client(server).call(system="s", user="u", max_tokens=3000)
    assert "reasoning_effort" not in server.seen[0]


# ── 2. refused fields ──────────────────────────────────────────────────────

def _lmstudio(body):
    if "response_format" in body:
        return 400, "'response_format.type' must be 'json_schema' or 'text'"
    return 200, {"content": GOOD}


def test_lm_studio_works_and_is_asked_only_once(server):
    server.answer = _lmstudio
    c = _client(server)
    for _ in range(2):
        r = c.call(system="s", user="u", json_mode=True)
        assert r.success and r.text == GOOD and r.attempts == 1
    assert len(server.seen) == 3        # one refused, then two plain ones


def test_a_server_that_refuses_the_thinking_fields(server):
    server.answer = lambda b: (400, "extra field reasoning_effort") if "reasoning_effort" in b else (200, {"content": GOOD})
    c = _client(server)
    assert c.call(system="s", user="u", json_mode=True).success
    assert c.call(system="s", user="u", json_mode=True).success
    assert len(server.seen) == 3 and "chat_template_kwargs" in server.seen[-1]


def test_a_small_server_gets_the_smaller_limit(server):
    server.answer = lambda b: (400, "max_tokens is too large: 8192") if b["max_tokens"] > 4000 else (200, {"content": GOOD})
    assert _client(server).call(system="s", user="u", max_tokens=300, json_mode=True).success
    assert server.seen[-1]["max_tokens"] == 300


def test_a_complaint_about_one_prompt_keeps_json_mode(server):
    server.answer = lambda b: ((400, "'messages' must contain the word 'json' to use 'response_format'")
                               if "response_format" in b else (200, {"content": GOOD}))
    c = _client(server, provider="deepseek")
    assert c.call(system="s", user="u", json_mode=True).success
    assert c._refused_fields == set()


def test_another_400_is_still_an_error(server):
    server.answer = lambda b: (400, "bad request")
    r = _client(server, provider="deepseek").call(system="s", user="u", json_mode=True)
    assert r.success is False and "bad request" in r.error and len(server.seen) == 1


def test_the_agents_get_the_same_treatment(server, agent):
    def answer(body):
        code, msg = _lmstudio(body)
        return (code, msg) if code != 200 else (200, {"content": THINK + GOOD})
    server.answer = answer
    assert agent._call_json("Return JSON", "one") == {"title": "right"}
    assert agent._call_json("Return JSON", "two") == {"title": "right"}
    assert len(server.seen) == 3
    assert server.seen[-1]["max_tokens"] == 8192 and server.seen[-1]["reasoning_effort"] == "none"
    assert {b["model"] for b in server.seen} == {"qwen3.5:9b"}      # 3. not the built-in default


# ── 3. the chosen model ────────────────────────────────────────────────────

@pytest.mark.parametrize("provider", ["local", "xai", "azure"])
def test_the_agents_use_the_model_the_user_chose(monkeypatch, provider):
    monkeypatch.setattr(config, "PROVIDER", provider)
    monkeypatch.setattr(config, "MODEL", "my-choice")
    for stage in ("ideation", "default"):
        assert speed_optimizer.route_for_stage(stage, prefer_provider=provider) == (provider, "my-choice")
    # the many small calls: your own computer's model, or the hosted provider's built-in default
    small = "my-choice" if provider == "local" else config._DEFAULT_MODELS[provider]
    assert speed_optimizer.route_for_stage("probe", prefer_provider=provider) == (provider, small)
    other = "xai" if provider != "xai" else "azure"
    assert speed_optimizer.route_for_stage("default", prefer_provider=other) == (other, config._DEFAULT_MODELS[other])


def test_xai_agents_talk_to_xai(monkeypatch):
    monkeypatch.setattr(config, "GROK_API_KEY", "xai-test")
    c = base_agent.BaseAgent._build_client_for_provider("xai")
    assert "api.x.ai" in str(c.base_url) and c.api_key == "xai-test"
    assert base_agent.BaseAgent.provider_key("xai") == "xai-test"


# ── 4. and 5. caches ───────────────────────────────────────────────────────

def test_another_model_does_not_get_the_first_ones_answer(server, agent, monkeypatch):
    server.answer = lambda b: (200, {"content": json.dumps({"title": b["model"]})})
    assert agent._call_json("s", "u")["title"] == "qwen3.5:9b"
    k1 = base_agent._disk_cache_key(base_agent._cache_key("s", "u", 1, 0.5))
    monkeypatch.setattr(config, "MODEL", "qwen3.5:4b")
    assert agent._call_json("s", "u")["title"] == "qwen3.5:4b"
    k2 = base_agent._disk_cache_key(base_agent._cache_key("s", "u", 1, 0.5))
    monkeypatch.setattr(config, "PROVIDER", "xai")
    assert len({k1, k2, base_agent._disk_cache_key(base_agent._cache_key("s", "u", 1, 0.5))}) == 3


def test_two_topics_do_not_share_an_idea(server, agent):
    """Unless someone turns the look-alike cache on, on this computer's settings."""
    from pathlib import Path
    src = Path(config.__file__).read_text(encoding="utf-8")
    assert 'os.getenv("ENABLE_SEMANTIC_CACHE", "false")' in src
    template = "You are a research ideation agent. " + " ".join(f"Rule {i}: be specific and testable." for i in range(60))
    server.answer = lambda b: (200, {"content": json.dumps({"title": b["messages"][1]["content"][-30:]})})
    a = agent._call_json(template, "Give one idea on the topic: coral reefs")
    b = agent._call_json(template, "Give one idea on the topic: night shifts")
    assert "coral" in a["title"] and "night" in b["title"]


# ── 6. slow computers ──────────────────────────────────────────────────────

def test_a_timeout_is_not_sent_again(server, agent, monkeypatch):
    server.delay = 1.0
    r = _client(server, timeout_s=0.2).call(system="s", user="u")
    assert r.success is False and "timeout" in r.error.lower() and len(server.seen) == 1
    server.seen.clear()
    monkeypatch.setattr(cp, "LOCAL_TIMEOUT_S", 0.2)
    assert agent._call_json("s", "slow") == {} and len(server.seen) == 1


def test_a_local_model_gets_ten_minutes(server):
    assert _client(server).timeout_s == 600 and _client(server, provider="kimi").timeout_s == 180


def test_swarm_limits_for_a_local_model():
    local, hosted = SimpleNamespace(provider_name="local"), SimpleNamespace(provider_name="deepseek")
    cfg = ns.SwarmConfig()
    out = ns._limits_for(local, cfg, 12)
    assert (out.max_workers, out.skill_timeout_s, out.stage_timeout_s) == (2, 3600.0, 1800.0)
    assert ns._limits_for(hosted, cfg, 12) is cfg and cfg.max_workers == 12
    own = ns._limits_for(local, ns.SwarmConfig(max_workers=5, skill_timeout_s=9.0), 12)
    assert (own.max_workers, own.skill_timeout_s) == (5, 9.0)


def test_the_swarm_asks_a_local_model_two_things_at_a_time():
    now, peak, lock = [0], [0], threading.Lock()

    class Slow:
        provider_name, is_configured, model = "local", True, "m"

        def call(self, **kw):
            with lock:
                now[0] += 1
                peak[0] = max(peak[0], now[0])
            time.sleep(0.02)
            with lock:
                now[0] -= 1
            return cp.ClaudeResponse(success=False, text="", error="x")

    res = ns.run_swarm("night shifts", ns.SwarmConfig(judge=False), claude_client=Slow())
    assert 1 <= peak[0] <= 2 and res.config["max_workers"] == 2


@pytest.mark.parametrize("setting,local,hosted", [
    (None, True, False), ("", True, False), ("off", False, False), ("on", True, True)])
def test_the_gap_reader_is_on_by_default_only_where_it_is_free(monkeypatch, setting, local, hosted):
    monkeypatch.delenv("IDEAGRAPH_GAP_JUDGE", raising=False)
    if setting is not None:
        monkeypatch.setenv("IDEAGRAPH_GAP_JUDGE", setting)
    mk = lambda **k: SimpleNamespace(is_configured=True, **k)
    assert gap_judge.enabled(mk(provider_name="local")) is local
    for c in (mk(provider_name="deepseek"), mk(provider_name="kimi"), mk()):     # mk(): the Claude client
        assert gap_judge.enabled(c) is hosted


def test_the_gap_reader_waits_longer_for_a_local_model(monkeypatch):
    monkeypatch.setenv("IDEAGRAPH_GAP_JUDGE", "on")
    monkeypatch.setattr(gap_judge, "TIMEOUT_S", 0.05)
    assert gap_judge.LOCAL_TIMEOUT_S == 120

    def call(**kw):
        time.sleep(0.3)
        return SimpleNamespace(success=True, text='{"cards": [{"id": 1, "grade": 3}]}')
    gaps = [{"statement": "No study has compared a and b.", "sources": [{"title": "t"}]}]
    assert gap_judge.ask(SimpleNamespace(provider_name="local", call=call), gaps, "t") is not None
    assert gap_judge.ask(SimpleNamespace(provider_name="kimi", call=call), gaps, "t") is None


# ── 7. preflight and 8. names ──────────────────────────────────────────────

def _models(*names):
    return lambda url, timeout: SimpleNamespace(status_code=200, json=lambda: {"data": [{"id": n} for n in names]})


def test_preflight_says_which_model_to_pull():
    chk = preflight.check_local_server({"IDEAGRAPH_MODEL": "qwen3.5:9b"}, get=_models("llama3.1:latest"))
    assert chk.status == preflight.WARN and "ollama pull qwen3.5:9b" in chk.fix and "llama3.1:latest" in chk.detail
    for name in ("qwen3.5:9b", "llama3.1"):
        env = {"IDEAGRAPH_MODEL": name}
        assert preflight.check_local_server(env, get=_models("qwen3.5:9b", "llama3.1:latest")).status == preflight.PASS


def test_the_default_local_model_is_one_name_everywhere():
    assert config._DEFAULT_MODELS["local"] == preflight.DEFAULT_LOCAL_MODEL == cp._provider_credentials("local")[2]
