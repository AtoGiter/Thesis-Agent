"""Answers from stored, code-verified results (the CURRENT done run of each paper). Rule-based only: no model
calls, no network, never invented text. A field without a verified answer is "not stated"."""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import PurePath

from thesis_agent.assistant.actions import ActionRequest, extract_request, parse_action
from thesis_agent.assistant.messages import join_names, msg
from thesis_agent.assistant.resolve import (detect_language, looks_like_pick, normalise, paper_numbers, pick_option,
                                            resolve_fields, resolve_papers_how)
from thesis_agent.assistant.types import Answer, Clarification, PendingAction, Source
from thesis_agent.assistant.values import RunValues, Value, run_values
from thesis_agent.fields import FieldSpec
from thesis_agent.store.runs import current_run

SPOKEN_MAX = 280
SPOKEN_VALUE_MAX = 200  # one spoken value, leaving room for "Paper N, Label: " and the review mark
MAX_OPTIONS = 3
MAX_SPOKEN_NAMES = 3
MAX_ALL_PAPERS = 5
SUMMARY_FIELDS = ("contribution", "main_results", "methodology")
_PRONOUNS = {"it", "its", "this", "that", "them", "these", "those", "they", "one", "es", "das", "dies", "diese",
             "dieses", "sie", "ihn", "ihm", "etwas", "something", "what", "was"}
_ALL_PAPERS = re.compile(r"\b(?:the papers|all (?:the |of the )?papers|each paper|every paper|all of them|"
                         r"alle (?:die )?paper\w*|allen paper\w*|die paper|jedes paper|den papern)\b")

_HELP = re.compile(r"^(?:help|hilfe)\b|\bwhat can (?:you|i) (?:do|ask|answer)\b|\bwas kannst du\b|"
                   r"\bwas kann ich (?:fragen|tun)\b")
_READ = re.compile(r"\bwhat (?:have|did) you read\b|\bwhich papers (?:are|have been|did you|have you|were)\b.*\bread\b|"
                   r"\bhow many papers\b|\bwas hast du gelesen\b|\bwelche paper\w* (?:hast du|sind|wurden)\b.*\bgelesen\b|"
                   r"\bwie viele paper")
_SUMMARY = re.compile(r"\bwhat(?:'s| is) new\b|\bsummar(?:ise|ize|y)\b|\boverview\b|\bwas ist neu\b|\bzusammenfass|"
                      r"\bfasse\b.*\bzusammen\b|\bworum geht|\bueberblick\b")
_LIMITS = re.compile(r"\blimitations?\b|\bweakness(?:es)?\b|\bshortcomings?\b|\beinschraenkung(?:en)?\b|"
                     r"\bschwaechen?\b|\blimitierung(?:en)?\b")
_USES = [
    re.compile(r"\bwhich\s+(?:papers?|studies|articles)\s+(?:use|uses|used|mention|mentions|apply|applies|employ|"
               r"employs|consider|considers|contain|contains|discuss|discusses|talk about|are about|include|"
               r"includes)\s+(?P<term>.+)", re.I | re.S),
    re.compile(r"\bwelche[nrs]?\s+(?:paper|papers|studien|artikel|arbeiten)\s+(?:nutzen|verwenden|benutzen|"
               r"erwähnen|erwaehnen|nennen|enthalten|betrachten|behandeln|setzen)\s+(?P<term>.+?)(?:\s+ein)?[\s?.!]*$",
               re.I | re.S),
]
_ARTICLE = re.compile(r"^(?:the|a|an|den|die|das|der|ein|eine|einen)\s+", re.I)


@dataclass
class _Block:
    text: str
    spoken: list[str]  # spoken sentences; each value sentence carries its own review mark
    sources: list[Source] = field(default_factory=list)


def answer(conn: sqlite3.Connection, text: str, fields: list[FieldSpec], language: str, last_paper_ids: list[int],
           clarification: Clarification | None = None) -> Answer:
    """Answer one question. `language` "en"/"de" is used as given; anything else is detected from the text.
    Pass the previous Answer's `clarification` so "the second one" picks from the papers offered; the caller
    stores the returned `paper_ids` as its new `last_paper_ids`."""
    lang = language if language in ("en", "de") else detect_language(text)
    last = tuple(last_paper_ids)
    if clarification is not None:
        rows = _rows(conn, list(clarification.paper_ids))
        picked = pick_option(text, [r["filename"] for r in rows])
        if picked is not None:
            asked = parse_action(clarification.text, lang, conn, list(last))
            if asked is not None and asked.kind == "extract":  # "extract the MPC paper" -> "the second one"
                return _action(conn, extract_request([rows[picked]]), clarification.text, lang, last)
            return _paper_question(conn, clarification.text, fields, lang, last, forced=[rows[picked]])
        if rows and looks_like_pick(text):  # "the fourth one" of three: ask the same question again
            return _which_one(clarification.text, rows, lang, last)
    request = parse_action(text, lang, conn, list(last))
    if request is not None:
        return _action(conn, request, text, lang, last)
    t = normalise(text)
    if _HELP.search(t):
        return _plain(msg(lang, "help"), lang, last, spoken=msg(lang, "help_spoken"))
    if _READ.search(t):
        return _read_list(conn, lang, last)
    term = _uses_term(text)
    if term is not None:
        if _vague(term):
            return _ask(msg(lang, "uses_what"), lang, last)
        return _uses(conn, term, fields, lang, last)
    return _paper_question(conn, text, fields, lang, last)


# ---- actions: only ever a question; the API layer acts after an explicit yes ------------------------

def _action(conn, request: ActionRequest, text: str, lang: str, last) -> Answer:
    if request.problem == "no_such_paper":
        return _plain(msg(lang, "no_such_paper", id=request.missing), lang, last)
    if request.problem == "which_paper":
        return _ask(msg(lang, "which_paper_extract"), lang, last)
    if request.problem == "ambiguous":
        return _which_one(text, _rows(conn, list(request.paper_ids)), lang, last)
    if request.problem in ("no_unread", "no_papers", "no_job"):
        return _plain(msg(lang, request.problem), lang, last)
    # The text is empty: the voice session adds the question "Shall I {description}?" and speaks it in full.
    return Answer(text="", spoken="", language=lang,
                  pending_action=PendingAction(request.description(lang), request.payload(lang)),
                  paper_ids=request.paper_ids or tuple(last))


# ---- one paper (or a few named ones) ----------------------------------------------------------------

def _paper_question(conn, text, fields, lang, last, forced=None) -> Answer:
    t = normalise(text)
    intent = "summary" if _SUMMARY.search(t) else "limitations" if _LIMITS.search(t) else None
    wanted = resolve_fields(text, fields) if intent is None else []
    if intent is None and wanted:
        intent = "fields"
    numbers = [] if forced else paper_numbers(text, strong_only=True)
    rows, how = (forced, "forced") if forced else resolve_papers_how(conn, text, list(last))
    missing = [n for n in numbers if n not in {r["id"] for r in rows}]
    if intent is not None and how in ("none", "last", "title") and _ALL_PAPERS.search(t):
        return _all_papers(conn, intent, wanted, fields, lang, last)
    if not rows:
        if missing:
            return _plain(msg(lang, "no_such_paper", id=missing[0]), lang, last)
        if intent is None:
            return _plain(msg(lang, "unknown"), lang, last)
        rows = _rows(conn, list(last))
        if not rows:
            return _ask(msg(lang, "which_paper"), lang, last)
    elif len(rows) > 1 and how == "title":
        return _which_one(text, rows[:MAX_OPTIONS], lang, last)
    if intent is None:
        return _ask(msg(lang, "what_about", id=rows[0]["id"]), lang, tuple(r["id"] for r in rows))
    blocks = [_about(conn, row, intent, wanted, fields, lang) for row in rows]
    blocks += [_Block(msg(lang, "no_such_paper", id=n), [msg(lang, "no_such_paper", id=n)]) for n in missing]
    return _combine(blocks, lang, tuple(r["id"] for r in rows))


def _which_one(text: str, shown: list[sqlite3.Row], lang: str, last) -> Answer:
    names = [r["filename"] for r in shown]
    return _ask(msg(lang, "which_one", options=join_names(lang, names, "or")), lang, last,
                options=tuple(names), clarification=Clarification(text, tuple(r["id"] for r in shown)),
                spoken=msg(lang, "which_one", options=join_names(lang, [_spoken_name(r) for r in shown], "or")))


def _all_papers(conn, intent: str, wanted: list[FieldSpec], fields: list[FieldSpec], lang: str, last) -> Answer:
    """A question about every paper ("which solver do the papers use"): one short block per read paper, at
    most five, then "and N more"."""
    papers = conn.execute("SELECT * FROM papers ORDER BY id").fetchall()
    read = [r for r in papers if current_run(conn, r["id"]) is not None]
    if not read:
        return _plain(msg(lang, "read_none", total=len(papers)) if papers else msg(lang, "no_papers"), lang, last)
    shown = read[:MAX_ALL_PAPERS]
    blocks = [_about(conn, row, intent, wanted, fields, lang) for row in shown]
    if len(read) > len(shown):
        more = msg(lang, "more_papers", n=len(read) - len(shown))
        blocks.append(_Block(more, [more]))
    return _combine(blocks, lang, tuple(r["id"] for r in shown))


def _about(conn, row, intent: str, wanted: list[FieldSpec], fields: list[FieldSpec], lang: str) -> _Block:
    pid = row["id"]
    run = current_run(conn, pid)
    if run is None:
        line = msg(lang, "not_read", id=pid)
        return _Block(line, [line])
    record = run_values(conn, run["id"])
    if intent == "limitations":
        return _limitations(row, record, lang)
    if intent == "summary":
        by_name = {f.name: f for f in fields}
        specs = [by_name.get(n) or FieldSpec(name=n, label=n.replace("_", " ").capitalize(), group="-", question="-")
                 for n in SUMMARY_FIELDS]
        head = msg(lang, "summary_head", paper=_paper(row, lang))
        parts = [_field_block(row, record, f, lang, short=True) for f in specs]
        return _Block("\n".join([head] + [p.text for p in parts]),
                      [msg(lang, "summary_head", paper=_paper_short(row, lang))] + [s for p in parts for s in p.spoken],
                      [s for p in parts for s in p.sources])
    parts = [_field_block(row, record, f, lang) for f in wanted]
    return _Block("\n".join(p.text for p in parts), [s for p in parts for s in p.spoken],
                  [s for p in parts for s in p.sources])


def _field_block(row, record: RunValues, f: FieldSpec, lang: str, short: bool = False) -> _Block:
    v = record.fields.get(f.name)
    if v is None:
        line = msg(lang, "not_stated", id=row["id"], label=_label(f.label, lang))
        return _Block(line, [line])
    src = _source(row, f.name, f.label, v)
    shown, said = _shown(v, lang), _shown(v, lang, spoken=True)
    if short:
        head = msg(lang, "value_short", label=f.label, value=shown)
        spoken = msg(lang, "value_short", label=f.label, value=said)
    else:
        head = msg(lang, "value", paper=_paper(row, lang), label=f.label, value=shown)
        spoken = msg(lang, "value", paper=_paper_short(row, lang), label=f.label, value=said)
    return _Block(_with_quotes(head, src, lang), [spoken], [src] if src else [])


def _limitations(row, record: RunValues, lang: str) -> _Block:
    if not record.limitations:
        line = msg(lang, "not_stated", id=row["id"], label=msg(lang, "limitations_label"))
        return _Block(line, [line])
    label = msg(lang, "limitation_field")
    lines = [msg(lang, "limitations_head", paper=_paper(row, lang))]
    sources: list[Source] = []
    for v in record.limitations:
        src = _source(row, "limitation", label, v)
        lines.append(_with_quotes(msg(lang, "item", value=_shown(v, lang)), src, lang))
        sources += [src] if src else []
    spoken = ([msg(lang, "limitations_head", paper=_paper_short(row, lang))]
              + [_shown(v, lang, spoken=True) for v in record.limitations])
    return _Block("\n".join(lines), spoken, sources)


def _shown(v: Value, lang: str, spoken: bool = False) -> str:
    """The value with the owner's mark: approved, your edit (with the model's value on screen), own note.
    Spoken: the VALUE is shortened first and the mark appended after it, so a long edit is never read aloud
    without "(your edit)"."""
    text = _shorten(v.text, SPOKEN_VALUE_MAX) if spoken else v.text
    if v.state == "approved":
        return text + msg(lang, "approved_mark")
    if v.state == "edited":
        return text + (msg(lang, "edited_mark_spoken") if spoken else msg(lang, "edited_mark", model=v.model_value))
    if v.state == "own_note":
        return text + msg(lang, "own_note_mark_spoken" if spoken else "own_note_mark")
    return text


def _source(row, name: str, label: str, v: Value) -> Source | None:
    """Only verified quotes become sources; for an edit they are marked as backing the model's value."""
    if not v.evidence:
        return None
    return Source(row["id"], row["filename"], name, label, v.evidence,
                  backs="model_value" if v.state == "edited" else "value")


def _with_quotes(line: str, src: Source | None, lang: str) -> str:
    if src is None:
        return line
    head = [msg(lang, "model_sources")] if src.backs == "model_value" else []
    return "\n".join([line] + head + [_quotes(src, lang)])


# ---- across papers -----------------------------------------------------------------------------------

def _uses_term(text: str) -> str | None:
    for pattern in _USES:
        m = pattern.search(text.strip())
        if m:
            term = _ARTICLE.sub("", m.group("term").strip().strip("?.!\"'“”„ ").strip())
            return " ".join(term.split())
    return None


def _vague(term: str) -> bool:
    """Too short or a pronoun ("which papers use it"): ask what to look for. Two-letter acronyms in capitals
    (PV, AI) are allowed."""
    if term.casefold() in _PRONOUNS:
        return True
    return len(term) < 2 or (len(term) == 2 and not term.isupper())


def _uses(conn, term: str, fields: list[FieldSpec], lang: str, last) -> Answer:
    needle = term.casefold()
    labels = {f.name: f.label for f in fields}
    blocks: list[_Block] = []
    papers: list[sqlite3.Row] = []
    for row in conn.execute("SELECT * FROM papers ORDER BY id").fetchall():
        run = current_run(conn, row["id"])
        if run is None:
            continue
        record = run_values(conn, run["id"])
        found = [(name, labels.get(name, name), v) for name, v in record.fields.items()]
        found += [("limitation", msg(lang, "limitation_field"), v) for v in record.limitations]
        hits = [(n, lab, v) for n, lab, v in found if needle in v.text.casefold()]
        for name, label, v in hits:
            src = _source(row, name, label, v)
            line = msg(lang, "value", paper=_paper(row, lang), label=label, value=_shown(v, lang))
            blocks.append(_Block(_with_quotes(line, src, lang), [], [src] if src else []))
        if hits:
            papers.append(row)
    if not papers:
        return _plain(msg(lang, "uses_none", term=term), lang, last)
    n = len(papers)
    head = msg(lang, "uses_head_one" if n == 1 else "uses_head_many", n=n, term=term)
    names = [_spoken_name(r) for r in papers[:MAX_SPOKEN_NAMES]]
    if n > MAX_SPOKEN_NAMES:
        names.append(msg(lang, "and_more", n=n - MAX_SPOKEN_NAMES))
        spoken_names = ", ".join(names)
    else:
        spoken_names = join_names(lang, names)
    spoken = msg(lang, "uses_spoken_one" if n == 1 else "uses_spoken", n=n, term=term, names=spoken_names)
    text = "\n".join([head] + [b.text for b in blocks])
    return Answer(text=text, spoken=_shorten(spoken), language=lang, sources=tuple(s for b in blocks for s in b.sources),
                  paper_ids=tuple(r["id"] for r in papers))


def _read_list(conn, lang: str, last) -> Answer:
    papers = conn.execute("SELECT * FROM papers ORDER BY id").fetchall()
    if not papers:
        return _plain(msg(lang, "no_papers"), lang, last)
    done = [r for r in papers if current_run(conn, r["id"]) is not None]
    if not done:
        return _plain(msg(lang, "read_none", total=len(papers)), lang, last)
    text = msg(lang, "read_some", done=len(done), total=len(papers),
               names=join_names(lang, [_paper(r, lang) for r in done]))
    shown = [_paper_short(r, lang) for r in done[:MAX_SPOKEN_NAMES]]
    if len(done) > MAX_SPOKEN_NAMES:
        shown.append(msg(lang, "and_more", n=len(done) - MAX_SPOKEN_NAMES))
    spoken = msg(lang, "read_some", done=len(done), total=len(papers), names=join_names(lang, shown))
    return Answer(text=text, spoken=_shorten(spoken), language=lang, paper_ids=last)


# ---- helpers ---------------------------------------------------------------------------------------

def _rows(conn, ids: list[int]) -> list[sqlite3.Row]:
    return [r for i in ids if (r := conn.execute("SELECT * FROM papers WHERE id = ?", (i,)).fetchone()) is not None]


def _paper(row, lang: str) -> str:
    return msg(lang, "paper", id=row["id"], name=row["filename"])


def _paper_short(row, lang: str) -> str:
    return msg(lang, "paper_short", id=row["id"])


def _label(label: str, lang: str) -> str:
    """English labels read lower case inside a sentence (acronyms kept); German nouns keep their capital."""
    return label if lang == "de" else " ".join(w if w.isupper() else w.lower() for w in label.split())


def _quotes(src: Source, lang: str) -> str:
    return "\n".join(msg(lang, "source", page=e.page, quote=e.quote) for e in src.evidence)


def _sentences(parts: list[str]) -> list[str]:
    """Spoken parts as sentences: each ends with punctuation so speech pauses between them."""
    out = []
    for p in (" ".join(p.split()) for p in parts):
        if p:
            out.append(p if p[-1] in ".!?:…" else p + ".")
    return out


def _fit(parts: list[str], lang: str, limit: int = SPOKEN_MAX) -> str:
    """Several spoken values: say as many WHOLE sentences as fit (each keeps its review mark), then "More on
    screen." instead of cutting the text in the middle of a value and losing a later "(your edit)"."""
    sentences = _sentences(parts)
    full = " ".join(sentences)
    if len(full) <= limit:
        return full
    more = msg(lang, "more_on_screen")
    said: list[str] = []
    for s in sentences:
        if len(" ".join(said + [s, more])) > limit:
            break
        said.append(s)
    if not said:  # even the first sentence is too long: shorten it, the value mark is already inside it
        return _shorten(sentences[0], limit - len(more) - 1) + " " + more
    return " ".join(said + [more])


def _spoken_name(row) -> str:
    """File name without its extension and with underscores as spaces, easier to listen to."""
    return " ".join(PurePath(row["filename"]).stem.replace("_", " ").split())


def _shorten(text: str, limit: int = SPOKEN_MAX) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    if " " in cut:
        cut = cut[: cut.rindex(" ")]
    return cut.rstrip(" ,;:") + "…"


def _combine(blocks: list[_Block], lang: str, paper_ids: tuple[int, ...]) -> Answer:
    return Answer(text="\n\n".join(b.text for b in blocks), spoken=_fit([s for b in blocks for s in b.spoken], lang),
                  language=lang, sources=tuple(s for b in blocks for s in b.sources), paper_ids=paper_ids)


def _plain(text: str, lang: str, paper_ids, spoken: str | None = None) -> Answer:
    return Answer(text=text, spoken=_shorten(spoken or text), language=lang, paper_ids=tuple(paper_ids))


def _ask(question: str, lang: str, paper_ids, options: tuple[str, ...] = (),
         clarification: Clarification | None = None, spoken: str | None = None) -> Answer:
    return Answer(text=question, spoken=_shorten(spoken or question), language=lang, question=question, options=options,
                  paper_ids=tuple(paper_ids), clarification=clarification)
