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


def _app_with_rows(tmp_path):
    from fastapi.testclient import TestClient
    from tests.conftest import make_lang_pdf
    from thesis_agent.api import create_app
    from thesis_agent.config import Settings
    from thesis_agent.stages.ingest import scan_folder
    from thesis_agent.store.db import connect

    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c")
    for n in "abc":
        make_lang_pdf(tmp_path / "p" / f"{n}.pdf", ["Method. We solve a linear program with the HiGHS solver " + n * 5])
    conn = connect(settings.db_path)
    scan_folder(tmp_path / "p", conn)
    conn.close()
    return create_app(settings), TestClient, settings


def test_request_connection_works_across_threads(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    app, TestClient, _ = _app_with_rows(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        def hammer(i):
            return [client.get(p).status_code for _ in range(20) for p in ("/api/v1/papers", "/api/v1/jobs")]
        with ThreadPoolExecutor(8) as pool:
            codes = [c for r in pool.map(hammer, range(8)) for c in r]
    assert set(codes) == {200}


def test_get_conn_yields_a_connection_usable_from_another_thread(tmp_path):
    import threading
    from fastapi import Request
    app, _, settings = _app_with_rows(tmp_path)
    def find(routes):
        for r in routes:
            dep = getattr(r, "dependant", None)
            if dep is not None:
                for d in dep.dependencies:
                    if d.call.__name__ == "get_conn":
                        return d.call
            inner = getattr(r, "routes", None) or getattr(getattr(r, "original_router", None), "routes", None)
            if inner and (found := find(inner)):
                return found
    get_conn = find(app.routes)
    assert get_conn is not None
    request = Request({"type": "http", "app": app, "headers": [], "method": "GET", "path": "/"})
    gen = get_conn(request)
    conn = next(gen)
    out = []

    def other():
        try:
            out.append(conn.execute("SELECT count(*) FROM papers").fetchone()[0])
            gen.close()
        except Exception as e:
            out.append(type(e).__name__)
    t = threading.Thread(target=other); t.start(); t.join()
    assert out == [3]
