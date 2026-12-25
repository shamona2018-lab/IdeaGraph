"""
db.py - SQLite database layer for user accounts, saved results, debates, papers, and agent memory.

Tables:
  - users: id, username, password_hash, salt, created_at
  - results: id, user_id (FK), topic, coverage, ideas_count, results_json, created_at
  - agent_memory: id, user_id, agent_role, memory_type, domain, content, relevance_score, ...
  - debates: id, user_id, result_id (FK), tournament_json, winner_idea_title, rounds_count, ...
  - papers_generated: id, user_id, idea_title, debate_id (FK), paper_markdown, created_at
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

_DB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
_DB_PATH = os.path.join(_DB_DIR, "ideagraph.db")

# ── Thread-local connection pool ─────────────────────────────────────────────
# Previously: one global threading.Lock serialized every DB op, and _get_conn()
# opened+closed a fresh connection on every call. For a Streamlit app with 14
# tabs that each make several db reads per rerun, this turned every rerun into
# a string of serialized connect/close cycles.
#
# Now: each thread gets one persistent SQLite connection cached on a
# threading.local. SQLite WAL mode supports concurrent readers, and
# busy_timeout=5000 handles writer contention at the SQLite layer, so the
# Python-level mutex is redundant. We keep `_lock` as a no-op so existing
# `with _lock:` call sites continue to compile unchanged.

_conn_local = threading.local()


class _PersistentConn:
    """
    Wrapper over sqlite3.Connection that makes .close() a no-op.

    Existing call sites do `conn = _get_conn() ... conn.close()` inside
    try/finally blocks. With thread-local caching we want to reuse the
    same connection, so close() must not actually close it — but it MUST
    roll back any dangling transaction so a failed call doesn't leave
    dirty state visible to the next caller on the same thread.

    Every other attribute delegates to the underlying sqlite3.Connection.
    """
    __slots__ = ("_conn",)

    def __init__(self, conn: sqlite3.Connection) -> None:
        object.__setattr__(self, "_conn", conn)

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_conn"), name)

    def __setattr__(self, name, value):
        setattr(object.__getattribute__(self, "_conn"), name, value)

    def close(self) -> None:
        # No-op close: connection is thread-local and reused across calls.
        # But roll back any dangling transaction so the next caller on this
        # thread inherits a clean state. rollback() is a no-op if there is
        # no open transaction, so this is safe to call unconditionally.
        try:
            object.__getattribute__(self, "_conn").rollback()
        except Exception:
            pass

    def __enter__(self):
        return object.__getattribute__(self, "_conn").__enter__()

    def __exit__(self, exc_type, exc, tb):
        return object.__getattribute__(self, "_conn").__exit__(exc_type, exc, tb)


class _NoOpLock:
    """
    Context manager that does nothing — kept so existing `with _lock:` blocks
    continue to compile. SQLite WAL + busy_timeout handles concurrency at the
    database layer, so the Python-level mutex only serialized ops unnecessarily.
    """
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def acquire(self, *args, **kwargs):
        return True

    def release(self):
        pass


_lock = _NoOpLock()  # API-compatible shim for existing call sites


def _get_conn() -> _PersistentConn:
    """
    Return a thread-local SQLite connection (reused across calls).

    The first call on a thread opens the underlying connection and sets
    pragmas; subsequent calls reuse it. `_PersistentConn.close()` is a
    no-op, so existing try/finally patterns keep working while avoiding
    repeated connect/close overhead.
    """
    wrapped = getattr(_conn_local, "wrapped", None)
    if wrapped is not None:
        return wrapped

    raw = sqlite3.connect(_DB_PATH, check_same_thread=False, timeout=10.0)
    raw.row_factory = sqlite3.Row
    raw.execute("PRAGMA journal_mode=WAL")
    raw.execute("PRAGMA synchronous=NORMAL")   # safe under WAL, much faster
    raw.execute("PRAGMA cache_size=-20000")    # ~20 MB page cache per conn
    raw.execute("PRAGMA mmap_size=30000000")   # 30 MB memory-mapped I/O for read-heavy workloads
    raw.execute("PRAGMA temp_store=MEMORY")
    raw.execute("PRAGMA foreign_keys=ON")
    raw.execute("PRAGMA busy_timeout=5000")    # auto-retry writer contention
    wrapped = _PersistentConn(raw)
    _conn_local.wrapped = wrapped
    return wrapped


def init_db() -> None:
    """Create tables if they don't exist. Safe to call multiple times."""
    os.makedirs(_DB_DIR, exist_ok=True)
    with _lock:
        conn = _get_conn()
        try:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    username    TEXT    NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    salt        TEXT    NOT NULL,
                    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
                );

                CREATE TABLE IF NOT EXISTS results (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id      INTEGER NOT NULL,
                    topic        TEXT    NOT NULL,
                    coverage     REAL    NOT NULL DEFAULT 0.0,
                    ideas_count  INTEGER NOT NULL DEFAULT 0,
                    results_json TEXT    NOT NULL,
                    created_at   TEXT    NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_results_user_id ON results(user_id);

                CREATE TABLE IF NOT EXISTS agent_memory (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id         INTEGER NOT NULL,
                    agent_role      TEXT    NOT NULL,
                    memory_type     TEXT    NOT NULL,
                    domain          TEXT    NOT NULL DEFAULT '',
                    content         TEXT    NOT NULL,
                    relevance_score REAL    NOT NULL DEFAULT 0.5,
                    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
                    last_used       TEXT,
                    use_count       INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_memory_lookup
                    ON agent_memory(user_id, agent_role, domain);

                CREATE TABLE IF NOT EXISTS debates (
                    id                INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id           INTEGER NOT NULL,
                    result_id         INTEGER,
                    tournament_json   TEXT    NOT NULL,
                    winner_idea_title TEXT,
                    rounds_count      INTEGER NOT NULL DEFAULT 0,
                    created_at        TEXT    NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (user_id)    REFERENCES users(id)    ON DELETE CASCADE,
                    FOREIGN KEY (result_id)  REFERENCES results(id)  ON DELETE SET NULL
                );
                CREATE INDEX IF NOT EXISTS idx_debates_user
                    ON debates(user_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS papers_generated (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id         INTEGER NOT NULL,
                    idea_title      TEXT    NOT NULL,
                    debate_id       INTEGER,
                    paper_markdown  TEXT    NOT NULL,
                    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (user_id)   REFERENCES users(id)   ON DELETE CASCADE,
                    FOREIGN KEY (debate_id) REFERENCES debates(id) ON DELETE SET NULL
                );
                CREATE INDEX IF NOT EXISTS idx_papers_user
                    ON papers_generated(user_id, created_at DESC);

                /* Per-result chat sessions (the 💬 Chat tab). One row per
                   distinct (user, result) "current session" + additional
                   rows when the user saves a named snapshot.

                   - `idea_title` is NULL for whole-result chats, set for
                     single-idea chats (idea_chat.py) if/when we persist
                     those too.
                   - `is_snapshot=0` = the auto-saved current session (one
                     per result, upserted in place). `is_snapshot=1` =
                     user-named snapshots (multiple allowed per result).
                */
                CREATE TABLE IF NOT EXISTS chat_sessions (
                    id            INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id       INTEGER NOT NULL,
                    result_id     INTEGER,
                    idea_title    TEXT,
                    title         TEXT NOT NULL DEFAULT '',
                    history_json  TEXT NOT NULL DEFAULT '[]',
                    message_count INTEGER NOT NULL DEFAULT 0,
                    is_snapshot   INTEGER NOT NULL DEFAULT 0,
                    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
                    updated_at    TEXT NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (user_id)   REFERENCES users(id)   ON DELETE CASCADE,
                    FOREIGN KEY (result_id) REFERENCES results(id) ON DELETE SET NULL
                );
                CREATE INDEX IF NOT EXISTS idx_chat_sessions_user
                    ON chat_sessions(user_id, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_chat_sessions_current
                    ON chat_sessions(user_id, result_id, idea_title, is_snapshot);

                CREATE TABLE IF NOT EXISTS idea_evolution (
                    id            INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id       INTEGER NOT NULL,
                    idea_title    TEXT    NOT NULL,
                    generation    INTEGER NOT NULL DEFAULT 0,
                    parent_id     INTEGER,
                    event_type    TEXT    NOT NULL,
                    score_before  REAL,
                    score_after   REAL,
                    diff_summary  TEXT,
                    snapshot_json TEXT    NOT NULL,
                    created_at    TEXT    NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (user_id)   REFERENCES users(id)   ON DELETE CASCADE,
                    FOREIGN KEY (parent_id) REFERENCES idea_evolution(id)
                );

                CREATE TABLE IF NOT EXISTS scientist_runs (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id         INTEGER NOT NULL,
                    topic           TEXT    NOT NULL,
                    status          TEXT    NOT NULL DEFAULT 'running',
                    iterations_json TEXT,
                    final_paper_md  TEXT,
                    final_paper_tex TEXT,
                    review_json     TEXT,
                    total_elapsed   REAL    DEFAULT 0,
                    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_scientist_runs_user
                    ON scientist_runs(user_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS bookmarks (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id     INTEGER NOT NULL,
                    idea_title  TEXT    NOT NULL,
                    idea_json   TEXT    NOT NULL,
                    note        TEXT    NOT NULL DEFAULT '',
                    tags        TEXT    NOT NULL DEFAULT '',
                    collection  TEXT    NOT NULL DEFAULT 'default',
                    rating      INTEGER NOT NULL DEFAULT 0,
                    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_bookmarks_user ON bookmarks(user_id);
                CREATE INDEX IF NOT EXISTS idx_bookmarks_user_created
                    ON bookmarks(user_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS share_tokens (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    token       TEXT    NOT NULL UNIQUE,
                    user_id     INTEGER NOT NULL,
                    idea_json   TEXT    NOT NULL,
                    topic       TEXT    NOT NULL DEFAULT '',
                    views       INTEGER NOT NULL DEFAULT 0,
                    likes       INTEGER NOT NULL DEFAULT 0,
                    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_share_token ON share_tokens(token);
                CREATE INDEX IF NOT EXISTS idx_share_tokens_popularity
                    ON share_tokens(views DESC, likes DESC);

                CREATE TABLE IF NOT EXISTS email_subscribers (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    email       TEXT    NOT NULL UNIQUE COLLATE NOCASE,
                    subscribed  INTEGER NOT NULL DEFAULT 1,
                    preferences TEXT    NOT NULL DEFAULT '',
                    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
                    last_sent   TEXT
                );

                CREATE TABLE IF NOT EXISTS subscriptions (
                    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id             INTEGER NOT NULL UNIQUE,
                    tier                TEXT    NOT NULL DEFAULT 'free',
                    stripe_customer_id  TEXT,
                    stripe_subscription_id TEXT,
                    status              TEXT    NOT NULL DEFAULT 'active',
                    current_period_end  TEXT,
                    runs_this_month     INTEGER NOT NULL DEFAULT 0,
                    created_at          TEXT    NOT NULL DEFAULT (datetime('now')),
                    updated_at          TEXT    NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS user_stats (
                    user_id       INTEGER PRIMARY KEY,
                    xp            INTEGER NOT NULL DEFAULT 0,
                    level         INTEGER NOT NULL DEFAULT 1,
                    current_streak INTEGER NOT NULL DEFAULT 0,
                    longest_streak INTEGER NOT NULL DEFAULT 0,
                    last_active_date TEXT,
                    total_ideas   INTEGER NOT NULL DEFAULT 0,
                    total_runs    INTEGER NOT NULL DEFAULT 0,
                    total_shares  INTEGER NOT NULL DEFAULT 0,
                    total_bookmarks INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS achievements (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id     INTEGER NOT NULL,
                    badge_key   TEXT    NOT NULL,
                    unlocked_at TEXT    NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                    UNIQUE(user_id, badge_key)
                );
                CREATE INDEX IF NOT EXISTS idx_achievements_user ON achievements(user_id);

                CREATE TABLE IF NOT EXISTS follows (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    follower_id INTEGER NOT NULL,
                    followed_id INTEGER NOT NULL,
                    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (follower_id) REFERENCES users(id) ON DELETE CASCADE,
                    FOREIGN KEY (followed_id) REFERENCES users(id) ON DELETE CASCADE,
                    UNIQUE(follower_id, followed_id)
                );

                CREATE TABLE IF NOT EXISTS activity_feed (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id     INTEGER NOT NULL,
                    activity_type TEXT  NOT NULL,
                    content     TEXT    NOT NULL,
                    metadata    TEXT,
                    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_activity_user ON activity_feed(user_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS daily_picks (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id     INTEGER NOT NULL,
                    idea_json   TEXT    NOT NULL,
                    date        TEXT    NOT NULL,
                    seen        INTEGER NOT NULL DEFAULT 0,
                    liked       INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                    UNIQUE(user_id, date)
                );

                CREATE TABLE IF NOT EXISTS onboarding_progress (
                    user_id     INTEGER PRIMARY KEY,
                    step        INTEGER NOT NULL DEFAULT 0,
                    completed   INTEGER NOT NULL DEFAULT 0,
                    tutorial_dismissed INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
            """)
            conn.commit()
        finally:
            conn.close()
    # Always run migrations after init (safe to call repeatedly).
    migrate_db()


# Idea lineage (lineage.py): operator and parents per idea, and what people
# did with it. user_id 0 in events = anonymous.
LINEAGE_SCHEMA = """
    CREATE TABLE IF NOT EXISTS idea_lineage (
        idea_key    TEXT    PRIMARY KEY,
        user_id     INTEGER,
        run_id      TEXT    NOT NULL DEFAULT '',
        title       TEXT    NOT NULL,
        operator    TEXT    NOT NULL,
        parents     TEXT    NOT NULL DEFAULT '[]',
        generation  INTEGER NOT NULL DEFAULT 0,
        cell        TEXT    NOT NULL DEFAULT '',
        created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
    );
    CREATE INDEX IF NOT EXISTS idx_idea_lineage_user ON idea_lineage(user_id);
    CREATE INDEX IF NOT EXISTS idx_idea_lineage_operator ON idea_lineage(operator);
    CREATE TABLE IF NOT EXISTS idea_lineage_events (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        idea_key    TEXT    NOT NULL,
        user_id     INTEGER NOT NULL DEFAULT 0,
        action      TEXT    NOT NULL,
        created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
        UNIQUE(idea_key, user_id, action)
    );
    CREATE INDEX IF NOT EXISTS idx_idea_lineage_events_user ON idea_lineage_events(user_id);
"""


def migrate_db() -> None:
    """
    Apply pending schema migrations (idempotent — safe to call every startup).

    Each migration is wrapped in its own try/except so a single failure doesn't
    block the rest. Column-add failures with "duplicate column" are silently
    ignored (= migration already applied).
    """
    def _try_exec(conn, sql: str) -> None:
        try:
            conn.executescript(sql)
            conn.commit()
        except Exception as e:
            if "duplicate column" not in str(e).lower():
                pass  # non-blocking: log and continue

    with _lock:
        conn = _get_conn()
        try:
            # Migration 1: Add elapsed_seconds + estimated_cost_usd to results.
            _try_exec(conn, "ALTER TABLE results ADD COLUMN elapsed_seconds REAL DEFAULT 0;")
            _try_exec(conn, "ALTER TABLE results ADD COLUMN estimated_cost_usd REAL DEFAULT 0;")

            # Migration 2: Composite index for time-series queries on results.
            _try_exec(conn, """
                CREATE INDEX IF NOT EXISTS idx_results_user_created
                    ON results(user_id, created_at DESC);
            """)

            # Migration 3: Cost tracking audit log.
            _try_exec(conn, """
                CREATE TABLE IF NOT EXISTS cost_tracking_log (
                    id                INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id           INTEGER,
                    timestamp         TEXT    NOT NULL DEFAULT (datetime('now')),
                    provider          TEXT    NOT NULL,
                    model             TEXT    NOT NULL,
                    prompt_tokens     INTEGER NOT NULL,
                    completion_tokens INTEGER NOT NULL,
                    cost_usd          REAL    NOT NULL,
                    stage             TEXT    NOT NULL DEFAULT 'unknown',
                    run_id            TEXT,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_cost_log_user
                    ON cost_tracking_log(user_id, timestamp DESC);
                CREATE INDEX IF NOT EXISTS idx_cost_log_run
                    ON cost_tracking_log(run_id);
            """)

            # Migration 4: Milestones table for engagement.
            _try_exec(conn, """
                CREATE TABLE IF NOT EXISTS milestones (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id         INTEGER NOT NULL,
                    milestone_type  TEXT    NOT NULL,
                    unlocked_at     TEXT    NOT NULL DEFAULT (datetime('now')),
                    notified        INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                    UNIQUE(user_id, milestone_type)
                );
            """)

            # Migration 5: Add elapsed_seconds to debates.
            _try_exec(conn, "ALTER TABLE debates ADD COLUMN elapsed_seconds REAL DEFAULT 0;")

            # Migration 6: User feedback on ideas (useful/not useful).
            _try_exec(conn, """
                CREATE TABLE IF NOT EXISTS idea_feedback (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id     INTEGER NOT NULL,
                    idea_title  TEXT    NOT NULL,
                    feedback    TEXT    NOT NULL DEFAULT 'neutral',
                    comment     TEXT    NOT NULL DEFAULT '',
                    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                    UNIQUE(user_id, idea_title)
                );
            """)

            # Migration 7: Referrals table.
            _try_exec(conn, """
                CREATE TABLE IF NOT EXISTS referrals (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    referrer_id INTEGER NOT NULL,
                    referred_id INTEGER NOT NULL,
                    code        TEXT    NOT NULL,
                    xp_awarded  INTEGER NOT NULL DEFAULT 0,
                    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (referrer_id) REFERENCES users(id),
                    FOREIGN KEY (referred_id) REFERENCES users(id),
                    UNIQUE(referred_id)
                );
            """)

            # Migration 8: Run credits (prepaid runs on top of the plan's
            # monthly quota) + a purchase log so a Stripe session is only
            # ever credited once.
            _try_exec(conn, """
                CREATE TABLE IF NOT EXISTS run_credits (
                    user_id    INTEGER PRIMARY KEY,
                    balance    INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT    NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS credit_purchases (
                    id         INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id    INTEGER NOT NULL,
                    credits    INTEGER NOT NULL,
                    source     TEXT    NOT NULL UNIQUE,
                    created_at TEXT    NOT NULL DEFAULT (datetime('now'))
                );
            """)

            # Migration 9: Month the run counter belongs to, so
            # runs_this_month starts over each calendar month.
            _try_exec(conn, "ALTER TABLE subscriptions ADD COLUMN runs_period TEXT;")

            # Migration: share links can expire and be revoked. Old rows keep
            # expires_at NULL and expire SHARE_LINK_TTL_DAYS after created_at.
            _try_exec(conn, "ALTER TABLE share_tokens ADD COLUMN expires_at TEXT;")
            _try_exec(conn, "ALTER TABLE share_tokens ADD COLUMN revoked INTEGER NOT NULL DEFAULT 0;")

            # Migration 11: Scoop watch — saved ideas re-searched for new
            # nearby papers, and the alerts those searches raise.
            _try_exec(conn, """
                CREATE TABLE IF NOT EXISTS scoop_watches (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id         INTEGER NOT NULL,
                    idea_title      TEXT    NOT NULL,
                    idea_json       TEXT    NOT NULL,
                    topic           TEXT    NOT NULL DEFAULT '',
                    baseline_json   TEXT    NOT NULL DEFAULT '[]',
                    active          INTEGER NOT NULL DEFAULT 1,
                    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
                    last_checked_at TEXT    NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS scoop_alerts (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    watch_id    INTEGER NOT NULL,
                    user_id     INTEGER NOT NULL,
                    paper_json  TEXT    NOT NULL,
                    similarity  REAL    NOT NULL,
                    seen        INTEGER NOT NULL DEFAULT 0,
                    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (watch_id) REFERENCES scoop_watches(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_scoop_alerts_user
                    ON scoop_alerts(user_id, seen);
            """)

            # Migration 10: Per-user API keys for the REST API. Only a
            # SHA-256 of each key is stored; the key itself is shown once.
            _try_exec(conn, """
                CREATE TABLE IF NOT EXISTS api_keys (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id      INTEGER NOT NULL,
                    key_hash     TEXT    NOT NULL UNIQUE,
                    prefix       TEXT    NOT NULL,
                    label        TEXT    NOT NULL DEFAULT '',
                    created_at   TEXT    NOT NULL DEFAULT (datetime('now')),
                    last_used_at TEXT,
                    revoked_at   TEXT,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
            """)

            # Migration 12: Labs — a group that shares ideas into one
            # portfolio map. Members pin ideas explicitly; nothing of
            # theirs is shared by joining.
            _try_exec(conn, """
                CREATE TABLE IF NOT EXISTS labs (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    name        TEXT    NOT NULL,
                    owner_id    INTEGER NOT NULL,
                    invite_code TEXT    NOT NULL UNIQUE,
                    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (owner_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS lab_members (
                    lab_id    INTEGER NOT NULL,
                    user_id   INTEGER NOT NULL,
                    role      TEXT    NOT NULL DEFAULT 'member',
                    joined_at TEXT    NOT NULL DEFAULT (datetime('now')),
                    PRIMARY KEY (lab_id, user_id),
                    FOREIGN KEY (lab_id) REFERENCES labs(id) ON DELETE CASCADE,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS lab_ideas (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    lab_id      INTEGER NOT NULL,
                    user_id     INTEGER NOT NULL,
                    idea_title  TEXT    NOT NULL,
                    idea_json   TEXT    NOT NULL,
                    added_at    TEXT    NOT NULL DEFAULT (datetime('now')),
                    UNIQUE (lab_id, user_id, idea_title),
                    FOREIGN KEY (lab_id) REFERENCES labs(id) ON DELETE CASCADE,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_lab_members_user ON lab_members(user_id);
            """)

            # Migration 13: Day passes — extra runs spent to unlock one paid
            # feature for a limited time.
            _try_exec(conn, """
                CREATE TABLE IF NOT EXISTS feature_passes (
                    id            INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id       INTEGER NOT NULL,
                    feature       TEXT    NOT NULL,
                    credits_spent INTEGER NOT NULL,
                    expires_at    TEXT    NOT NULL,
                    created_at    TEXT    NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_feature_passes_user
                    ON feature_passes(user_id, feature, expires_at);
            """)

            # Migration 14: Idea lineage (operator, parents, keep/save/export
            # events) for per-operator calibration. See lineage.py.
            _try_exec(conn, LINEAGE_SCHEMA)

        finally:
            conn.close()


def save_idea_feedback(user_id: int, idea_title: str, feedback: str,
                       comment: str = "") -> None:
    """Save user feedback (useful/not_useful/neutral) on an idea."""
    with _lock:
        conn = _get_conn()
        try:
            conn.execute(
                """INSERT INTO idea_feedback (user_id, idea_title, feedback, comment)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(user_id, idea_title)
                   DO UPDATE SET feedback = excluded.feedback,
                                 comment = excluded.comment,
                                 created_at = datetime('now')""",
                (user_id, idea_title, feedback, comment),
            )
            conn.commit()
        finally:
            conn.close()


def get_idea_feedback(user_id: int) -> Dict[str, str]:
    """Get all feedback for a user as {idea_title: feedback}."""
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                "SELECT idea_title, feedback FROM idea_feedback WHERE user_id = ?",
                (user_id,),
            ).fetchall()
            return {r["idea_title"]: r["feedback"] for r in rows}
        finally:
            conn.close()


# ── Persistent cost logging (writes to cost_tracking_log table) ──────────────

def log_cost(
    provider: str, model: str, prompt_tokens: int, completion_tokens: int,
    cost_usd: float, stage: str = "unknown",
    user_id: Optional[int] = None, run_id: Optional[str] = None,
) -> None:
    """Append one LLM-call cost record to the audit trail."""
    with _lock:
        conn = _get_conn()
        try:
            conn.execute(
                """INSERT INTO cost_tracking_log
                   (user_id, provider, model, prompt_tokens, completion_tokens,
                    cost_usd, stage, run_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (user_id, provider, model, prompt_tokens, completion_tokens,
                 cost_usd, stage, run_id),
            )
            conn.commit()
        except Exception:
            pass
        finally:
            conn.close()


def get_user_cost_summary(user_id: int) -> Dict[str, Any]:
    """Get cost summary for a user (total, by provider, by stage)."""
    with _lock:
        conn = _get_conn()
        try:
            total = conn.execute(
                "SELECT COALESCE(SUM(cost_usd), 0) FROM cost_tracking_log WHERE user_id = ?",
                (user_id,),
            ).fetchone()[0]
            by_provider = conn.execute(
                """SELECT provider, SUM(cost_usd) as total, COUNT(*) as calls
                   FROM cost_tracking_log WHERE user_id = ?
                   GROUP BY provider ORDER BY total DESC""",
                (user_id,),
            ).fetchall()
            return {
                "total_usd": round(total, 4),
                "by_provider": [dict(r) for r in by_provider],
            }
        finally:
            conn.close()


# ── Password hashing ─────────────────────────────────────────────────────────

def _hash_password(password: str, salt: bytes) -> str:
    """PBKDF2-HMAC-SHA256 with 260k iterations."""
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 260_000)
    return dk.hex()


def _hash_matches(candidate: str, stored: str) -> bool:
    """Constant-time comparison, so response timing can't leak the hash."""
    return hmac.compare_digest(
        (candidate or "").encode("utf-8"), (stored or "").encode("utf-8")
    )


# ── User operations ──────────────────────────────────────────────────────────

def register_user(username: str, password: str) -> Optional[int]:
    """
    Register a new user. Returns user_id on success, None if username taken.
    """
    username = username.strip()
    if not username or not password:
        return None

    salt = os.urandom(32)
    pw_hash = _hash_password(password, salt)

    with _lock:
        conn = _get_conn()
        try:
            conn.execute(
                "INSERT INTO users (username, password_hash, salt) VALUES (?, ?, ?)",
                (username, pw_hash, salt.hex()),
            )
            conn.commit()
            user_id = conn.execute(
                "SELECT id FROM users WHERE username = ?", (username,)
            ).fetchone()["id"]
            return user_id
        except sqlite3.IntegrityError:
            return None  # username already exists
        finally:
            conn.close()


def login_user(username: str, password: str) -> Optional[int]:
    """
    Validate credentials. Returns user_id on success, None on failure.
    """
    username = username.strip()
    with _lock:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT id, password_hash, salt FROM users WHERE username = ?",
                (username,),
            ).fetchone()
            if row is None:
                return None
            pw_hash = _hash_password(password, bytes.fromhex(row["salt"]))
            if _hash_matches(pw_hash, row["password_hash"]):
                return row["id"]
            return None
        finally:
            conn.close()


def get_user_profile(user_id: int) -> Optional[Dict[str, Any]]:
    """Return profile fields for the Manage Account page. Returns None
    if the user doesn't exist."""
    with _lock:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT id, username, created_at FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()


def change_password(
    user_id: int, old_password: str, new_password: str,
) -> Dict[str, Any]:
    """Change a user's password after verifying the old one.

    Returns {"ok": True} on success or {"ok": False, "error": "..."} with
    a human-readable reason on failure (wrong old password, too weak,
    user not found).
    """
    from production_optimization import validate_password
    with _lock:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT password_hash, salt FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            if row is None:
                return {"ok": False, "error": "User not found."}
            old_hash = _hash_password(old_password, bytes.fromhex(row["salt"]))
            if not _hash_matches(old_hash, row["password_hash"]):
                return {"ok": False, "error": "Current password is incorrect."}
            ok, why = validate_password(new_password)   # same rule as sign-up
            if not ok:
                return {"ok": False, "error": why}
            new_salt = os.urandom(32)
            new_hash = _hash_password(new_password, new_salt)
            conn.execute(
                "UPDATE users SET password_hash = ?, salt = ? WHERE id = ?",
                (new_hash, new_salt.hex(), user_id),
            )
            conn.commit()
            return {"ok": True}
        finally:
            conn.close()


def delete_user(user_id: int, password_confirm: str) -> Dict[str, Any]:
    """Delete a user account after verifying their password.

    Cascades to results / subscriptions / etc. via FK ON DELETE CASCADE
    where wired; for tables without cascade, deletes rows by user_id.
    Returns {"ok": True, "deleted": <user_id>} or {"ok": False, "error": ...}.
    """
    with _lock:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT password_hash, salt FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            if row is None:
                return {"ok": False, "error": "User not found."}
            pw_hash = _hash_password(password_confirm, bytes.fromhex(row["salt"]))
            if not _hash_matches(pw_hash, row["password_hash"]):
                return {"ok": False, "error": "Password is incorrect."}

            # Manual cleanup for tables that may not have ON DELETE CASCADE
            # in older schemas. Wrapped in try/except per-table so a missing
            # table doesn't abort the whole deletion.
            for tbl in (
                "results", "subscriptions", "user_stats",
                "achievements", "saved_presets",
                "remember_tokens", "session_recovery_tokens",
                "idea_lineage", "idea_lineage_events",
            ):
                try:
                    conn.execute(f"DELETE FROM {tbl} WHERE user_id = ?", (user_id,))
                except Exception:
                    pass

            # referrals links two users and has no cascade, so its rows would
            # block the delete below.
            try:
                conn.execute(
                    "DELETE FROM referrals WHERE referrer_id = ? OR referred_id = ?",
                    (user_id, user_id),
                )
            except sqlite3.OperationalError:
                pass   # an old database without the table
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            conn.commit()
            return {"ok": True, "deleted": user_id}
        finally:
            conn.close()


def export_user_data(user_id: int) -> Dict[str, Any]:
    """Return everything we have on this user as a JSON-serializable dict.

    Used by the "Export my data" button on the Manage Account page (GDPR-
    style takeout). Does NOT include password hashes or salts.
    """
    out: Dict[str, Any] = {
        "exported_at": _datetime_now_iso(),
        "user": None,
        "subscription": None,
        "results": [],
    }
    with _lock:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT id, username, created_at FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            if not row:
                return out
            out["user"] = dict(row)

            try:
                sub = conn.execute(
                    "SELECT id, user_id, tier, status, current_period_end, "
                    "       runs_this_month, created_at, updated_at "
                    "  FROM subscriptions WHERE user_id = ?",
                    (user_id,),
                ).fetchone()
                if sub:
                    out["subscription"] = dict(sub)
            except Exception:
                pass

            try:
                res = conn.execute(
                    "SELECT id, topic, coverage, ideas_count, results_json, created_at "
                    "  FROM results WHERE user_id = ? ORDER BY created_at DESC",
                    (user_id,),
                ).fetchall()
                out["results"] = [dict(r) for r in res]
            except Exception:
                pass
        finally:
            conn.close()
    return out


def _datetime_now_iso() -> str:
    """ISO-8601 'now' for export timestamps. Local helper so we don't
    import datetime at module top just for this."""
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


# ── Results operations ───────────────────────────────────────────────────────

def save_result(
    user_id: int,
    topic: str,
    coverage: float,
    ideas_count: int,
    results_dict: Dict[str, Any],
) -> int:
    """Save a pipeline result for a user. Returns the result row id."""
    results_json = json.dumps(results_dict, ensure_ascii=False, default=str)
    # Extract timing + cost from results if available (set by pipeline).
    stats = results_dict.get("stats", {})
    elapsed = stats.get("elapsed_seconds", 0)
    cost = stats.get("estimated_cost_usd", 0)
    with _lock:
        conn = _get_conn()
        try:
            cursor = conn.execute(
                """INSERT INTO results
                   (user_id, topic, coverage, ideas_count, results_json,
                    elapsed_seconds, estimated_cost_usd)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (user_id, topic.strip(), coverage, ideas_count, results_json,
                 elapsed, cost),
            )
            conn.commit()
            return cursor.lastrowid
        finally:
            conn.close()


def get_user_results(user_id: int) -> List[Dict[str, Any]]:
    """Get summary list of all results for a user (newest first)."""
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                """SELECT id, topic, coverage, ideas_count, created_at
                   FROM results WHERE user_id = ? ORDER BY created_at DESC""",
                (user_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def search_user_results(
    user_id: int, query: str, limit: int = 50,
) -> List[Dict[str, Any]]:
    """Search a user's saved results by topic AND idea content.

    Performs a case-insensitive substring search over:
      - results.topic
      - results.results_json (the full pipeline output blob — so idea
        titles, motivations, methods, etc. are all searchable)

    Empty / whitespace-only query returns the full list (same shape as
    get_user_results). Token splitting: any whitespace splits the query
    into AND-ed terms — every term must appear somewhere in the row.
    """
    q = (query or "").strip()
    if not q:
        return get_user_results(user_id)[:limit]

    terms = [t for t in q.split() if t]
    if not terms:
        return get_user_results(user_id)[:limit]

    # Build SQL: WHERE (topic LIKE ? OR results_json LIKE ?) AND (..) ...
    where = ["user_id = ?"]
    params: List[Any] = [user_id]
    for t in terms:
        like = f"%{t}%"
        where.append("(LOWER(topic) LIKE LOWER(?) OR LOWER(results_json) LIKE LOWER(?))")
        params.extend([like, like])
    params.append(limit)

    sql = (
        "SELECT id, topic, coverage, ideas_count, created_at "
        "  FROM results "
        " WHERE " + " AND ".join(where) +
        " ORDER BY created_at DESC LIMIT ?"
    )
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def load_result(result_id: int, user_id: int) -> Optional[Dict[str, Any]]:
    """Load the full results JSON for a specific result owned by user.
    None when there is no such row or its content is damaged."""
    with _lock:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT results_json FROM results WHERE id = ? AND user_id = ?",
                (result_id, user_id),
            ).fetchone()
            if row is None:
                return None
            try:
                data = json.loads(row["results_json"])
            except (TypeError, ValueError):
                return None
            return data if isinstance(data, dict) else None
        finally:
            conn.close()


def get_user_results_full(user_id: int) -> List[Dict[str, Any]]:
    """
    Batched variant of get_user_results + load_result(per row): returns every
    saved run for the user with its full parsed `results_json` payload merged
    in, in a SINGLE SQL query. Eliminates the N+1 round-trip pattern used by
    `idea_evolution.get_idea_history` and `compute_quality_trajectory`.

    Returned dicts contain the same summary keys as `get_user_results`
    (id, topic, coverage, ideas_count, created_at) plus all keys from the
    parsed JSON (ideas, stats, etc.). Rows whose JSON fails to parse are
    skipped.
    """
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                """SELECT id, topic, coverage, ideas_count, created_at, results_json
                   FROM results WHERE user_id = ? ORDER BY created_at DESC""",
                (user_id,),
            ).fetchall()
        finally:
            conn.close()

    out: List[Dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        raw = d.pop("results_json", None)
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if not isinstance(payload, dict):
            continue
        # Merge: summary fields take precedence over duplicates in JSON
        for k, v in payload.items():
            d.setdefault(k, v)
        out.append(d)
    return out


def delete_result(result_id: int, user_id: int) -> bool:
    """Delete a result owned by user. Returns True if a row was deleted."""
    with _lock:
        conn = _get_conn()
        try:
            cursor = conn.execute(
                "DELETE FROM results WHERE id = ? AND user_id = ?",
                (result_id, user_id),
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()


# ── Chat session operations (💬 Chat tab persistence) ───────────────────────

def save_chat_session(
    user_id: int,
    history: List[Dict[str, Any]],
    result_id: Optional[int] = None,
    idea_title: Optional[str] = None,
    title: str = "",
    is_snapshot: bool = False,
    session_id: Optional[int] = None,
) -> int:
    """Save a chat transcript.

    Two flavors keyed by `is_snapshot`:

    - **Current session** (`is_snapshot=False`): upsert keyed on
      (user_id, result_id, idea_title). One row per chat context,
      overwritten as new messages arrive. Pass `session_id` only if
      you already know it — otherwise the helper finds-or-creates.

    - **Named snapshot** (`is_snapshot=True`): always inserts a fresh
      row, leaving prior snapshots intact so users can keep multiple
      "saved versions" of an evolving conversation.

    Returns the row id of the saved session.
    """
    history_json = json.dumps(history or [], ensure_ascii=False)
    msg_count = len(history or [])
    with _lock:
        conn = _get_conn()
        try:
            # ── Snapshot path: always INSERT ────────────────────────────
            if is_snapshot:
                cur = conn.execute(
                    "INSERT INTO chat_sessions "
                    "(user_id, result_id, idea_title, title, "
                    " history_json, message_count, is_snapshot) "
                    "VALUES (?, ?, ?, ?, ?, ?, 1)",
                    (user_id, result_id, idea_title, title or "Snapshot",
                     history_json, msg_count),
                )
                conn.commit()
                return cur.lastrowid

            # ── Current-session path: find-or-create then UPDATE ───────
            if session_id is None:
                row = conn.execute(
                    "SELECT id FROM chat_sessions "
                    " WHERE user_id = ? AND is_snapshot = 0 "
                    "   AND COALESCE(result_id, -1) = COALESCE(?, -1) "
                    "   AND COALESCE(idea_title, '') = COALESCE(?, '') "
                    " LIMIT 1",
                    (user_id, result_id, idea_title),
                ).fetchone()
                if row is None:
                    cur = conn.execute(
                        "INSERT INTO chat_sessions "
                        "(user_id, result_id, idea_title, title, "
                        " history_json, message_count, is_snapshot) "
                        "VALUES (?, ?, ?, ?, ?, ?, 0)",
                        (user_id, result_id, idea_title, title or "",
                         history_json, msg_count),
                    )
                    conn.commit()
                    return cur.lastrowid
                session_id = row["id"]

            conn.execute(
                "UPDATE chat_sessions SET history_json = ?, "
                "       message_count = ?, "
                "       title = COALESCE(NULLIF(?, ''), title), "
                "       updated_at = datetime('now') "
                " WHERE id = ? AND user_id = ?",
                (history_json, msg_count, title, session_id, user_id),
            )
            conn.commit()
            return session_id
        finally:
            conn.close()


def load_chat_session(session_id: int, user_id: int) -> Optional[Dict[str, Any]]:
    """Load one chat session by id. Returns None if not found / not owned."""
    with _lock:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT id, user_id, result_id, idea_title, title, "
                "       history_json, message_count, is_snapshot, "
                "       created_at, updated_at "
                "  FROM chat_sessions "
                " WHERE id = ? AND user_id = ?",
                (session_id, user_id),
            ).fetchone()
            if row is None:
                return None
            out = dict(row)
            try:
                out["history"] = json.loads(out.pop("history_json") or "[]")
            except Exception:
                out["history"] = []
            return out
        finally:
            conn.close()


def load_current_chat_session(
    user_id: int,
    result_id: Optional[int] = None,
    idea_title: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Convenience: load the auto-saved current session for a chat
    context (the panel calls this on open to hydrate session_state).
    Returns None when nothing has been saved yet."""
    with _lock:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT id FROM chat_sessions "
                " WHERE user_id = ? AND is_snapshot = 0 "
                "   AND COALESCE(result_id, -1) = COALESCE(?, -1) "
                "   AND COALESCE(idea_title, '') = COALESCE(?, '') "
                " LIMIT 1",
                (user_id, result_id, idea_title),
            ).fetchone()
        finally:
            conn.close()
    if row is None:
        return None
    return load_chat_session(row["id"], user_id)


def list_chat_sessions(
    user_id: int,
    result_id: Optional[int] = None,
    snapshots_only: bool = False,
    limit: int = 100,
) -> List[Dict[str, Any]]:
    """List chat sessions for a user, newest first. Filterable by
    result_id and by snapshot-vs-current."""
    where = ["user_id = ?"]
    params: List[Any] = [user_id]
    if result_id is not None:
        where.append("result_id = ?")
        params.append(result_id)
    if snapshots_only:
        where.append("is_snapshot = 1")
    params.append(limit)
    sql = (
        "SELECT id, result_id, idea_title, title, message_count, "
        "       is_snapshot, created_at, updated_at "
        "  FROM chat_sessions "
        " WHERE " + " AND ".join(where) +
        " ORDER BY updated_at DESC LIMIT ?"
    )
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def delete_chat_session(session_id: int, user_id: int) -> bool:
    """Delete a chat session owned by user. Returns True if a row was deleted."""
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                "DELETE FROM chat_sessions WHERE id = ? AND user_id = ?",
                (session_id, user_id),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


# ── Agent memory operations ──────────────────────────────────────────────────

def save_agent_memory(
    user_id: int, agent_role: str, memory_type: str,
    domain: str, content_dict: Dict[str, Any],
    relevance_score: float = 0.5,
) -> int:
    """Store an agent memory entry. Returns the row id."""
    content_json = json.dumps(content_dict, ensure_ascii=False)
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                """INSERT INTO agent_memory
                   (user_id, agent_role, memory_type, domain, content, relevance_score)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (user_id, agent_role, memory_type, domain, content_json, relevance_score),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()


def query_agent_memory(
    user_id: int, agent_role: str, domain: str, limit: int = 5,
) -> List[Dict[str, Any]]:
    """Retrieve relevant memories sorted by relevance × recency. Increments use_count."""
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                """SELECT id, agent_role, memory_type, domain, content,
                          relevance_score, created_at, use_count
                   FROM agent_memory
                   WHERE user_id = ? AND agent_role = ? AND domain = ?
                   ORDER BY relevance_score DESC, created_at DESC
                   LIMIT ?""",
                (user_id, agent_role, domain, limit),
            ).fetchall()
            if not rows:
                return []
            # Batch the use_count bump into a single UPDATE. Previously this
            # fired one UPDATE per row inside the read loop — an N+1 that
            # turned a 5-row read into 6 SQL statements. Using `id IN (...)`
            # collapses it to two statements total for any `limit`.
            ids = [r["id"] for r in rows]
            placeholders = ",".join("?" * len(ids))
            conn.execute(
                f"UPDATE agent_memory SET use_count = use_count + 1, "
                f"last_used = datetime('now') WHERE id IN ({placeholders})",
                ids,
            )
            conn.commit()
            results = []
            for r in rows:
                d = dict(r)
                d["content"] = json.loads(d["content"])
                results.append(d)
            return results
        finally:
            conn.close()


# ── Debate operations ────────────────────────────────────────────────────────

def save_debate(
    user_id: int, result_id: Optional[int], tournament_dict: Dict[str, Any],
    winner_title: str, rounds_count: int,
) -> int:
    """Save a tournament debate. Returns the debate row id."""
    tj = json.dumps(tournament_dict, ensure_ascii=False)
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                """INSERT INTO debates
                   (user_id, result_id, tournament_json, winner_idea_title, rounds_count)
                   VALUES (?, ?, ?, ?, ?)""",
                (user_id, result_id, tj, winner_title, rounds_count),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()


def get_user_debates(user_id: int) -> List[Dict[str, Any]]:
    """List all debates for a user (newest first)."""
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                """SELECT id, result_id, winner_idea_title, rounds_count, created_at
                   FROM debates WHERE user_id = ? ORDER BY created_at DESC""",
                (user_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def load_debate(debate_id: int, user_id: int) -> Optional[Dict[str, Any]]:
    """Load full tournament JSON for a debate."""
    with _lock:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT tournament_json FROM debates WHERE id = ? AND user_id = ?",
                (debate_id, user_id),
            ).fetchone()
            if row is None:
                return None
            try:
                return json.loads(row["tournament_json"])
            except (TypeError, ValueError):
                return None   # damaged row
        finally:
            conn.close()


# ── Paper operations ─────────────────────────────────────────────────────────

def save_paper(
    user_id: int, idea_title: str, paper_markdown: str,
    debate_id: Optional[int] = None,
) -> int:
    """Save a generated paper. Returns the paper row id."""
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                """INSERT INTO papers_generated
                   (user_id, idea_title, debate_id, paper_markdown)
                   VALUES (?, ?, ?, ?)""",
                (user_id, idea_title, debate_id, paper_markdown),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()


def get_user_papers(user_id: int) -> List[Dict[str, Any]]:
    """List all papers for a user (newest first)."""
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                """SELECT id, idea_title, debate_id, created_at
                   FROM papers_generated WHERE user_id = ? ORDER BY created_at DESC""",
                (user_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def load_paper(paper_id: int, user_id: int) -> Optional[str]:
    """Load a paper's markdown content."""
    with _lock:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT paper_markdown FROM papers_generated WHERE id = ? AND user_id = ?",
                (paper_id, user_id),
            ).fetchone()
            return row["paper_markdown"] if row else None
        finally:
            conn.close()


# ── Idea evolution operations ────────────────────────────────────────────────

def save_idea_event(
    user_id: int, idea_title: str, generation: int, event_type: str,
    score_before: float, score_after: float, diff_summary: str,
    snapshot_dict: Dict[str, Any], parent_id: Optional[int] = None,
) -> int:
    """Record an idea evolution event. Returns the row id."""
    sj = json.dumps(snapshot_dict, ensure_ascii=False)
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                """INSERT INTO idea_evolution
                   (user_id, idea_title, generation, parent_id, event_type,
                    score_before, score_after, diff_summary, snapshot_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (user_id, idea_title, generation, parent_id, event_type,
                 score_before, score_after, diff_summary, sj),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()


def get_idea_history(user_id: int, idea_title: str) -> List[Dict[str, Any]]:
    """Get evolution history for a specific idea."""
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                """SELECT id, idea_title, generation, event_type,
                          score_before, score_after, diff_summary, created_at
                   FROM idea_evolution
                   WHERE user_id = ? AND idea_title = ?
                   ORDER BY created_at ASC""",
                (user_id, idea_title),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def get_all_user_ideas(user_id: int) -> List[Dict[str, Any]]:
    """Extract all ideas across all saved results for analytics. Flattens them."""
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                """SELECT id, topic, coverage, results_json, created_at
                   FROM results WHERE user_id = ? ORDER BY created_at DESC""",
                (user_id,),
            ).fetchall()
            all_ideas = []
            for r in rows:
                try:
                    data = json.loads(r["results_json"])
                    for idea in data.get("ideas", []):
                        idea["_run_id"] = r["id"]
                        idea["_topic"] = r["topic"]
                        idea["_run_date"] = r["created_at"]
                        all_ideas.append(idea)
                except (ValueError, KeyError, TypeError, AttributeError):
                    pass
            return all_ideas
        finally:
            conn.close()


# ── Scientist run operations ─────────────────────────────────────────────

def save_scientist_run(
    user_id: int, topic: str, results_dict: Dict[str, Any],
) -> int:
    """Save a full automated scientist run. Returns the row id."""
    iterations_json = json.dumps(results_dict.get("iterations", []), ensure_ascii=False)
    paper = results_dict.get("final_paper", {}) or {}
    review = results_dict.get("final_review", {}) or {}
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                """INSERT INTO scientist_runs
                   (user_id, topic, status, iterations_json, final_paper_md,
                    final_paper_tex, review_json, total_elapsed)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (user_id, topic, results_dict.get("status", "completed"),
                 iterations_json, paper.get("markdown", ""),
                 paper.get("latex", ""), json.dumps(review, ensure_ascii=False),
                 results_dict.get("total_elapsed", 0)),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()


def get_user_scientist_runs(user_id: int) -> List[Dict[str, Any]]:
    """List all scientist runs for a user (newest first)."""
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                """SELECT id, topic, status, total_elapsed, created_at
                   FROM scientist_runs WHERE user_id = ? ORDER BY created_at DESC""",
                (user_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def load_scientist_run(
    run_id: int,
    user_id: int,
    include_latex: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Load a full scientist run.

    `include_latex=False` (default) skips the `final_paper_tex` blob, which is
    only needed for the LaTeX export path. Skipping it avoids reading and
    transferring potentially hundreds of KB per call.
    """
    cols = (
        "id, user_id, topic, status, iterations_json, final_paper_md, "
        "review_json, total_elapsed, created_at"
    )
    if include_latex:
        cols += ", final_paper_tex"
    with _lock:
        conn = _get_conn()
        try:
            row = conn.execute(
                f"""SELECT {cols} FROM scientist_runs
                    WHERE id = ? AND user_id = ?""",
                (run_id, user_id),
            ).fetchone()
            if row is None:
                return None
            d = dict(row)
            for src, dst in (("iterations_json", "iterations"), ("review_json", "review")):
                try:
                    if d.get(src):
                        d[dst] = json.loads(d[src])
                except ValueError:
                    pass   # damaged column: the rest of the run still loads
            return d
        finally:
            conn.close()


def load_scientist_run_summary(
    run_id: int, user_id: int,
) -> Optional[Dict[str, Any]]:
    """
    Lightweight variant: returns only the small metadata columns
    (no iterations_json / final_paper_md / final_paper_tex / review_json).
    Use this for status checks, listing details, or progress headers.
    """
    with _lock:
        conn = _get_conn()
        try:
            row = conn.execute(
                """SELECT id, user_id, topic, status, total_elapsed, created_at
                   FROM scientist_runs WHERE id = ? AND user_id = ?""",
                (run_id, user_id),
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()


# ── Bookmark operations ──────────────────────────────────────────────────────

def bookmark_idea(
    user_id: int, idea_title: str, idea_dict: Dict[str, Any],
    note: str = "", tags: str = "", collection: str = "default", rating: int = 0,
) -> int:
    """Bookmark an idea with optional note, tags, and collection. Returns bookmark id."""
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                """INSERT INTO bookmarks (user_id, idea_title, idea_json, note, tags, collection, rating)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (user_id, idea_title, json.dumps(idea_dict, ensure_ascii=False, default=str),
                 note, tags, collection, rating),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()


def get_bookmarks(user_id: int, collection: str = None) -> List[Dict[str, Any]]:
    """Get all bookmarks for a user, optionally filtered by collection."""
    with _lock:
        conn = _get_conn()
        try:
            if collection:
                rows = conn.execute(
                    """SELECT id, user_id, idea_title, idea_json, note, tags,
                              collection, rating, created_at
                       FROM bookmarks WHERE user_id = ? AND collection = ?
                       ORDER BY created_at DESC""",
                    (user_id, collection),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT id, user_id, idea_title, idea_json, note, tags,
                              collection, rating, created_at
                       FROM bookmarks WHERE user_id = ?
                       ORDER BY created_at DESC""",
                    (user_id,),
                ).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                try:
                    d["idea"] = json.loads(d.get("idea_json", "{}"))
                except Exception:
                    d["idea"] = {}
                result.append(d)
            return result
        finally:
            conn.close()


def update_bookmark(bookmark_id: int, user_id: int,
                    note: str = None, tags: str = None,
                    collection: str = None, rating: int = None) -> bool:
    """Update a bookmark's note, tags, collection, or rating."""
    updates = []
    params = []
    if note is not None:
        updates.append("note = ?")
        params.append(note)
    if tags is not None:
        updates.append("tags = ?")
        params.append(tags)
    if collection is not None:
        updates.append("collection = ?")
        params.append(collection)
    if rating is not None:
        updates.append("rating = ?")
        params.append(rating)
    if not updates:
        return False
    params.extend([bookmark_id, user_id])
    with _lock:
        conn = _get_conn()
        try:
            conn.execute(
                f"UPDATE bookmarks SET {', '.join(updates)} WHERE id = ? AND user_id = ?",
                params,
            )
            conn.commit()
            return True
        finally:
            conn.close()


def delete_bookmark(bookmark_id: int, user_id: int) -> bool:
    """Delete a bookmark."""
    with _lock:
        conn = _get_conn()
        try:
            conn.execute("DELETE FROM bookmarks WHERE id = ? AND user_id = ?", (bookmark_id, user_id))
            conn.commit()
            return True
        finally:
            conn.close()


def get_bookmark_collections(user_id: int) -> List[str]:
    """Get all unique collection names for a user."""
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                "SELECT DISTINCT collection FROM bookmarks WHERE user_id = ? ORDER BY collection",
                (user_id,),
            ).fetchall()
            return [r["collection"] for r in rows]
        finally:
            conn.close()


# ── Share token operations ───────────────────────────────────────────────────

SHARE_LINK_TTL_DAYS_DEFAULT = 90


def share_link_ttl_days() -> int:
    """Days a share link stays live (env SHARE_LINK_TTL_DAYS, default 90).
    0 or less means links never expire."""
    try:
        return int(os.getenv("SHARE_LINK_TTL_DAYS", str(SHARE_LINK_TTL_DAYS_DEFAULT)))
    except ValueError:
        return SHARE_LINK_TTL_DAYS_DEFAULT


def share_live_sql(alias: str = "") -> str:
    """SQL condition that is true only for share links that are not revoked
    and not expired. Links made before expiry existed (expires_at NULL)
    expire SHARE_LINK_TTL_DAYS after they were created."""
    p = f"{alias}." if alias else ""
    ttl = share_link_ttl_days()
    legacy = f"datetime({p}created_at, '+{ttl} days')" if ttl > 0 else "'9999-12-31 23:59:59'"
    return (f"COALESCE({p}revoked, 0) = 0 "
            f"AND COALESCE({p}expires_at, {legacy}) > datetime('now')")


def create_share_token(user_id: int, idea_dict: Dict[str, Any], topic: str = "") -> str:
    """Create a public share token for an idea. Returns the token string.
    The link expires after share_link_ttl_days() and can be revoked."""
    import secrets
    token = secrets.token_urlsafe(16)
    ttl = share_link_ttl_days()
    with _lock:
        conn = _get_conn()
        try:
            conn.execute(
                """INSERT INTO share_tokens (token, user_id, idea_json, topic, expires_at)
                   VALUES (?, ?, ?, ?,
                           CASE WHEN ? > 0 THEN datetime('now', '+' || ? || ' days') END)""",
                (token, user_id, json.dumps(idea_dict, default=str), topic, ttl, ttl),
            )
            conn.commit()
            return token
        finally:
            conn.close()


def revoke_share_token(user_id: int, token: str) -> bool:
    """Turn off one of the user's share links. True if a link was revoked."""
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                "UPDATE share_tokens SET revoked = 1 WHERE token = ? AND user_id = ? AND revoked = 0",
                (token, user_id),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def revoke_all_share_tokens(user_id: int) -> int:
    """Turn off every share link the user made. Returns how many."""
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                "UPDATE share_tokens SET revoked = 1 WHERE user_id = ? AND revoked = 0",
                (user_id,),
            )
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()


def list_share_links(user_id: int, limit: int = 50) -> List[Dict[str, Any]]:
    """The user's live share links, newest first (no idea body)."""
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                f"""SELECT token, topic, views, likes, created_at, expires_at
                    FROM share_tokens WHERE user_id = ? AND {share_live_sql()}
                    ORDER BY created_at DESC LIMIT ?""",
                (user_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def get_shared_idea(token: str) -> Optional[Dict[str, Any]]:
    """Get a shared idea by its public token. Increments view count."""
    with _lock:
        conn = _get_conn()
        try:
            row = conn.execute(
                f"""SELECT id, token, user_id, idea_json, topic, views, likes, created_at
                   FROM share_tokens WHERE token = ? AND {share_live_sql()}""",
                (token,),
            ).fetchone()
            if not row:
                return None
            conn.execute(
                "UPDATE share_tokens SET views = views + 1 WHERE token = ?", (token,),
            )
            conn.commit()
            d = dict(row)
            try:
                d["idea"] = json.loads(d.get("idea_json", "{}"))
            except (TypeError, ValueError):
                return None   # damaged row: same as a removed link
            return d
        finally:
            conn.close()


def delete_share_token(token: str, user_id: int) -> bool:
    """Remove one share link. Only its owner can; True when it was removed."""
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                "DELETE FROM share_tokens WHERE token = ? AND user_id = ?", (token, user_id),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def like_shared_idea(token: str) -> int:
    """Like a shared idea. Returns new like count."""
    with _lock:
        conn = _get_conn()
        try:
            conn.execute(
                f"UPDATE share_tokens SET likes = likes + 1 WHERE token = ? AND {share_live_sql()}",
                (token,),
            )
            conn.commit()
            row = conn.execute(
                "SELECT likes FROM share_tokens WHERE token = ?", (token,),
            ).fetchone()
            return row["likes"] if row else 0
        finally:
            conn.close()


def get_top_shared_ideas(limit: int = 20) -> List[Dict[str, Any]]:
    """Get top shared ideas by views (for public leaderboard)."""
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                f"""SELECT token, idea_json, topic, views, likes, created_at
                   FROM share_tokens WHERE {share_live_sql()}
                   ORDER BY (views + likes * 3) DESC LIMIT ?""",
                (limit,),
            ).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                try:
                    d["idea"] = json.loads(d.get("idea_json", "{}"))
                except Exception:
                    d["idea"] = {}
                result.append(d)
            return result
        finally:
            conn.close()


def get_top_shared_metadata(limit: int = 20) -> List[Dict[str, Any]]:
    """
    Lightweight variant of get_top_shared_ideas that skips the idea_json blob
    and its JSON parse step. Returns just token, topic, views, likes, created_at.
    Use this for leaderboard counts / stats where the full idea is not needed.
    """
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                f"""SELECT token, topic, views, likes, created_at
                   FROM share_tokens WHERE {share_live_sql()}
                   ORDER BY (views + likes * 3) DESC LIMIT ?""",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


# ── Email subscriber operations ──────────────────────────────────────────────

def add_email_subscriber(email: str, preferences: str = "") -> bool:
    """Add an email to the newsletter. Returns True if new, False if already exists."""
    try:
        with _lock:
            conn = _get_conn()
            try:
                conn.execute(
                    "INSERT INTO email_subscribers (email, preferences) VALUES (?, ?)",
                    (email.strip().lower(), preferences),
                )
                conn.commit()
                return True
            finally:
                conn.close()
    except sqlite3.IntegrityError:
        return False


def unsubscribe_email(email: str) -> bool:
    """Unsubscribe an email address."""
    with _lock:
        conn = _get_conn()
        try:
            conn.execute(
                "UPDATE email_subscribers SET subscribed = 0 WHERE email = ?",
                (email.strip().lower(),),
            )
            conn.commit()
            return True
        finally:
            conn.close()


def get_active_subscribers() -> List[Dict[str, Any]]:
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                """SELECT id, email, subscribed, preferences, created_at, last_sent
                   FROM email_subscribers WHERE subscribed = 1""",
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


# ── Subscription operations ──────────────────────────────────────────────────

def _current_period() -> str:
    """Calendar month (UTC) that run counts belong to, e.g. '2026-10'."""
    return datetime.now(timezone.utc).strftime("%Y-%m")


def _roll_run_period(conn, user_id: int) -> None:
    """Zero runs_this_month when the stored month isn't the current one.
    Reads first: plans are read on every page load, and an UPDATE takes the
    write lock even when it changes nothing."""
    period = _current_period()
    row = conn.execute(
        "SELECT runs_period FROM subscriptions WHERE user_id = ?", (user_id,),
    ).fetchone()
    if row is None or row["runs_period"] == period:
        return
    conn.execute(
        "UPDATE subscriptions SET runs_this_month = 0, runs_period = ? "
        "WHERE user_id = ? AND (runs_period IS NULL OR runs_period != ?)",
        (period, user_id, period),
    )


def get_user_subscription(user_id: int) -> Dict[str, Any]:
    """Get user's subscription info. Creates free tier if none exists."""
    with _lock:
        conn = _get_conn()
        try:
            _roll_run_period(conn, user_id)
            conn.commit()   # no-op unless the month changed
            row = conn.execute(
                """SELECT id, user_id, tier, stripe_customer_id, stripe_subscription_id,
                          status, current_period_end, runs_this_month, created_at, updated_at
                   FROM subscriptions WHERE user_id = ?""", (user_id,),
            ).fetchone()
            if row:
                return dict(row)
            # Create free tier
            conn.execute(
                "INSERT INTO subscriptions (user_id, tier) VALUES (?, 'free')",
                (user_id,),
            )
            conn.commit()
            row = conn.execute(
                """SELECT id, user_id, tier, stripe_customer_id, stripe_subscription_id,
                          status, current_period_end, runs_this_month, created_at, updated_at
                   FROM subscriptions WHERE user_id = ?""", (user_id,),
            ).fetchone()
            return dict(row) if row else {"tier": "free", "runs_this_month": 0}
        finally:
            conn.close()


def update_subscription(user_id: int, tier: str = None,
                        stripe_customer_id: str = None,
                        stripe_subscription_id: str = None,
                        status: str = None,
                        current_period_end: str = None) -> None:
    updates = []
    params = []
    if tier is not None:
        updates.append("tier = ?"); params.append(tier)
    if stripe_customer_id is not None:
        updates.append("stripe_customer_id = ?"); params.append(stripe_customer_id)
    if stripe_subscription_id is not None:
        updates.append("stripe_subscription_id = ?"); params.append(stripe_subscription_id)
    if status is not None:
        updates.append("status = ?"); params.append(status)
    if current_period_end is not None:
        updates.append("current_period_end = ?"); params.append(current_period_end)
    if not updates:
        return
    updates.append("updated_at = datetime('now')")
    params.append(user_id)
    with _lock:
        conn = _get_conn()
        try:
            conn.execute(
                f"UPDATE subscriptions SET {', '.join(updates)} WHERE user_id = ?",
                params,
            )
            conn.commit()
        finally:
            conn.close()


def user_id_for_stripe_customer(customer_id: str) -> Optional[int]:
    """The user whose subscription row carries this Stripe customer id."""
    if not customer_id:
        return None
    with _lock:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT user_id FROM subscriptions WHERE stripe_customer_id = ? "
                "ORDER BY updated_at DESC LIMIT 1", (str(customer_id),),
            ).fetchone()
            return int(row["user_id"]) if row else None
        finally:
            conn.close()


def increment_run_count(user_id: int) -> int:
    """Increment user's monthly run count. Returns new count."""
    with _lock:
        conn = _get_conn()
        try:
            # Ensure subscription exists
            conn.execute(
                "INSERT OR IGNORE INTO subscriptions (user_id, tier) VALUES (?, 'free')",
                (user_id,),
            )
            _roll_run_period(conn, user_id)
            conn.execute(
                "UPDATE subscriptions SET runs_this_month = runs_this_month + 1 WHERE user_id = ?",
                (user_id,),
            )
            conn.commit()
            row = conn.execute(
                "SELECT runs_this_month FROM subscriptions WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            return row["runs_this_month"] if row else 0
        finally:
            conn.close()



# ── Run credits ───────────────────────────────────────────────────────────────

def get_run_credits(user_id: int) -> int:
    """Prepaid runs left for this user (0 when none were ever bought)."""
    with _lock:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT balance FROM run_credits WHERE user_id = ?", (user_id,),
            ).fetchone()
            return int(row["balance"]) if row else 0
        finally:
            conn.close()


def add_run_credits(user_id: int, credits: int, source: str) -> bool:
    """Add `credits` prepaid runs. `source` (a Stripe session id, or an
    admin grant id) is recorded once: a repeat call with the same source
    adds nothing and returns False."""
    if credits <= 0:
        raise ValueError("credits must be positive")
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                "INSERT OR IGNORE INTO credit_purchases (user_id, credits, source) "
                "VALUES (?, ?, ?)",
                (user_id, int(credits), str(source)),
            )
            if cur.rowcount == 0:
                conn.commit()
                return False
            conn.execute(
                "INSERT INTO run_credits (user_id, balance) VALUES (?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET "
                "balance = balance + excluded.balance, updated_at = datetime('now')",
                (user_id, int(credits)),
            )
            conn.commit()
            return True
        finally:
            conn.close()


def consume_run_credit(user_id: int) -> bool:
    """Spend one prepaid run. Returns False when the balance is empty."""
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                "UPDATE run_credits SET balance = balance - 1, "
                "updated_at = datetime('now') "
                "WHERE user_id = ? AND balance > 0",
                (user_id,),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def refund_run_credit(user_id: int) -> None:
    """Give back one prepaid run that was held for a run that failed."""
    with _lock:
        conn = _get_conn()
        try:
            conn.execute(
                "INSERT INTO run_credits (user_id, balance) VALUES (?, 1) "
                "ON CONFLICT(user_id) DO UPDATE SET "
                "balance = balance + 1, updated_at = datetime('now')",
                (user_id,),
            )
            conn.commit()
        finally:
            conn.close()


# ── API keys ──────────────────────────────────────────────────────────────────

API_KEY_PREFIX = "ig_"


def _hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def create_api_key(user_id: int, label: str = "") -> str:
    """Create an API key for `user_id` and return it. Only its hash is
    stored, so this is the only time the full key is available."""
    import secrets
    key = API_KEY_PREFIX + secrets.token_urlsafe(32)
    with _lock:
        conn = _get_conn()
        try:
            conn.execute(
                "INSERT INTO api_keys (user_id, key_hash, prefix, label) "
                "VALUES (?, ?, ?, ?)",
                (user_id, _hash_api_key(key), key[:10], (label or "")[:80]),
            )
            conn.commit()
        finally:
            conn.close()
    return key


def list_api_keys(user_id: int) -> List[Dict[str, Any]]:
    """The user's active keys (prefix only, never the key), newest first."""
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                "SELECT id, prefix, label, created_at, last_used_at FROM api_keys "
                "WHERE user_id = ? AND revoked_at IS NULL ORDER BY id DESC",
                (user_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def revoke_api_key(user_id: int, key_id: int) -> bool:
    """Revoke one of the user's keys. False if it isn't theirs or is gone."""
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                "UPDATE api_keys SET revoked_at = datetime('now') "
                "WHERE id = ? AND user_id = ? AND revoked_at IS NULL",
                (key_id, user_id),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def user_for_api_key(key: str) -> Optional[int]:
    """The user id an active API key belongs to, or None."""
    if not key or not key.startswith(API_KEY_PREFIX):
        return None
    with _lock:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT id, user_id FROM api_keys "
                "WHERE key_hash = ? AND revoked_at IS NULL",
                (_hash_api_key(key),),
            ).fetchone()
            if not row:
                return None
            conn.execute(
                "UPDATE api_keys SET last_used_at = datetime('now') WHERE id = ?",
                (row["id"],),
            )
            conn.commit()
            return int(row["user_id"])
        finally:
            conn.close()

def search_bookmarks(user_id: int, query: str, limit: int = 500) -> List[Dict[str, Any]]:
    """Search bookmarks by title, note, or tags. Capped at `limit` rows for safety."""
    with _lock:
        conn = _get_conn()
        try:
            # Pre-compute the LIKE pattern once instead of three f-strings
            pattern = f"%{query}%"
            rows = conn.execute(
                """SELECT id, user_id, idea_title, idea_json, note, tags,
                          collection, rating, created_at
                   FROM bookmarks WHERE user_id = ?
                   AND (idea_title LIKE ? OR note LIKE ? OR tags LIKE ?)
                   ORDER BY created_at DESC LIMIT ?""",
                (user_id, pattern, pattern, pattern, limit),
            ).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                try:
                    d["idea"] = json.loads(d.get("idea_json", "{}"))
                except Exception:
                    d["idea"] = {}
                result.append(d)
            return result
        finally:
            conn.close()


# ── Scoop watch ───────────────────────────────────────────────────────────────

def _watch_row(r) -> Dict[str, Any]:
    d = dict(r)
    d["baseline"] = json.loads(d.pop("baseline_json") or "[]")
    return d


def add_scoop_watch(user_id: int, idea_title: str, idea_json: str,
                    topic: str, baseline: List[str]) -> int:
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                "INSERT INTO scoop_watches (user_id, idea_title, idea_json, topic, baseline_json) "
                "VALUES (?, ?, ?, ?, ?)",
                (user_id, idea_title[:300], idea_json, topic or "", json.dumps(baseline)),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def update_scoop_watch(watch_id: int, baseline: List[str]) -> None:
    with _lock:
        conn = _get_conn()
        try:
            conn.execute(
                "UPDATE scoop_watches SET baseline_json = ?, "
                "last_checked_at = datetime('now') WHERE id = ?",
                (json.dumps(baseline), watch_id),
            )
            conn.commit()
        finally:
            conn.close()


def list_scoop_watches(user_id: int) -> List[Dict[str, Any]]:
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                "SELECT * FROM scoop_watches WHERE user_id = ? AND active = 1 "
                "ORDER BY id DESC", (user_id,),
            ).fetchall()
            return [_watch_row(r) for r in rows]
        finally:
            conn.close()


def stop_scoop_watch(user_id: int, watch_id: int) -> bool:
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                "UPDATE scoop_watches SET active = 0 WHERE id = ? AND user_id = ?",
                (watch_id, user_id),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def due_scoop_watches(hours: float, limit: int = 200) -> List[Dict[str, Any]]:
    """Active watches last checked at least `hours` ago, oldest first."""
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                "SELECT * FROM scoop_watches WHERE active = 1 AND "
                "last_checked_at <= datetime('now', ?) "
                "ORDER BY last_checked_at LIMIT ?",
                (f"-{float(hours)} hours", int(limit)),
            ).fetchall()
            return [_watch_row(r) for r in rows]
        finally:
            conn.close()


def add_scoop_alert(watch_id: int, user_id: int, paper: Dict[str, Any],
                    similarity: float) -> int:
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                "INSERT INTO scoop_alerts (watch_id, user_id, paper_json, similarity) "
                "VALUES (?, ?, ?, ?)",
                (watch_id, user_id, json.dumps(paper, default=str), float(similarity)),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_scoop_alerts(user_id: int, unseen_only: bool = True,
                      limit: int = 50) -> List[Dict[str, Any]]:
    """Alerts with their idea title, newest first."""
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                "SELECT a.id, a.watch_id, a.paper_json, a.similarity, a.seen, "
                "a.created_at, w.idea_title FROM scoop_alerts a "
                "JOIN scoop_watches w ON w.id = a.watch_id "
                "WHERE a.user_id = ? " + ("AND a.seen = 0 " if unseen_only else "")
                + "ORDER BY a.id DESC LIMIT ?",
                (user_id, int(limit)),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["paper"] = json.loads(d.pop("paper_json"))
                out.append(d)
            return out
        finally:
            conn.close()


def mark_scoop_alerts_seen(user_id: int) -> int:
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                "UPDATE scoop_alerts SET seen = 1 WHERE user_id = ? AND seen = 0",
                (user_id,),
            )
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()


# ── Labs (shared portfolio map) ───────────────────────────────────────────

def _new_invite_code() -> str:
    import secrets
    return secrets.token_urlsafe(9)


def create_lab(owner_id: int, name: str) -> Dict[str, Any]:
    """Create a lab owned by `owner_id`, who joins it as owner."""
    code = _new_invite_code()
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                "INSERT INTO labs (name, owner_id, invite_code) VALUES (?, ?, ?)",
                ((name or "My lab").strip()[:80] or "My lab", owner_id, code),
            )
            lab_id = cur.lastrowid
            conn.execute(
                "INSERT INTO lab_members (lab_id, user_id, role) VALUES (?, ?, 'owner')",
                (lab_id, owner_id),
            )
            conn.commit()
            return {"id": lab_id, "invite_code": code}
        finally:
            conn.close()


def get_lab(lab_id: int) -> Optional[Dict[str, Any]]:
    with _lock:
        conn = _get_conn()
        try:
            r = conn.execute(
                "SELECT id, name, owner_id, invite_code, created_at FROM labs WHERE id = ?",
                (lab_id,),
            ).fetchone()
            return dict(r) if r else None
        finally:
            conn.close()


def lab_for_invite(code: str) -> Optional[Dict[str, Any]]:
    with _lock:
        conn = _get_conn()
        try:
            r = conn.execute(
                "SELECT id, name, owner_id, invite_code, created_at FROM labs WHERE invite_code = ?",
                ((code or "").strip(),),
            ).fetchone()
            return dict(r) if r else None
        finally:
            conn.close()


def rotate_lab_invite(owner_id: int, lab_id: int) -> Optional[str]:
    """New invite code (old one stops working). Owner only."""
    code = _new_invite_code()
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                "UPDATE labs SET invite_code = ? WHERE id = ? AND owner_id = ?",
                (code, lab_id, owner_id),
            )
            conn.commit()
            return code if cur.rowcount else None
        finally:
            conn.close()


def add_lab_member(lab_id: int, user_id: int, max_seats: int = -1) -> bool:
    """Add a member. False if they were already in the lab, or if the lab
    already has `max_seats` members (checked in the same statement, so two
    simultaneous joins can't both take the last seat; -1 = no cap)."""
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                "INSERT OR IGNORE INTO lab_members (lab_id, user_id) "
                "SELECT ?, ? WHERE ? < 0 OR "
                "(SELECT COUNT(*) FROM lab_members WHERE lab_id = ?) < ?",
                (lab_id, user_id, int(max_seats), lab_id, int(max_seats)),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def remove_lab_member(lab_id: int, user_id: int) -> bool:
    """Remove a member and the ideas they shared. The owner can't be removed."""
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                "DELETE FROM lab_members WHERE lab_id = ? AND user_id = ? AND role != 'owner'",
                (lab_id, user_id),
            )
            if cur.rowcount:
                conn.execute(
                    "DELETE FROM lab_ideas WHERE lab_id = ? AND user_id = ?",
                    (lab_id, user_id),
                )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def delete_lab(owner_id: int, lab_id: int) -> bool:
    with _lock:
        conn = _get_conn()
        try:
            conn.execute("DELETE FROM lab_ideas WHERE lab_id = ? AND lab_id IN "
                         "(SELECT id FROM labs WHERE owner_id = ?)", (lab_id, owner_id))
            conn.execute("DELETE FROM lab_members WHERE lab_id = ? AND lab_id IN "
                         "(SELECT id FROM labs WHERE owner_id = ?)", (lab_id, owner_id))
            cur = conn.execute("DELETE FROM labs WHERE id = ? AND owner_id = ?",
                               (lab_id, owner_id))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def list_user_labs(user_id: int) -> List[Dict[str, Any]]:
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                """SELECT l.id, l.name, l.owner_id, l.invite_code, l.created_at, m.role
                   FROM labs l JOIN lab_members m ON m.lab_id = l.id
                   WHERE m.user_id = ? ORDER BY l.created_at""",
                (user_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def lab_role(lab_id: int, user_id: int) -> Optional[str]:
    with _lock:
        conn = _get_conn()
        try:
            r = conn.execute(
                "SELECT role FROM lab_members WHERE lab_id = ? AND user_id = ?",
                (lab_id, user_id),
            ).fetchone()
            return r["role"] if r else None
        finally:
            conn.close()


def list_lab_members(lab_id: int) -> List[Dict[str, Any]]:
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                """SELECT m.user_id, u.username, m.role, m.joined_at
                   FROM lab_members m JOIN users u ON u.id = m.user_id
                   WHERE m.lab_id = ? ORDER BY m.role = 'owner' DESC, m.joined_at""",
                (lab_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def add_lab_idea(lab_id: int, user_id: int, idea_title: str,
                 idea: Dict[str, Any]) -> bool:
    """Share an idea into a lab. Members only; the same title from the same
    member is stored once. Returns True if it was added."""
    with _lock:
        conn = _get_conn()
        try:
            if not conn.execute(
                "SELECT 1 FROM lab_members WHERE lab_id = ? AND user_id = ?",
                (lab_id, user_id),
            ).fetchone():
                return False
            cur = conn.execute(
                """INSERT OR IGNORE INTO lab_ideas (lab_id, user_id, idea_title, idea_json)
                   VALUES (?, ?, ?, ?)""",
                (lab_id, user_id, (idea_title or "Untitled")[:300],
                 json.dumps(idea, ensure_ascii=False, default=str)),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def list_lab_ideas(lab_id: int) -> List[Dict[str, Any]]:
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                """SELECT i.id, i.user_id, u.username, i.idea_title, i.idea_json, i.added_at
                   FROM lab_ideas i JOIN users u ON u.id = i.user_id
                   WHERE i.lab_id = ? ORDER BY i.added_at DESC""",
                (lab_id,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                try:
                    d["idea"] = json.loads(d.pop("idea_json") or "{}")
                except (ValueError, TypeError):
                    d["idea"] = {}
                out.append(d)
            return out
        finally:
            conn.close()


def remove_lab_idea(lab_id: int, user_id: int, idea_id: int) -> bool:
    """Remove a shared idea: its sharer or the lab owner may do this."""
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                """DELETE FROM lab_ideas WHERE id = ? AND lab_id = ? AND (
                       user_id = ? OR EXISTS (SELECT 1 FROM labs
                           WHERE id = ? AND owner_id = ?))""",
                (idea_id, lab_id, user_id, lab_id, user_id),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


# ── Feature day passes ────────────────────────────────────────────────────

def buy_feature_pass(user_id: int, feature: str, cost: int, hours: float) -> Optional[str]:
    """Spend `cost` prepaid runs for `hours` of access to `feature`.
    An active pass is extended rather than duplicated. Returns the new
    expiry ('YYYY-MM-DD HH:MM:SS' UTC) or None when the balance is short."""
    with _lock:
        conn = _get_conn()
        try:
            cur = conn.execute(
                "UPDATE run_credits SET balance = balance - ?, updated_at = datetime('now') "
                "WHERE user_id = ? AND balance >= ?",
                (cost, user_id, cost),
            )
            if cur.rowcount == 0:
                conn.rollback()
                return None
            row = conn.execute(
                "SELECT max(expires_at) AS e FROM feature_passes "
                "WHERE user_id = ? AND feature = ? AND expires_at > datetime('now')",
                (user_id, feature),
            ).fetchone()
            start = row["e"] if row and row["e"] else None
            expires = conn.execute(
                "SELECT datetime(COALESCE(?, datetime('now')), ?) AS e",
                (start, f"+{int(hours * 3600)} seconds"),
            ).fetchone()["e"]
            conn.execute(
                "INSERT INTO feature_passes (user_id, feature, credits_spent, expires_at) "
                "VALUES (?, ?, ?, ?)",
                (user_id, feature, cost, expires),
            )
            conn.commit()
            return expires
        finally:
            conn.close()


def active_feature_pass(user_id: int, feature: str) -> Optional[str]:
    """Expiry of the user's active pass for `feature`, or None."""
    with _lock:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT max(expires_at) AS e FROM feature_passes "
                "WHERE user_id = ? AND feature = ? AND expires_at > datetime('now')",
                (user_id, feature),
            ).fetchone()
            return row["e"] if row and row["e"] else None
        finally:
            conn.close()


def list_feature_passes(user_id: int) -> List[Dict[str, Any]]:
    """Active passes: [{"feature", "expires_at"}], soonest expiry first."""
    with _lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                "SELECT feature, max(expires_at) AS expires_at FROM feature_passes "
                "WHERE user_id = ? AND expires_at > datetime('now') "
                "GROUP BY feature ORDER BY expires_at",
                (user_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
