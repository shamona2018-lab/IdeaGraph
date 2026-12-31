"""Novelty check (off by default): labels an idea New, Taken or Cannot tell.

Built step by step on branch novelty-check; see docs/novelty-check.md.
Switch: IDEAGRAPH_NOVELTY_CHECK=on. Nothing in the app calls this package
while the switch is off.
"""
import os


def enabled() -> bool:
    return (os.getenv("IDEAGRAPH_NOVELTY_CHECK") or "").strip().lower() in ("1", "on", "true", "yes")
