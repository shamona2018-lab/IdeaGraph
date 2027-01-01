"""
lab_hide.py - options hidden in the REMOVE step of the friendly interface.

The owner agreed to every verdict in friendly-ui/first/FIRST-audit.md and on
2027-01-01 asked to remove what Lab does not need. His rule: hide first,
delete the code no earlier than two weeks later, in its own commit, and never
delete user data. So nothing here deletes anything: the hidden options stop
being drawn, and IDEAGRAPH_SHOW_HIDDEN=1 brings every one of them back.

Hidden (audit row numbers):
  10  home stats row (level, XP, streak)        12  welcome banner, tutorial
  11  "Show extras" switch and 9 home tabs; Blind Review, Collaborators and
      Mentor stay
  18  sidebar XP card, quest, invite link       20  sidebar plan card
      (plans stay in Manage account)
  46  result tabs Trends and Community          53  "Report a bug" menu link
"""
from __future__ import annotations

import os
from typing import Any, Callable, List, Optional, Sequence

from open_tabs import HIDDEN_TAB

HUB_TABS_HIDDEN = {"🌟 Daily Pick", "🧬 Mutation Lab", "📜 Manifesto", "🎰 Roulette", "🔮 Prophecy",
                   "🏅 Olympics", "🏆 Achievements", "📣 Feed", "ℹ️ How it Works"}
RESULT_TABS_HIDDEN = {"Trends", "Community"}


def on() -> bool:
    """True while the hidden options stay hidden (the default)."""
    return os.environ.get("IDEAGRAPH_SHOW_HIDDEN", "").strip().lower() not in ("1", "true", "yes", "on")


def tabs(make_tabs: Callable[..., List[Any]], labels: Sequence[str], key: str, hidden: set,
         shown: Optional[Sequence[str]] = None, **kw: Any) -> List[Any]:
    """open_tabs.make_tabs (passed in) without the hidden labels. Returns one entry per label, in the
    same order, so the code that indexes the list is unchanged; a hidden label
    gets HIDDEN_TAB, which open_tab never opens."""
    shown = list(shown) if shown is not None else None
    keep = [i for i, n in enumerate(labels) if not (on() and n in hidden)]
    made = make_tabs([labels[i] for i in keep], key=key,
                     shown=[shown[i] for i in keep] if shown is not None else None, **kw)
    out: List[Any] = [HIDDEN_TAB] * len(labels)
    for j, i in enumerate(keep):
        out[i] = made[j]
    return out
