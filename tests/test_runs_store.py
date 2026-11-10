import json
import shutil
import sqlite3
from pathlib import Path

import pytest

from thesis_agent.core.schema import Claim, Evidence, ExtractionRecord
from thesis_agent.store import runs
from thesis_agent.store.migrations import apply_migrations

MIGS = Path(__file__).parent.parent / "thesis_agent" / "store" / "migrations"


def _paper(conn, n=1):
    conn.execute(
        "INSERT INTO papers (id, sha256, path, filename) VALUES (?, ?, ?, ?)", (n, f"sha{n}", f"/p{n}.pdf", f"p{n}.pdf")
    )
    conn.commit()


def _record():
    return ExtractionRecord(
        fields={
            "zeta": Claim(
                value="A", quote="q1", page=2, verified=True,
                evidence=[Evidence(quote="q1", page=2), Evidence(quote="q0", page=1), Evidence(quote="q9", page=7)],
            ),
            "alpha": None,
            "beta": Claim(
                value="B", quote="qb", page=3, kind="agent-inferred", verified=False,
                evidence=[Evidence(quote="qb", page=3)],
            ),
        },
        limitations=[
            Claim(value="L2", quote="l2", page=5, verified=True, evidence=[Evidence(quote="l2", page=5)]),
            Claim(value="L1", quote="l1", page=4, evidence=[Evidence(quote="l1", page=4)]),
        ],
        sector="same sector",
        stats={"chunks": 3, "dropped": 1},
    )


def test_record_round_trips_through_tables(conn):
    _paper(conn)
    rid = runs.create_run(conn, 1, "prov", "mod", "abcd1234")
    rec = _record()
    runs.finish_run(conn, rid, "done", rec, None)
    back = runs.load_record(conn, rid)
    assert back == rec  # lossless, None fields included
    assert back.fields["alpha"] is None
    assert back.fields["zeta"] == rec.fields["zeta"]
    assert [e.quote for e in back.fields["zeta"].evidence] == ["q1", "q0", "q9"]
    assert back.limitations == rec.limitations
    assert back.sector == "same sector" and back.stats == rec.stats
    row = runs.current_run(conn, 1)
    assert row["id"] == rid and row["finished_at"] and row["prompt_hash"] == "abcd1234"


def test_field_order_preserved_exactly(conn):
    _paper(conn)
    names = ["m", "a", "z", "b", "k"]
    rec = ExtractionRecord(fields={
        "m": None,
        "a": Claim(value="x", quote="q", page=1, evidence=[Evidence(quote="q", page=1)]),
        "z": None,
        "b": Claim(value="y", quote="q2", page=2, evidence=[Evidence(quote="q2", page=2)]),
        "k": None,
    })
    rid = runs.create_run(conn, 1, "p", "m", "h")
    assert list(runs.load_record(conn, rid).fields) == []  # never saved: NULL field_order, no claims
    runs.finish_run(conn, rid, "done", rec, None)
    assert list(runs.load_record(conn, rid).fields) == names
    assert runs.load_record(conn, rid) == rec


def test_save_record_replaces_existing_claims(conn):
    _paper(conn)
    rid = runs.create_run(conn, 1, "p", "m", "h")
    runs.save_record(conn, rid, _record())
    runs.save_record(conn, rid, _record())
    assert conn.execute("SELECT COUNT(*) FROM claims").fetchone()[0] == 4


def test_current_run_is_latest_done(conn):
    _paper(conn)
    a = runs.create_run(conn, 1, "p", "m", "h")
    runs.finish_run(conn, a, "done", _record(), None)
    b = runs.create_run(conn, 1, "p", "m", "h")
    runs.finish_run(conn, b, "done", _record(), None)
    assert runs.current_run(conn, 1)["id"] == b
    assert [r["id"] for r in runs.list_runs(conn, 1)] == [b, a]
    assert runs.current_run(conn, 99) is None


def test_failed_run_never_becomes_current(conn):
    _paper(conn)
    a = runs.create_run(conn, 1, "p", "m", "h")
    runs.finish_run(conn, a, "done", _record(), None)
    b = runs.create_run(conn, 1, "p", "m", "h")
    runs.finish_run(conn, b, "failed", None, "boom")
    c = runs.create_run(conn, 1, "p", "m", "h")  # still running
    assert runs.current_run(conn, 1)["id"] == a
    assert runs.list_runs(conn, 1)[1]["error"] == "boom"
    assert c > b


def test_cascade_delete_removes_claims_and_evidence(conn):
    _paper(conn)
    rid = runs.create_run(conn, 1, "p", "m", "h")
    runs.finish_run(conn, rid, "done", _record(), None)
    cid = conn.execute("SELECT id FROM claims LIMIT 1").fetchone()[0]
    conn.execute("INSERT INTO reviews (claim_id, action, created_at) VALUES (?, 'approve', 'now')", (cid,))
    conn.execute("INSERT INTO chunk_results (run_id, chunk_index, raw_json, chunk_sha) VALUES (?, 0, '{}', 'x')", (rid,))
    conn.commit()
    with conn:
        conn.execute("DELETE FROM runs WHERE id = ?", (rid,))
    for t in ("claims", "evidence", "reviews", "chunk_results"):
        assert conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == 0


def test_status_check_constraint(conn):
    _paper(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO runs (paper_id, provider, model, prompt_hash, status, started_at) "
            "VALUES (1, 'p', 'm', 'h', 'bogus', 'now')"
        )


# ---- import of old records ----

def _old_db(tmp_path):
    only1 = tmp_path / "only1"
    only1.mkdir()
    shutil.copy(MIGS / "001_baseline.sql", only1)
    conn = sqlite3.connect(tmp_path / "old.db")
    conn.row_factory = sqlite3.Row
    apply_migrations(conn, only1)
    for n in (1, 2, 3, 4):
        conn.execute(
            "INSERT INTO papers (id, sha256, path, filename) VALUES (?, ?, ?, ?)", (n, f"s{n}", f"/{n}", f"{n}.pdf")
        )
    old_style = {
        "fields": {
            "b_field": {"value": "VB", "quote": "old quote", "page": 4, "verified": True, "kind": "author-stated"},
            "a_field": None,
            "c_field": {"value": "VC", "quote": "cq", "page": 1, "verified": False, "kind": "agent-inferred"},
        },
        "limitations": [{"value": "LIM", "quote": "lq", "page": 9, "verified": True}],
        "sector": "building/other",
        "stats": {"chunks": 2},
    }
    new_style = _record().model_dump(mode="json")
    ins = (
        "INSERT INTO extractions (paper_id, status, provider, model, prompt_version, created_at, record_json, error) "
        "VALUES (?,?,?,?,?,?,?,?)"
    )
    conn.execute(ins, (1, "done", "prov", "m1", "v1", "2026-01-01T10:00:00", json.dumps(old_style), None))
    conn.execute(ins, (2, "done", "prov", "m2", "1a2b3c4d", "2026-01-02T10:00:00", json.dumps(new_style), None))
    conn.execute(ins, (3, "skipped_long", "prov", "m3", "v3", "2026-01-03T10:00:00", None, "too long"))
    conn.execute(ins, (4, "failed", "prov", "m4", "v2", "2026-01-04T10:00:00", None, "kaput"))
    conn.commit()
    return conn, old_style, new_style


def test_import_copies_existing_extractions_exactly(tmp_path):
    conn, _, new_style = _old_db(tmp_path)
    assert apply_migrations(conn) == ["002_runs_claims", "003_import_records", "004_jobs", "005_panel_settings", "006_plan", "007_dashboards", "008_project_data"]
    rows = {r["paper_id"]: r for r in conn.execute("SELECT * FROM runs")}
    assert len(rows) == 4
    assert (rows[1]["status"], rows[1]["prompt_hash"], rows[1]["model"], rows[1]["provider"]) == ("done", "v1", "m1", "prov")
    assert rows[1]["started_at"] == rows[1]["finished_at"] == "2026-01-01T10:00:00"
    assert rows[1]["sector"] == "building/other" and json.loads(rows[1]["stats_json"]) == {"chunks": 2}
    assert (rows[3]["status"], rows[3]["error"]) == ("skipped_long", "too long")
    assert (rows[4]["status"], rows[4]["error"]) == ("failed", "kaput")
    assert conn.execute("SELECT COUNT(*) FROM claims WHERE run_id IN (?, ?)", (rows[3]["id"], rows[4]["id"])).fetchone()[0] == 0
    assert runs.load_record(conn, rows[2]["id"]) == ExtractionRecord.model_validate(new_style)
    assert runs.current_run(conn, 3) is None
    assert runs.current_run(conn, 2)["id"] == rows[2]["id"]
    assert conn.execute("SELECT COUNT(*) FROM extractions").fetchone()[0] == 4  # old table untouched


def test_import_twice_creates_no_duplicates(tmp_path):
    conn, _, _ = _old_db(tmp_path)
    apply_migrations(conn)
    counts = lambda: [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("runs", "claims", "evidence")]
    before = counts()
    assert apply_migrations(conn) == []
    # even if the schema_version record were lost
    conn.execute("DELETE FROM schema_version WHERE name = '003_import_records'")
    conn.commit()
    assert apply_migrations(conn) == ["003_import_records"]
    assert counts() == before


def test_old_style_claim_without_evidence_imports_one_evidence_row(tmp_path):
    conn, old_style, _ = _old_db(tmp_path)
    apply_migrations(conn)
    rid = conn.execute("SELECT id FROM runs WHERE paper_id = 1").fetchone()[0]
    ev = conn.execute(
        "SELECT e.quote, e.page, e.position FROM evidence e JOIN claims c ON c.id = e.claim_id "
        "WHERE c.run_id = ? AND c.field = 'b_field'", (rid,)
    ).fetchall()
    assert [tuple(r) for r in ev] == [("old quote", 4, 0)]
    rec = runs.load_record(conn, rid)
    assert list(rec.fields) == ["b_field", "a_field", "c_field"]
    assert rec.fields["a_field"] is None
    b = rec.fields["b_field"]
    assert (b.quote, b.page, b.verified) == ("old quote", 4, True)
    assert b.evidence == [Evidence(quote="old quote", page=4)]
    assert rec.limitations[0].value == "LIM" and rec.limitations[0].page == 9


def test_migration_003_does_not_commit_inside_runner(tmp_path):
    conn, _, _ = _old_db(tmp_path)
    d = tmp_path / "mig"
    d.mkdir()
    for name in ("001_baseline.sql", "002_runs_claims.sql", "003_import_records.py"):
        shutil.copy(MIGS / name, d)
    (d / "004_boom.sql").write_text("CREATE TABLE t4 (x); INSERT INTO nonexistent VALUES (1);")
    # 001 recorded in old db? no: old db only has schema_version 001; rest run in a single go
    with pytest.raises(RuntimeError, match="004"):
        apply_migrations(conn, d)
    names = [r[0] for r in conn.execute("SELECT name FROM schema_version ORDER BY name")]
    assert names == ["001_baseline", "002_runs_claims", "003_import_records"]
    assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 4
    assert not conn.in_transaction


def test_003_rolls_back_with_its_own_transaction(tmp_path):
    conn, _, _ = _old_db(tmp_path)
    d = tmp_path / "mig"
    d.mkdir()
    for name in ("001_baseline.sql", "002_runs_claims.sql"):
        shutil.copy(MIGS / name, d)
    # a 003 that imports (via the real module) and then fails must leave nothing behind
    src = (MIGS / "003_import_records.py").read_text()
    (d / "003_import_records.py").write_text(src + "\n_orig = run\n\ndef run(conn):\n    _orig(conn)\n    raise ValueError('late')\n")
    with pytest.raises(RuntimeError, match="late"):
        apply_migrations(conn, d)
    assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM claims").fetchone()[0] == 0
    assert "003_import_records" not in [r[0] for r in conn.execute("SELECT name FROM schema_version")]


# ---- messy old data must never brick the import ----

GOOD = {"value": "ok", "quote": "q", "page": 1, "verified": True}


def _messy(tmp_path, rows):
    """rows: list of (paper_id, record_json str or None)."""
    conn, _, _ = _old_db(tmp_path)
    conn.execute("DELETE FROM extractions")
    for pid, rj in rows:
        conn.execute(
            "INSERT INTO extractions (paper_id, status, provider, model, prompt_version, created_at, record_json) "
            "VALUES (?, 'done', 'prov', 'mm', 'v3', ?, ?)", (pid, f"2026-02-0{pid}", rj),
        )
    conn.commit()
    return conn


@pytest.mark.parametrize("raw,reason", [
    ("{not json", "import:"),
    (json.dumps([1, 2]), "import: record is not an object"),
    (json.dumps("text"), "import: record is not an object"),
    (json.dumps({"fields": [1]}), "import: fields is not an object"),
    (json.dumps({"fields": {}, "limitations": "x"}), "import: limitations is not a list"),
])
def test_unusable_record_becomes_failed_run(tmp_path, raw, reason):
    conn = _messy(tmp_path, [(1, raw)])
    assert "003_import_records" in apply_migrations(conn)
    r = conn.execute("SELECT * FROM runs").fetchall()
    assert len(r) == 1 and r[0]["status"] == "failed" and r[0]["error"].startswith(reason)
    assert (r[0]["provider"], r[0]["model"], r[0]["prompt_hash"], r[0]["started_at"]) == ("prov", "mm", "v3", "2026-02-01")
    assert conn.execute("SELECT COUNT(*) FROM claims").fetchone()[0] == 0
    assert conn.execute("SELECT 1 FROM schema_version WHERE name = '003_import_records'").fetchone()


@pytest.mark.parametrize("bad", [
    "just a string",
    {"value": "v", "page": 1},                       # missing quote
    {"value": None, "quote": "q", "page": 1},        # null value
    {"value": "v", "quote": "q", "page": 0},         # bad page
    {"value": "v", "quote": "q", "page": 1, "evidence": ["nope", 5]},  # evidence not dicts: falls back to quote/page
])
def test_bad_claim_is_skipped_good_one_kept(tmp_path, bad):
    rec = {"fields": {"bad": bad, "good": GOOD}, "limitations": [bad, GOOD]}
    conn = _messy(tmp_path, [(1, json.dumps(rec))])
    apply_migrations(conn)
    r = conn.execute("SELECT * FROM runs").fetchone()
    assert r["status"] == "done"
    loaded = runs.load_record(conn, r["id"])
    assert loaded.fields["good"].value == "ok"
    assert [c.value for c in loaded.limitations].count("ok") == 1
    if isinstance(bad, dict) and bad.get("evidence"):  # salvageable: evidence entries dropped, quote/page used
        assert loaded.fields["bad"].evidence == [Evidence(quote="q", page=1)]
    else:
        assert loaded.fields["bad"] is None  # name kept in field_order, no claim


def test_bad_row_followed_by_good_row(tmp_path):
    good = json.dumps({"fields": {"f": GOOD}})
    conn = _messy(tmp_path, [(1, "{broken"), (2, good)])
    assert "003_import_records" in apply_migrations(conn)
    by_paper = {r["paper_id"]: r for r in conn.execute("SELECT * FROM runs")}
    assert by_paper[1]["status"] == "failed" and by_paper[2]["status"] == "done"
    assert runs.load_record(conn, by_paper[2]["id"]).fields["f"].value == "ok"


def test_done_row_with_null_record_imports_as_done_without_claims(tmp_path):
    conn = _messy(tmp_path, [(1, None)])
    apply_migrations(conn)
    r = conn.execute("SELECT * FROM runs").fetchone()
    assert r["status"] == "done" and conn.execute("SELECT COUNT(*) FROM claims").fetchone()[0] == 0


def test_connect_survives_messy_database(tmp_path):
    from thesis_agent.store.db import connect
    conn = _messy(tmp_path, [(1, "{broken"), (2, json.dumps([]))])
    conn.close()
    c = connect(tmp_path / "old.db")
    assert c.execute("SELECT COUNT(*) FROM runs WHERE status = 'failed'").fetchone()[0] == 2
    c.close()
