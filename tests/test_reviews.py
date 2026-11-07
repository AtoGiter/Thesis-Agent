import pytest

from thesis_agent.core.schema import Claim, Evidence, ExtractionRecord
from thesis_agent.store import runs
from thesis_agent.store.reviews import (ReviewError, add_own_note, add_review, effective_value, latest_note,
                                        latest_review, review_state)


def _claim(value="HiGHS"):
    return Claim(value=value, quote="q", page=1, verified=True, evidence=[Evidence(quote="q", page=1)])


def _run(conn, record=None, status="done"):
    conn.execute("INSERT OR IGNORE INTO papers (id, sha256, path, filename) VALUES (1, 's', '/p.pdf', 'p.pdf')")
    conn.commit()
    rid = runs.create_run(conn, 1, "ollama", "m", "h")
    record = record or ExtractionRecord(fields={"solver": _claim(), "gap": None},
                                        limitations=[_claim("ignores losses")], stats={"verified": 2})
    runs.finish_run(conn, rid, status, record, None)
    return rid


def _solver_id(conn, rid):
    return conn.execute("SELECT id FROM claims WHERE run_id = ? AND field = 'solver'", (rid,)).fetchone()[0]


def test_edit_keeps_model_value_and_shows_edited_value(conn):
    rid = _run(conn)
    cid = _solver_id(conn, rid)
    add_review(conn, cid, "edit", edited_value="  Gurobi  ")
    assert effective_value(conn, cid) == "Gurobi"
    assert conn.execute("SELECT value FROM claims WHERE id = ?", (cid,)).fetchone()[0] == "HiGHS"
    assert runs.load_record(conn, rid).fields["solver"].value == "HiGHS"
    assert review_state(conn, cid) == "edited"
    assert latest_review(conn, cid)["edited_value"] == "Gurobi"


def test_approve_marks_reviewed_and_keeps_value(conn):
    cid = _solver_id(conn, _run(conn))
    assert review_state(conn, cid) == "none" and latest_review(conn, cid) is None
    add_review(conn, cid, "approve")
    assert review_state(conn, cid) == "approved" and effective_value(conn, cid) == "HiGHS"
    add_review(conn, cid, "note", note="check page 3")
    assert review_state(conn, cid) == "approved" and latest_note(conn, cid) == "check page 3"
    assert effective_value(conn, cid) == "HiGHS"


def test_edit_after_approve_is_edited_and_approve_after_edit_is_approved_with_edited_value(conn):
    cid = _solver_id(conn, _run(conn))
    add_review(conn, cid, "approve")
    add_review(conn, cid, "edit", edited_value="Gurobi")
    assert review_state(conn, cid) == "edited"
    add_review(conn, cid, "approve")
    assert review_state(conn, cid) == "approved"
    assert effective_value(conn, cid) == "Gurobi"  # the approve keeps the edited text
    add_review(conn, cid, "edit", edited_value="CPLEX")
    assert effective_value(conn, cid) == "CPLEX"


def test_own_note_has_no_evidence_and_is_not_counted_verified(conn):
    rid = _run(conn)
    nid = add_own_note(conn, rid, "gap", "  My own remark  ")
    row = conn.execute("SELECT * FROM claims WHERE id = ?", (nid,)).fetchone()
    assert row["supporting_note"] == "My own remark" and row["value"] == "My own remark"
    assert row["verified"] == 0 and row["kind"] == "author-stated"
    assert conn.execute("SELECT COUNT(*) FROM evidence WHERE claim_id = ?", (nid,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM claims WHERE run_id = ? AND verified = 1 AND supporting_note IS NULL",
                        (rid,)).fetchone()[0] == 2


def test_load_record_skips_own_note_claims_and_stats_stay_model_only(conn):
    rid = _run(conn)
    before = runs.load_record(conn, rid)
    add_own_note(conn, rid, "gap", "mine")
    after = runs.load_record(conn, rid)
    assert after == before and after.fields["gap"] is None and after.stats == {"verified": 2}


def test_claim_without_evidence_does_not_crash_load_record(conn):
    rid = _run(conn)
    conn.execute("INSERT INTO claims (run_id, field, value, position) VALUES (?, 'bare', 'v', 9)", (rid,))
    conn.commit()
    c = runs.load_record(conn, rid).fields["bare"]
    assert c.value == "v" and c.evidence == []


def test_new_run_starts_without_reviews_and_old_run_keeps_them(conn):
    old = _run(conn)
    cid = _solver_id(conn, old)
    add_review(conn, cid, "edit", edited_value="Gurobi")
    new = _run(conn)
    new_cid = _solver_id(conn, new)
    assert new_cid != cid and review_state(conn, new_cid) == "none"
    assert effective_value(conn, new_cid) == "HiGHS"
    assert review_state(conn, cid) == "edited" and effective_value(conn, cid) == "Gurobi"
    assert runs.current_run(conn, 1)["id"] == new


def test_edit_requires_non_empty_value_and_max_4000(conn):
    cid = _solver_id(conn, _run(conn))
    for bad in (None, "", "   "):
        with pytest.raises(ReviewError, match="edited answer"):
            add_review(conn, cid, "edit", edited_value=bad)
    with pytest.raises(ReviewError, match="note"):
        add_review(conn, cid, "note", note=" ")
    add_review(conn, cid, "edit", edited_value="x" * 4000)
    with pytest.raises(ReviewError, match="4000"):
        add_review(conn, cid, "edit", edited_value="x" * 4001)
    assert conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 1


def test_unknown_claim_and_invalid_action_raise_plain_errors(conn):
    cid = _solver_id(conn, _run(conn))
    with pytest.raises(ReviewError, match="Claim 999 not found"):
        add_review(conn, 999, "approve")
    with pytest.raises(ReviewError, match="Unknown action"):
        add_review(conn, cid, "delete")


def test_add_own_note_refused_when_model_claim_exists(conn):
    rid = _run(conn)
    with pytest.raises(ReviewError, match="use Add note on it instead"):
        add_own_note(conn, rid, "solver", "mine")
    add_own_note(conn, rid, "gap", "one")
    with pytest.raises(ReviewError, match="already has your own note"):
        add_own_note(conn, rid, "gap", "two")
    with pytest.raises(ReviewError, match="empty"):
        add_own_note(conn, rid, "other", " ")


def test_add_own_note_refused_for_a_not_done_run(conn):
    rid = _run(conn, status="failed")
    with pytest.raises(ReviewError, match="no finished results"):
        add_own_note(conn, rid, "gap", "mine")
    with pytest.raises(ReviewError, match="Run 99 not found"):
        add_own_note(conn, 99, "gap", "mine")


def test_save_record_on_a_reviewed_run_deletes_its_reviews_documented(conn):
    rid = _run(conn)
    cid = _solver_id(conn, rid)
    add_review(conn, cid, "approve")
    runs.save_record(conn, rid, ExtractionRecord(fields={"solver": _claim()}))
    assert conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 0  # documented warning, not a feature


def test_own_note_can_be_edited_and_effective_text_is_the_edit(conn):
    rid = _run(conn)
    nid = add_own_note(conn, rid, "gap", "first")
    add_review(conn, nid, "edit", edited_value="  second ")
    assert effective_value(conn, nid) == "second"
    assert conn.execute("SELECT value FROM claims WHERE id = ?", (nid,)).fetchone()[0] == "first"
    assert review_state(conn, nid) == "edited"


def test_own_note_refuses_approve_and_note_actions(conn):
    rid = _run(conn)
    nid = add_own_note(conn, rid, "gap", "first")
    for action, kw in (("approve", {}), ("note", {"note": "x"})):
        with pytest.raises(ReviewError, match="Your own note can only be edited."):
            add_review(conn, nid, action, **kw)
    assert conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 0
