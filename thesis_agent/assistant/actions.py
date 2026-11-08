"""Requests to DO something: "extract paper 3", "read the food-plant paper", "extract all unread papers",
"cancel the job" (and German: "lies Paper drei", "alle ungelesenen Papers lesen", "Auftrag abbrechen").

Rule-based and pure: this module only reads the database. It never starts or cancels anything: the assistant
turns an ActionRequest into a pending action ("Shall I ...?"), and the API layer calls the job runner only after
an explicit yes/ja. The assistant never picks a provider or a policy; the job runner enforces both.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from thesis_agent.assistant.messages import join_names, msg
from thesis_agent.assistant.resolve import normalise, paper_numbers, resolve_papers_how
from thesis_agent.assistant.types import Answer
from thesis_agent.store.jobs import newest_active_job
from thesis_agent.store.runs import current_run

MAX_NAMES = 3  # file names listed in the question, then "and N more"


@dataclass(frozen=True)
class ActionRequest:
    kind: str  # "extract" or "cancel_job"
    paper_ids: tuple[int, ...] = ()
    description_en: str = ""  # spoken as "Shall I {description}?"
    description_de: str = ""  # spoken as "Soll ich {description}?"
    job_id: int | None = None  # cancel_job: the newest queued/running job when asked
    # Set when no action can be offered: "no_such_paper" (see `missing`), "which_paper", "ambiguous" (the papers
    # offered are in `paper_ids`), "no_unread", "no_papers" or "no_job".
    problem: str | None = None
    missing: int | None = None

    def description(self, language: str) -> str:
        return self.description_de if language == "de" else self.description_en

    def payload(self, language: str) -> dict:
        if self.kind == "cancel_job":
            return {"kind": "cancel_job", "job_id": self.job_id, "language": language}
        return {"kind": "extract", "paper_ids": list(self.paper_ids), "language": language}


# Polite openers before an imperative: "please", "can you", "bitte", "kannst du".
_LEAD = (r"^(?:(?:please|ok|okay|now|then|and|so|bitte|jetzt|dann|und|also)\s+)*"
         r"(?:(?:can|could|would|will)\s+you\s+|(?:kannst|koenntest|wuerdest)\s+du\s+)?(?:(?:please|bitte)\s+)?")
# "read me the solver" / "lies mir ... vor" ask to hear an answer: not an action.
_EXTRACT_START = re.compile(_LEAD + r"(?:extract|read(?!\s+(?:me|us|out|aloud|to))|start (?:reading|extracting)|"
                                    r"extrahiere|extrahier|(?:lies|lese)(?!\s+(?:mir|uns|vor)\b))\b")
# German puts the infinitive last: "Paper drei extrahieren", "alle ungelesenen Papers lesen", "kannst du ... lesen?"
_EXTRACT_END = re.compile(r"\b(?:extrahieren|lesen|einlesen)(?:\s+bitte)?\s*[.!?]*$")
_CANCEL = re.compile(
    r"\b(?:cancel|stop|abort|halt)\b(?:\s+\w+){0,3}?\s+(?:job|jobs|extraction|extracting|reading)\b"
    r"|\b(?:auftrag|job|extraktion)\b.*\b(?:abbrechen|stoppen|beenden|anhalten)\b"
    r"|\b(?:brich|breche|stoppe|stopp|beende)\b.*\b(?:auftrag|job|extraktion)\b")
# A question about reading ("has paper 3 been read?", "was hast du gelesen") is never an action.
_QUESTION = re.compile(r"^(?:what|which|how|why|who|where|when|has|have|had|did|does|is|are|were|"
                       r"welche\w*|was|wie|warum|wer|wo|wann|hast|habe|hat|wurde\w*|ist|sind|soll)\b")
_UNREAD = re.compile(r"\b(?:unread|not (?:yet )?(?:been )?read|ungelesen\w*|(?:noch )?nicht gelesen\w*)\b")
_ALL = re.compile(r"\b(?:all|every|each|alle\w*|jedes)\b")


def parse_action(text: str, language: str, conn: sqlite3.Connection,
                 last_paper_ids: list[int]) -> ActionRequest | None:
    """The action the text asks for, or None when it is not a request to act. Both languages are always
    understood (`language` only names the conversation's language); "it" / "this paper" mean `last_paper_ids`."""
    t = normalise(text).strip()
    if _QUESTION.match(t):
        return None
    if _CANCEL.search(t):
        job = newest_active_job(conn)
        return ActionRequest("cancel_job", (), msg("en", "cancel_job"), msg("de", "cancel_job"), job_id=job,
                             problem=None if job is not None else "no_job")
    if not (_EXTRACT_START.search(t) or _EXTRACT_END.search(t)):
        return None
    unread = bool(_UNREAD.search(t))
    if unread or (_ALL.search(t) and not paper_numbers(text)):
        papers = conn.execute("SELECT * FROM papers ORDER BY id").fetchall()
        rows = [r for r in papers if r["readable"] and not r["is_scanned"]]  # what the Jobs route reads for "all"
        if unread:
            rows = [r for r in rows if current_run(conn, r["id"]) is None]
        if not rows:
            return ActionRequest("extract", problem="no_unread" if papers else "no_papers")
        return extract_request(rows)
    rows, how = resolve_papers_how(conn, text, list(last_paper_ids))
    if how == "number":
        known = {r["id"] for r in rows}
        missing = [n for n in paper_numbers(text, strong_only=True) if n not in known]
        if missing:  # never offer only part of what was asked for
            return ActionRequest("extract", problem="no_such_paper", missing=missing[0])
    if how == "title" and len(rows) > 1:
        return ActionRequest("extract", tuple(r["id"] for r in rows[:MAX_NAMES]), problem="ambiguous")
    if not rows:
        return ActionRequest("extract", problem="which_paper")
    return extract_request(rows)


def extract_request(rows: list[sqlite3.Row]) -> ActionRequest:
    """An extract request for these paper rows, with its question in both languages."""
    return ActionRequest("extract", tuple(r["id"] for r in rows), _describe("en", rows), _describe("de", rows))


def _describe(lang: str, rows: list[sqlite3.Row]) -> str:
    if len(rows) == 1:
        return msg(lang, "extract_one", id=rows[0]["id"], name=rows[0]["filename"])
    names = [r["filename"] for r in rows[:MAX_NAMES]]
    if len(rows) > MAX_NAMES:
        listed = ", ".join(names) + " " + msg(lang, "and_more", n=len(rows) - MAX_NAMES)
    else:
        listed = join_names(lang, names)
    return msg(lang, "extract_many", n=len(rows), names=listed)


def choose_model_answer(language: str, paper_ids: tuple[int, ...]) -> Answer:
    """No model is chosen (in the page or in the settings): ask for one instead of offering the action."""
    text = msg(language, "choose_model")
    return Answer(text=text, spoken=text, language=language, paper_ids=tuple(paper_ids))
