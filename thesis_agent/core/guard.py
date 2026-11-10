"""Confidentiality rules: default deny.

Only papers labelled "unclassified" (owner has reviewed them and cleared them) may
leave this machine. "unreviewed" (the default) and "confidential" are both blocked.

RULE: every future function that sends paper text to an API MUST call
assert_sendable(conn, paper_id) first.
"""
import sqlite3
from typing import Literal, get_args

Confidentiality = Literal["unreviewed", "confidential", "unclassified"]
_LABELS = get_args(Confidentiality)


class ConfidentialPaperError(Exception):
    """Raised when a paper that is not cleared would be sent to an API."""


def _state(conn: sqlite3.Connection, paper_id: int) -> str:
    row = conn.execute("SELECT confidentiality FROM papers WHERE id = ?", (paper_id,)).fetchone()
    if row is None:
        raise KeyError(paper_id)
    return row["confidentiality"]


def set_confidentiality(conn: sqlite3.Connection, paper_id: int, label: Confidentiality) -> None:
    if label not in _LABELS:
        raise ValueError(f"Unknown confidentiality label: {label!r}")
    _state(conn, paper_id)
    conn.execute("UPDATE papers SET confidentiality = ? WHERE id = ?", (label, paper_id))
    conn.commit()


def set_confidentiality_many(
    conn: sqlite3.Connection, paper_ids: list[int], label: Confidentiality
) -> int:
    """All-or-nothing: if any id is unknown, KeyError and nothing changes. Returns rows updated."""
    if label not in _LABELS:
        raise ValueError(f"Unknown confidentiality label: {label!r}")
    ids = sorted(set(paper_ids))
    if not ids:
        raise ValueError("No papers selected.")
    marks = ",".join("?" * len(ids))
    found = {r["id"] for r in conn.execute(f"SELECT id FROM papers WHERE id IN ({marks})", ids)}
    missing = [i for i in ids if i not in found]
    if missing:
        raise KeyError(missing[0])
    conn.execute(f"UPDATE papers SET confidentiality = ? WHERE id IN ({marks})", [label, *ids])
    conn.commit()
    return len(ids)


def assert_sendable(conn: sqlite3.Connection, paper_id: int) -> None:
    state = _state(conn, paper_id)
    if state != "unclassified":
        raise ConfidentialPaperError(
            f"Paper {paper_id} is '{state}' and must not be sent to an API."
        )


def sendable_ids(conn: sqlite3.Connection) -> list[int]:
    rows = conn.execute("SELECT id FROM papers WHERE confidentiality = 'unclassified' ORDER BY id")
    return [r["id"] for r in rows]
