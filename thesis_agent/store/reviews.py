"""Human reviews of claims: approve, edit, note, and the author's own notes.

Rule: a review never changes the model's claim row. Reviews are separate rows that point at the claim;
the page shows the effective value and keeps the model's value one click away. Like runs.py, each write
is one `with conn:` block and none calls commit().
"""
import sqlite3
from datetime import datetime, timezone
from typing import Literal

ACTIONS = ("approve", "edit", "note")
MAX_LEN = 4000
ReviewState = Literal["none", "approved", "edited"]


class ReviewError(ValueError):
    """A review that cannot be saved; the message is plain English and safe to show."""


class FieldHasAnswer(ReviewError):
    """An own note was asked for a field the model already answered (the routes map it to 409)."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _text(value: str | None, what: str) -> str:
    text = (value or "").strip()
    if not text:
        raise ReviewError(f"Write the {what} first; it is empty.")
    if len(text) > MAX_LEN:
        raise ReviewError(f"The {what} is too long ({len(text)} characters); the limit is {MAX_LEN}.")
    return text


def _claim(conn: sqlite3.Connection, claim_id: int) -> sqlite3.Row:
    conn.row_factory = conn.row_factory or sqlite3.Row
    row = conn.execute("SELECT * FROM claims WHERE id = ?", (claim_id,)).fetchone()
    if row is None:
        raise ReviewError(f"Claim {claim_id} not found.")
    return row


def add_review(conn: sqlite3.Connection, claim_id: int, action: str, edited_value: str | None = None,
               note: str | None = None) -> int:
    if action not in ACTIONS:
        raise ReviewError(f'Unknown action "{action}". Use approve, edit or note.')
    claim = _claim(conn, claim_id)
    if claim["supporting_note"] is not None and action != "edit":
        raise ReviewError("Your own note can only be edited.")
    edited = _text(edited_value, "edited answer") if action == "edit" else None
    text = _text(note, "note") if action == "note" else None
    with conn:
        cur = conn.execute(
            "INSERT INTO reviews (claim_id, action, edited_value, note, created_at) VALUES (?,?,?,?,?)",
            (claim_id, action, edited, text, _now()),
        )
    return cur.lastrowid


def latest_review(conn: sqlite3.Connection, claim_id: int) -> sqlite3.Row | None:
    conn.row_factory = conn.row_factory or sqlite3.Row
    return conn.execute("SELECT * FROM reviews WHERE claim_id = ? ORDER BY id DESC LIMIT 1", (claim_id,)).fetchone()


def effective_value(conn: sqlite3.Connection, claim_id: int) -> str:
    """The latest edit if there is one, else the model's value. Approve and note never change the value."""
    claim = _claim(conn, claim_id)
    row = conn.execute(
        "SELECT edited_value FROM reviews WHERE claim_id = ? AND action = 'edit' ORDER BY id DESC LIMIT 1",
        (claim_id,)).fetchone()
    return row[0] if row else claim["value"]


def review_state(conn: sqlite3.Connection, claim_id: int) -> ReviewState:
    """The latest edit or approve decides the label: an edit after an approve is 'edited'; an approve after an
    edit is 'approved'. The value is separate: it stays the edited text in both cases (see effective_value).
    Notes do not change the state."""
    row = conn.execute(
        "SELECT action FROM reviews WHERE claim_id = ? AND action IN ('edit','approve') ORDER BY id DESC LIMIT 1",
        (claim_id,)).fetchone()
    return "none" if row is None else ("edited" if row[0] == "edit" else "approved")


def latest_note(conn: sqlite3.Connection, claim_id: int) -> str | None:
    row = conn.execute(
        "SELECT note FROM reviews WHERE claim_id = ? AND action = 'note' ORDER BY id DESC LIMIT 1",
        (claim_id,)).fetchone()
    return row[0] if row else None


def review_overview(conn: sqlite3.Connection, run_id: int) -> dict[int, tuple[ReviewState, str | None, str | None]]:
    """For every reviewed claim of a run, with ONE query: {claim_id: (state, latest edited value or None,
    latest note or None)}. Same rules as review_state / effective_value / latest_note, which stay the
    per-claim versions; a claim without reviews is absent."""
    out: dict[int, list] = {}
    for cid, action, edited, note in conn.execute(
        "SELECT r.claim_id, r.action, r.edited_value, r.note FROM reviews r JOIN claims c ON c.id = r.claim_id "
        "WHERE c.run_id = ? ORDER BY r.id", (run_id,)
    ):
        cur = out.setdefault(cid, ["none", None, None])
        if action == "edit":
            cur[0], cur[1] = "edited", edited
        elif action == "approve":
            cur[0] = "approved"
        elif action == "note":
            cur[2] = note
    return {cid: (v[0], v[1], v[2]) for cid, v in out.items()}


def add_own_note(conn: sqlite3.Connection, run_id: int, field: str, text: str) -> int:
    """The author's own note for a field the model did not answer: a claim with supporting_note set, no
    evidence, verified 0. runs.load_record skips these so the model's record and its stats stay model-only."""
    run = conn.execute("SELECT status FROM runs WHERE id = ?", (run_id,)).fetchone()
    if run is None:
        raise ReviewError(f"Run {run_id} not found.")
    if run[0] != "done":
        raise ReviewError("This run has no finished results, so a note cannot be added to it.")
    note = _text(text, "note")
    if field == "limitation":
        raise ReviewError("Limitations cannot have an own note; add a note on a limitation instead.")
    if conn.execute("SELECT 1 FROM claims WHERE run_id = ? AND field = ? AND supporting_note IS NULL",
                    (run_id, field)).fetchone():
        raise FieldHasAnswer("This field already has an answer; use Add note on it instead.")
    if conn.execute("SELECT 1 FROM claims WHERE run_id = ? AND field = ? AND supporting_note IS NOT NULL",
                    (run_id, field)).fetchone():
        raise ReviewError("This field already has your own note.")
    with conn:
        cur = conn.execute(
            "INSERT INTO claims (run_id, field, kind, value, position, verified, supporting_note) "
            "VALUES (?, ?, 'author-stated', ?, 0, 0, ?)", (run_id, field, note, note))
    return cur.lastrowid


def claim_ids(conn: sqlite3.Connection, run_id: int) -> tuple[dict[str, int], list[int]]:
    """Ids of the run's model claims: {field: id} and the limitation ids in load_record order."""
    fields: dict[str, int] = {}
    lims: list[int] = []
    for r in conn.execute("SELECT id, field FROM claims WHERE run_id = ? AND supporting_note IS NULL "
                          "ORDER BY position, id", (run_id,)):
        if r[1] == "limitation":
            lims.append(r[0])
        else:
            fields[r[1]] = r[0]
    return fields, lims


def own_notes(conn: sqlite3.Connection, run_id: int) -> dict[str, tuple[int, str]]:
    return {r[1]: (r[0], r[2]) for r in conn.execute(
        "SELECT id, field, supporting_note FROM claims WHERE run_id = ? AND supporting_note IS NOT NULL "
        "ORDER BY id", (run_id,))}
