"""Copy every row of the old `extractions` table into runs/claims/evidence.

Runs inside the migration runner's open transaction: never commit, roll back
the transaction or call executescript here (SAVEPOINTs are fine). Self-contained
on purpose (a frozen snapshot of the record format of its day), plain dict
handling, no imports from the app. Messy old data never raises: a row that cannot
be imported becomes a 'failed' run with error "import: <reason>"; inside a good
row a bad claim or evidence entry is skipped. A 'done' row with NULL record_json
imports as a done run without claims.
"""
import json


def _is_page(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 1


def _evidence_list(claim):
    good = []
    for ev in claim.get("evidence") or []:
        if isinstance(ev, dict) and isinstance(ev.get("quote"), str) and _is_page(ev.get("page")):
            good.append(ev)
    if not good and isinstance(claim.get("quote"), str) and _is_page(claim.get("page")):
        good = [{"quote": claim["quote"], "page": claim["page"]}]  # old style: single quote/page
    return good


def _insert_claim(conn, run_id, field, claim, position):
    """Insert one claim; return False (inserting nothing) when it is unusable."""
    if not isinstance(claim, dict) or not isinstance(claim.get("value"), str):
        return False
    evidence = _evidence_list(claim)
    if not evidence:
        return False
    cur = conn.execute(
        "INSERT INTO claims (run_id, field, kind, value, position, verified) VALUES (?,?,?,?,?,?)",
        (run_id, field, claim.get("kind") or "author-stated", claim["value"], position,
         1 if claim.get("verified") else 0),
    )
    for i, ev in enumerate(evidence):
        conn.execute(
            "INSERT INTO evidence (claim_id, quote, page, position) VALUES (?,?,?,?)",
            (cur.lastrowid, ev["quote"], ev["page"], i),
        )
    return True


def _import_row(conn, paper_id, status, provider, model, version, created, record_json, error):
    record = None
    if record_json:
        record = json.loads(record_json)
        if not isinstance(record, dict):
            raise ValueError("record is not an object")
    fields = record.get("fields") if record else None
    if fields is not None and not isinstance(fields, dict):
        raise ValueError("fields is not an object")
    limitations = record.get("limitations") if record else None
    if limitations is not None and not isinstance(limitations, list):
        raise ValueError("limitations is not a list")
    sector = record.get("sector") if record else None
    stats = record.get("stats") if record else None
    cur = conn.execute(
        "INSERT INTO runs (paper_id, provider, model, prompt_hash, status, error, sector, stats_json, "
        "field_order, started_at, finished_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            paper_id, provider, model, version, status, error,
            sector if isinstance(sector, str) else None,
            json.dumps(stats if isinstance(stats, dict) else {}) if record else None,
            json.dumps(list(fields)) if record and fields is not None else None,
            created, created,
        ),
    )
    if not record:
        return
    pos = 0
    for field, claim in (fields or {}).items():
        if _insert_claim(conn, cur.lastrowid, field, claim, pos):
            pos += 1
    pos = 0
    for claim in limitations or []:
        if _insert_claim(conn, cur.lastrowid, "limitation", claim, pos):
            pos += 1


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
        conn.execute("SAVEPOINT imp_row")
        try:
            _import_row(conn, paper_id, status, provider, model, version, created, record_json, error)
        except Exception as exc:
            conn.execute("ROLLBACK TO imp_row")
            reason = str(exc).replace("\n", " ")[:120] or type(exc).__name__
            conn.execute(
                "INSERT INTO runs (paper_id, provider, model, prompt_hash, status, error, started_at, finished_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (paper_id, provider, model, version, "failed", f"import: {reason}", created, created),
            )
        conn.execute("RELEASE imp_row")
