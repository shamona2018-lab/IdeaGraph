"""
tools/lanes.py — one small queue per paper source, so a slow source can only delay itself.

Before (Rounds 3-4): every source call of every search ran on one shared
32-thread pool. arXiv lets one call through every 3 s and Semantic Scholar
one every 1.2 s, so under load their calls piled up inside those gates and
held the shared threads; OpenAlex, PubMed and Crossref calls then never got
a thread before the search deadline. Measured with the real pacing gates
and a 0.3 s stand-in for the network: 20 new topics at once left 51 of 60
searches with no source at all.

Now each source has a lane: its own few worker threads (as many as the
source lets through at once), a count of calls waiting or running, and a
running average of seconds per call. A new call is refused at once when every worker
of its lane is taken and

    (waiting / workers + 1) * seconds_per_call  >  the search deadline

because it could not answer in time anyway. A call whose search already
returned is cancelled while it is still queued, which frees its place.
Same measurement with lanes: 0 of 59 searches without a source.

Public API:
    lane(name) → Lane
    Lane.submit(fn, *args, budget_s) → Future | None   (None = refused)
    stats() → {name: {"pending", "workers", "service_s", "refused", "done"}}
    reset()                                            (tests)
"""
from __future__ import annotations

import importlib
import os
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Callable, Dict, Optional

# (workers, first guess of seconds per call). Workers follow what the
# source's own gate lets through at once.
_DEFAULTS = {"arxiv": (1, 3.0), "semantic_scholar": (1, 1.2), "openalex": (3, 0.6),
             "crossref": (1, 1.0), "pubmed": (1, 0.8)}
_TYPICAL_HTTP_S = 0.3


class Lane:
    def __init__(self, name: str, workers: int = 1, service_s: float = 1.0) -> None:
        self.name = name
        self.workers = max(1, int(workers))
        self.service_s = max(0.05, float(service_s))
        self.pending = 0            # waiting + running
        self.refused = 0
        self.done = 0
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix=f"lane-{name}")

    def est_wait_s(self) -> float:
        with self._lock:
            return self.pending * self.service_s / self.workers

    def _admit(self, budget_s: float) -> bool:
        with self._lock:
            # a free worker always takes the call; only a queue can be too long
            if self.pending >= self.workers and (self.pending / self.workers + 1) * self.service_s > budget_s:
                self.refused += 1
                return False
            self.pending += 1
            return True

    def _release(self, dt: Optional[float]) -> None:
        with self._lock:
            self.pending = max(0, self.pending - 1)
            if dt is not None:
                self.done += 1
                # a moving average, capped so one very slow call does not close the lane for long
                self.service_s = max(0.05, min(30.0, 0.7 * self.service_s + 0.3 * dt))

    def submit(self, fn: Callable[..., Any], *args: Any, budget_s: float) -> Optional[Future]:
        """A Future, or None when this source's queue is already longer than `budget_s`."""
        if not self._admit(float(budget_s)):
            return None
        box: Dict[str, float] = {}

        def run() -> Any:
            t = time.monotonic()
            try:
                return fn(*args)
            finally:
                box["dt"] = time.monotonic() - t

        try:
            fut = self._pool.submit(run)
        except RuntimeError:            # interpreter shutting down
            self._release(None)
            return None
        fut.add_done_callback(lambda f: self._release(None if f.cancelled() else box.get("dt")))
        return fut


_LANES: Dict[str, Lane] = {}
_LOCK = threading.Lock()


def _config(name: str) -> tuple:
    workers, service = _DEFAULTS.get(name, (1, 1.0))
    try:
        m = importlib.import_module("tools." + name)
        workers = int(getattr(m, "_CONCURRENCY", workers))
        gap = float(m.min_gap()) if hasattr(m, "min_gap") else float(getattr(m, "_MIN_GAP", service))
        calls = 2 if name == "pubmed" else 1          # esearch + efetch
        service = calls * max(gap, _TYPICAL_HTTP_S)
    except Exception:  # noqa: BLE001
        pass
    env = os.environ.get("IDEAGRAPH_LANE_" + name.upper(), "").strip()
    if env:
        try:
            workers = max(1, int(env))
        except ValueError:
            pass
    return workers, service


def lane(name: str) -> Lane:
    with _LOCK:
        ln = _LANES.get(name)
        if ln is None:
            workers, service = _config(name)
            ln = _LANES[name] = Lane(name, workers, service)
        return ln


def stats() -> Dict[str, Dict[str, Any]]:
    with _LOCK:
        lanes = dict(_LANES)
    return {n: {"pending": ln.pending, "workers": ln.workers, "service_s": round(ln.service_s, 2),
                "refused": ln.refused, "done": ln.done} for n, ln in lanes.items()}


def reset() -> None:
    """Forget every lane (tests). Running calls finish on their old threads."""
    with _LOCK:
        old = list(_LANES.values())
        _LANES.clear()
    for ln in old:
        ln._pool.shutdown(wait=False, cancel_futures=True)
