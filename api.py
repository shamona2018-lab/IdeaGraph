"""
api.py - REST API for programmatic IdeaGraph pipeline access.

Endpoints:
  POST /api/run          — Start a pipeline run (returns run_id)
  GET  /api/status/{id}  — Check run status + live progress
  GET  /api/results/{id} — Get full results
  GET  /api/ideas/{id}   — Get just the ideas
  GET  /api/runs         — List all runs
  GET  /api/health       — Health check

Auth (send `Authorization: Bearer <token>`):
  - Personal API key (`ig_…`, created under Manage account → API keys):
    Team plan and up. Each run counts against the owner's monthly runs and
    extra-run credits, and a key only sees its owner's runs.
  - API_BEARER_TOKEN (operator): unmetered, sees every run.
  - No token: allowed only while API_BEARER_TOKEN is unset and
    API_ALLOW_ANONYMOUS isn't 0 (local development). Set
    API_ALLOW_ANONYMOUS=0 on a public deployment.

Usage:
  uvicorn api:app --port 8502
  # or
  python api.py

Example:
  curl -X POST http://localhost:8502/api/run \
    -H "Content-Type: application/json" \
    -d '{"topic": "transformer attention mechanisms", "budget_usd": 1.0}'

  curl http://localhost:8502/api/status/<run_id>
  curl http://localhost:8502/api/results/<run_id>
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

try:
    from fastapi import FastAPI, HTTPException, Request, Header
    from fastapi.middleware.cors import CORSMiddleware
    from pydantic import BaseModel, Field
    HAS_FASTAPI = True
except ImportError:
    HAS_FASTAPI = False

from production_optimization import (
    InputValidationError,
    RateLimiter,
    address_key,
    get_bad_token_limiter,
    get_circuit_breaker,
    get_concurrency_guard,
    get_cost_tracker,
    get_rate_limiter,
    health_snapshot,
    trust_proxy,
    validate_run_input,
)

# CORS allowlist — comma-separated origins via env, defaults to localhost only.
_ALLOWED_ORIGINS = [
    o.strip() for o in os.getenv(
        "API_ALLOWED_ORIGINS",
        "http://localhost:8510,http://localhost:3000",
    ).split(",") if o.strip()
]
# Optional bearer token for API auth (opt-in; set API_BEARER_TOKEN to enforce).
_API_BEARER_TOKEN = os.getenv("API_BEARER_TOKEN", "").strip()


_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


def _allow_anonymous(client_host: Optional[str] = None, forwarded: bool = False) -> bool:
    """Tokenless calls are a local-development convenience: only while no
    operator token is set, and only from this machine. A request that came
    through a proxy (X-Forwarded-For) is never anonymous, so a server behind
    a reverse proxy on localhost isn't opened to the internet."""
    if _API_BEARER_TOKEN:
        return False
    if os.getenv("API_ALLOW_ANONYMOUS", "1").strip().lower() in ("0", "false", "no", "off"):
        return False
    if client_host is None:
        return True
    return (not forwarded) and client_host in _LOOPBACK_HOSTS

# Run-retention: drop completed runs older than N seconds to bound memory.
_RUN_RETENTION_S = int(os.getenv("API_RUN_RETENTION_S", "3600"))
_RUN_MAX_ENTRIES = int(os.getenv("API_RUN_MAX_ENTRIES", "10000"))

# Status and result reads allowed per minute, per key owner or address.
_READ_LIMIT = max(1, int(os.getenv("API_READ_LIMIT", "240")))

# Storage for active/completed runs. In this process's memory: run the API
# with one worker, or a status call can land on a worker that lacks the run.
_RUNS: Dict[str, Dict[str, Any]] = {}
_RUNS_LOCK = threading.Lock()


def _gc_runs() -> None:
    """Evict old completed runs so _RUNS doesn't grow unbounded."""
    now = time.time()
    with _RUNS_LOCK:
        if len(_RUNS) <= _RUN_MAX_ENTRIES and all(
            now - r.get("created_at", now) < _RUN_RETENTION_S
            for r in _RUNS.values()
        ):
            return
        # Prefer evicting completed/errored runs first.
        victims = [
            (rid, r) for rid, r in _RUNS.items()
            if r.get("status") in ("completed", "error")
            and now - r.get("completed_at", r.get("created_at", now)) > _RUN_RETENTION_S
        ]
        for rid, _ in victims:
            _RUNS.pop(rid, None)
        # If still oversize, drop the oldest completed/errored.
        if len(_RUNS) > _RUN_MAX_ENTRIES:
            completed = sorted(
                ((rid, r) for rid, r in _RUNS.items()
                 if r.get("status") in ("completed", "error")),
                key=lambda kv: kv[1].get("completed_at") or kv[1].get("created_at", 0),
            )
            for rid, _ in completed[: len(_RUNS) - _RUN_MAX_ENTRIES]:
                _RUNS.pop(rid, None)


if HAS_FASTAPI:

    class RunRequest(BaseModel):
        topic: str = Field(..., description="Research topic to explore")
        budget_usd: float = Field(2.0, description="API budget in USD")
        max_iterations: int = Field(10, description="Max ideation iterations")
        max_scientist_iterations: int = Field(2, description="Max scientist loop iterations (1-5)")
        debate_enabled: bool = Field(False, description="Enable debate arena")
        execution_timeout: int = Field(600, description="Execution timeout (seconds, 60-3600)")
        provider: str = Field("", description="LLM provider override")
        model: str = Field("", description="Model override")

    class RunResponse(BaseModel):
        run_id: str
        status: str
        message: str

    class StatusResponse(BaseModel):
        run_id: str
        status: str
        progress: List[str] = []
        elapsed_s: float = 0
        error: Optional[str] = None

    app = FastAPI(
        title="IdeaGraph API",
        description="REST API for automated research ideation and experimentation",
        version="2.0.0",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )

    def _client_ip(request: Request) -> str:
        # Anyone can send X-Forwarded-For, so it counts only when the operator
        # says a proxy sets it (API_TRUST_PROXY=1). The last entry is the one
        # that proxy added; earlier ones came with the request.
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd and trust_proxy():
            return fwd.split(",")[-1].strip()
        return request.client.host if request.client else "unknown"

    # Fingerprints of keys that worked, so that a stranger's wrong tokens from
    # a shared address do not shut out the people using theirs.
    _GOOD_TOKENS: Dict[str, bool] = {}

    def _require_auth(authorization: Optional[str], request: Request) -> Dict[str, Any]:
        """Identify the caller: {"kind": "operator" | "user" | "anonymous",
        "user_id": int | None}. Raises 401 when no valid credential is
        given and tokenless access isn't allowed."""
        token = ""
        if authorization and authorization.lower().startswith("bearer "):
            token = authorization.split(" ", 1)[1].strip()
        if not token:
            host = request.client.host if request.client else ""
            if _allow_anonymous(host, bool(request.headers.get("x-forwarded-for"))):
                return {"kind": "anonymous", "user_id": None}
            raise HTTPException(401, "Missing bearer token")
        # Constant-time comparison to thwart timing attacks.
        import hmac
        if _API_BEARER_TOKEN and hmac.compare_digest(token, _API_BEARER_TOKEN):
            return {"kind": "operator", "user_id": None}
        import hashlib
        failed, addr = get_bad_token_limiter(), address_key(_client_ip(request)) or _client_ip(request)
        mark = hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()
        wait = failed.retry_after(addr)
        if wait and mark not in _GOOD_TOKENS:
            raise HTTPException(429, f"Too many invalid tokens from this address. Retry in {wait}s.")
        try:
            import db
            user_id = db.user_for_api_key(token)
        except Exception:
            user_id = None
        if user_id:
            if len(_GOOD_TOKENS) >= 10_000:
                _GOOD_TOKENS.clear()
            _GOOD_TOKENS[mark] = True
            return {"kind": "user", "user_id": user_id}
        _GOOD_TOKENS.pop(mark, None)
        failed.record(addr)
        raise HTTPException(401, "Invalid bearer token")

    def _visible(run: Dict[str, Any], caller: Dict[str, Any]) -> bool:
        """The operator sees every run; a personal key only its own; a
        tokenless local caller only tokenless runs."""
        if caller["kind"] == "operator":
            return True
        return run.get("owner_id") == caller["user_id"]

    def _get_run(run_id: str, caller: Dict[str, Any]) -> Dict[str, Any]:
        with _RUNS_LOCK:
            run = _RUNS.get(run_id)
        if not run or not _visible(run, caller):
            raise HTTPException(404, "Run not found")
        return run

    # Reading a run costs almost nothing and clients poll it, so reads have
    # their own limit (API_READ_LIMIT a minute) and never use up the run limit.
    _READ_LIMITER = RateLimiter(
        user_limit=_READ_LIMIT, ip_limit=_READ_LIMIT,
        bucket_capacity=max(1, _READ_LIMIT // 2), bucket_refill=_READ_LIMIT / 60.0,
    )

    def _check_limit(limiter: RateLimiter, request: Request, caller: Dict[str, Any]) -> None:
        """Counted per owner of the API key, or per address without one."""
        if caller["kind"] == "user":
            ok, reason = limiter.check(user_id=caller["user_id"])
        elif caller["kind"] == "operator":
            ok, reason = limiter.check(user_id="operator")
        else:
            ok, reason = limiter.check(ip=address_key(_client_ip(request)) or _client_ip(request))
        if not ok:
            raise HTTPException(429, reason)

    def _check_read_limit(request: Request, caller: Dict[str, Any]) -> None:
        _check_limit(_READ_LIMITER, request, caller)

    def _run_pipeline_bg(run_id: str, params: dict) -> None:
        """Run pipeline in background thread."""
        try:
            import config
            from run_context import run_settings
            from pipeline_v2 import AutomatedScientist

            progress_log: List[str] = []
            def on_progress(msg: str) -> None:
                progress_log.append(msg)
                with _RUNS_LOCK:
                    _RUNS[run_id]["progress"] = progress_log[-50:]

            with _RUNS_LOCK:
                _RUNS[run_id]["status"] = "running"
                _RUNS[run_id]["started_at"] = time.time()

            scientist = AutomatedScientist()
            # The provider and model apply to this run only.
            provider, model = params.get("provider") or "", params.get("model") or ""
            if provider and not model and provider != config.PROVIDER:
                model = config._DEFAULT_MODELS.get(provider, "")   # the server's model belongs to its own provider
            with run_settings(provider, model):
                results = scientist.run(
                    topic=params["topic"],
                    budget_usd=params.get("budget_usd", 2.0),
                    max_ideation_iterations=params.get("max_iterations", 10),
                    max_scientist_iterations=params.get("max_scientist_iterations", 2),
                    execution_timeout=params.get("execution_timeout", 600),
                    on_progress=on_progress,
                    debate_enabled=params.get("debate_enabled", False),
                    user_id=params.get("owner_id"),
                )

            with _RUNS_LOCK:
                _RUNS[run_id]["status"] = "completed"
                _RUNS[run_id]["results"] = results
                _RUNS[run_id]["completed_at"] = time.time()

        except Exception as exc:
            with _RUNS_LOCK:
                _RUNS[run_id]["status"] = "error"
                _RUNS[run_id]["error"] = str(exc)

    @app.get("/metrics")
    def metrics_endpoint():
        """Prometheus scrape endpoint (text/plain; version=0.0.4)."""
        from fastapi.responses import PlainTextResponse
        from observability import metrics
        return PlainTextResponse(
            metrics.render_prometheus(),
            media_type="text/plain; version=0.0.4",
        )

    @app.get("/api/health")
    def health():
        active = sum(1 for r in _RUNS.values() if r.get("status") == "running")
        snap = health_snapshot()
        try:
            import prior_art
            papers = prior_art.source_status()   # which paper sources are skipped as offline
        except Exception:
            papers = {}
        return {
            "status": "ok",
            "version": "2.0.0",
            "active_runs": active,
            "total_runs": len(_RUNS),
            "diagnostics": snap,
            "paper_search": papers,
        }

    @app.post("/api/run", response_model=RunResponse)
    def start_run(
        req: RunRequest,
        request: Request,
        authorization: Optional[str] = Header(None),
    ):
        caller = _require_auth(authorization, request)
        owner_id = caller["user_id"]

        # 0. Personal keys: plan must include the API, the shared
        #    server's provider/model can't be switched, and the run must
        #    fit the owner's monthly runs + credits.
        if caller["kind"] == "user":
            import billing
            if not billing.has_feature(owner_id, "api_access"):
                raise HTTPException(403, billing.locked_message("api_access"))

        # The operator pays for the AI, so only the operator may pick it.
        if caller["kind"] != "operator" and (
            (req.provider or "").strip() or (req.model or "").strip()
        ):
            raise HTTPException(
                400, "provider and model overrides need the operator token",
            )

        # 1. Rate limit.
        ip = _client_ip(request)
        _check_limit(get_rate_limiter(), request, caller)

        # 2. Validate & sanitise input (prevents prompt-injection + DoS-by-huge-topic).
        try:
            clean_topic, clean_budget, clean_iters = validate_run_input(
                req.topic, req.budget_usd, req.max_iterations, tier="pro",
            )
        except InputValidationError as exc:
            raise HTTPException(400, str(exc))

        # 3. Monthly runs (personal keys only; operator runs are unmetered).
        if owner_id is not None:
            from production_optimization import get_quota_enforcer
            ok_q, reason_q = get_quota_enforcer().try_acquire_run(owner_id)
            if not ok_q:
                raise HTTPException(402, reason_q)

        def _release_quota(success: bool) -> None:
            if owner_id is not None:
                from production_optimization import get_quota_enforcer
                get_quota_enforcer().release_run(owner_id, success=success)

        # 4. Global concurrency cap.
        ok_c, reason_c = get_concurrency_guard().acquire(user_id=None)
        if not ok_c:
            _release_quota(False)
            raise HTTPException(503, reason_c)

        # 5. Reject providers with an open circuit breaker.
        provider_pref = (req.provider or "").strip().lower() or None
        if provider_pref:
            ok_cb, reason_cb = get_circuit_breaker().allow(provider_pref)
            if not ok_cb:
                get_concurrency_guard().release(user_id=None)
                _release_quota(False)
                raise HTTPException(503, reason_cb)

        _gc_runs()

        run_id = uuid.uuid4().hex[:12]
        params = req.model_dump() if hasattr(req, "model_dump") else req.dict()
        params["topic"] = clean_topic
        params["budget_usd"] = clean_budget
        params["max_iterations"] = clean_iters
        # Same limits as the sliders in the app.
        params["max_scientist_iterations"] = max(1, min(5, req.max_scientist_iterations))
        params["execution_timeout"] = max(60, min(3600, req.execution_timeout))
        params["provider"] = (req.provider or "").strip().lower()
        params["model"] = (req.model or "").strip()
        params["owner_id"] = owner_id
        with _RUNS_LOCK:
            _RUNS[run_id] = {
                "status": "queued", "topic": clean_topic,
                "params": params, "progress": [],
                "results": None, "error": None, "created_at": time.time(),
                "client_ip": ip, "owner_id": owner_id,
            }

        def _bg_wrapper(_rid: str, _params: dict) -> None:
            try:
                _run_pipeline_bg(_rid, _params)
            finally:
                get_concurrency_guard().release(user_id=None)
                with _RUNS_LOCK:
                    _ok = _RUNS.get(_rid, {}).get("status") == "completed"
                _release_quota(_ok)

        thread = threading.Thread(target=_bg_wrapper, args=(run_id, params), daemon=True)
        thread.start()
        return RunResponse(run_id=run_id, status="queued", message=f"Pipeline started for: {clean_topic}")

    @app.get("/api/status/{run_id}", response_model=StatusResponse)
    def get_status(
        run_id: str, request: Request,
        authorization: Optional[str] = Header(None),
    ):
        caller = _require_auth(authorization, request)
        _check_read_limit(request, caller)
        run = _get_run(run_id, caller)
        elapsed = 0
        if run.get("started_at"):
            elapsed = (run.get("completed_at") or time.time()) - run["started_at"]
        return StatusResponse(
            run_id=run_id, status=run["status"],
            progress=run.get("progress", [])[-20:],
            elapsed_s=round(elapsed, 1), error=run.get("error"),
        )

    @app.get("/api/results/{run_id}")
    def get_results(run_id: str, request: Request,
                    authorization: Optional[str] = Header(None)):
        caller = _require_auth(authorization, request)
        _check_read_limit(request, caller)
        run = _get_run(run_id, caller)
        if run["status"] != "completed":
            raise HTTPException(400, f"Run not complete yet (status: {run['status']})")
        return {"run_id": run_id, "topic": run["topic"], "results": run["results"]}

    @app.get("/api/ideas/{run_id}")
    def get_ideas(run_id: str, request: Request,
                  authorization: Optional[str] = Header(None)):
        caller = _require_auth(authorization, request)
        _check_read_limit(request, caller)
        run = _get_run(run_id, caller)
        if run["status"] != "completed":
            raise HTTPException(400, f"Run not complete (status: {run['status']})")
        ideas = (run.get("results") or {}).get("ideas", [])
        return {"run_id": run_id, "topic": run["topic"], "ideas_count": len(ideas), "ideas": ideas}

    @app.post("/stripe/webhook")
    async def stripe_webhook(request: Request):
        """Stripe events: completed checkouts and subscription changes
        (a cancellation drops the user to Free). Point the Stripe dashboard
        webhook at https://<api-host>/stripe/webhook and set
        STRIPE_WEBHOOK_SECRET."""
        import stripe_integration as _si
        if not _si.STRIPE_WEBHOOK_SECRET:
            raise HTTPException(503, "STRIPE_WEBHOOK_SECRET is not set")
        payload = await request.body()
        sig = request.headers.get("stripe-signature", "")
        if not sig:
            raise HTTPException(400, "Missing Stripe-Signature header")
        handled = _si.handle_webhook(payload, sig)
        return {"received": True, "handled": bool(handled)}

    @app.get("/api/runs")
    def list_runs(request: Request, authorization: Optional[str] = Header(None)):
        caller = _require_auth(authorization, request)
        _check_read_limit(request, caller)
        with _RUNS_LOCK:
            return [
                {"run_id": rid, "topic": r["topic"], "status": r["status"], "created_at": r.get("created_at", 0)}
                for rid, r in sorted(_RUNS.items(), key=lambda x: x[1].get("created_at", 0), reverse=True)
                if _visible(r, caller)
            ]

else:
    app = None


if __name__ == "__main__":
    if not HAS_FASTAPI:
        print("Install FastAPI: pip install fastapi uvicorn")
    else:
        import uvicorn
        print("IdeaGraph API: http://localhost:8502")
        print("API Docs: http://localhost:8502/docs")
        uvicorn.run(app, host="0.0.0.0", port=8502)
