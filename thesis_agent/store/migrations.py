"""Numbered schema migrations: NNN_name.sql or NNN_name.py (with run(conn))."""
import importlib.util
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

# NOTE: migrations/ is a data directory, not a package: it has no __init__.py and its
# .py files are loaded by path (see _run_file). Adding an __init__.py would shadow
# this module (store/migrations.py) on import.
MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_NAME = re.compile(r"^(\d{3})_[a-z0-9_]+\.(sql|py)$")


def _discover(directory: Path) -> list[Path]:
    found = [p for p in directory.iterdir() if p.is_file() and _NAME.match(p.name)]
    return sorted(found, key=lambda p: (int(p.name[:3]), p.name))


def _statements(script: str):
    buf = ""
    for piece in script.split(";"):
        buf += piece + ";"
        if sqlite3.complete_statement(buf):
            yield buf
            buf = ""
    if buf.strip(" \n\t;"):
        yield buf.rstrip(";")


def _run_file(conn: sqlite3.Connection, path: Path) -> None:
    if path.suffix == ".sql":
        for stmt in _statements(path.read_text(encoding="utf-8")):
            conn.execute(stmt)
        return
    spec = importlib.util.spec_from_file_location(f"_migration_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.run(conn)


def apply_migrations(conn: sqlite3.Connection, directory: Path | None = None) -> list[str]:
    """Apply pending migrations, one transaction each; return names applied now."""
    directory = Path(directory) if directory is not None else MIGRATIONS_DIR
    conn.commit()
    conn.execute("PRAGMA busy_timeout = 5000")
    files = _discover(directory)
    # Fast path (every API request lands here): read-only, no BEGIN and no write lock. Only when the
    # table is missing or a migration is pending do we fall through to the locked path below.
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_version'").fetchone():
        recorded = {r[0] for r in conn.execute("SELECT name FROM schema_version")}
        if all(p.stem in recorded for p in files):
            return []
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (name TEXT PRIMARY KEY, applied_at TEXT)")
    conn.commit()
    applied: list[str] = []
    for path in files:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if conn.execute("SELECT 1 FROM schema_version WHERE name = ?", (path.stem,)).fetchone():
                conn.execute("ROLLBACK")
                continue
            _run_file(conn, path)
            conn.execute(
                "INSERT INTO schema_version (name, applied_at) VALUES (?, ?)",
                (path.stem, datetime.now(timezone.utc).isoformat(timespec="seconds")),
            )
            conn.execute("COMMIT")
        except Exception as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise RuntimeError(f"migration {path.name} failed: {exc}") from exc
        applied.append(path.stem)
    return applied
