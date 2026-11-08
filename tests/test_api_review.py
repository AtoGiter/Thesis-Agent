import json

import pytest
from fastapi.testclient import TestClient

from tests.test_api_contract import _setup
from thesis_agent.store.db import connect


@pytest.fixture
def env(tmp_path):
    settings, client = _setup(tmp_path)
    return settings, client


def _solver(client, **kw):
    body = client.get("/api/v1/papers/1/extraction", **kw).json()
    return body, next(f for f in body["fields"] if f["name"] == "solver")


def _count(settings, table):
    conn = connect(settings.db_path)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


def test_patch_edit_returns_effective_and_model_value(env):
    _, c = env
    cid = _solver(c)[1]["claim_id"]
    r = c.patch(f"/api/v1/claims/{cid}/review", json={"action": "edit", "edited_value": "Gurobi"})
    assert r.status_code == 200
    assert r.json() == {"claim_id": cid, "review": "edited", "value": "Gurobi", "model_value": "HiGHS0", "note": None}
    r = c.patch(f"/api/v1/claims/{cid}/review", json={"action": "note", "note": "see p.2"})
    assert r.json()["note"] == "see p.2" and r.json()["review"] == "edited" and r.json()["value"] == "Gurobi"
    assert c.patch(f"/api/v1/claims/{cid}/review", json={"action": "approve"}).json()["review"] == "approved"


def test_patch_validation_plain_errors(env):
    _, c = env
    cid = _solver(c)[1]["claim_id"]
    url = f"/api/v1/claims/{cid}/review"
    r = c.patch(url, json={"action": "edit", "edited_value": "  "})
    assert r.status_code == 422 and "empty" in r.json()["detail"]
    r = c.patch(url, json={"action": "note"})
    assert r.status_code == 422 and "note" in r.json()["detail"]
    r = c.patch(url, json={"action": "edit", "edited_value": "x" * 4001})
    assert r.status_code == 422 and "4000" in r.json()["detail"]
    r = c.patch(url, json={"action": "delete"})
    assert r.status_code == 422
    assert _solver(c)[1]["review"] == "none"


def test_patch_unknown_claim_404(env):
    _, c = env
    r = c.patch("/api/v1/claims/9999/review", json={"action": "approve"})
    assert r.status_code == 404 and r.json()["detail"] == "Claim 9999 not found."


def test_patch_claim_of_a_not_done_run_is_refused(env):
    settings, c = env
    cid = _solver(c)[1]["claim_id"]
    conn = connect(settings.db_path)
    conn.execute("UPDATE runs SET status = 'failed'")
    conn.commit()
    conn.close()
    assert c.patch(f"/api/v1/claims/{cid}/review", json={"action": "approve"}).status_code == 409


def test_post_own_note_201_and_409_when_answer_exists(env):
    _, c = env
    body, _s = _solver(c)
    empty = next(f for f in body["fields"] if f["model_value"] is None)
    r = c.post(f"/api/v1/runs/{body['run_id']}/fields/{empty['name']}/note", json={"text": "  mine  "})
    assert r.status_code == 201
    assert r.json() == {"claim_id": r.json()["claim_id"], "field": empty["name"], "text": "mine"}
    r = c.post(f"/api/v1/runs/{body['run_id']}/fields/solver/note", json={"text": "x"})
    assert r.status_code == 409 and r.json()["detail"] == "This field already has an answer; use Add note on it instead."
    assert c.post(f"/api/v1/runs/99/fields/solver/note", json={"text": "x"}).status_code == 404
    assert c.post(f"/api/v1/runs/{body['run_id']}/fields/nope/note", json={"text": "x"}).status_code == 404
    assert c.post(f"/api/v1/runs/{body['run_id']}/fields/{empty['name']}/note", json={"text": " "}).status_code == 422


def test_extraction_shows_effective_value_review_state_notes_and_own_note(env):
    _, c = env
    body, s = _solver(c)
    assert s["review"] == "none" and s["note"] is None and s["own_note"] is None and s["model_value"] == s["value"] == "HiGHS0"
    cid = s["claim_id"]
    c.patch(f"/api/v1/claims/{cid}/review", json={"action": "edit", "edited_value": "Gurobi"})
    c.patch(f"/api/v1/claims/{cid}/review", json={"action": "note", "note": "my note <b>"})
    lim = body["limitations"][0]
    c.patch(f"/api/v1/claims/{lim['claim_id']}/review", json={"action": "approve"})
    empty = next(f for f in body["fields"] if f["model_value"] is None)
    c.post(f"/api/v1/runs/{body['run_id']}/fields/{empty['name']}/note", json={"text": "own"})
    body2, s2 = _solver(c)
    assert (s2["value"], s2["model_value"], s2["review"], s2["note"]) == ("Gurobi", "HiGHS0", "edited", "my note <b>")
    e2 = next(f for f in body2["fields"] if f["name"] == empty["name"])
    assert e2["value"] is None and e2["own_note"] == "own" and e2["claim_id"] is None and e2["review"] == "none"
    assert body2["limitations"][0]["review"] == "approved"
    assert body2["limitations"][0]["value"] == "ignores losses"
    assert body2["stats"] == body["stats"]  # own notes and edits never touch the model's stats


def test_extraction_keys_pinned_after_the_change(env):
    _, c = env
    body, s = _solver(c)
    assert set(s) == {"name", "label", "group", "question", "value", "evidence", "claim_id", "model_value",
                      "review", "note", "own_note", "own_note_id"}
    assert set(body["limitations"][0]) == {"value", "quote", "page", "verified", "kind", "evidence", "claim_id",
                                           "review", "model_value", "note"}


def test_foreign_origin_refused_on_review_routes(env):
    _, c = env
    cid = _solver(c)[1]["claim_id"]
    h = {"Origin": "http://evil.example"}
    assert c.patch(f"/api/v1/claims/{cid}/review", json={"action": "approve"}, headers=h).status_code == 403
    assert c.post("/api/v1/runs/1/fields/gap/note", json={"text": "x"}, headers=h).status_code == 403
    assert _solver(c)[1]["review"] == "none"


def test_review_routes_do_not_create_runs_or_jobs(env):
    settings, c = env
    body, s = _solver(c)
    runs, jobs = _count(settings, "runs"), _count(settings, "jobs")
    c.patch(f"/api/v1/claims/{s['claim_id']}/review", json={"action": "edit", "edited_value": "z"})
    empty = next(f for f in body["fields"] if f["model_value"] is None)
    c.post(f"/api/v1/runs/{body['run_id']}/fields/{empty['name']}/note", json={"text": "z"})
    assert (_count(settings, "runs"), _count(settings, "jobs")) == (runs, jobs)
    assert _count(settings, "reviews") == 1


def test_old_paths_do_not_exist_for_review_routes(env):
    _, c = env
    assert c.patch("/claims/1/review", json={"action": "approve"}).status_code in (404, 405)


def _own(c):
    body, _s = _solver(c)
    empty = next(f for f in body["fields"] if f["model_value"] is None)
    cid = c.post(f"/api/v1/runs/{body['run_id']}/fields/{empty['name']}/note", json={"text": "first"}).json()["claim_id"]
    return empty["name"], cid


def test_patch_edit_on_own_note_claim_updates_own_note_in_extraction(env):
    _, c = env
    name, cid = _own(c)
    r = c.patch(f"/api/v1/claims/{cid}/review", json={"action": "edit", "edited_value": "second"})
    assert r.status_code == 200
    assert r.json() == {"claim_id": cid, "review": "edited", "value": "second", "model_value": "first", "note": None}
    f = next(x for x in c.get("/api/v1/papers/1/extraction").json()["fields"] if x["name"] == name)
    assert f["own_note"] == "second" and f["own_note_id"] == cid and f["value"] is None and f["claim_id"] is None


def test_patch_approve_on_own_note_is_422_plain(env):
    _, c = env
    _n, cid = _own(c)
    for body in ({"action": "approve"}, {"action": "note", "note": "x"}):
        r = c.patch(f"/api/v1/claims/{cid}/review", json=body)
        assert r.status_code == 422 and r.json()["detail"] == "Your own note can only be edited."


def test_extraction_exposes_own_note_id_and_none_otherwise(env):
    _, c = env
    body, s = _solver(c)
    assert all(f["own_note_id"] is None for f in body["fields"])
    name, cid = _own(c)
    fields = c.get("/api/v1/papers/1/extraction").json()["fields"]
    assert {f["name"]: f["own_note_id"] for f in fields if f["own_note_id"]} == {name: cid}


def test_patch_over_http_leaves_claim_row_identical_and_identical_edit_is_edited(env):
    settings, c = env
    cid = _solver(c)[1]["claim_id"]

    def row():
        conn = connect(settings.db_path)
        try:
            return tuple(conn.execute("SELECT * FROM claims WHERE id = ?", (cid,)).fetchone())
        finally:
            conn.close()

    before = row()
    r = c.patch(f"/api/v1/claims/{cid}/review", json={"action": "edit", "edited_value": "HiGHS0"})
    assert r.status_code == 200 and r.json()["review"] == "edited" and r.json()["value"] == "HiGHS0"
    c.patch(f"/api/v1/claims/{cid}/review", json={"action": "note", "note": "n"})
    assert row() == before


def test_own_note_on_answered_field_is_409(env):
    _, c = env
    r = c.post("/api/v1/runs/1/fields/solver/note", json={"text": "x"})
    assert r.status_code == 409 and r.json()["detail"] == "This field already has an answer; use Add note on it instead."
