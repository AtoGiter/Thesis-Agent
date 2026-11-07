import sqlite3

import pytest


def _tables(conn):
    return {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _insert(conn, sha="a" * 64, **extra):
    cols = ["sha256", "path", "filename", *extra]
    vals = [sha, "/x/a.pdf", "a.pdf", *extra.values()]
    conn.execute(
        f"INSERT INTO papers ({','.join(cols)}) VALUES ({','.join('?' * len(vals))})", vals
    )


def test_schema_created(conn):
    assert {"papers", "spend"} <= _tables(conn)


def test_confidentiality_default_is_unreviewed(conn):
    _insert(conn)
    row = conn.execute("SELECT confidentiality FROM papers").fetchone()
    assert row["confidentiality"] == "unreviewed"


def test_confidentiality_check_rejects_bad_value(conn):
    with pytest.raises(sqlite3.IntegrityError):
        _insert(conn, confidentiality="public")


def test_sha256_unique(conn):
    _insert(conn)
    with pytest.raises(sqlite3.IntegrityError):
        _insert(conn)


def test_connection_can_cross_threads_only_when_asked(tmp_path):
    import threading
    from thesis_agent.store.db import connect

    def use_elsewhere(conn):
        out = []
        t = threading.Thread(target=lambda: out.append(_try(conn)))
        t.start(); t.join()
        return out[0]

    def _try(conn):
        try:
            conn.execute("SELECT 1").fetchone()
            conn.close()
            return "ok"
        except Exception as e:
            return type(e).__name__

    assert use_elsewhere(connect(tmp_path / "a.db")) == "ProgrammingError"
    assert use_elsewhere(connect(tmp_path / "b.db", check_same_thread=False)) == "ok"
