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
