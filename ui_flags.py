"""ui_flags.py — what a visitor sees by default.

Field-best round 1, step 3 ("the trial"): every option got a verdict of
keep, merge, hide or cut (/mnt/project-files/ideagraph/field-best/trial.md).
Hidden options are not deleted: IDEAGRAPH_SHOW_ALL=1 brings every one back.
Nothing is cut until the owner agrees.
"""
from __future__ import annotations

import os

# Result tabs kept in view (trial row 37); the others are hidden (row 38).
KEPT_RESULT_TABS = ("Scientist", "Ideas", "💬 Chat", "Proposal")

# Home hub tabs kept in view (trial row 14); the rest are hidden (row 13).
KEPT_HUB_TABS = ("ℹ️ How it Works",)

# Account tabs hidden (trial row 43): payments are deferred and the API plan unused.
HIDDEN_ACCOUNT_TABS = ("💳 Plan & billing", "📊 Usage", "🔑 API keys", "🧪 Lab")

REPO_ISSUES = "https://github.com/shamona2018-lab/IdeaGraph/issues"


def show_all() -> bool:
    """True when the deployment asks for every option, hidden ones included."""
    return str(os.getenv("IDEAGRAPH_SHOW_ALL", "")).strip().lower() in ("1", "true", "yes", "on")


def hidden(names, kept) -> set:
    """The names to hide: all but `kept`, unless show_all()."""
    return set() if show_all() else {n for n in names if n not in kept}
