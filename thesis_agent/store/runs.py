"""Extraction runs and their normalised claims/evidence.

None of these functions call commit(): each write uses one `with conn:` block,
which commits when it exits cleanly and rolls back on error, so every call is
atomic on its own.
"""
import json
import sqlite3
from datetime import datetime, timezone

from thesis_agent.core.schema import Claim, Evidence, ExtractionRecord


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def create_run(conn: sqlite3.Connection, paper_id: int, provider: str, model: str, prompt_hash: str) -> int:
    with conn:
        cur = conn.execute(
            "INSERT INTO runs (paper_id, provider, model, prompt_hash, status, started_at) "
            "VALUES (?, ?, ?, ?, 'running', ?)",
            (paper_id, provider, model, prompt_hash, _now()),
        )
    return cur.lastrowid


def _insert_claim(conn, run_id: int, field: str, claim: Claim, position: int) -> None:
    cur = conn.execute(
        "INSERT INTO claims (run_id, field, kind, value, position, verified) VALUES (?,?,?,?,?,?)",
        (run_id, field, claim.kind, claim.value, position, 1 if claim.verified else 0),
    )
    evidence = claim.evidence or [Evidence(quote=claim.quote, page=claim.page)]
    for i, ev in enumerate(evidence):
        conn.execute(
            "INSERT INTO evidence (claim_id, quote, page, position) VALUES (?,?,?,?)",
            (cur.lastrowid, ev.quote, ev.page, i),
        )


def _save(conn, run_id: int, record: ExtractionRecord) -> None:
    conn.execute("DELETE FROM claims WHERE run_id = ?", (run_id,))
    conn.execute("UPDATE runs SET field_order = ? WHERE id = ?", (json.dumps(list(record.fields)), run_id))
    pos = 0
    for field, claim in record.fields.items():
        if claim is None:
            continue
        _insert_claim(conn, run_id, field, claim, pos)
        pos += 1
    for i, claim in enumerate(record.limitations):
        _insert_claim(conn, run_id, "limitation", claim, i)


def save_record(conn: sqlite3.Connection, run_id: int, record: ExtractionRecord) -> None:
    """Replace the run's claims with `record`.

    Warning: this deletes the old claims and, by cascade, their reviews. A claim
    with `evidence=[]` is stored with one evidence row built from its quote/page,
    so it loads back with that single evidence entry.
    """
    with conn:
        _save(conn, run_id, record)


def finish_run(
    conn: sqlite3.Connection, run_id: int, status: str, record: ExtractionRecord | None, error: str | None
) -> None:
    with conn:
        conn.execute(
            "UPDATE runs SET finished_at = ?, status = ?, error = ?, sector = ?, stats_json = ? WHERE id = ?",
            (
                _now(), status, error,
                record.sector if record else None,
                json.dumps(record.stats) if record else None,
                run_id,
            ),
        )
        if record is not None:
            _save(conn, run_id, record)


def _claim(row: sqlite3.Row, evidence: list[Evidence]) -> Claim:
    first = evidence[0] if evidence else Evidence(quote="", page=1)
    return Claim(
        value=row["value"], quote=first.quote, page=first.page,
        verified=bool(row["verified"]), kind=row["kind"], evidence=evidence,
    )


def load_record(conn: sqlite3.Connection, run_id: int) -> ExtractionRecord:
    conn.row_factory = conn.row_factory or sqlite3.Row
    run = conn.execute("SELECT sector, stats_json, field_order FROM runs WHERE id = ?", (run_id,)).fetchone()
    if run is None:
        raise KeyError(f"no run {run_id}")
    evidence: dict[int, list[Evidence]] = {}
    for e in conn.execute(
        "SELECT e.claim_id, e.quote, e.page FROM evidence e JOIN claims c ON c.id = e.claim_id "
        "WHERE c.run_id = ? ORDER BY e.claim_id, e.position, e.id", (run_id,)
    ):
        evidence.setdefault(e[0], []).append(Evidence(quote=e[1], page=e[2]))
    found: dict[str, Claim] = {}
    limitations: list[Claim] = []
    for row in conn.execute(
        "SELECT * FROM claims WHERE run_id = ? AND supporting_note IS NULL ORDER BY position, id", (run_id,)
    ):  # own notes (supporting_note set) are the author's, not the model's: see store/reviews.py
        claim = _claim(row, evidence.get(row["id"], []))
        if row["field"] == "limitation":
            limitations.append(claim)
        else:
            found[row["field"]] = claim
    order = json.loads(run["field_order"]) if run["field_order"] else list(found)
    fields: dict[str, Claim | None] = {name: found.get(name) for name in order}
    for name, claim in found.items():  # defensive: a claim not named in field_order
        fields.setdefault(name, claim)
    return ExtractionRecord(
        fields=fields, limitations=limitations, sector=run["sector"],
        stats=json.loads(run["stats_json"]) if run["stats_json"] else {},
    )


def current_run(conn: sqlite3.Connection, paper_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM runs WHERE paper_id = ? AND status = 'done' ORDER BY id DESC LIMIT 1", (paper_id,)
    ).fetchone()


def list_runs(conn: sqlite3.Connection, paper_id: int) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM runs WHERE paper_id = ? ORDER BY id DESC", (paper_id,)).fetchall()


def save_chunk(conn: sqlite3.Connection, run_id: int, index: int, raw_json: str, chunk_sha: str) -> None:
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO chunk_results (run_id, chunk_index, raw_json, chunk_sha) VALUES (?,?,?,?)",
            (run_id, index, raw_json, chunk_sha),
        )


def load_chunks(conn: sqlite3.Connection, run_id: int) -> dict[int, tuple[str, str]]:
    return {
        r[0]: (r[1], r[2])
        for r in conn.execute("SELECT chunk_index, raw_json, chunk_sha FROM chunk_results WHERE run_id = ?", (run_id,))
    }


def find_resumable(conn: sqlite3.Connection, paper_id: int, model: str, prompt_hash: str) -> sqlite3.Row | None:
    """The latest 'interrupted' run of this paper with the same model and prompt hash that is newer than the
    paper's latest 'done' run (an older one would finish without becoming current). A newer 'failed' run does
    not block it."""
    return conn.execute(
        "SELECT * FROM runs WHERE paper_id = ? AND status = 'interrupted' AND model = ? AND prompt_hash = ? "
        "AND id > COALESCE((SELECT MAX(id) FROM runs WHERE paper_id = ? AND status = 'done'), 0) "
        "ORDER BY id DESC LIMIT 1",
        (paper_id, model, prompt_hash, paper_id),
    ).fetchone()


def reopen_run(conn: sqlite3.Connection, run_id: int) -> None:
    with conn:
        conn.execute("UPDATE runs SET status = 'running', error = NULL, finished_at = NULL WHERE id = ?", (run_id,))


def current_done_hashes(conn: sqlite3.Connection) -> dict[int, str]:
    """paper_id -> prompt_hash of its current (newest done) run, in one query. Papers without a done run are absent."""
    rows = conn.execute(
        "SELECT paper_id, prompt_hash FROM runs WHERE id IN "
        "(SELECT MAX(id) FROM runs WHERE status = 'done' GROUP BY paper_id)"
    ).fetchall()
    return {r["paper_id"]: r["prompt_hash"] for r in rows}
