"""SQLite storage: one file, schema managed by numbered migrations."""
import sqlite3
from pathlib import Path

from thesis_agent.store.migrations import apply_migrations


def connect(db_path: Path, check_same_thread: bool = True) -> sqlite3.Connection:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    apply_migrations(conn)
    return conn
