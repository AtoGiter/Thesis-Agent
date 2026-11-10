"""Read-only questions about the jobs table (the job runner owns writing it)."""
from __future__ import annotations

import sqlite3


def newest_active_job(conn: sqlite3.Connection) -> int | None:
    """Id of the newest queued or running job, or None."""
    row = conn.execute("SELECT id FROM jobs WHERE status IN ('queued', 'running') ORDER BY id DESC LIMIT 1").fetchone()
    return row[0] if row else None
