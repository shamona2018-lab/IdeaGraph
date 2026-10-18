"""
tools/circuit_breaker.py — per-source circuit breaker for the paper-search
wrappers (arXiv, Semantic Scholar, OpenAlex).

Why: when a source is unreachable every call used to pay the full retry
budget (connect error + 2-3 s sleep + retry, or 2 × the read timeout when
the network hangs), once per idea, forever. The breaker turns a source
that keeps failing into an instant "skipped: offline" answer for a while.

Rules (thread-safe, one breaker per source name):
  - `threshold` consecutive network errors / timeouts / 5xx  → OPEN
  - while OPEN, `allow()` is False for `cooldown_s` seconds, so callers
    return immediately with a clear reason instead of touching the network
  - after the cooldown one probe request is let through (HALF-OPEN); its
    failure re-opens the breaker, its success closes it
  - any success resets the failure count

Tuning via env: PAPER_SEARCH_BREAKER_THRESHOLD (default 3),
PAPER_SEARCH_BREAKER_COOLDOWN_S (default 300).

Public API:
    get(name, label="") → CircuitBreaker
    status_all() → {name: status dict}
    reset_all() → None
"""
from __future__ import annotations

import os
import threading
import time
from typing import Any, Dict, Optional


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, str(default))))
    except (TypeError, ValueError):
        return default


DEFAULT_THRESHOLD = _env_int("PAPER_SEARCH_BREAKER_THRESHOLD", 3)
DEFAULT_COOLDOWN_S = float(_env_int("PAPER_SEARCH_BREAKER_COOLDOWN_S", 300))
# A half-open probe that never reports back (thread died) stops blocking
# other callers after this long.
_PROBE_TTL_S = 120.0


class CircuitBreaker:
    def __init__(self, name: str, threshold: int = DEFAULT_THRESHOLD,
                 cooldown_s: float = DEFAULT_COOLDOWN_S,
                 clock=time.monotonic, label: str = "") -> None:
        self.name = name
        self.label = label or name
        self.threshold = max(1, int(threshold))
        self.cooldown_s = float(cooldown_s)
        self._clock = clock
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at: Optional[float] = None
        self._probe_started: Optional[float] = None
        self._last_reason = ""

    # ── queries ──────────────────────────────────────────────────────────
    def allow(self) -> bool:
        """True when a request may go to the network now."""
        with self._lock:
            if self._opened_at is None:
                return True
            now = self._clock()
            if now - self._opened_at < self.cooldown_s:
                return False
            # Cooldown over: let exactly one probe through.
            if self._probe_started is not None and now - self._probe_started < _PROBE_TTL_S:
                return False
            self._probe_started = now
            return True

    def has_recent_failure(self) -> bool:
        """True after at least one consecutive failure. Callers use it to
        skip their in-call retry: a source that just failed is unlikely to
        recover two seconds later, and the retry doubles the wait."""
        with self._lock:
            return self._failures > 0

    def is_open(self) -> bool:
        with self._lock:
            return self._opened_at is not None

    def retry_in(self) -> float:
        """Seconds until the next probe is allowed (0 when closed)."""
        with self._lock:
            if self._opened_at is None:
                return 0.0
            return max(0.0, self.cooldown_s - (self._clock() - self._opened_at))

    def skip_message(self) -> str:
        secs = int(round(self.retry_in()))
        reason = self._last_reason or "repeated network errors"
        return (f"{self.label} skipped: offline after {self.threshold} consecutive "
                f"failures ({reason}); retrying in ~{max(1, secs)}s")

    def status(self) -> Dict[str, Any]:
        with self._lock:
            state = "closed"
            if self._opened_at is not None:
                state = "half_open" if self._probe_started is not None else "open"
            return {"name": self.name, "state": state,
                    "consecutive_failures": self._failures,
                    "last_reason": self._last_reason}

    # ── updates ──────────────────────────────────────────────────────────
    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None
            self._probe_started = None
            self._last_reason = ""

    def record_failure(self, reason: str = "") -> None:
        with self._lock:
            self._failures += 1
            self._last_reason = (reason or "")[:160]
            if self._opened_at is not None:
                # A failed half-open probe re-opens for a full cooldown.
                self._opened_at = self._clock()
                self._probe_started = None
            elif self._failures >= self.threshold:
                self._opened_at = self._clock()
                self._probe_started = None

    def reset(self) -> None:
        self.record_success()


_REGISTRY: Dict[str, CircuitBreaker] = {}
_REGISTRY_LOCK = threading.Lock()


def get(name: str, label: str = "") -> CircuitBreaker:
    """The process-wide breaker for `name` (created on first use)."""
    with _REGISTRY_LOCK:
        br = _REGISTRY.get(name)
        if br is None:
            br = _REGISTRY[name] = CircuitBreaker(name, label=label)
        return br


def status_all() -> Dict[str, Dict[str, Any]]:
    with _REGISTRY_LOCK:
        items = list(_REGISTRY.items())
    return {k: v.status() for k, v in items}


def reset_all() -> None:
    with _REGISTRY_LOCK:
        items = list(_REGISTRY.values())
    for br in items:
        br.reset()
