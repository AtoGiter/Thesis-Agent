"""build_extraction_view: one query per kind of data for the whole run, and the same output as asking per claim."""
from tests.conftest import make_lang_pdf
from thesis_agent.core.schema import Claim, Evidence, ExtractionRecord
from thesis_agent.fields import FieldSpec
from thesis_agent.stages.ingest import scan_folder
from thesis_agent.stages.views import build_extraction_view
from thesis_agent.store.reviews import (FieldHasAnswer, ReviewError, add_own_note, add_review, claim_ids,
                                        effective_value, latest_note, own_notes, review_state)
from thesis_agent.store.runs import create_run, finish_run, load_record, save_record

N_FIELDS, N_LIMS = 16, 8


def _claim(value):
    return Claim(value=value, quote="q " + value, page=1, verified=True, evidence=[Evidence(quote="q " + value, page=1)])


def _big_run(conn, tmp_path):
    make_lang_pdf(tmp_path / "p" / "a.pdf", ["Some text on the page, long enough to be read as English text here."])
    scan_folder(tmp_path / "p", conn)
    specs = [FieldSpec(name=f"f{i}", label=f"F{i}", group="g", question="?") for i in range(N_FIELDS)]
    record = ExtractionRecord(
        fields={s.name: (_claim("v" + s.name) if i < N_FIELDS - 2 else None) for i, s in enumerate(specs)},
        limitations=[_claim(f"lim{i}") for i in range(N_LIMS)], sector="energy", stats={"verified": 20})
    run = create_run(conn, 1, "fake", "m", "hash")
    save_record(conn, run, record)
    finish_run(conn, run, "done", record, None)
    fids, lids = claim_ids(conn, run)
    for i, cid in enumerate([*fids.values(), *lids]):
        if i % 2 == 0:
            add_review(conn, cid, "approve")
        if i % 3 == 0:
            add_review(conn, cid, "edit", edited_value=f"edited {i}")
        if i % 4 == 0:
            add_review(conn, cid, "note", note=f"note {i}")
        if i % 6 == 0:
            add_review(conn, cid, "approve")  # an approve after an edit: state approved, value stays edited
    add_own_note(conn, run, "f15", "my own words")
    own_id = own_notes(conn, run)["f15"][0]
    add_review(conn, own_id, "edit", edited_value="my own words, edited")
    return run, specs


def _old_view(conn, run, specs):
    """The view the way it was computed before (several queries per claim), as a reference."""
    record = load_record(conn, run)
    fids, lids = claim_ids(conn, run)
    notes = own_notes(conn, run)
    out = []
    for s in specs:
        claim = record.fields.get(s.name)
        cid = fids.get(s.name) if claim else None
        out.append({
            "name": s.name, "value": effective_value(conn, cid) if cid else None,
            "claim_id": cid, "review": review_state(conn, cid) if cid else "none",
            "note": latest_note(conn, cid) if cid else None,
            "own_note": effective_value(conn, notes[s.name][0]) if not claim and s.name in notes else None,
        })
    lims = [{"claim_id": cid, "value": effective_value(conn, cid), "review": review_state(conn, cid),
             "note": latest_note(conn, cid)} for cid in lids]
    return out, lims


def test_extraction_view_uses_a_small_constant_number_of_statements_and_matches_per_claim_answers(conn, tmp_path):
    run, specs = _big_run(conn, tmp_path)
    statements = []
    conn.set_trace_callback(statements.append)
    view = build_extraction_view(conn, 1, run, specs, "hash")
    conn.set_trace_callback(None)
    assert len(statements) <= 12, statements
    old_fields, old_lims = _old_view(conn, run, specs)
    keys = ("name", "value", "claim_id", "review", "note", "own_note")
    assert [{k: f[k] for k in keys} for f in view["fields"]] == old_fields
    assert [{k: lim[k] for k in ("claim_id", "value", "review", "note")} for lim in view["limitations"]] == old_lims
    assert any(f["review"] == "approved" for f in view["fields"]) and any(f["review"] == "edited" for f in view["fields"])
    assert next(f for f in view["fields"] if f["name"] == "f15")["own_note"] == "my own words, edited"


def test_field_has_answer_is_a_review_error_with_the_same_message(conn, tmp_path):
    run, _ = _big_run(conn, tmp_path)
    try:
        add_own_note(conn, run, "f0", "x")
    except FieldHasAnswer as e:
        assert isinstance(e, ReviewError) and str(e) == "This field already has an answer; use Add note on it instead."
    else:
        raise AssertionError("expected FieldHasAnswer")
    try:
        add_own_note(conn, run, "f15", "again")
    except ReviewError as e:
        assert not isinstance(e, FieldHasAnswer)


def test_edit_identical_to_the_model_value_is_accepted_and_state_is_edited(conn, tmp_path):
    run, _ = _big_run(conn, tmp_path)
    cid = claim_ids(conn, run)[0]["f1"]
    add_review(conn, cid, "edit", edited_value="vf1")
    assert review_state(conn, cid) == "edited" and effective_value(conn, cid) == "vf1"


def test_patch_leaves_the_claim_row_byte_identical(conn, tmp_path):
    run, _ = _big_run(conn, tmp_path)
    cid = claim_ids(conn, run)[0]["f1"]
    before = tuple(conn.execute("SELECT * FROM claims WHERE id = ?", (cid,)).fetchone())
    ev_before = [tuple(r) for r in conn.execute("SELECT * FROM evidence WHERE claim_id = ?", (cid,))]
    for action, kw in (("approve", {}), ("edit", {"edited_value": "Z"}), ("note", {"note": "n"})):
        add_review(conn, cid, action, **kw)
    assert tuple(conn.execute("SELECT * FROM claims WHERE id = ?", (cid,)).fetchone()) == before
    assert [tuple(r) for r in conn.execute("SELECT * FROM evidence WHERE claim_id = ?", (cid,))] == ev_before
