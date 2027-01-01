"""One small SQLite file for the catch memory (B6), the records (B11) and the seats (B13).

Nothing is ever deleted: a label that changes gets a new version row and the
old one stays with the reason. IDEAGRAPH_NC_DB picks the file.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

_LOCK = threading.Lock()
SCHEMA = """
CREATE TABLE IF NOT EXISTS catches (line TEXT, idea TEXT, paper_json TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS labels (idea_key TEXT, version INTEGER, at TEXT, label TEXT, reason TEXT, record_json TEXT,
                                   PRIMARY KEY (idea_key, version));
CREATE TABLE IF NOT EXISTS seats (parent TEXT, left_words TEXT, came_words TEXT, user_id TEXT, at TEXT,
                                  UNIQUE (parent, left_words, came_words, user_id));
"""


def path() -> Path:
    p = Path(os.getenv("IDEAGRAPH_NC_DB") or Path(__file__).resolve().parent.parent / "data" / "novelty_check.sqlite")
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def conn() -> sqlite3.Connection:
    c = sqlite3.connect(str(path()), timeout=30)
    c.executescript(SCHEMA)
    return c


def execute(sql: str, args: tuple = ()) -> List[tuple]:
    with _LOCK:
        c = conn()
        try:
            rows = c.execute(sql, args).fetchall()
            c.commit()
            return rows
        finally:
            c.close()


def dumps(x: Any) -> str:
    return json.dumps(x, ensure_ascii=False, sort_keys=True)
