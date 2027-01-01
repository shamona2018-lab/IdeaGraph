"""
claude_provider.py - Native Anthropic Claude API integration for IdeaGraph.

Patterns ported from ChatApp's ClaudeArchitectService:

  * Native /v1/messages endpoint (NOT OpenAI-compatible proxy)
  * Bearer auth + anthropic-version header
  * Prompt caching via cache_control:ephemeral (~90% input-token discount)
  * Retry policy: 3 attempts, jittered backoff (1s/2s, or Retry-After ≤30s) on transient errors
  * Atomic budget reservation with refund on failure
  * 180s timeout (Opus can take >60s)
  * Token usage tracking (input, output, cache_read, cache_write)

Models supported:
  - claude-fable-5-2       (most capable, recommended top tier, $8/$40 per M tokens)
  - claude-fable-5-1       (previous Fable release, $10/$50 per M tokens)
  - claude-fable-5         (older Fable release, $10/$50)
  - claude-opus-5-6        (current Opus, $4/$20 per M tokens)
  - claude-opus-4-7        (premium, $5/$25 per M tokens)
  - claude-sonnet-4-6      (balanced, $3/$15)
  - claude-haiku-4-5       (fast/cheap, $1/$5)

Why native instead of OpenAI proxy:
  - Prompt caching gives huge cost savings on repeated system prompts
  - Tool use / extended thinking only available via native API
  - Better error messages and rate-limit headers
"""

from __future__ import annotations

import json
import random
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import requests


ANTHROPIC_VERSION = "2023-06-01"
# aiprimetech.io is the proxy used by ChatApp (PhD thesis project).
# It accepts the same Anthropic API contract — Bearer auth + /v1/messages.
DEFAULT_BASE_URL = "https://aiprimetech.io"
PROMPT_CACHING_BETA = "prompt-caching-2024-07-31"

# Models that reject the `temperature` parameter with a 400 ("temperature is
# deprecated for this model"); the request omits it for these.
NO_TEMPERATURE_MODELS = {"claude-opus-4-7", "claude-opus-5-6", "claude-fable-5",
                         "claude-fable-5-1", "claude-fable-5-2"}

# Fable models and Opus 5.6 always think, and thinking tokens count toward max_tokens.
# The per-call caps in this app were tuned for models that answer directly
# (some are 300-1000 tokens), so on these models thinking alone could use the
# whole cap and leave an empty answer. For them the request raises max_tokens
# to a floor (a ceiling only: unused tokens cost nothing), sets the thinking
# effort, and waits longer for the reply.
ALWAYS_THINKING_MODELS = {"claude-fable-5", "claude-fable-5-1", "claude-fable-5-2",
                          "claude-opus-5-6"}
THINKING_MIN_MAX_TOKENS = 16000
THINKING_TIMEOUT_S = 600.0
# low | medium | high | xhigh | max. Medium keeps cost and wait reasonable
# for ideation; override with IDEAGRAPH_CLAUDE_EFFORT.
DEFAULT_THINKING_EFFORT = "medium"
_EFFORT_LEVELS = {"low", "medium", "high", "xhigh", "max"}

# Fable 5.1 / 5.2 and Opus 5.6 can decline a request through its safety classifiers
# (stop_reason "refusal"). With this beta the API re-runs a declined request
# on a fallback model inside the same call, so the user still gets an answer.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
SERVER_FALLBACK_MODELS = {"claude-fable-5-1", "claude-fable-5-2", "claude-opus-5-6"}

# JSON answers are useless when cut off, and Claude models write longer JSON
# than the per-call caps were tuned for (a 900-token cap truncated most
# Sonnet idea write-ups mid-object). max_tokens is only a ceiling the model
# never sees, so raising it costs nothing unless the answer really is long.
JSON_MIN_MAX_TOKENS = 4096
JSON_MAX_TOKENS_CAP = 8192

# Anthropic's server-side web search tool. The basic variant works on every
# current model and needs no code-execution sandbox; billed per search.
WEB_SEARCH_TOOL = "web_search_20250305"
WEB_SEARCH_USD_PER_SEARCH = 0.01

# Statuses we retry on (matches ChatApp's TransientStatuses set).
TRANSIENT_STATUSES = {408, 425, 429, 500, 502, 503, 504}

# Per-million-token pricing (USD) — kept in sync with config.COST_RATES.
CLAUDE_PRICING = {
    "claude-fable-5-2":  {"input":  8.0, "output": 40.0, "cache_read": 0.20, "cache_write": 10.00},
    "claude-fable-5-1":  {"input": 10.0, "output": 50.0, "cache_read": 0.25, "cache_write": 12.50},
    "claude-fable-5":    {"input": 10.0, "output": 50.0, "cache_read": 1.00, "cache_write": 12.50},
    "claude-opus-5-6":   {"input":  4.0, "output": 20.0, "cache_read": 0.20, "cache_write":  5.00},
    "claude-opus-4-7":   {"input":  5.0, "output": 25.0, "cache_read": 0.50, "cache_write":  6.25},
    "claude-sonnet-4-6": {"input":  3.0, "output": 15.0, "cache_read": 0.30, "cache_write":  3.75},
    "claude-haiku-4-5":  {"input":  1.0, "output":  5.0, "cache_read": 0.10, "cache_write":  1.25},
}

AVAILABLE_MODELS = list(CLAUDE_PRICING.keys())

# Models a Fable / Opus 5.6 refusal can fall back to. Not offered in the model
# picker; only used to price a reply that a fallback model served.
_FALLBACK_PRICING = {
    "claude-opus-5-5": {"input": 4.0, "output": 20.0, "cache_read": 0.20, "cache_write": 5.00},
    "claude-opus-5":   {"input": 5.0, "output": 25.0, "cache_read": 0.50, "cache_write": 6.25},
    "claude-opus-4-8": {"input": 5.0, "output": 25.0, "cache_read": 0.50, "cache_write": 6.25},
}

# Short labels for the model pickers in the app and the admin dashboard.
CLAUDE_MODEL_LABELS = {
    "claude-fable-5-2":  "Fable 5.2 (recommended) — Most capable ($8/$40 per M)",
    "claude-fable-5-1":  "Fable 5.1 — Previous Fable ($10/$50 per M)",
    "claude-fable-5":    "Fable 5 — Older Fable ($10/$50 per M)",
    "claude-opus-5-6":   "Opus 5.6 — Newest Opus ($4/$20 per M)",
    "claude-opus-4-7":   "Opus 4.7 — Premium ($5/$25 per M)",
    "claude-sonnet-4-6": "Sonnet 4.6 — Balanced ($3/$15)",
    "claude-haiku-4-5":  "Haiku 4.5 — Fast & Cheap ($1/$5)",
}
RECOMMENDED_MODEL = "claude-fable-5-2"


def thinking_effort() -> str:
    """Effort level sent to always-thinking models (env IDEAGRAPH_CLAUDE_EFFORT)."""
    import os
    v = (os.getenv("IDEAGRAPH_CLAUDE_EFFORT") or "").strip().lower()
    return v if v in _EFFORT_LEVELS else DEFAULT_THINKING_EFFORT


def _served_model(data: Dict[str, Any], requested: str) -> str:
    """Model that produced the reply (a fallback may differ), if we can price it."""
    m = str(data.get("model") or "")
    return m if (m in CLAUDE_PRICING or m in _FALLBACK_PRICING) else requested


def _apply_model_rules(body: Dict[str, Any], model: str, temperature: Optional[float],
                       direct_api: bool = True) -> List[str]:
    """Add the per-model request fields to body; return extra beta names.

    Server-side fallbacks are only requested from api.anthropic.com itself;
    a proxy may not know the parameter."""
    betas: List[str] = []
    if temperature is not None and model not in NO_TEMPERATURE_MODELS:
        body["temperature"] = max(0.0, min(1.0, temperature))
    if model in ALWAYS_THINKING_MODELS:
        body["max_tokens"] = max(int(body.get("max_tokens") or 0), THINKING_MIN_MAX_TOKENS)
        body["output_config"] = {"effort": thinking_effort()}
    if direct_api and model in SERVER_FALLBACK_MODELS:
        body["fallbacks"] = "default"
        betas.append(FALLBACK_BETA)
    return betas

# The process-wide client (get_claude_client) lives as long as the server, so
# a small lifetime cap would brick every later run once it is spent. Callers
# that want a cap meter per run (novelty_swarm reads _calls_made before/after).
SHARED_CALL_BUDGET = 10 ** 9

# Longest wait we accept from a server's Retry-After header (seconds).
RETRY_AFTER_CAP_S = 30.0


def _retry_delay(attempt: int, resp: Any = None) -> float:
    """Backoff before the next attempt: the server's Retry-After on 429/503
    (capped at RETRY_AFTER_CAP_S), else 1s/2s exponential; plus small jitter
    so parallel workers don't retry in lockstep."""
    delay = float(2 ** (attempt - 1))
    if resp is not None and getattr(resp, "status_code", None) in (429, 503):
        try:
            raw = (getattr(resp, "headers", None) or {}).get("Retry-After")
            if isinstance(raw, (str, int, float)) and str(raw).strip():
                delay = max(0.0, min(RETRY_AFTER_CAP_S, float(raw)))
        except (TypeError, ValueError, AttributeError):
            pass  # HTTP-date or junk: keep the exponential delay
    return delay + random.uniform(0.0, 0.25)


@dataclass
class ClaudeResponse:
    success: bool
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0
    model: str = ""
    error: Optional[str] = None
    attempts: int = 0
    stop_reason: str = ""


class ClaudeClient:
    """
    Thread-safe Claude API client with budget tracking + retry + prompt caching.
    """

    def __init__(
        self,
        api_key: str,
        model: str = "claude-sonnet-4-6",
        base_url: str = DEFAULT_BASE_URL,
        timeout_s: float = 180.0,
        call_budget: int = 100,
    ) -> None:
        self.api_key = str(api_key or "").strip()      # a pasted key often ends in a line break
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.call_budget = call_budget
        self._calls_made = 0
        self._lock = threading.Lock()
        # Running spend since the client was created (benchmarks read deltas).
        self.usage_totals = {"cost_usd": 0.0, "input_tokens": 0, "output_tokens": 0, "calls": 0}

        # Reuse one Session for connection pooling
        self._session = requests.Session()

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key) and not self.api_key.startswith("sk-xxx")

    @property
    def _is_direct_api(self) -> bool:
        return self.base_url.startswith("https://api.anthropic.com")

    @property
    def remaining_budget(self) -> int:
        with self._lock:
            return max(0, self.call_budget - self._calls_made)

    def reset_budget(self) -> None:
        with self._lock:
            self._calls_made = 0

    def _reserve_slot(self) -> bool:
        """Atomically claim a budget slot. Returns False if exhausted."""
        with self._lock:
            if self._calls_made >= self.call_budget:
                return False
            self._calls_made += 1
            return True

    def _refund_slot(self) -> None:
        with self._lock:
            self._calls_made = max(0, self._calls_made - 1)

    def call(
        self,
        system: str,
        user: str,
        max_tokens: int = 1024,
        temperature: float = 0.7,
        model_override: Optional[str] = None,
        cache_system: bool = True,
        json_mode: bool = False,
    ) -> ClaudeResponse:
        """
        Make a single Claude API call with retry + caching.

        Args:
            system: System prompt (cached if cache_system=True).
            user: User message content.
            max_tokens: Max output tokens.
            temperature: Sampling temperature [0.0, 1.0].
            model_override: Use a specific model for this call (must be in AVAILABLE_MODELS).
            cache_system: If True, mark system prompt for ephemeral caching.
            json_mode: If True, append JSON-only instruction to user prompt.
        """
        if not self.is_configured:
            return ClaudeResponse(
                success=False, text="",
                error="ANTHROPIC_API_KEY not configured", model=self.model,
            )

        # Validate model
        effective_model = self.model
        if model_override and model_override in AVAILABLE_MODELS:
            effective_model = model_override

        # Reserve budget slot
        if not self._reserve_slot():
            return ClaudeResponse(
                success=False, text="",
                error=f"Budget exhausted ({self.call_budget} calls). Reset to continue.",
                model=effective_model,
            )

        # Build request body
        if json_mode:
            user = f"{user}\n\nReturn ONLY valid JSON. No prose, no markdown fences."
            max_tokens = min(JSON_MAX_TOKENS_CAP, max(int(max_tokens), JSON_MIN_MAX_TOKENS))

        # System prompt as content-block array with cache_control for ~90% discount
        if cache_system:
            system_blocks = [{
                "type": "text",
                "text": system,
                "cache_control": {"type": "ephemeral"},
            }]
        else:
            system_blocks = [{"type": "text", "text": system}]

        body = {
            "model": effective_model,
            "max_tokens": max_tokens,
            "system": system_blocks,
            "messages": [{"role": "user", "content": user}],
        }
        extra_betas = _apply_model_rules(body, effective_model, temperature,
                                         direct_api=self._is_direct_api)
        timeout_s = (max(self.timeout_s, THINKING_TIMEOUT_S)
                     if effective_model in ALWAYS_THINKING_MODELS else self.timeout_s)

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "anthropic-version": ANTHROPIC_VERSION,
            "anthropic-beta": ",".join([PROMPT_CACHING_BETA] + extra_betas),
            "Content-Type": "application/json",
        }
        url = f"{self.base_url}/v1/messages"

        # Retry with exponential backoff
        max_attempts = 3
        last_error: Optional[str] = None
        last_status = 0

        for attempt in range(1, max_attempts + 1):
            resp = None
            try:
                resp = self._session.post(
                    url, headers=headers, json=body, timeout=timeout_s,
                )
                last_status = resp.status_code

                if resp.status_code == 200:
                    data = resp.json()
                    usage = data.get("usage", {})
                    in_tok = int(usage.get("input_tokens", 0))
                    out_tok = int(usage.get("output_tokens", 0))
                    cache_r = int(usage.get("cache_read_input_tokens", 0))
                    cache_w = int(usage.get("cache_creation_input_tokens", 0))

                    # Extract text from content array
                    content = data.get("content", [])
                    text = ""
                    if content and isinstance(content, list):
                        for block in content:
                            if block.get("type") == "text":
                                text += block.get("text", "")

                    # A fallback model may have served the reply; price it as that model.
                    served_by = _served_model(data, effective_model)
                    cost = self._compute_cost(
                        served_by, in_tok, out_tok, cache_r, cache_w,
                    )
                    with self._lock:
                        t = self.usage_totals
                        t["cost_usd"] += cost
                        t["input_tokens"] += in_tok + cache_r + cache_w
                        t["output_tokens"] += out_tok
                        t["calls"] += 1

                    stop_reason = str(data.get("stop_reason") or "")
                    if stop_reason == "refusal" and not text.strip():
                        cat = (data.get("stop_details") or {}).get("category")
                        return ClaudeResponse(
                            success=False, text="",
                            error=f"Model declined the request (refusal{': ' + cat if cat else ''})",
                            input_tokens=in_tok, output_tokens=out_tok,
                            cost_usd=cost, model=effective_model,
                            attempts=attempt, stop_reason=stop_reason,
                        )

                    return ClaudeResponse(
                        success=True, text=text,
                        input_tokens=in_tok, output_tokens=out_tok,
                        cache_read_tokens=cache_r, cache_write_tokens=cache_w,
                        cost_usd=cost, model=effective_model,
                        attempts=attempt, stop_reason=str(data.get("stop_reason") or ""),
                    )

                # Non-2xx response
                last_error = redact(resp.text, self.api_key, self.base_url)[:200]

                # Don't retry 4xx (auth/validation errors)
                if last_status not in TRANSIENT_STATUSES:
                    self._refund_slot()
                    return ClaudeResponse(
                        success=False, text="",
                        error=f"API {last_status}: {last_error}",
                        model=effective_model, attempts=attempt,
                    )

            except requests.Timeout:
                last_error = "Request timeout"
                last_status = 504
            except requests.RequestException as e:
                last_error = redact(e, self.api_key, self.base_url)[:200]
                last_status = 0

            # Backoff before next attempt (skip after last)
            if attempt < max_attempts:
                time.sleep(_retry_delay(attempt, resp))  # ~1s, ~2s or Retry-After

        # All attempts exhausted on transient errors
        self._refund_slot()
        return ClaudeResponse(
            success=False, text="",
            error=f"All {max_attempts} attempts failed. Last: {last_error}",
            model=effective_model, attempts=max_attempts,
        )

    def web_search(
        self,
        prompt: str,
        max_uses: int = 2,
        max_tokens: int = 1500,
        model_override: Optional[str] = None,
    ) -> Dict[str, Any]:
        """One request with Anthropic's server-side web search tool.

        Returns {"success", "text", "sources": [{"title", "url"}], "searches",
        "cost_usd", "error"}. The search runs on Anthropic's side, so it works
        wherever the Messages API is reachable. Each search is billed at
        WEB_SEARCH_USD_PER_SEARCH on top of tokens; the result's cost_usd and
        usage_totals include both. Never raises."""
        out: Dict[str, Any] = {"success": False, "text": "", "sources": [], "searches": 0,
                               "cost_usd": 0.0, "error": None}
        if not self.is_configured:
            out["error"] = "ANTHROPIC_API_KEY not configured"
            return out
        model = model_override if model_override in AVAILABLE_MODELS else self.model
        if not self._reserve_slot():
            out["error"] = f"Budget exhausted ({self.call_budget} calls)."
            return out
        body: Dict[str, Any] = {
            "model": model, "max_tokens": int(max_tokens),
            "tools": [{"type": WEB_SEARCH_TOOL, "name": "web_search", "max_uses": max(1, int(max_uses))}],
            "messages": [{"role": "user", "content": prompt}],
        }
        extra_betas = _apply_model_rules(body, model, None, direct_api=self._is_direct_api)
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "anthropic-version": ANTHROPIC_VERSION,
            "Content-Type": "application/json",
        }
        if extra_betas:
            headers["anthropic-beta"] = ",".join(extra_betas)
        timeout_s = (max(self.timeout_s, THINKING_TIMEOUT_S)
                     if model in ALWAYS_THINKING_MODELS else self.timeout_s)
        try:
            resp = self._session.post(f"{self.base_url}/v1/messages", headers=headers, json=body,
                                      timeout=timeout_s)
        except requests.RequestException as e:
            self._refund_slot()
            out["error"] = redact(e, self.api_key, self.base_url)[:200]
            return out
        if resp.status_code != 200:
            self._refund_slot()
            out["error"] = f"API {resp.status_code}: {redact(resp.text, self.api_key, self.base_url)[:200]}"
            return out
        try:
            data = resp.json()
        except ValueError:
            out["error"] = "unreadable response"
            return out
        usage = data.get("usage") or {}
        in_tok = int(usage.get("input_tokens", 0))
        out_tok = int(usage.get("output_tokens", 0))
        cache_r = int(usage.get("cache_read_input_tokens", 0))
        cache_w = int(usage.get("cache_creation_input_tokens", 0))
        searches = int((usage.get("server_tool_use") or {}).get("web_search_requests", 0))
        cost = self._compute_cost(_served_model(data, model), in_tok, out_tok, cache_r, cache_w) + searches * WEB_SEARCH_USD_PER_SEARCH
        with self._lock:
            t = self.usage_totals
            t["cost_usd"] += cost
            t["input_tokens"] += in_tok + cache_r + cache_w
            t["output_tokens"] += out_tok
            t["calls"] += 1
        text, sources, seen = "", [], set()
        for block in data.get("content") or []:
            btype = block.get("type")
            if btype == "text":
                text += block.get("text", "")
            elif btype == "web_search_tool_result" and isinstance(block.get("content"), list):
                for r in block["content"]:
                    url = str(r.get("url") or "")
                    if url and url not in seen:
                        seen.add(url)
                        sources.append({"title": str(r.get("title") or "")[:300], "url": url,
                                        "page_age": str(r.get("page_age") or "")})
        out.update(success=True, text=text, sources=sources, searches=searches, cost_usd=round(cost, 6))
        return out

    @staticmethod
    def _compute_cost(
        model: str, input_tok: int, output_tok: int,
        cache_read_tok: int = 0, cache_write_tok: int = 0,
    ) -> float:
        """Compute USD cost based on per-token Claude pricing."""
        rates = (CLAUDE_PRICING.get(model) or _FALLBACK_PRICING.get(model)
                 or CLAUDE_PRICING["claude-sonnet-4-6"])
        # Note: input_tokens excludes cache reads/writes per Anthropic API contract
        cost = (
            input_tok * rates["input"]
            + output_tok * rates["output"]
            + cache_read_tok * rates["cache_read"]
            + cache_write_tok * rates["cache_write"]
        ) / 1_000_000.0
        return round(cost, 6)


def redact(text: Any, api_key: str = "", base_url: str = "") -> str:
    """An error text without the key, a password in an address, or what
    follows the "?" of an address: these texts are shown to the user."""
    from urllib.parse import parse_qsl, quote, urlsplit
    out = str(text or "")
    secrets = [api_key]
    try:
        u = urlsplit(base_url or "")
        secrets += [u.password or ""] + [v for _, v in parse_qsl(u.query)]
    except ValueError:
        pass
    for x in secrets:
        x = str(x or "").strip()
        if len(x) >= 6:                     # "local", the stand-in key, is an ordinary word
            for form in {x, quote(x, safe="")}:
                out = out.replace(form, "[key hidden]")
    out = re.sub(r"(?i)\bbearer\s+(?!\[key hidden\])[\w.~+/=\-]{6,}", "Bearer [key hidden]", out)
    out = re.sub(r"(?<=://)[^/\s@'\"]+@", "", out)
    return re.sub(r"(https?://[^\s?'\"<>]*|\burl: [^\s?]*)\?[^\s'\")<>]+", r"\1?[hidden]", out)


# ─────────────────────────────────────────────────────────────────────────────
# OpenAI-compatible client (DeepSeek / Kimi / OpenAI / Groq / Gemini / Azure)
# ─────────────────────────────────────────────────────────────────────────────
#
# Every non-Anthropic provider supported by IdeaGraph speaks the OpenAI
# chat-completions wire format: POST {base_url}/chat/completions with
# {"model","messages","max_tokens","temperature",...}. This class wraps
# that format and presents the SAME interface as ClaudeClient.call() —
# returning a ClaudeResponse — so the rest of the codebase (regenerator,
# Novelty Lab modules, etc.) doesn't have to know which backend it got.

# A model on the user's own computer is slow and usually thinks first. Tokens
# cost nothing there, so it gets room to think and still answer, and time to.
LOCAL_MIN_MAX_TOKENS = 8192
LOCAL_TIMEOUT_S = 600.0
SHORT_ANSWER_TOKENS = 1024
THINKING_USED_IT_ALL = "The model used its whole answer limit on thinking and gave no answer"

_THINK_BLOCK = re.compile(r"\s*<think>.*?(?:</think>\s*|\Z)", re.S)
# Some chat templates open the block inside the prompt, so the answer holds
# only its end. JSON is left alone: it may talk about the tag.
_THINK_END_ONLY = re.compile(r"(?!\s*[\[{`])(?:(?!<think>).)*?</think>[ \t]*\n\s*", re.S)


def strip_thinking(text: str) -> str:
    """The answer without the model's leading <think> block. A block that
    never ends means the answer was never written: "" is returned."""
    text = text or ""
    m = _THINK_BLOCK.match(text) or _THINK_END_ONLY.match(text)
    return text[m.end():] if m else text


def local_request_fields(provider: str, json_mode: bool, max_tokens: int) -> Dict[str, Any]:
    """Extra body fields for a local server when the caller wants JSON or a
    short answer: do not think first. Ollama and llama.cpp read
    reasoning_effort, vLLM and llama.cpp read chat_template_kwargs."""
    if provider != "local" or not (json_mode or max_tokens <= SHORT_ANSWER_TOKENS):
        return {}
    return {"reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}}


def drop_refused_field(body: Dict[str, Any], error: str, asked_max_tokens: int,
                       refused: set) -> bool:
    """After a 400/422: take out of `body` the optional field the server
    refused. True when there is something to try again. `refused` remembers
    it for the next calls; a complaint about this one prompt is not kept."""
    low = (error or "").lower()
    if "response_format" in body and "response_format" in low:
        del body["response_format"]
        if "the word" not in low:      # "messages must contain the word 'json'"
            refused.add("response_format")
        return True
    if ("max_tokens" in low or "context length" in low) and body.get("max_tokens", 0) > asked_max_tokens:
        body["max_tokens"] = asked_max_tokens
        return True
    extra = [k for k in ("reasoning_effort", "chat_template_kwargs") if k in body]
    if extra:
        named = [k for k in extra if k in low or (k == "chat_template_kwargs" and "enable_thinking" in low)]
        for k in named or extra:
            del body[k]
        refused.update(named)
        return True
    return False


class OpenAICompatClient:
    """Provider-agnostic OpenAI-compatible chat client.

    Same .call(system, user, max_tokens, temperature, json_mode) signature
    as ClaudeClient — returns a ClaudeResponse so callers are unchanged.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        provider_name: str = "openai",
        timeout_s: Optional[float] = None,   # None: 600 s for a local model, else 180 s
        call_budget: int = 100,
    ) -> None:
        self.api_key = str(api_key or "").strip()      # a pasted key often ends in a line break
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.provider_name = provider_name
        self.timeout_s = timeout_s if timeout_s is not None else (
            LOCAL_TIMEOUT_S if provider_name == "local" else 180.0)
        self.call_budget = call_budget
        self._calls_made = 0
        self._lock = threading.Lock()
        self._session = requests.Session()
        self._refused_fields: set = set()   # optional request fields this server answered 400 to

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key) and not self.api_key.startswith("sk-xxx")

    @property
    def remaining_budget(self) -> int:
        with self._lock:
            return max(0, self.call_budget - self._calls_made)

    def reset_budget(self) -> None:
        with self._lock:
            self._calls_made = 0

    def _reserve_slot(self) -> bool:
        with self._lock:
            if self._calls_made >= self.call_budget:
                return False
            self._calls_made += 1
            return True

    def _refund_slot(self) -> None:
        with self._lock:
            self._calls_made = max(0, self._calls_made - 1)

    def _coerce_temperature(self, t: float) -> float:
        """Provider-specific temperature quirks.

        Kimi's kimi-k2 reasoning models REQUIRE temperature=1.0 — they
        reject other values with a 400. This mirrors base_agent's coercion.
        """
        t = max(0.0, min(2.0, float(t)))
        if (self.provider_name == "kimi"
                and (self.model or "").lower().startswith("kimi-k2")):
            return 1.0
        return t

    def call(
        self,
        system: str,
        user: str,
        max_tokens: int = 1024,
        temperature: float = 0.7,
        model_override: Optional[str] = None,
        cache_system: bool = True,  # unused — OpenAI-compat has no prompt caching
        json_mode: bool = False,
    ) -> ClaudeResponse:
        if not self.is_configured:
            return ClaudeResponse(
                success=False, text="",
                error=f"{self.provider_name.upper()}_API_KEY not configured",
                model=self.model,
            )

        effective_model = (model_override or self.model).strip()
        if not effective_model:
            return ClaudeResponse(
                success=False, text="",
                error=f"No model configured for provider {self.provider_name}",
                model="",
            )

        if not self._reserve_slot():
            return ClaudeResponse(
                success=False, text="",
                error=f"Budget exhausted ({self.call_budget} calls). Reset to continue.",
                model=effective_model,
            )

        body: Dict[str, Any] = {
            "model": effective_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": max_tokens,
            "temperature": self._coerce_temperature(temperature),
        }
        if json_mode:
            # Both DeepSeek + Kimi + OpenAI + Groq support this; Gemini's
            # OpenAI-compat shim does too. Safe to send unconditionally.
            body["response_format"] = {"type": "json_object"}
        if self.provider_name == "local":
            body["max_tokens"] = max(int(max_tokens), LOCAL_MIN_MAX_TOKENS)
            body.update(local_request_fields("local", json_mode, max_tokens))
        for k in tuple(self._refused_fields):
            body.pop(k, None)

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        url = f"{self.base_url}/chat/completions"

        max_attempts = 3
        last_error: Optional[str] = None
        last_status = 0

        for attempt in range(1, max_attempts + 1):
            resp = None
            try:
                resp = self._session.post(
                    url, headers=headers, json=body, timeout=self.timeout_s,
                )
                while resp.status_code in (400, 422) and drop_refused_field(
                        body, str(resp.text or ""), max_tokens, self._refused_fields):
                    resp = self._session.post(
                        url, headers=headers, json=body, timeout=self.timeout_s,
                    )
                last_status = resp.status_code

                if resp.status_code == 200:
                    data = resp.json()
                    choices = data.get("choices") or []
                    text = ""
                    msg: Dict[str, Any] = {}
                    if choices:
                        msg = (choices[0] or {}).get("message") or {}
                        text = msg.get("content") or ""
                    thought = bool(msg.get("reasoning_content") or msg.get("reasoning") or text.strip())
                    text = strip_thinking(text)
                    usage = data.get("usage") or {}
                    in_tok = int(usage.get("prompt_tokens", 0))
                    out_tok = int(usage.get("completion_tokens", 0))
                    cost = self._compute_cost(in_tok, out_tok)
                    stop_reason = str(data.get("stop_reason") or "")
                    if stop_reason == "refusal" and not text.strip():
                        cat = (data.get("stop_details") or {}).get("category")
                        return ClaudeResponse(
                            success=False, text="",
                            error=f"Model declined the request (refusal{': ' + cat if cat else ''})",
                            input_tokens=in_tok, output_tokens=out_tok,
                            cost_usd=cost, model=effective_model,
                            attempts=attempt, stop_reason=stop_reason,
                        )

                    if not text.strip():
                        return ClaudeResponse(
                            success=False, text="",
                            error=THINKING_USED_IT_ALL if thought else "The model returned an empty answer",
                            input_tokens=in_tok, output_tokens=out_tok,
                            cost_usd=cost, model=effective_model, attempts=attempt,
                        )

                    return ClaudeResponse(
                        success=True, text=text,
                        input_tokens=in_tok, output_tokens=out_tok,
                        cost_usd=cost, model=effective_model,
                        attempts=attempt,
                    )

                # Surface the provider's error verbatim so the regenerator's
                # _classify_api_error can recognise INSUFFICIENT_BALANCE etc.
                last_error = redact(resp.text, self.api_key, self.base_url)[:300]

                if last_status not in TRANSIENT_STATUSES:
                    self._refund_slot()
                    return ClaudeResponse(
                        success=False, text="",
                        error=f"API {last_status}: {last_error}",
                        model=effective_model, attempts=attempt,
                    )

            except requests.Timeout:
                last_error = "Request timeout"
                last_status = 504
                if self.provider_name == "local":
                    # Asking a slow computer again only doubles the wait.
                    self._refund_slot()
                    return ClaudeResponse(
                        success=False, text="",
                        error=f"Request timeout: no answer from the local model in {self.timeout_s:.0f} s",
                        model=effective_model, attempts=attempt,
                    )
            except requests.RequestException as e:
                last_error = redact(e, self.api_key, self.base_url)[:200]
                last_status = 0

            if attempt < max_attempts:
                time.sleep(_retry_delay(attempt, resp))

        self._refund_slot()
        return ClaudeResponse(
            success=False, text="",
            error=f"All {max_attempts} attempts failed. Last: {last_error}",
            model=effective_model, attempts=max_attempts,
        )

    def _compute_cost(self, input_tok: int, output_tok: int) -> float:
        """Cost via config.COST_RATES — same rates the rest of the app uses."""
        try:
            import config
            rates = (config.COST_RATES.get(self.provider_name)
                       or {"input": 0.0, "output": 0.0})
        except Exception:
            rates = {"input": 0.0, "output": 0.0}
        return round(
            (input_tok * rates["input"] + output_tok * rates["output"])
            / 1_000_000.0,
            6,
        )


# ─────────────────────────────────────────────────────────────────────────────
# Per-provider config table (api_key, base_url, default_model)
# ─────────────────────────────────────────────────────────────────────────────

def _provider_credentials(provider: str) -> Tuple[str, str, str]:
    """Return (api_key, base_url, default_model) for one of the supported
    OpenAI-compatible providers. Reads from os.environ first, then config."""
    import os
    try:
        import config as cfg
    except Exception:
        cfg = None  # type: ignore[assignment]

    def _ck(name: str) -> str:
        v = os.getenv(name, "")
        if v:
            return v
        return (getattr(cfg, name, "") or "") if cfg else ""

    if provider == "deepseek":
        base = (cfg and getattr(cfg, "DEEPSEEK_BASE_URL", "")) or "https://api.deepseek.com"
        return _ck("DEEPSEEK_API_KEY"), base, "deepseek-chat"
    if provider == "kimi":
        base = (cfg and getattr(cfg, "KIMI_BASE_URL", "")) or "https://api.moonshot.ai/v1"
        return (_ck("KIMI_API_KEY") or _ck("MOONSHOT_API_KEY")), base, "moonshot-v1-32k"
    if provider == "openai":
        return _ck("OPENAI_API_KEY"), "https://api.openai.com/v1", "gpt-4o"
    if provider == "groq":
        base = (cfg and getattr(cfg, "GROQ_BASE_URL", "")) or "https://api.groq.com/openai/v1"
        return _ck("GROQ_API_KEY"), base, "llama-3.3-70b-versatile"
    if provider == "xai":
        # xAI Grok (Elon's Grok) — OpenAI-compatible at api.x.ai. Auth
        # key starts with `xai-…`. Distinct from `groq` above (Groq is
        # fast Llama inference at api.groq.com). Key resolution prefers
        # GROK_API_KEY then XAI_API_KEY for backward compat.
        base = (cfg and getattr(cfg, "XAI_BASE_URL", "")) or "https://api.x.ai/v1"
        key = _ck("GROK_API_KEY") or _ck("XAI_API_KEY")
        return key, base, "grok-2-latest"
    if provider == "local":
        # Ollama / LM Studio / llama.cpp server on this machine.
        base = _ck("LOCAL_LLM_BASE_URL") or "http://localhost:11434/v1"
        return (_ck("LOCAL_LLM_API_KEY") or "local"), base, "qwen3.5:9b"
    if provider == "gemini":
        base = ((cfg and getattr(cfg, "GEMINI_BASE_URL", ""))
                or "https://generativelanguage.googleapis.com/v1beta/openai/")
        return _ck("GEMINI_API_KEY"), base, "gemini-2.0-flash"
    if provider == "azure":
        base = _ck("AZURE_BASE_URL")
        return _ck("AZURE_API_KEY"), base, "DeepSeek-V3.2-Speciale"
    return "", "", ""


# ─────────────────────────────────────────────────────────────────────────────
# Shared clients, one per provider and model
# ─────────────────────────────────────────────────────────────────────────────

_GLOBAL_CLIENT: Optional[Any] = None  # the one made last: ClaudeClient OR OpenAICompatClient
_CLIENTS: Dict[Tuple[str, str], Any] = {}
_GLOBAL_LOCK = threading.Lock()


def get_claude_client(reload: bool = False) -> Optional[Any]:
    """Get the shared LLM client for the provider and model in use: the ones
    this run chose (config reads them from the run), else the server's. A
    client one run made is never handed to a run that chose another model.
    `reload` drops all of them, after a key or setting changed.

    DESPITE THE HISTORICAL NAME, this is the provider-aware client
    factory. It dispatches based on `config.PROVIDER`:

      • provider == "anthropic" → ClaudeClient (Anthropic /v1/messages)
      • provider in {deepseek, kimi, openai, groq, gemini, azure, xai}
        → OpenAICompatClient pointed at that provider's base_url + key
        (xai = xAI Grok at api.x.ai; distinct from groq's Llama inference)

    Existing callers (regenerator, every Novelty Lab module, etc.) need
    no change — both client classes expose the SAME `.call()` interface
    returning a `ClaudeResponse`.
    """
    global _GLOBAL_CLIENT
    with _GLOBAL_LOCK:
        if reload or _GLOBAL_CLIENT is None:
            _CLIENTS.clear()
        try:
            import os
            try:
                import config as cfg
            except Exception:
                cfg = None  # type: ignore[assignment]

            provider = ((getattr(cfg, "PROVIDER", "") or "anthropic")
                          .lower().strip()) if cfg else "anthropic"
            wanted = (provider, str(getattr(cfg, "MODEL", "") or ""))
            if wanted in _CLIENTS:
                return _CLIENTS[wanted]
            if len(_CLIENTS) >= 32:
                _CLIENTS.clear()

            if provider in ("anthropic", "claude"):
                api_key = (
                    os.getenv("ANTHROPIC_API_KEY")
                    or os.getenv("ANTHROPIC_AUTH_TOKEN")
                    or ""
                )
                base_url = os.getenv("ANTHROPIC_BASE_URL", DEFAULT_BASE_URL).strip()
                if cfg and not api_key:
                    api_key = getattr(cfg, "ANTHROPIC_API_KEY", "") or ""
                model = (getattr(cfg, "MODEL", "claude-sonnet-4-6")
                          if cfg else "claude-sonnet-4-6")
                if model not in AVAILABLE_MODELS:
                    model = "claude-sonnet-4-6"
                _GLOBAL_CLIENT = ClaudeClient(
                    api_key=api_key, model=model, base_url=base_url,
                    call_budget=SHARED_CALL_BUDGET,
                )
                _CLIENTS[wanted] = _GLOBAL_CLIENT
                return _GLOBAL_CLIENT

            # OpenAI-compatible providers — DeepSeek, Kimi, OpenAI, Groq,
            # Gemini, Azure. Each has a different base_url + env var key.
            api_key, base_url, default_model = _provider_credentials(provider)
            if not api_key or not base_url:
                # Mis-configured — return None so the caller can degrade
                # to its no-LLM path with a sensible diagnostic.
                return None
            model = (getattr(cfg, "MODEL", "") or default_model) if cfg else default_model
            _GLOBAL_CLIENT = OpenAICompatClient(
                api_key=api_key, model=model, base_url=base_url,
                provider_name=provider, call_budget=SHARED_CALL_BUDGET,
            )
            _CLIENTS[wanted] = _GLOBAL_CLIENT
            return _GLOBAL_CLIENT
        except Exception:
            return None


# Alias for clearer future code — same singleton accessor.
get_llm_client = get_claude_client


def is_anthropic_provider(provider: str) -> bool:
    """True if the given provider name uses the native Anthropic API."""
    return provider.lower() in ("anthropic", "claude")
