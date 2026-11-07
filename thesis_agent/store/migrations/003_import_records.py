"""Copy every row of the old `extractions` table into runs/claims/evidence.

Runs inside the migration runner's open transaction: never commit, roll back
or call executescript here. Self-contained on purpose (a frozen snapshot of the
record format of its day), plain dict handling, no imports from the app.
"""
import json


def _insert_claim(conn, run_id, field, claim, position):
    cur = conn.execute(
        "INSERT INTO claims (run_id, field, kind, value, position, verified) VALUES (?,?,?,?,?,?)",
        (
            run_id,
            field,
            claim.get("kind") or "author-stated",
            claim["value"],
            position,
            1 if claim.get("verified") else 0,
        ),
    )
    evidence = claim.get("evidence") or []
    if not evidence:  # old style: one quote/page on the claim itself
        evidence = [{"quote": claim["quote"], "page": claim["page"]}]
    for i, ev in enumerate(evidence):
        conn.execute(
            "INSERT INTO evidence (claim_id, quote, page, position) VALUES (?,?,?,?)",
            (cur.lastrowid, ev["quote"], ev["page"], i),
        )


def run(conn):
    rows = conn.execute(
        "SELECT paper_id, status, provider, model, prompt_version, created_at, record_json, error "
        "FROM extractions ORDER BY paper_id"
    ).fetchall()
    for r in rows:
        paper_id, status, provider, model, version, created, record_json, error = tuple(r)
        if conn.execute(
            "SELECT 1 FROM runs WHERE paper_id = ? AND started_at = ? AND model = ?", (paper_id, created, model)
        ).fetchone():
            continue
        record = json.loads(record_json) if record_json else None
        cur = conn.execute(
            "INSERT INTO runs (paper_id, provider, model, prompt_hash, status, error, sector, stats_json, "
            "started_at, finished_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                paper_id, provider, model, version, status, error,
                record.get("sector") if record else None,
                json.dumps(record.get("stats") or {}) if record else None,
                created, created,
            ),
        )
        if not record:
            continue
        pos = 0
        for field, claim in (record.get("fields") or {}).items():
            if claim is None:
                continue
            _insert_claim(conn, cur.lastrowid, field, claim, pos)
            pos += 1
        for pos, claim in enumerate(record.get("limitations") or []):
            _insert_claim(conn, cur.lastrowid, "limitation", claim, pos)
