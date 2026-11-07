"""SQLite storage: one file, two tables (papers, spend)."""
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
    id INTEGER PRIMARY KEY,
    sha256 TEXT UNIQUE NOT NULL,
    path TEXT NOT NULL,
    filename TEXT NOT NULL,
    pages INTEGER,
    text_chars INTEGER,
    language TEXT,
    is_scanned INTEGER NOT NULL DEFAULT 0,
    readable INTEGER NOT NULL DEFAULT 1,
    confidentiality TEXT NOT NULL DEFAULT 'unreviewed'
        CHECK (confidentiality IN ('unreviewed','confidential','unclassified')),
    parsed_at TEXT
);
CREATE TABLE IF NOT EXISTS extractions (
    paper_id INTEGER PRIMARY KEY REFERENCES papers(id),
    status TEXT NOT NULL CHECK (status IN ('done','skipped_long','skipped_scanned','failed')),
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    record_json TEXT,
    error TEXT
);
CREATE TABLE IF NOT EXISTS spend (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    eur REAL NOT NULL,
    note TEXT NOT NULL
);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn
