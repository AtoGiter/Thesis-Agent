"""Starting and cancelling jobs: ONE code path for the Jobs route and for a confirmed spoken or typed action.

`enqueue_extract` holds the Jobs route's checks (non-empty paper list, a model, every paper known); the job
runner then applies the confidentiality and budget policy to each paper. `execute_action` is called by the
dialogue engine only after an explicit yes/ja; it never picks a provider.
"""
from __future__ import annotations

from thesis_agent.assistant.messages import msg
from thesis_agent.config import Settings
from thesis_agent.jobs.runner import JobFinished, JobRunner
from thesis_agent.store.db import connect

NOT_AVAILABLE = "That action is not available yet."
NO_MODEL = "Choose a model: run `ollama list` to see the ones you have."


class JobRequestError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def enqueue_extract(conn, runner: JobRunner, settings: Settings, paper_ids: list[int] | None,
                    model: str | None, force: bool = False) -> tuple[int, list[int]]:
    """Queue one extract job; returns (job id, paper ids). `paper_ids` None means every readable, non-scanned
    paper. Raises JobRequestError (400 or 404) with a plain message."""
    if paper_ids is not None and not paper_ids:
        raise JobRequestError(400, "paper_ids is empty. Name at least one paper, or leave it out for every paper.")
    model = model or settings.llm_model
    if not model:
        raise JobRequestError(400, NO_MODEL)
    if paper_ids is None:
        ids = [r[0] for r in conn.execute(
            "SELECT id FROM papers WHERE readable = 1 AND is_scanned = 0 ORDER BY filename")]
    else:
        ids = list(dict.fromkeys(paper_ids))
        known = {r[0] for r in conn.execute(f"SELECT id FROM papers WHERE id IN ({','.join('?' * len(ids))})", ids)}
        for pid in ids:
            if pid not in known:
                raise JobRequestError(404, f"Paper {pid} not found")
    return runner.enqueue("extract", {"paper_ids": ids, "model": model, "force": force}), ids


def execute_action(runner: JobRunner, settings: Settings, payload: dict) -> str:
    """Carry out a confirmed action and say what happened, in the payload's language."""
    lang = payload.get("language", "en")
    kind = payload.get("kind")
    if kind == "extract":
        conn = connect(settings.db_path)
        try:
            _, ids = enqueue_extract(conn, runner, settings, list(payload.get("paper_ids") or []), payload.get("model"))
        except JobRequestError as e:
            return msg(lang, "not_started", reason=str(e))
        finally:
            conn.close()
        return msg(lang, "started_one", id=ids[0]) if len(ids) == 1 else msg(lang, "started_many", n=len(ids))
    if kind == "cancel_job" and payload.get("job_id") is not None:
        job_id = payload["job_id"]
        try:
            runner.cancel(job_id)
        except (KeyError, JobFinished):
            return msg(lang, "job_finished")
        return msg(lang, "job_cancelled" if runner.get(job_id)["status"] == "cancelled" else "job_cancelling")
    return NOT_AVAILABLE
