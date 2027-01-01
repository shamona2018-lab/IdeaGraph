"""One small question at a time. An Asker is any callable (system, user) -> text."""
from __future__ import annotations

import re
from typing import Any, Callable, Optional, Sequence

Asker = Callable[[str, str], str]


def from_client(client: Any, model: Optional[str] = None, max_tokens: int = 60) -> Asker:
    """Wrap an app client (claude_provider) as an Asker; a failed call answers ""."""
    def ask(system: str, user: str) -> str:
        kw = dict(max_tokens=max_tokens, temperature=0.0)
        if model:
            kw["model_override"] = model
        try:
            r = client.call(system=system, user=user, **kw)
        except Exception:  # noqa: BLE001
            return ""
        return (getattr(r, "text", "") or "") if getattr(r, "success", True) else ""
    return ask


def choice(text: str, options: Sequence[str]) -> str:
    """The first option named in the answer (options checked longest first), or ""."""
    t = (text or "").upper()
    hits = [(t.find(o.upper()), o) for o in sorted(options, key=len, reverse=True) if o.upper() in t]
    return min(hits)[1] if hits else ""


def first_line(text: str) -> str:
    return (text or "").strip().splitlines()[0].strip() if (text or "").strip() else ""


def strip_quotes(text: str) -> str:
    return re.sub(r'^[\s"“”\']+|[\s"“”\']+$', "", text or "")
