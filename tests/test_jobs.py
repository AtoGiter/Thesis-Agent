import json
import shutil
import threading
import time
from pathlib import Path

import pytest

from tests.conftest import make_lang_pdf
from tests.fakes import FakeProvider
from thesis_agent.config import Settings
from thesis_agent.core.guard import set_confidentiality
from thesis_agent.fields import load_fields
from thesis_agent.jobs.runner import JobRunner
from thesis_agent.stages.ingest import scan_folder
from thesis_agent.stages.prompts import prompt_hash
from thesis_agent.store.db import connect

ROOT = Path(__file__).resolve().parent.parent
PAGES = [
    "Introduction. The controller minimizes the primary energy consumption of the brick plant while raising self-sufficiency.",
    "Method. We solve a linear program with the HiGHS solver over a rolling horizon of twenty-four hours with hourly steps.",
    "Limitations. The model was validated on a single plant only and uses perfect forecasts of the photovoltaic output.",
]
REPLY = json.dumps({"fields": {}, "limitations": [], "sector": None})
DEADLINE = 10.0


@pytest.fixture
def env(tmp_path):
    """Settings with two 3-chunk papers in the database; runners made here are always stopped."""
    shutil.copy(ROOT / "config" / "fields.yaml", tmp_path / "fields.yaml")
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "cache", chunk_chars=130,
                        fields_path=tmp_path / "fields.yaml", template_path=ROOT / "config" / "prompts" / "system.md")
    make_lang_pdf(tmp_path / "p" / "a.pdf", PAGES)
    make_lang_pdf(tmp_path / "p" / "b.pdf", [p + " B" for p in PAGES])
    conn = connect(settings.db_path)
    scan_folder(tmp_path / "p", conn)
    conn.close()
    made = []

    def make(provider=None, factory=None):
        r = JobRunner(settings.db_path, settings, factory or (lambda model: provider or FakeProvider([REPLY])))
        made.append(r)
        return r

    yield settings, make
    for r in made:
        r.stop(timeout=5)


def wait_for(runner, job_id, statuses=("done", "failed", "cancelled", "interrupted")):
    end = time.monotonic() + DEADLINE
    while time.monotonic() < end:
        job = runner.get(job_id)
        if job["status"] in statuses:
            return job
        time.sleep(0.02)
    pytest.fail(f"job {job_id} did not reach {statuses} within {DEADLINE}s: {runner.get(job_id)}")


def test_enqueued_job_runs_to_done_with_fake_provider(env):
    settings, make = env
    r = make()
    r.start()
    jid = r.enqueue("extract", {"paper_ids": [1, 2], "model": "fake-model", "force": False})
    job = wait_for(r, jid)
    assert job["status"] == "done" and job["error"] is None and job["finished_at"]
    assert [x["status"] for x in job["progress"]["results"]] == ["done", "done"]
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM runs WHERE status = 'done'").fetchone()[0] == 2


def test_two_jobs_run_one_after_the_other(env):
    settings, make = env
    log = []
    r = make()

    class Slow(FakeProvider):
        def complete_json(self, system, user):
            log.append([j["status"] for j in (r.get(1), r.get(2))])
            return super().complete_json(system, user)

    r.provider_factory = lambda model: Slow([REPLY])
    a = r.enqueue("extract", {"paper_ids": [1], "model": "m", "force": False})
    b = r.enqueue("extract", {"paper_ids": [2], "model": "m", "force": False})
    r.start()
    wait_for(r, b)
    assert wait_for(r, a)["status"] == "done"
    assert all(s != ["running", "running"] for s in log) and ["done", "running"] in log


def test_progress_reports_paper_and_chunk(env):
    settings, make = env
    seen = []
    r = make()

    class Spy(FakeProvider):
        def complete_json(self, system, user):
            p = r.get(1)["progress"]
            seen.append((p["paper"], p["papers"], p["chunk"], p["chunks"], p["current"]))
            return super().complete_json(system, user)

    r.provider_factory = lambda model: Spy([REPLY])
    r.start()
    jid = r.enqueue("extract", {"paper_ids": [1, 2], "model": "m", "force": False})
    wait_for(r, jid)
    assert seen[:3] == [(1, 2, c, 3, "a.pdf") for c in (1, 2, 3)]
    assert seen[3][0] == 2 and seen[3][4] == "b.pdf"


def test_cancel_stops_between_chunks_and_keeps_saved_chunks(env):
    settings, make = env
    r = make()

    class Canceller(FakeProvider):
        def complete_json(self, system, user):
            if not self.calls:
                r.cancel(1)
            return super().complete_json(system, user)

    r.provider_factory = lambda model: Canceller([REPLY])
    r.start()
    jid = r.enqueue("extract", {"paper_ids": [1, 2], "model": "m", "force": False})
    job = wait_for(r, jid)
    assert job["status"] == "cancelled"
    conn = connect(settings.db_path)
    runs = conn.execute("SELECT * FROM runs").fetchall()
    assert len(runs) == 1 and runs[0]["status"] == "interrupted"
    assert conn.execute("SELECT COUNT(*) FROM chunk_results").fetchone()[0] == 1


def test_running_job_at_startup_becomes_interrupted(env):
    settings, make = env
    conn = connect(settings.db_path)
    conn.execute("INSERT INTO jobs (type, params_json, status, created_at) VALUES ('extract', '{}', 'running', 'x')")
    conn.execute("INSERT INTO jobs (type, params_json, status, created_at) VALUES "
                 "('extract', '{\"paper_ids\": [], \"model\": \"m\"}', 'queued', 'x')")
    conn.execute("INSERT INTO runs (paper_id, provider, model, prompt_hash, status, started_at) "
                 "VALUES (1, 'fake', 'm', 'h', 'running', 'x')")
    conn.commit()
    conn.close()
    r = make()
    r.start()
    first = r.get(1)
    assert first["status"] == "interrupted" and first["error"] == "The server stopped while this job was running."
    conn = connect(settings.db_path)
    run = conn.execute("SELECT status, error FROM runs").fetchone()
    assert run["status"] == "interrupted" and run["error"] == "Interrupted: the server stopped."
    assert wait_for(r, 2)["status"] == "done"  # a leftover queued job still runs


def test_job_keeps_the_fields_it_started_with(env):
    settings, make = env
    start_hash = prompt_hash(settings.template_path.read_text(encoding="utf-8"), load_fields(settings.fields_path))
    r = make()

    class Editor(FakeProvider):
        def complete_json(self, system, user):
            if not self.calls:
                text = settings.fields_path.read_text(encoding="utf-8")
                settings.fields_path.write_text(text.replace("What is new in this paper?", "Changed question?"))
            return super().complete_json(system, user)

    r.provider_factory = lambda model: Editor([REPLY])
    r.start()
    jid = r.enqueue("extract", {"paper_ids": [1, 2], "model": "m", "force": False})
    assert wait_for(r, jid)["status"] == "done"
    conn = connect(settings.db_path)
    hashes = {x[0] for x in conn.execute("SELECT prompt_hash FROM runs")}
    assert hashes == {start_hash}
    assert prompt_hash(settings.template_path.read_text(encoding="utf-8"), load_fields(settings.fields_path)) != start_hash


def test_confidential_paper_with_remote_provider_fails_that_paper_with_policy_message_and_job_continues(env):
    settings, make = env
    conn = connect(settings.db_path)
    set_confidentiality(conn, 1, "confidential")
    set_confidentiality(conn, 2, "unclassified")
    conn.close()
    settings = settings.model_copy(update={"monthly_cap_eur": 5.0})
    remote = FakeProvider([REPLY], remote=True)
    r = JobRunner(settings.db_path, settings, lambda model: remote)
    r.start()
    try:
        jid = r.enqueue("extract", {"paper_ids": [1, 2], "model": "m", "force": False})
        job = wait_for(r, jid)
    finally:
        r.stop(timeout=5)
    res = job["progress"]["results"]
    assert job["status"] == "done"
    assert res[0]["paper_id"] == 1 and res[0]["status"] == "failed" and res[0]["error"]
    assert res[1]["status"] == "done"
    assert len(remote.calls) == 3  # nothing of paper 1 was sent


def test_job_fails_plainly_when_fields_file_is_broken(env):
    settings, make = env
    settings.fields_path.write_text("fields: [not a field]\n")
    r = make()
    r.start()
    jid = r.enqueue("extract", {"paper_ids": [1], "model": "m", "force": False})
    job = wait_for(r, jid)
    assert job["status"] == "failed" and "fields.yaml" in job["error"]


def test_job_fails_plainly_when_every_field_is_disabled(env):
    settings, make = env
    settings.fields_path.write_text(
        "fields:\n  - name: a\n    label: A\n    group: g\n    question: Q a?\n    enabled: false\n", encoding="utf-8")
    provider = FakeProvider([REPLY])
    r = make(provider)
    r.start()
    jid = r.enqueue("extract", {"paper_ids": [1], "model": "m", "force": False})
    job = wait_for(r, jid)
    assert job["status"] == "failed" and "At least one field must be enabled." in job["error"]
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM chunk_results").fetchone()[0] == 0
    conn.close()
    assert provider.calls == []


def test_job_with_unknown_provider_fails_with_plain_message(env):
    settings, make = env
    settings.llm_provider = "claude"
    r = JobRunner(settings.db_path, settings)  # the real construction path, no test factory
    try:
        r.start()
        job = wait_for(r, r.enqueue("extract", {"paper_ids": [1], "model": "m", "force": False}))
    finally:
        r.stop(timeout=5)
    assert job["status"] == "failed"
    assert 'Unknown provider "claude"' in job["error"] and "pipeline.yaml" in job["error"]


def test_job_fails_when_no_model(env):
    settings, make = env
    r = make()
    r.start()
    job = wait_for(r, r.enqueue("extract", {"paper_ids": [1], "model": None, "force": False}))
    assert job["status"] == "failed" and "model" in job["error"].lower()


def test_stop_leaves_no_run_running(env):
    settings, make = env
    started = threading.Event()
    r = make()

    class Blocker(FakeProvider):
        def complete_json(self, system, user):
            started.set()
            end = time.monotonic() + DEADLINE
            while not r._stop.is_set() and time.monotonic() < end:
                time.sleep(0.01)
            return super().complete_json(system, user)

    r.provider_factory = lambda model: Blocker([REPLY])
    r.start()
    jid = r.enqueue("extract", {"paper_ids": [1, 2], "model": "m", "force": False})
    assert started.wait(DEADLINE), "the job never started"
    r.stop(timeout=DEADLINE)
    assert not r._thread
    assert r.get(jid)["status"] == "interrupted"
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM runs WHERE status = 'running'").fetchone()[0] == 0
    assert threading.active_count() >= 1 and not any(t.name == "job-runner" for t in threading.enumerate())


def test_queued_job_cancel_is_immediate(env):
    settings, make = env
    r = make()  # not started: the job stays queued
    jid = r.enqueue("extract", {"paper_ids": [1], "model": "m", "force": False})
    r.cancel(jid)
    job = r.get(jid)
    assert job["status"] == "cancelled" and job["finished_at"]


def test_worker_survives_an_unexpected_error_and_runs_the_next_job(env, monkeypatch):
    settings, make = env
    r = make()
    r.error_pause = 0.01
    real, calls = r._claim, []

    def flaky(conn, job_id):
        calls.append(job_id)
        if len(calls) == 1:
            raise RuntimeError("database is locked")
        return real(conn, job_id)

    monkeypatch.setattr(r, "_claim", flaky)
    r.start()
    jid = r.enqueue("extract", {"paper_ids": [1], "model": "m", "force": False})
    assert wait_for(r, jid)["status"] == "done"
    assert len(calls) >= 2


def test_worker_logs_the_unexpected_error(env, monkeypatch, caplog):
    settings, make = env
    r = make()
    r.error_pause = 0.01
    real, calls = r._claim, []

    def flaky(conn, job_id):
        calls.append(job_id)
        if len(calls) == 1:
            raise RuntimeError("database is locked")
        return real(conn, job_id)

    monkeypatch.setattr(r, "_claim", flaky)
    with caplog.at_level("ERROR"):
        r.start()
        jid = r.enqueue("extract", {"paper_ids": [1], "model": "m", "force": False})
        wait_for(r, jid)
    assert "database is locked" in caplog.text


def test_job_with_a_template_without_fields_placeholder_fails_plainly_and_calls_no_model(env):
    settings, make = env
    bad = settings.db_path.parent / "bad.md"
    bad.write_text("Extract things. Sectors: {sectors}", encoding="utf-8")
    settings.template_path = bad
    provider = FakeProvider([REPLY])
    r = make(provider)
    r.start()
    jid = r.enqueue("extract", {"paper_ids": [1], "model": "m", "force": False})
    job = wait_for(r, jid)
    assert job["status"] == "failed" and str(bad) in job["error"] and "{fields}" in job["error"]
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
    conn.close()
    assert provider.calls == []
