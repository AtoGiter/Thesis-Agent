"""The Fields API: read and edit config/fields.yaml (always a temp copy here), prompt hash, out-of-date counts."""
import json
import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import make_lang_pdf
from tests.fakes import FakeProvider
from tests.ui_server import GatedProvider
from thesis_agent.api import create_app
from thesis_agent.config import Settings
from thesis_agent.fields import load_all_fields, load_fields
from thesis_agent.stages.extract import extract_paper
from thesis_agent.stages.ingest import scan_folder
from thesis_agent.stages.prompts import prompt_hash
from thesis_agent.store.db import connect

PAGE = "Method. We solve a linear program with the HiGHS solver over a rolling horizon of twenty-four hours."
QUOTE = "solve a linear program with the HiGHS solver"
SHIPPED = Path(__file__).resolve().parent.parent / "config" / "fields.yaml"
REPLY = json.dumps({"fields": {"solver": {"value": "HiGHS", "evidence": [{"quote": QUOTE, "page": 1}]}},
                    "limitations": [], "sector": None})


def make_settings(tmp_path):
    fields = tmp_path / "fields.yaml"
    shutil.copy(SHIPPED, fields)
    template = tmp_path / "system.md"
    template.write_text(Settings().template_path.read_text(encoding="utf-8"), encoding="utf-8")
    return Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", fields_path=fields, template_path=template)


def rows_of(client):
    return client.get("/api/v1/fields").json()["fields"]


@pytest.fixture
def env(tmp_path):
    settings = make_settings(tmp_path)
    make_lang_pdf(tmp_path / "p" / "a.pdf", [PAGE])
    make_lang_pdf(tmp_path / "p" / "b.pdf", [PAGE + " two"])
    conn = connect(settings.db_path)
    scan_folder(tmp_path / "p", conn)
    extract_paper(conn, 1, FakeProvider([REPLY]), settings, fields=load_fields(settings.fields_path),
                  template=settings.template_path.read_text())
    conn.close()
    app = create_app(settings, provider_factory=lambda m: FakeProvider([REPLY]))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield settings, c


def test_get_fields_lists_all_with_hash_and_count(env):
    settings, c = env
    r = c.get("/api/v1/fields")
    assert r.status_code == 200
    body = r.json()
    assert [f["name"] for f in body["fields"]] == [f.name for f in load_all_fields(SHIPPED)]
    assert len(body["fields"]) == 16
    assert body["prompt_hash"] == prompt_hash(settings.template_path.read_text(), load_fields(SHIPPED))
    assert body["out_of_date_papers"] == 0
    assert body["path"] == str(settings.fields_path)


def test_fields_keys_pinned(env):
    _, c = env
    body = c.get("/api/v1/fields").json()
    assert set(body) == {"fields", "prompt_hash", "out_of_date_papers", "path", "warning"}
    assert set(body["fields"][0]) == {"name", "label", "group", "question", "hint", "enabled"}
    put = c.put("/api/v1/fields", json={"fields": body["fields"]}).json()
    assert set(put) == {"fields", "prompt_hash", "out_of_date_papers", "path", "warning"}
    assert set(put["fields"][0]) == {"name", "label", "group", "question", "hint", "enabled"}


def test_get_with_every_field_disabled_in_the_file_is_200_with_a_warning(env):
    settings, c = env
    assert c.get("/api/v1/fields").json()["warning"] is None
    rows = rows_of(c)
    for f in rows:
        f["enabled"] = False
    text = "fields:\n" + "".join(
        f"  - name: {f['name']}\n    label: {f['label']}\n    group: {f['group']}\n"
        f"    question: {json.dumps(f['question'])}\n    enabled: false\n" for f in rows)
    settings.fields_path.write_text(text, encoding="utf-8")
    r = c.get("/api/v1/fields")
    assert r.status_code == 200
    body = r.json()
    assert len(body["fields"]) == 16 and not any(f["enabled"] for f in body["fields"])
    assert body["warning"] == (f"No field is switched on in {settings.fields_path}, so extraction will not start "
                               "until you switch at least one on (or fix the file by hand and press Revert).")
    assert "last fields" not in body["warning"] and body["warning"].count(body["path"]) == 1
    put = c.put("/api/v1/fields", json={"fields": body["fields"]})  # still refused
    assert put.status_code == 422 and "At least one field must be enabled." in put.json()["detail"]
    body["fields"][0]["enabled"] = True  # the page repairs the file
    fixed = c.put("/api/v1/fields", json={"fields": body["fields"]})
    assert fixed.status_code == 200 and fixed.json()["warning"] is None


def test_get_with_a_broken_file_is_still_the_plain_422(env):
    settings, c = env
    settings.fields_path.write_text("fields:\n  - name: Bad Name\n    label: x\n    group: g\n    question: q\n",
                                    encoding="utf-8")
    r = c.get("/api/v1/fields")
    assert r.status_code == 422 and isinstance(r.json()["detail"], str) and "Bad Name" in r.json()["detail"]


def test_put_fields_writes_file_and_changes_hash(env):
    settings, c = env
    before = c.get("/api/v1/fields").json()
    fields = before["fields"]
    fields[0]["question"] = "What is truly new here?"
    r = c.put("/api/v1/fields", json={"fields": fields})
    assert r.status_code == 200
    assert r.json()["prompt_hash"] != before["prompt_hash"]
    assert load_all_fields(settings.fields_path)[0].question == "What is truly new here?"
    assert settings.fields_path.read_text(encoding="utf-8").startswith("# Edited from the Fields page")
    assert c.get("/api/v1/fields").json()["prompt_hash"] == r.json()["prompt_hash"]


def test_put_duplicate_question_returns_422_and_file_unchanged(env):
    settings, c = env
    raw = settings.fields_path.read_bytes()
    fields = rows_of(c)
    fields[1]["question"] = fields[0]["question"].upper() + "  "
    r = c.put("/api/v1/fields", json={"fields": fields})
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert isinstance(detail, str) and "ask the same question" in detail and str(settings.fields_path) in detail
    assert settings.fields_path.read_bytes() == raw
    assert [p.name for p in settings.fields_path.parent.glob("fields.yaml*")] == ["fields.yaml"]


def test_put_other_invalid_input_is_422_with_plain_text(env):
    settings, c = env
    raw = settings.fields_path.read_bytes()
    base = rows_of(c)
    for bad in [[], [{**base[0], "name": "Bad Name"}], [{**base[0], "label": " "}], base + [base[0]],
                [{**base[0], "question": 5}], [{**base[0], "surprise": 1}], ["x"]]:
        r = c.put("/api/v1/fields", json={"fields": bad})
        assert r.status_code == 422 and isinstance(r.json()["detail"], str), bad
        assert settings.fields_path.read_bytes() == raw


def test_reorder_changes_file_order(env):
    settings, c = env
    fields = rows_of(c)
    fields[0], fields[1] = fields[1], fields[0]
    c.put("/api/v1/fields", json={"fields": fields})
    names = [f.name for f in load_all_fields(settings.fields_path)]
    assert names[:2] == ["methodology", "contribution"]
    assert [f["name"] for f in rows_of(c)][:2] == ["methodology", "contribution"]


def test_papers_become_out_of_date_after_put(env):
    _, c = env
    papers = c.get("/api/v1/papers").json()
    assert [p["out_of_date"] for p in papers] == [False, False]  # the second paper has no run: never out of date
    fields = rows_of(c)
    fields[0]["question"] = "A different question entirely?"
    r = c.put("/api/v1/fields", json={"fields": fields}).json()
    assert r["out_of_date_papers"] == 1
    papers = c.get("/api/v1/papers").json()
    assert [p["out_of_date"] for p in papers] == [True, False]
    assert c.get("/api/v1/fields").json()["out_of_date_papers"] == 1


def test_put_updates_app_state_so_extraction_out_of_date_follows(env):
    _, c = env
    assert c.get("/api/v1/papers/1/extraction").json()["out_of_date"] is False
    fields = rows_of(c)
    fields[0]["question"] = "A different question entirely?"
    c.put("/api/v1/fields", json={"fields": fields})
    body = c.get("/api/v1/papers/1/extraction").json()
    assert body["out_of_date"] is True
    assert next(f for f in body["fields"] if f["name"] == "contribution")["question"] == "A different question entirely?"


def test_disabled_field_is_kept_in_file_and_excluded_from_prompt_hash(env):
    settings, c = env
    before = c.get("/api/v1/fields").json()
    fields = before["fields"]
    fields[-1]["enabled"] = False
    r = c.put("/api/v1/fields", json={"fields": fields}).json()
    assert len(r["fields"]) == 16 and r["fields"][-1]["enabled"] is False
    assert len(load_all_fields(settings.fields_path)) == 16 and len(load_fields(settings.fields_path)) == 15
    assert r["prompt_hash"] != before["prompt_hash"]  # one enabled field fewer
    # editing the text of a disabled field does not change the hash
    fields[-1]["question"] = "Reworded while switched off?"
    r2 = c.put("/api/v1/fields", json={"fields": fields}).json()
    assert r2["prompt_hash"] == r["prompt_hash"]
    assert c.app.state.fields == load_fields(settings.fields_path)


def test_foreign_origin_refused_on_put(env):
    settings, c = env
    raw = settings.fields_path.read_bytes()
    r = c.put("/api/v1/fields", json={"fields": rows_of(c)[:1]}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    assert settings.fields_path.read_bytes() == raw


def test_old_unversioned_path_is_not_served(env):
    _, c = env
    assert c.get("/fields").status_code in (404, 405)


def test_put_while_job_running_does_not_change_that_jobs_hash(tmp_path):
    settings = make_settings(tmp_path)
    make_lang_pdf(tmp_path / "p" / "a.pdf", [PAGE])
    make_lang_pdf(tmp_path / "p" / "b.pdf", [PAGE + " two"])
    conn = connect(settings.db_path)
    scan_folder(tmp_path / "p", conn)
    conn.close()
    provider = GatedProvider([REPLY])
    app = create_app(settings, provider_factory=lambda m: provider)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        start_hash = c.get("/api/v1/fields").json()["prompt_hash"]
        job = c.post("/api/v1/jobs", json={"type": "extract", "paper_ids": [1, 2], "model": "m"}).json()["id"]
        assert provider.started.wait(10)
        fields = rows_of(c)
        fields[0]["question"] = "Edited while the job runs?"
        new_hash = c.put("/api/v1/fields", json={"fields": fields}).json()["prompt_hash"]
        assert new_hash != start_hash
        provider.gate.set()
        _wait_done(c, job)
        conn = connect(settings.db_path)
        hashes = [r[0] for r in conn.execute("SELECT prompt_hash FROM runs WHERE status = 'done'")]
        assert hashes == [start_hash, start_hash]
        # both papers read with the old prompt are now out of date; a later job uses the new hash
        assert c.get("/api/v1/fields").json()["out_of_date_papers"] == 2
        job2 = c.post("/api/v1/jobs", json={"type": "extract", "paper_ids": [1], "model": "m", "force": True}).json()["id"]
        _wait_done(c, job2)
        newest = conn.execute("SELECT prompt_hash FROM runs WHERE status = 'done' ORDER BY id DESC LIMIT 1").fetchone()[0]
        conn.close()
        assert newest == new_hash
        assert c.get("/api/v1/fields").json()["out_of_date_papers"] == 1


def _wait_done(c, job_id):
    end = time.monotonic() + 15
    while time.monotonic() < end:
        if c.get(f"/api/v1/jobs/{job_id}").json()["status"] not in ("queued", "running"):
            return
        time.sleep(0.02)
    pytest.fail("job did not finish")


def test_put_all_disabled_returns_422_and_file_unchanged_and_state_unchanged(env):
    settings, c = env
    raw = settings.fields_path.read_bytes()
    before_state = list(c.app.state.fields)
    fields = rows_of(c)
    for f in fields:
        f["enabled"] = False
    r = c.put("/api/v1/fields", json={"fields": fields})
    assert r.status_code == 422 and "At least one field must be enabled." in r.json()["detail"]
    assert settings.fields_path.read_bytes() == raw
    assert c.app.state.fields == before_state


def test_put_quoted_enabled_is_422(env):
    settings, c = env
    raw = settings.fields_path.read_bytes()
    fields = rows_of(c)
    fields[0]["enabled"] = "false"
    r = c.put("/api/v1/fields", json={"fields": fields})
    assert r.status_code == 422 and "without quotes" in r.json()["detail"]
    assert settings.fields_path.read_bytes() == raw


def test_editing_only_label_group_or_hint_keeps_hash_and_marks_no_papers_out_of_date(env):
    _, c = env
    before = c.get("/api/v1/fields").json()
    fields = before["fields"]
    fields[0].update(label="New label", group="new group", hint="a new hint")
    r = c.put("/api/v1/fields", json={"fields": fields}).json()
    assert r["prompt_hash"] == before["prompt_hash"] and r["out_of_date_papers"] == 0
    assert r["fields"][0]["label"] == "New label"
    assert [p["out_of_date"] for p in c.get("/api/v1/papers").json()] == [False, False]


def test_saving_from_the_page_keeps_hand_written_aliases_and_alias_edits_never_mark_papers_out_of_date(env):
    settings, c = env
    before = c.get("/api/v1/fields").json()
    assert before["out_of_date_papers"] == 0
    solver_aliases = next(f for f in load_all_fields(settings.fields_path) if f.name == "solver").aliases
    assert "Löser" in solver_aliases
    text = settings.fields_path.read_text(encoding="utf-8").replace("Löser", "Löser, Rechenkern")
    settings.fields_path.write_text(text, encoding="utf-8")  # a hand edit of an alias
    after_edit = c.get("/api/v1/fields").json()
    assert after_edit["out_of_date_papers"] == 0 and after_edit["prompt_hash"] == before["prompt_hash"]
    rows = after_edit["fields"]  # the page sends rows without aliases
    assert all("aliases" not in r for r in rows)
    rows[0]["label"] = "Contribution (new label)"
    r = c.put("/api/v1/fields", json={"fields": rows})
    assert r.status_code == 200 and r.json()["out_of_date_papers"] == 0
    kept = {f.name: f.aliases for f in load_all_fields(settings.fields_path)}
    i = solver_aliases.index("Löser") + 1
    assert kept["solver"] == solver_aliases[:i] + ["Rechenkern"] + solver_aliases[i:]
    assert all(kept[f.name] == f.aliases for f in load_all_fields(SHIPPED) if f.name != "solver")
    rows[1]["aliases"] = ["only this"]  # an explicit list (another client) replaces the stored one
    c.put("/api/v1/fields", json={"fields": rows})
    assert next(f for f in load_all_fields(settings.fields_path) if f.name == rows[1]["name"]).aliases == ["only this"]
