"""One worker thread that runs queued jobs, one at a time.

The thread opens its own sqlite connection (a connection is never shared across threads); every other
method opens a short connection of its own. Job types are dispatched in `JobRunner._run_job`.
"""
import json
import logging
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from thesis_agent.config import Settings
from thesis_agent.core.budget import BudgetGuard
from thesis_agent.fields import ConfigError, load_fields
from thesis_agent.providers.base import LLMProvider
from thesis_agent.stages.extract import extract_paper
from thesis_agent.store.db import connect

log = logging.getLogger(__name__)
STOPPED_JOB = "The server stopped while this job was running."
STOPPED_RUN = "Interrupted: the server stopped."


class JobFinished(Exception):
    """The job already finished, so it cannot be cancelled."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _default_factory(settings: Settings) -> Callable[[str], LLMProvider]:
    def build(model: str) -> LLMProvider:
        from thesis_agent.providers.registry import make_provider
        return make_provider(settings.llm_provider, model, settings)
    return build


def _decode(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"], "type": row["type"], "status": row["status"],
        "progress": json.loads(row["progress_json"] or "{}"), "error": row["error"],
        "created_at": row["created_at"], "finished_at": row["finished_at"],
        "params": json.loads(row["params_json"]),
    }


class JobRunner:
    def __init__(self, db_path: Path, settings: Settings,
                 provider_factory: Callable[[str], LLMProvider] | None = None):
        self.db_path = Path(db_path)
        self.settings = settings
        self.provider_factory = provider_factory or _default_factory(settings)
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._cancel: set[int] = set()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.error_pause = 1.0  # seconds to wait after an unexpected worker error

    # ---- lifecycle
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        conn = connect(self.db_path)
        try:
            with conn:
                conn.execute("UPDATE jobs SET status = 'interrupted', error = ?, finished_at = ? "
                             "WHERE status = 'running'", (STOPPED_JOB, _now()))
                conn.execute("UPDATE runs SET status = 'interrupted', error = ?, finished_at = ? "
                             "WHERE status = 'running'", (STOPPED_RUN, _now()))
        finally:
            conn.close()
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="job-runner", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 30.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None

    # ---- API used by request handlers
    def enqueue(self, job_type: str, params: dict) -> int:
        conn = connect(self.db_path)
        try:
            with conn:
                cur = conn.execute(
                    "INSERT INTO jobs (type, params_json, status, created_at) VALUES (?, ?, 'queued', ?)",
                    (job_type, json.dumps(params), _now()))
            job_id = cur.lastrowid
        finally:
            conn.close()
        self._wake.set()
        return job_id

    def get(self, job_id: int) -> dict:
        conn = connect(self.db_path)
        try:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        finally:
            conn.close()
        if row is None:
            raise KeyError(job_id)
        return _decode(row)

    def cancel(self, job_id: int) -> None:
        """Queued jobs are cancelled at once; a running job stops at its next model call.
        Raises KeyError for an unknown job and JobFinished for a finished one."""
        conn = connect(self.db_path)
        try:
            with conn:
                cur = conn.execute("UPDATE jobs SET status = 'cancelled', finished_at = ? "
                                   "WHERE id = ? AND status = 'queued'", (_now(), job_id))
            if cur.rowcount:
                return
            row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
        finally:
            conn.close()
        if row is None:
            raise KeyError(job_id)
        if row["status"] != "running":
            raise JobFinished("This job already finished.")
        with self._lock:
            self._cancel.add(job_id)

    # ---- worker thread
    def _loop(self) -> None:
        conn = connect(self.db_path)
        try:
            while not self._stop.is_set():
                try:
                    row = conn.execute("SELECT * FROM jobs WHERE status = 'queued' ORDER BY id LIMIT 1").fetchone()
                    if row is None:
                        self._wake.wait(0.5)
                        self._wake.clear()
                        continue
                    if self._claim(conn, row["id"]):
                        self._run_job(conn, row)
                except Exception:  # the worker must outlive any single failure
                    log.exception("Job worker error; retrying shortly.")
                    if conn.in_transaction:
                        conn.rollback()
                    self._stop.wait(self.error_pause)
        finally:
            conn.close()

    def _claim(self, conn, job_id: int) -> bool:
        with conn:
            return bool(conn.execute("UPDATE jobs SET status = 'running' WHERE id = ? AND status = 'queued'",
                                     (job_id,)).rowcount)

    def _cancelled(self, job_id: int) -> bool:
        with self._lock:
            return job_id in self._cancel

    def _finish(self, conn, job_id: int, status: str, error: str | None = None) -> None:
        with conn:
            conn.execute("UPDATE jobs SET status = ?, error = ?, finished_at = ? WHERE id = ?",
                         (status, error, _now(), job_id))
        with self._lock:
            self._cancel.discard(job_id)

    def _run_job(self, conn, row) -> None:
        job_id = row["id"]
        try:
            if row["type"] == "extract":  # add new job types here
                self._run_extract(conn, job_id, json.loads(row["params_json"]))
            else:
                self._finish(conn, job_id, "failed", f"Unknown job type: {row['type']}.")
        except Exception as e:  # a bug must not kill the worker
            self._finish(conn, job_id, "failed", f"{type(e).__name__}: {e}")

    def _run_extract(self, conn, job_id: int, params: dict) -> None:
        settings = self.settings
        model = params.get("model")
        if not model:
            return self._finish(conn, job_id, "failed", "No model was given. Choose a model first.")
        try:  # fields and template are read once and held for the whole job
            fields = load_fields(settings.fields_path)
            try:
                template = settings.template_path.read_text(encoding="utf-8")
            except OSError:
                raise ConfigError(f"Prompt template not found: {settings.template_path}.") from None
        except ConfigError as e:
            return self._finish(conn, job_id, "failed", " ".join(str(e).split()))
        try:
            provider = self.provider_factory(model)
        except ConfigError as e:
            return self._finish(conn, job_id, "failed", " ".join(str(e).split()))
        except Exception as e:
            return self._finish(conn, job_id, "failed", f"The model could not be set up: {e}")
        budget = BudgetGuard(conn, settings.monthly_cap_eur)
        ids = list(params.get("paper_ids") or [])
        names = {r["id"]: r["filename"] for r in conn.execute("SELECT id, filename FROM papers")}
        progress = {"paper": 0, "papers": len(ids), "chunk": 0, "chunks": 0, "current": "", "results": []}

        def save() -> None:
            with conn:
                conn.execute("UPDATE jobs SET progress_json = ? WHERE id = ?", (json.dumps(progress), job_id))

        def should_cancel() -> bool:
            return self._cancelled(job_id) or self._stop.is_set()

        def on_progress(i: int, n: int) -> None:
            progress["chunk"], progress["chunks"] = i + 1, n
            save()

        save()
        for k, pid in enumerate(ids, start=1):
            if should_cancel():
                break
            progress.update(paper=k, chunk=0, chunks=0, current=names.get(pid, f"paper {pid}"))
            save()
            try:
                res = extract_paper(conn, pid, provider, settings, budget=budget, force=bool(params.get("force")),
                                    fields=fields, template=template,
                                    on_progress=on_progress, should_cancel=should_cancel)
            except KeyError:
                progress["results"].append({"paper_id": pid, "status": "failed", "error": f"Paper {pid} not found."})
            except Exception as e:  # refused by policy, or a bug in one paper: the job goes on
                progress["results"].append({"paper_id": pid, "status": "failed", "error": str(e) or type(e).__name__})
            else:
                if res.status == "cancelled":
                    break
                progress["results"].append({"paper_id": pid, "status": res.status, "error": res.error})
            save()
        save()
        if self._cancelled(job_id):
            self._finish(conn, job_id, "cancelled")
        elif self._stop.is_set() and len(progress["results"]) < len(ids):
            self._finish(conn, job_id, "interrupted", STOPPED_JOB)
        else:
            self._finish(conn, job_id, "done")
