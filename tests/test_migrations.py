import sqlite3
from pathlib import Path

import pytest

from thesis_agent.store.migrations import apply_migrations

BASELINE = Path(__file__).parent.parent / "thesis_agent" / "store" / "migrations" / "001_baseline.sql"


def _tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _recorded(conn):
    return [r[0] for r in conn.execute("SELECT name FROM schema_version ORDER BY name")]


def test_fresh_database_gets_all_tables():
    conn = sqlite3.connect(":memory:")
    assert apply_migrations(conn) == ["001_baseline", "002_runs_claims", "003_import_records", "004_jobs", "005_panel_settings", "006_plan", "007_dashboards", "008_project_data"]
    assert {"papers", "extractions", "spend", "schema_version"} <= _tables(conn)


def test_second_call_applies_nothing():
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    assert apply_migrations(conn) == []
    assert _recorded(conn) == ["001_baseline", "002_runs_claims", "003_import_records", "004_jobs", "005_panel_settings", "006_plan", "007_dashboards", "008_project_data"]


def test_existing_database_with_papers_keeps_rows_and_records_baseline():
    conn = sqlite3.connect(":memory:")
    conn.executescript(BASELINE.read_text(encoding="utf-8"))
    conn.execute("INSERT INTO papers (sha256, path, filename) VALUES ('abc', '/x.pdf', 'x.pdf')")
    conn.execute(
        "INSERT INTO extractions (paper_id, status, provider, model, prompt_version, created_at)"
        " VALUES (1, 'done', 'p', 'm', 'v', 'now')"
    )
    conn.commit()
    assert apply_migrations(conn) == ["001_baseline", "002_runs_claims", "003_import_records", "004_jobs", "005_panel_settings", "006_plan", "007_dashboards", "008_project_data"]
    assert conn.execute("SELECT sha256 FROM papers").fetchall() == [("abc",)]
    assert conn.execute("SELECT status FROM extractions").fetchall() == [("done",)]
    assert _recorded(conn) == ["001_baseline", "002_runs_claims", "003_import_records", "004_jobs", "005_panel_settings", "006_plan", "007_dashboards", "008_project_data"]


def test_failed_migration_rolls_back_and_is_not_recorded(tmp_path):
    (tmp_path / "001_ok.sql").write_text("CREATE TABLE a (x INTEGER);")
    (tmp_path / "002_bad.sql").write_text("CREATE TABLE b (x INTEGER); INSERT INTO nope VALUES (1);")
    conn = sqlite3.connect(":memory:")
    with pytest.raises(Exception, match="002_bad"):
        apply_migrations(conn, tmp_path)
    assert "a" in _tables(conn)
    assert "b" not in _tables(conn)
    assert _recorded(conn) == ["001_ok"]
    assert not conn.in_transaction


def test_migrations_run_in_numeric_order(tmp_path):
    (tmp_path / "010_third.sql").write_text("INSERT INTO log VALUES ('third');")
    (tmp_path / "002_second.py").write_text(
        "def run(conn):\n    conn.execute(\"INSERT INTO log VALUES ('second')\")\n"
    )
    (tmp_path / "001_first.sql").write_text("CREATE TABLE log (n TEXT); INSERT INTO log VALUES ('first');")
    conn = sqlite3.connect(":memory:")
    assert apply_migrations(conn, tmp_path) == ["001_first", "002_second", "010_third"]
    assert [r[0] for r in conn.execute("SELECT n FROM log ORDER BY rowid")] == ["first", "second", "third"]


def test_non_migration_files_are_ignored(tmp_path):
    (tmp_path / "__init__.py").write_text("raise RuntimeError('never imported')")
    (tmp_path / "notes.sql").write_text("DROP TABLE everything;")
    (tmp_path / "1_short.sql").write_text("DROP TABLE everything;")
    (tmp_path / "001_Upper.sql").write_text("DROP TABLE everything;")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "001_real.sql").write_text("CREATE TABLE t (x INTEGER);")
    conn = sqlite3.connect(":memory:")
    assert apply_migrations(conn, tmp_path) == ["001_real"]


def _race(tmp_path, worker, rounds=25, threads=16):
    import threading

    for i in range(rounds):
        db = tmp_path / f"r{i}" / "t.db"
        db.parent.mkdir()
        barrier = threading.Barrier(threads)
        results, errors = [], []

        def target():
            try:
                barrier.wait()
                results.append(worker(db))
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        ts = [threading.Thread(target=target) for _ in range(threads)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        assert not errors, f"round {i}: {errors[:2]}"
        check = sqlite3.connect(db)
        assert [r[0] for r in check.execute("SELECT name FROM schema_version ORDER BY name")] == ["001_baseline", "002_runs_claims", "003_import_records", "004_jobs", "005_panel_settings", "006_plan", "007_dashboards", "008_project_data"]
        check.close()
        yield results


def test_concurrent_connect_on_fresh_database_never_fails(tmp_path):
    from thesis_agent.store.db import connect

    def worker(db):
        conn = connect(db)
        conn.close()

    for _ in _race(tmp_path, worker):
        pass


def test_concurrent_apply_reports_applied_by_exactly_one_caller(tmp_path):
    def worker(db):
        conn = sqlite3.connect(db)
        try:
            return apply_migrations(conn)
        finally:
            conn.close()

    for results in _race(tmp_path, worker):
        applied = sorted(name for r in results for name in r)
        assert applied == ["001_baseline", "002_runs_claims", "003_import_records", "004_jobs", "005_panel_settings", "006_plan", "007_dashboards", "008_project_data"]  # each applied exactly once


def test_up_to_date_database_takes_no_write_lock(tmp_path):
    db = tmp_path / "t.db"
    first = sqlite3.connect(db)
    apply_migrations(first)
    first.close()
    holder = sqlite3.connect(db, isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")  # another connection holds the write lock
    try:
        conn = sqlite3.connect(db)
        conn.execute("PRAGMA busy_timeout = 0")
        # apply_migrations sets its own busy_timeout (5 s); a write attempt would wait that long and fail
        import time
        start = time.monotonic()
        assert apply_migrations(conn) == []
        assert time.monotonic() - start < 1.0
        conn.close()
    finally:
        holder.execute("ROLLBACK")
        holder.close()


def test_pending_migration_still_applied_after_fast_path_added(tmp_path):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    apply_migrations(conn)
    d = tmp_path / "extra"
    d.mkdir()
    for p in (Path(__file__).parent.parent / "thesis_agent" / "store" / "migrations").iterdir():
        if p.is_file():
            (d / p.name).write_text(p.read_text(encoding="utf-8"))
    (d / "005_extra.sql").write_text("CREATE TABLE extra (x INTEGER);")
    assert apply_migrations(conn, d) == ["005_extra"]
    assert apply_migrations(conn, d) == []
    assert "extra" in _tables(conn)
