"""SQLite persistence for transcript VC requests."""

from __future__ import annotations

import os
import sqlite3

PATH_SETTING = "PORTAL_DB"


def db_path() -> str:
    """The request database's file. Raises naming the setting when it is not set."""
    path = os.environ.get(PATH_SETTING)
    if not path:
        raise RuntimeError(f"{PATH_SETTING} is not set: set it to a file on the portal-db volume (compose.mock.yaml)")
    return path


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(db_path(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection | None = None) -> None:
    own = conn is None
    if own:
        conn = connect()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id TEXT NOT NULL,
            degree_id TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected')),
            created_at TEXT NOT NULL,
            decided_at TEXT
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_requests_student_degree ON requests (student_id, degree_id)"
    )
    conn.commit()
    if own:
        conn.close()


def reset_db() -> None:
    """Drop and recreate the requests table (tests)."""
    conn = connect()
    conn.execute("DROP TABLE IF EXISTS requests")
    init_db(conn)
    conn.close()
