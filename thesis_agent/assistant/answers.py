"""Answers from stored, code-verified results (the CURRENT done run of each paper). Rule-based only: no model
calls, no network, never invented text. A field without a verified answer is "not stated"."""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import PurePath

from thesis_agent.assistant.messages import join_names, msg
from thesis_agent.assistant.resolve import (detect_language, normalise, paper_numbers, pick_option,
                                            refers_to_last, resolve_fields, resolve_papers)
from thesis_agent.assistant.types import Answer, Clarification, Source
from thesis_agent.core.schema import Claim, ExtractionRecord
from thesis_agent.fields import FieldSpec
from thesis_agent.store.runs import current_run, load_record

SPOKEN_MAX = 280
MAX_OPTIONS = 3
MAX_SPOKEN_NAMES = 3
SUMMARY_FIELDS = ("contribution", "main_results", "methodology")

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
    spoken: str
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
            return _paper_question(conn, clarification.text, fields, lang, last, forced=[rows[picked]])
    t = normalise(text)
    if _HELP.search(t):
        return _plain(msg(lang, "help"), lang, last)
    if _READ.search(t):
        return _read_list(conn, lang, last)
    term = _uses_term(text)
    if term:
        return _uses(conn, term, fields, lang, last)
    return _paper_question(conn, text, fields, lang, last)


# ---- one paper (or a few named ones) ----------------------------------------------------------------

def _paper_question(conn, text, fields, lang, last, forced=None) -> Answer:
    t = normalise(text)
    intent = "summary" if _SUMMARY.search(t) else "limitations" if _LIMITS.search(t) else None
    wanted = resolve_fields(text, fields) if intent is None else []
    if intent is None and wanted:
        intent = "fields"
    numbers = [] if forced else paper_numbers(text)
    rows = forced or resolve_papers(conn, text, list(last))
    missing = [n for n in numbers if n not in {r["id"] for r in rows}]
    if not rows:
        if missing:
            return _plain(msg(lang, "no_such_paper", id=missing[0]), lang, last)
        if intent is None:
            return _plain(msg(lang, "unknown"), lang, last)
        rows = _rows(conn, list(last))
        if not rows:
            return _ask(msg(lang, "which_paper"), lang, last)
    elif len(rows) > 1 and not forced and not numbers and not (last and refers_to_last(text)):
        shown = rows[:MAX_OPTIONS]
        names = [r["filename"] for r in shown]
        return _ask(msg(lang, "which_one", options=join_names(lang, names, "or")), lang, last,
                    options=tuple(names), clarification=Clarification(text, tuple(r["id"] for r in shown)),
                    spoken=msg(lang, "which_one", options=join_names(lang, [_spoken_name(r) for r in shown], "or")))
    if intent is None:
        return _ask(msg(lang, "what_about", id=rows[0]["id"]), lang, tuple(r["id"] for r in rows))
    blocks = [_about(conn, row, intent, wanted, fields, lang) for row in rows]
    blocks += [_Block(msg(lang, "no_such_paper", id=n), msg(lang, "no_such_paper", id=n)) for n in missing]
    return _combine(blocks, lang, tuple(r["id"] for r in rows))


def _about(conn, row, intent: str, wanted: list[FieldSpec], fields: list[FieldSpec], lang: str) -> _Block:
    pid = row["id"]
    run = current_run(conn, pid)
    if run is None:
        line = msg(lang, "not_read", id=pid)
        return _Block(line, line)
    record = load_record(conn, run["id"])
    if intent == "limitations":
        return _limitations(row, record, lang)
    if intent == "summary":
        by_name = {f.name: f for f in fields}
        specs = [by_name.get(n) or FieldSpec(name=n, label=n.replace("_", " ").capitalize(), group="-", question="-")
                 for n in SUMMARY_FIELDS]
        head = msg(lang, "summary_head", paper=_paper(row, lang))
        parts = [_field_block(row, record, f, lang, short=True) for f in specs]
        return _Block("\n".join([head] + [p.text for p in parts]),
                      _say([msg(lang, "summary_head", paper=_paper_short(row, lang))] + [p.spoken for p in parts]),
                      [s for p in parts for s in p.sources])
    parts = [_field_block(row, record, f, lang) for f in wanted]
    return _Block("\n".join(p.text for p in parts), _say([p.spoken for p in parts]),
                  [s for p in parts for s in p.sources])


def _field_block(row, record: ExtractionRecord, f: FieldSpec, lang: str, short: bool = False) -> _Block:
    claim = _verified(record.fields.get(f.name))
    if claim is None:
        line = msg(lang, "not_stated", id=row["id"], label=_label(f.label, lang))
        return _Block(line, line)
    src = Source(row["id"], row["filename"], f.name, f.label, tuple(claim.evidence))
    if short:
        head = msg(lang, "value_short", label=f.label, value=claim.value)
        spoken = head
    else:
        head = msg(lang, "value", paper=_paper(row, lang), label=f.label, value=claim.value)
        spoken = msg(lang, "value", paper=_paper_short(row, lang), label=f.label, value=claim.value)
    return _Block(head + "\n" + _quotes(src, lang), spoken, [src])


def _limitations(row, record: ExtractionRecord, lang: str) -> _Block:
    claims = [c for c in map(_verified, record.limitations) if c is not None]
    if not claims:
        line = msg(lang, "not_stated", id=row["id"], label=msg(lang, "limitations_label"))
        return _Block(line, line)
    label = msg(lang, "limitation_field")
    sources = [Source(row["id"], row["filename"], "limitation", label, tuple(c.evidence)) for c in claims]
    lines = [msg(lang, "limitations_head", paper=_paper(row, lang))]
    for c, s in zip(claims, sources):
        lines += [msg(lang, "item", value=c.value), _quotes(s, lang)]
    spoken = _say([msg(lang, "limitations_head", paper=_paper_short(row, lang))] + [c.value for c in claims])
    return _Block("\n".join(lines), spoken, sources)


# ---- across papers -----------------------------------------------------------------------------------

def _uses_term(text: str) -> str | None:
    for pattern in _USES:
        m = pattern.search(text.strip())
        if m:
            term = _ARTICLE.sub("", m.group("term").strip().strip("?.!\"'“”„ ").strip())
            term = " ".join(term.split())
            return term or None
    return None


def _uses(conn, term: str, fields: list[FieldSpec], lang: str, last) -> Answer:
    needle = term.casefold()
    labels = {f.name: f.label for f in fields}
    blocks: list[_Block] = []
    papers: list[sqlite3.Row] = []
    for row in conn.execute("SELECT * FROM papers ORDER BY id").fetchall():
        run = current_run(conn, row["id"])
        if run is None:
            continue
        record = load_record(conn, run["id"])
        found = [(name, labels.get(name, name), c) for name, c in record.fields.items()]
        found += [("limitation", msg(lang, "limitation_field"), c) for c in record.limitations]
        checked = [(n, lab, _verified(c)) for n, lab, c in found]
        hits = [(n, lab, c) for n, lab, c in checked if c is not None and needle in c.value.casefold()]
        for name, label, c in hits:
            src = Source(row["id"], row["filename"], name, label, tuple(c.evidence))
            line = msg(lang, "value", paper=_paper(row, lang), label=label, value=c.value)
            blocks.append(_Block(line + "\n" + _quotes(src, lang), "", [src]))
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

def _verified(claim: Claim | None) -> Claim | None:
    """Only code-verified claims with a value and at least one quote are ever shown."""
    if claim is None or not claim.verified or not claim.value.strip() or not claim.evidence:
        return None
    return claim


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


def _say(parts: list[str]) -> str:
    """Spoken parts as sentences: each ends with punctuation so speech pauses between them."""
    out = []
    for p in (" ".join(p.split()) for p in parts):
        if p:
            out.append(p if p[-1] in ".!?:…" else p + ".")
    return " ".join(out)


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
    return Answer(text="\n\n".join(b.text for b in blocks), spoken=_shorten(_say([b.spoken for b in blocks])),
                  language=lang, sources=tuple(s for b in blocks for s in b.sources), paper_ids=paper_ids)


def _plain(text: str, lang: str, paper_ids) -> Answer:
    return Answer(text=text, spoken=_shorten(text), language=lang, paper_ids=tuple(paper_ids))


def _ask(question: str, lang: str, paper_ids, options: tuple[str, ...] = (),
         clarification: Clarification | None = None, spoken: str | None = None) -> Answer:
    return Answer(text=question, spoken=_shorten(spoken or question), language=lang, question=question, options=options,
                  paper_ids=tuple(paper_ids), clarification=clarification)
