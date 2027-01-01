"""Exact numbers: Clopper-Pearson limits, Wilson ranges, the chance, the overlap estimate."""
from __future__ import annotations

import math
import random
from typing import List, Optional, Sequence, Tuple


def _binom_cdf(k: int, n: int, p: float) -> float:
    if p <= 0:
        return 1.0
    if p >= 1:
        return 0.0 if k < n else 1.0
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(0, k + 1))


def cp_upper(k: int, n: int, alpha: float = 0.05) -> float:
    """Exact one-sided (1-alpha) upper limit for k of n (Clopper-Pearson)."""
    if n == 0:
        return 1.0
    if k >= n:
        return 1.0
    lo, hi = k / n, 1.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if _binom_cdf(k, n, mid) > alpha:
            lo = mid
        else:
            hi = mid
    return hi


def cp_lower(k: int, n: int, alpha: float = 0.05) -> float:
    if n == 0 or k == 0:
        return 0.0
    return 1.0 - cp_upper(n - k, n, alpha)


def wilson(k: int, n: int, z: float = 1.96) -> Tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


PRIOR = 5   # the two fives: a cautious start for a topic with few ideas


def chance(found: int, not_found: int, miss_rate: float) -> float:
    """((found + 5) / (not found + 5)) x (miss / (1 - miss)), at most 1."""
    if miss_rate >= 1:
        return 1.0
    return min(1.0, (found + PRIOR) / (not_found + PRIOR) * (miss_rate / (1 - miss_rate)))


def overlap_estimate(w_only: int, c_only: int, both: int) -> Optional[Tuple[float, float]]:
    """(estimated total, overlap miss rate) from one word route and one citation
    route, or None when fewer than 5 ideas were found by both."""
    if both < 5:
        return None
    W, C, B = w_only + both, c_only + both, both
    total = (W + 1) * (C + 1) / (B + 1) - 1
    seen = w_only + c_only + both
    return total, max(0.0, (total - seen) / total) if total > 0 else 0.0


def overlap_p5(found_by: Sequence[Tuple[bool, bool]], n: int = 200, seed: int = 1) -> Optional[float]:
    """5th percentile of the overlap miss rate over n resamples of the Taken ideas.
    found_by: one (found by the word route, found by a citation route) per idea."""
    base = [x for x in found_by if x[0] or x[1]]
    if sum(1 for w, c in base if w and c) < 5:
        return None
    rng = random.Random(seed)
    vals: List[float] = []
    for _ in range(n):
        s = [rng.choice(base) for _ in base]
        w = sum(1 for a, b in s if a and not b)
        c = sum(1 for a, b in s if b and not a)
        bb = sum(1 for a, b in s if a and b)
        est = overlap_estimate(w, c, bb)
        if est:
            vals.append(est[1])
    if not vals:
        return None
    vals.sort()
    return vals[max(0, int(0.05 * len(vals)) - 1)]
