"""
run_guard.py — keep a public deployment polite and its errors friendly.

Two small tools for the Streamlit app, both usable (and tested) without
Streamlit installed:

1. A per-user run limiter for the expensive actions (swarm runs, full
   pipeline runs) so one visitor cannot drain the LLM budget:

       ok, msg = check_run_allowed("swarm", user_key)
       if not ok:
           st.warning(msg); st.stop()

   Limits come from the environment and are read on every call, so an
   operator can change them without a code change:

       IDEAGRAPH_RUNS_PER_HOUR=30            # default for every kind
       IDEAGRAPH_SWARM_RUNS_PER_HOUR=10      # per-kind override
       IDEAGRAPH_PIPELINE_RUNS_PER_HOUR=0    # 0 or negative = unlimited
       IDEAGRAPH_SERVER_RUNS_PER_DAY=200     # whole server, any 24 hours

   State is in memory (per process). That is enough for a single-machine
   deployment; a restart forgets the counts, which only errs in the
   visitor's favour.

2. An error boundary that turns a crash into one plain sentence, an
   incident id the visitor can quote, and a next step, while the full
   traceback goes to the server log:

       with error_boundary(st, "novelty swarm"):
           run_the_swarm()

   Set IDEAGRAPH_DEBUG=1 to also show the traceback in the page.

Public API:
    check_run_allowed(kind, key, now=None) -> (bool, str)
    runs_per_hour(kind) -> int        # effective limit, <= 0 means unlimited
    reset() -> None                   # forget all counts (tests)
    error_boundary(st, where)         # context manager
    friendly_message(exc) -> str
    is_control_flow(exc) -> bool
"""
from __future__ import annotations

import logging
import math
import os
import threading
import time
import traceback
import uuid
from collections import deque
from contextlib import contextmanager
from typing import Any, Deque, Dict, Iterator, Mapping, Optional, Tuple

log = logging.getLogger("ideagraph.run_guard")

WINDOW_S = 3600.0
DEFAULT_RUNS_PER_HOUR = 30

_lock = threading.Lock()
_runs: Dict[Tuple[str, str], Deque[float]] = {}


# ── Rate limiting ───────────────────────────────────────────────────────────

def _env_int(name: str, env: Optional[Mapping[str, str]] = None) -> Optional[int]:
    raw = ((os.environ if env is None else env).get(name) or "").strip()
    if not raw:
        return None
    try:
        return int(float(raw))
    except ValueError:
        log.warning("Ignoring non-numeric %s=%r", name, raw)
        return None


def runs_per_hour(kind: str, env: Optional[Mapping[str, str]] = None) -> int:
    """Effective hourly limit for *kind*; a value <= 0 means unlimited.
    Reads os.environ unless another mapping is passed (preflight does)."""
    specific = _env_int(f"IDEAGRAPH_{(kind or '').strip().upper()}_RUNS_PER_HOUR", env)
    if specific is not None:
        return specific
    general = _env_int("IDEAGRAPH_RUNS_PER_HOUR", env)
    return DEFAULT_RUNS_PER_HOUR if general is None else general


def _prune(t: float) -> None:
    """Drop expired timestamps and the buckets they empty (caller holds _lock),
    so the store only holds keys active in the last hour."""
    for k in list(_runs):
        q = _runs[k]
        while q and q[0] <= t - WINDOW_S:
            q.popleft()
        if not q:
            del _runs[k]


# ── Whole-server ceiling ────────────────────────────────────────────────────
# Per-user limits do not stop many new accounts from spending the operator's
# AI key together. IDEAGRAPH_SERVER_RUNS_PER_DAY caps the real runs the whole
# server starts in any 24 hours (0 or negative = no ceiling). Unset, a shared
# server gets DEFAULT_SERVER_RUNS_PER_DAY; a one-person install
# (IDEAGRAPH_SINGLE_USER=1) gets no ceiling.

DAY_S = 86400.0
DEFAULT_SERVER_RUNS_PER_DAY = 200
_server_runs: Deque[float] = deque()


def server_runs_per_day(env: Optional[Mapping[str, str]] = None) -> int:
    """Effective whole-server daily ceiling; <= 0 means none."""
    value = _env_int("IDEAGRAPH_SERVER_RUNS_PER_DAY", env)
    if value is not None:
        return value
    single = str((os.environ if env is None else env).get("IDEAGRAPH_SINGLE_USER", "0")).strip() == "1"
    return 0 if single else DEFAULT_SERVER_RUNS_PER_DAY


def _server_day_allows(t: float) -> Tuple[bool, str]:
    cap = server_runs_per_day()
    if cap <= 0:
        return True, ""
    with _lock:
        while _server_runs and _server_runs[0] <= t - DAY_S:
            _server_runs.popleft()
        if len(_server_runs) < cap:
            return True, ""
        wait_s = max(0.0, _server_runs[0] + DAY_S - t)
    log.warning("Server-wide daily run ceiling reached (%d runs in 24h)", cap)
    hours = max(1, int(math.ceil(wait_s / 3600.0)))
    return False, ("IdeaGraph has reached today's limit of AI runs for everyone. "
                   f"Please try again in about {hours} hour{'s' if hours != 1 else ''}.")


def _server_day_record(t: float, locked: bool = False) -> None:
    if server_runs_per_day() <= 0:
        return
    if locked:
        _server_runs.append(t)
        return
    with _lock:
        _server_runs.append(t)


def refund_run(kind: str, key: str) -> None:
    """Give back the most recent run counted for (kind, key): for a run that
    was refused or failed before doing any LLM work."""
    bucket_key = ((kind or "").strip().lower(), str(key or "anonymous"))
    with _lock:
        q = _runs.get(bucket_key)
        if q:
            q.pop()
            if not q:
                del _runs[bucket_key]
            if _server_runs:
                _server_runs.pop()


def check_run_allowed(kind: str, key: str, now: Optional[float] = None) -> Tuple[bool, str]:
    """Record a run for (kind, key) if the sliding one-hour window allows it.

    Returns (True, "") when the run may start (and counts it), or
    (False, friendly sentence) when the visitor has to wait.
    """
    t = time.time() if now is None else float(now)
    ok, why = _server_day_allows(t)
    if not ok:
        return False, why
    limit = runs_per_hour(kind)
    if limit <= 0:
        _server_day_record(t)
        return True, ""
    bucket_key = ((kind or "").strip().lower(), str(key or "anonymous"))
    with _lock:
        _prune(t)
        q = _runs.setdefault(bucket_key, deque())
        if len(q) < limit:
            q.append(t)
            _server_day_record(t, locked=True)
            return True, ""
        wait_s = max(0.0, q[0] + WINDOW_S - t)
    minutes = max(1, int(math.ceil(wait_s / 60.0)))
    unit = "minute" if minutes == 1 else "minutes"
    label = bucket_key[0] or "run"
    return False, (f"You've reached the limit of {limit} {label} runs per hour; "
                   f"you can start the next one in about {minutes} {unit}.")


def session_key(session_state: Any) -> str:
    """Rate-limit key for a Streamlit session: the logged-in user id when there
    is one, otherwise a random id kept in the session for its lifetime."""
    try:
        uid = session_state.get("user_id")
        if uid:
            return f"user:{uid}"
        sid = session_state.get("_run_guard_sid")
        if not sid:
            sid = uuid.uuid4().hex
            session_state["_run_guard_sid"] = sid
        return f"session:{sid}"
    except Exception:  # noqa: BLE001 — a broken session object must not block runs
        return "session:unknown"


def reset() -> None:
    """Forget every recorded run (for tests and admin resets)."""
    with _lock:
        _runs.clear()
        _server_runs.clear()


# ── Error boundary ──────────────────────────────────────────────────────────

_CONTROL_FLOW_NAMES = {"RerunException", "StopException"}
_CONTROL_FLOW_TYPES: Tuple[type, ...] = ()
try:  # pragma: no cover - depends on the installed Streamlit
    from streamlit.runtime.scriptrunner import RerunException as _Rerun  # type: ignore
    _CONTROL_FLOW_TYPES += (_Rerun,)
except Exception:  # noqa: BLE001
    pass
try:  # pragma: no cover
    from streamlit.runtime.scriptrunner import StopException as _Stop  # type: ignore
    _CONTROL_FLOW_TYPES += (_Stop,)
except Exception:  # noqa: BLE001
    pass


def is_control_flow(exc: BaseException) -> bool:
    """True for Streamlit's rerun/stop signals, which must never be swallowed."""
    if _CONTROL_FLOW_TYPES and isinstance(exc, _CONTROL_FLOW_TYPES):
        return True
    return any(c.__name__ in _CONTROL_FLOW_NAMES for c in type(exc).__mro__)


def _debug_enabled() -> bool:
    return (os.environ.get("IDEAGRAPH_DEBUG") or "").strip().lower() in {"1", "true", "yes", "on"}


def friendly_message(exc: BaseException) -> str:
    """One actionable line for the most common failures."""
    name = type(exc).__name__
    raw = f"{name}: {exc}"
    low = raw.lower()
    status = None
    resp = getattr(exc, "response", None)
    code = getattr(resp, "status_code", None) or getattr(exc, "status_code", None)
    if isinstance(code, int):
        status = code
    if status in (401, 403) or "unauthorized" in low or "invalid api key" in low or "incorrect api key" in low:
        return "The AI provider rejected the API key; an admin should check it in Admin → LLM Provider."
    if status == 429 or "rate limit" in low or "quota" in low or "too many requests" in low:
        return "The AI provider's rate limit or quota is used up; wait a few minutes and try again."
    if isinstance(exc, TimeoutError) or "timeout" in low or "timed out" in low:
        return "The AI provider took too long to answer; try again, or pick a smaller run."
    if (isinstance(exc, ConnectionError) or "proxyerror" in low or "connectionerror" in low
            or "max retries" in low or "name or service not known" in low or "tunnel" in low):
        return "The app could not reach the AI provider (network or proxy problem); try again shortly."
    if isinstance(status, int) and 500 <= status < 600:
        return "The AI provider is having an outage; try again in a few minutes."
    try:
        from novelty_swarm import humanize_llm_error
        line = humanize_llm_error(raw)
        if line and line != raw[:160]:
            return line[0].upper() + line[1:] + "."
    except Exception:  # noqa: BLE001
        pass
    return "Something went wrong on our side while doing this."


@contextmanager
def error_boundary(st: Any, where: str) -> Iterator[None]:
    """Show a friendly error instead of a traceback; log the details.

    Re-raises Streamlit control-flow exceptions (st.rerun / st.stop) and
    anything that is not an Exception (KeyboardInterrupt, SystemExit).
    """
    try:
        yield
    except Exception as exc:  # noqa: BLE001
        if is_control_flow(exc):
            raise
        incident = uuid.uuid4().hex[:8]
        log.error("Incident %s in %s: %s\n%s", incident, where, exc,
                  "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
        msg = (f"{friendly_message(exc)} (incident {incident}, while running {where}). "
               "Please try again; if it keeps happening, share the incident id with the site owner.")
        try:
            st.error(msg)
            if _debug_enabled():
                st.exception(exc)
        except Exception as ui_exc:  # noqa: BLE001
            if is_control_flow(ui_exc):
                raise
            log.error("Incident %s: could not render the error message: %s", incident, ui_exc)


def show_error(st: Any, label: str, exc: BaseException) -> str:
    """Inline version of error_boundary for code that already caught `exc`:
    log the traceback under an incident id and show `label` plus one plain
    line instead of the raw exception text. Returns the incident id."""
    if not isinstance(exc, BaseException):      # some callers hold an error string
        exc = RuntimeError(str(exc))
    incident = uuid.uuid4().hex[:8]
    log.error("Incident %s (%s): %s\n%s", incident, label, exc,
              "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
    try:
        st.error(f"{label.rstrip('.:')}. {friendly_message(exc)} (incident {incident})")
        if _debug_enabled():
            st.exception(exc)
    except Exception as ui_exc:  # noqa: BLE001
        if is_control_flow(ui_exc):
            raise
        log.error("Incident %s: could not render the error message: %s", incident, ui_exc)
    return incident
