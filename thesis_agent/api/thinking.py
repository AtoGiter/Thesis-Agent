"""The thinking layer's model call: one background job at a time, through the provider registry and the policy.

`ThinkingJobs.start` is called by the dialogue engine for an answer with `needs_thinking`; it returns at once.
The job runs in its own thread with its own read-only connection: it builds the material (assistant/thinking.py),
builds the provider with `providers.registry.make_provider` from Settings (`thinking_provider`, else the pipeline
provider; `thinking_model`, else the model the page chose, else `llm_model`), asks `core.policy.ensure_allowed`
for every paper in the material (a remote provider is refused for unreviewed or confidential papers and while
`monthly_cap_eur` is 0). Until thinking's spend is metered, a remote provider is then refused outright (see the
ARCHITECTURE.md recipe "Plug in a paid model for thinking"). Then the model is called. The assistant never picks a
provider. Cancelling marks the job "cancelled" at once, but the slot stays taken until the worker thread has
returned (an abandoned model call may still be using the GPU; its result is discarded): a new question meanwhile
hears "Still finishing the cancelled question". Nothing is written to the database, and replies live in memory
only (the last few jobs are kept for polling).

A job started by a spoken question is `voice_originated`. When any job ends "done" or "failed", the `on_done`
callback (wired by the API layer, app.py) gets a `ThinkingDone` and may read it aloud; what it returns is kept as
the job's `read_aloud` and published together with the final state, so a poll never sees "done" before it.

Lock order (no cycles): a conversation's lock (request handlers) -> `ThinkingJobs._lock` -> nothing. The job thread
takes no conversation lock, and holds NO lock while it calls `on_done` (and so the voice service, whose own state
lock is innermost): the callback may call back into get()/running()/cancel() freely. While the callback runs the job
is "delivering": it still reads as running to a poll, but cancel() and running() treat it as finished.
"""
from __future__ import annotations

import logging
import re
import secrets
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Callable

from thesis_agent.assistant.messages import msg
from thesis_agent.assistant.thinking import (ThinkingContext, ThinkingReply, build_context, build_prompt, parse_reply,
                                             reply_sources)
from thesis_agent.assistant.types import Source
from thesis_agent.core.budget import BudgetExceeded, BudgetGuard
from thesis_agent.core.errors import ConfigError
from thesis_agent.core.guard import ConfidentialPaperError
from thesis_agent.core.policy import ProviderPolicyError, ensure_allowed
from thesis_agent.providers.base import LLMProvider, ProviderUnavailable
from thesis_agent.store.db import connect

log = logging.getLogger(__name__)
KEEP_JOBS = 20
SHORT_ERROR_CHARS = 240


class ThinkingBusy(Exception):
    """Another thinking job is still running."""


class ThinkingUnavailable(Exception):
    """Thinking cannot start (switched off, or no model chosen); the message is a plain note for the owner."""


def think(provider: LLMProvider, ctx: ThinkingContext, text: str, language: str, template: str,
          spoken_max: int = 0) -> ThinkingReply:
    """One model call: the prompt from the template and the material, the reply read and its citations checked.
    `spoken_max` is the optional spoken-reply cap (voice_max_spoken_chars; 0 = the whole reply is spoken)."""
    system, user = build_prompt(template, ctx, text, language)
    return parse_reply(provider.complete_json(system, user), ctx, language, spoken_max)


@dataclass
class ThinkingJob:
    id: str
    text: str
    language: str
    last_paper_ids: list[int]
    model: str
    state: str = "running"  # running | done | failed | cancelled
    reply_text: str = ""
    spoken: str = ""
    sources: tuple[Source, ...] = ()
    error: str | None = None
    cancel: threading.Event = field(default_factory=threading.Event)
    voice_originated: bool = False  # asked by voice: the finished reply may be read aloud
    read_aloud: bool | None = None  # True spoken; False not spoken because the voice was busy; None not attempted
    delivering: bool = False  # the result is being handed to `on_done`; no longer cancellable


@dataclass(frozen=True)
class ThinkingDone:
    """A finished job as handed to `on_done` (state "done" or "failed"; `spoken` is what may be said)."""
    id: str
    state: str
    spoken: str
    language: str
    voice_originated: bool


def short_error(text: str) -> str:
    """One plain sentence for speech: the first sentence of the message's last line (the specific reason)."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return ""
    first = re.split(r"(?<=[.!?])\s+", lines[-1], maxsplit=1)[0]
    if len(first) > SHORT_ERROR_CHARS:  # a long technical reason: keep the plain part before it
        first = first.split(": ", 1)[0].rstrip(".") + "."
    return first


class ThinkingJobs:
    def __init__(self, settings: Callable, fields: Callable, template: Callable,
                 make_provider: Callable[[str, str, object], LLMProvider] | None = None,
                 on_done: Callable[[ThinkingDone], bool | None] | None = None):
        """`settings`, `fields` and `template` are read when a job starts (app.state may be changed by tests).
        `on_done` is called from the job thread, with no lock held, when a job ends done or failed."""
        self._settings, self._fields, self._template = settings, fields, template
        self._make_provider = make_provider or _registry_provider
        self._on_done = on_done
        self._lock = threading.Lock()
        self._jobs: OrderedDict[str, ThinkingJob] = OrderedDict()
        self._running: str | None = None  # the job whose worker thread has not returned yet (the model slot)
        self._idle = threading.Event()
        self._idle.set()

    # ---- called by request handlers
    def start(self, text: str, language: str, last_paper_ids: list[int], page_model: str | None,
              voice_originated: bool = False) -> str:
        """Start a job and return its id. ThinkingUnavailable (plain note) or ThinkingBusy."""
        settings = self._settings()
        if not settings.thinking_enabled:
            raise ThinkingUnavailable(msg(language, "thinking_off"))
        model = settings.thinking_model or page_model or settings.llm_model
        if not model:
            raise ThinkingUnavailable(msg(language, "thinking_no_model"))
        with self._lock:
            if self._running is not None:
                busy = self._jobs.get(self._running)
                key = "thinking_busy" if busy is not None and busy.state == "running" else "thinking_finishing"
                raise ThinkingBusy(msg(language, key))
            job = ThinkingJob(secrets.token_hex(8), text, language, list(last_paper_ids), model,
                              voice_originated=voice_originated)
            self._jobs[job.id] = job
            while len(self._jobs) > KEEP_JOBS:
                self._jobs.popitem(last=False)
            self._running = job.id
            self._idle.clear()
        threading.Thread(target=self._run, args=(job,), name=f"thinking-{job.id}", daemon=True).start()
        return job.id

    def running(self, job_id: str | None) -> bool:
        """True while the job is still being thought about (not cancelled, not finished)."""
        with self._lock:
            job = self._jobs.get(job_id) if job_id else None
            return job is not None and job.state == "running" and not job.delivering

    def wait_idle(self, timeout: float | None = None) -> bool:
        """Wait until no worker thread holds the model slot (used by tests and at shutdown)."""
        return self._idle.wait(timeout)

    def get(self, job_id: str) -> dict:
        """KeyError for an unknown (or long forgotten) id."""
        with self._lock:
            return self._view(self._jobs[job_id])

    def cancel(self, job_id: str) -> dict:
        """A running job becomes "cancelled" at once; the slot is freed when its worker returns. A finished job
        is left as it is."""
        with self._lock:
            job = self._jobs[job_id]
            if job.state == "running" and not job.delivering:
                job.cancel.set()
                job.state = "cancelled"
            return self._view(job)

    def cancel_all(self) -> None:
        with self._lock:
            ids = [j.id for j in self._jobs.values() if j.state == "running" and not j.delivering]
        for job_id in ids:
            self.cancel(job_id)

    def _view(self, job: ThinkingJob) -> dict:
        return {"state": job.state, "text": job.reply_text, "spoken": job.spoken, "sources": job.sources,
                "label": msg(job.language, "thinking_label"), "error": job.error, "read_aloud": job.read_aloud}

    # ---- the job thread
    def _finish(self, job: ThinkingJob, state: str, text: str = "", spoken: str = "", sources=(),
                error: str | None = None) -> None:
        with self._lock:
            if job.state != "running":  # cancelled meanwhile: the late result is discarded
                return
            job.delivering = True  # from here on the job counts as finished: cancel() leaves it alone
        read_aloud = None
        if self._on_done is not None:  # NO lock is held here (see the lock order in the module docstring)
            try:
                read_aloud = self._on_done(ThinkingDone(job.id, state, spoken, job.language, job.voice_originated))
            except Exception:  # reading aloud is a courtesy: the reply is still shown
                log.exception("Could not hand the finished thinking job on.")
        with self._lock:
            job.state, job.reply_text, job.spoken, job.sources, job.error = state, text, spoken, tuple(sources), error
            job.read_aloud, job.delivering = read_aloud, False

    def _fail(self, job: ThinkingJob, text: str, error: str) -> None:
        self._finish(job, "failed", text, short_error(text), (), " ".join(error.split()))

    def _run(self, job: ThinkingJob) -> None:
        lang = job.language
        try:
            settings = self._settings()
            conn = connect(settings.db_path, check_same_thread=False)
            try:
                conn.execute("PRAGMA query_only=ON")  # thinking never writes
                ctx = build_context(conn, job.text, self._fields(), job.last_paper_ids,
                                    settings.thinking_max_context_chars)
                if not ctx.papers:
                    if ctx.missing:
                        note = msg(lang, "no_such_paper", id=ctx.missing[0])
                    elif ctx.unread:
                        note = msg(lang, "not_read", id=ctx.unread[0])
                    else:
                        note = msg(lang, "thinking_none_read")
                    return self._fail(job, note, note)
                if job.cancel.is_set():
                    return
                try:
                    provider = self._make_provider(settings.effective_thinking_provider, job.model, settings)
                except ConfigError as e:
                    return self._fail(job, msg(lang, "thinking_failed", reason=" ".join(str(e).split())), str(e))
                budget = BudgetGuard(conn, settings.monthly_cap_eur)
                try:
                    for pid in ctx.papers:
                        ensure_allowed(conn, provider, pid, budget)
                except (ConfidentialPaperError, BudgetExceeded, ProviderPolicyError) as e:
                    return self._fail(job, msg(lang, "thinking_refused", reason=str(e)), str(e))
                if provider.remote:  # spend is not metered for thinking yet: never send to a paid/remote model
                    note = msg(lang, "thinking_remote")
                    return self._fail(job, note, note)
                template = self._template()
            finally:
                conn.close()
            if job.cancel.is_set():
                return
            try:
                reply = think(provider, ctx, job.text, lang, template, settings.voice_max_spoken_chars)
            except ProviderUnavailable as e:
                note = msg(lang, "thinking_down") if "not running" in str(e).lower() else \
                    msg(lang, "thinking_failed", reason=str(e))
                return self._fail(job, msg(lang, "unknown") + "\n" + note, str(e))
            except ValueError as e:  # the reply could not be read
                return self._fail(job, msg(lang, "thinking_failed", reason=str(e)), str(e))
            if job.cancel.is_set():
                return
            self._finish(job, "done", reply.text, reply.spoken, reply_sources(ctx, reply.cited))
        except Exception as e:  # a bug must not leave the slot taken or the page polling forever
            log.exception("Thinking job failed.")
            reason = f"{type(e).__name__}: {e}"
            self._fail(job, msg(lang, "thinking_failed", reason=reason), reason)
        finally:
            with self._lock:
                if self._running == job.id:
                    self._running = None
                    self._idle.set()


def _registry_provider(name: str, model: str, settings) -> LLMProvider:
    from thesis_agent.providers.registry import make_provider
    return make_provider(name, model, settings)
