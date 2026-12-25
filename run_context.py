"""
run_context.py - What belongs to one run, kept apart from every other run.

Budget, user id, pause controller, provider, model, ideation knobs and token
counts used to be process-wide values, so two people running at once changed
each other's cap, owner and model. They now live in a RunContext held by a
contextvar. `config._current_*`, `config.PROVIDER`, `config.MODEL` and
`config._ideation_knobs` read the active run first and fall back to the
module's own value when no run is active, so existing readers need no change.

Threads don't inherit contextvars: use RunThreadPool where a run fans out.
"""

from __future__ import annotations

import contextvars
import functools
import inspect
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any, Callable, Dict, Iterator, Optional

_EMPTY_METRICS = {"calls": 0, "cache_hits": 0, "errors": 0, "retries": 0}


class RunContext:
    """One run. A run started inside another (the Scientist's ideation stage)
    has its own cap and counters, and what it spends also counts for the
    outer run."""

    def __init__(self, parent: Optional["RunContext"] = None, **values: Any) -> None:
        self.parent = parent
        self.run_id: Optional[str] = values.get("run_id")
        self.budget_usd: Optional[float] = values.get("budget_usd")
        for name in ("user_id", "controller", "provider", "model", "knobs"):
            value = values.get(name)
            if value is None and parent is not None:
                value = getattr(parent, name)
            setattr(self, name, value)
        self._lock = threading.Lock()
        self._tokens: Dict[str, int] = {"prompt": 0, "completion": 0}
        self._metrics: Dict[str, int] = dict(_EMPTY_METRICS)

    # ── Counters ─────────────────────────────────────────────────────────
    def add_usage(self, prompt: int, completion: int) -> None:
        ctx: Optional[RunContext] = self
        while ctx is not None:
            with ctx._lock:
                ctx._tokens["prompt"] += prompt
                ctx._tokens["completion"] += completion
            ctx = ctx.parent

    def add_metric(self, key: str, increment: int = 1) -> None:
        ctx: Optional[RunContext] = self
        while ctx is not None:
            with ctx._lock:
                ctx._metrics[key] = ctx._metrics.get(key, 0) + increment
            ctx = ctx.parent

    def usage(self) -> Dict[str, int]:
        with self._lock:
            return dict(self._tokens)

    def metrics(self) -> Dict[str, int]:
        with self._lock:
            return dict(self._metrics)

    def over_budget(self, cost_of: Callable[[Dict[str, int]], float],
                    slack: float = 1.1) -> bool:
        """True when this run, or a run it is part of, has spent its cap."""
        ctx: Optional[RunContext] = self
        while ctx is not None:
            if ctx.budget_usd and cost_of(ctx.usage()) >= ctx.budget_usd * slack:
                return True
            ctx = ctx.parent
        return False


_RUN: "contextvars.ContextVar[Optional[RunContext]]" = contextvars.ContextVar(
    "ideagraph_run", default=None,
)


def current() -> Optional[RunContext]:
    """The run this thread is working for, or None."""
    return _RUN.get()


@contextmanager
def _activate(ctx: RunContext) -> Iterator[RunContext]:
    token = _RUN.set(ctx)
    try:
        yield ctx
    finally:
        _RUN.reset(token)   # the outer run, if any, is active again


@contextmanager
def run_settings(provider: str = "", model: str = "", knobs: Any = None) -> Iterator[RunContext]:
    """Choices made by whoever starts the run. Wrap the call to run() in it."""
    with _activate(RunContext(parent=current(), provider=provider or None,
                              model=model or None, knobs=knobs)) as ctx:
        yield ctx


@contextmanager
def run_scope(budget_usd: Optional[float] = None, user_id: Optional[int] = None,
              controller: Any = None) -> Iterator[RunContext]:
    """One run. Provider and model are fixed at its start, so a switch in the
    admin page can't change a run half way."""
    import config
    provider, model = config.PROVIDER, config.MODEL
    with _activate(RunContext(
        parent=current(), run_id=uuid.uuid4().hex[:12], budget_usd=budget_usd,
        user_id=user_id, controller=controller, provider=provider, model=model,
    )) as ctx:
        yield ctx


def scoped_run(fn: Callable) -> Callable:
    """Decorator for a pipeline's run(): gives each call its own run_scope."""
    sig = inspect.signature(fn)

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        bound = sig.bind(*args, **kwargs)
        bound.apply_defaults()
        given = bound.arguments
        with run_scope(budget_usd=given.get("budget_usd"), user_id=given.get("user_id"),
                       controller=given.get("runtime_controller")):
            return fn(*args, **kwargs)
    return wrapper


class RunThreadPool(ThreadPoolExecutor):
    """ThreadPoolExecutor whose jobs belong to the run that submitted them."""

    def submit(self, fn: Callable, /, *args: Any, **kwargs: Any):
        return super().submit(contextvars.copy_context().run, fn, *args, **kwargs)
