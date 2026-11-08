"""Word export of the results (python-docx). To change the layout, edit this file only."""
import io
import re
import sqlite3
from datetime import date

from docx import Document
from docx.shared import Cm

from thesis_agent.fields import FieldSpec
from thesis_agent.stages.views import build_extraction_view
from thesis_agent.store.runs import current_run

NOT_STATED = "Not stated in this paper."
# Characters XML 1.0 cannot hold: control characters except tab and newline, lone surrogates, U+FFFE/U+FFFF.
_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")


def clean(text) -> str:
    """Safe for the document: no XML-illegal characters, every newline form becomes \\n (a line break)."""
    return _BAD.sub("", str(text if text is not None else "")).replace("\r\n", "\n").replace("\r", "\n")


def _day(iso) -> str:
    return (iso or "")[:10]


def _quotes(doc, evidence) -> None:
    for e in evidence:
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(1)
        p.add_run(clean(f"“{e['quote']}” (p. {e['page']})")).italic = True


def _header_line(view: dict) -> str:
    stats = view["stats"]
    line = (f"Read by {view['meta']['model']} · prompt {view['prompt_hash']} · {_day(view['meta']['created_at'])}"
            f" · {stats.get('verified', 0)} answers verified, {stats.get('rejected', 0)} rejected")
    return line + (f" · sector: {view['sector']}" if view["sector"] else "")


def _answer(doc, label: str, item: dict, include_evidence: bool, own_note_ok: bool) -> None:
    doc.add_paragraph().add_run(clean(label)).bold = True
    own = own_note_ok and item["value"] is None and item.get("own_note") is not None
    text = item["own_note"] if own else item["value"]
    if text is None:
        doc.add_paragraph(NOT_STATED)
    else:
        mark = " (my own note)" if own else " (edited by you)" if item["review"] == "edited" else ""
        doc.add_paragraph(clean(text) + mark)
    if item.get("note"):
        doc.add_paragraph(clean("Your note: " + item["note"]))
    if include_evidence:
        _quotes(doc, item["evidence"])


def build_docx(conn: sqlite3.Connection, paper_ids: list[int], fields: list[FieldSpec], *,
               include_evidence: bool = True, current_hash: str | None = None) -> tuple[bytes, list[int]]:
    """The .docx bytes and the ids skipped because the paper has no finished run. Papers in file-name order."""
    ids = list(dict.fromkeys(paper_ids))
    marks = ",".join("?" * len(ids))
    names = {r[0]: r[1] for r in conn.execute(f"SELECT id, filename FROM papers WHERE id IN ({marks})", ids)}
    ordered = sorted(ids, key=lambda i: (names.get(i, ""), i))
    doc = Document()
    doc.core_properties.title = "Thesis results"
    doc.core_properties.author = "Thesis Agent"
    doc.add_heading("Thesis results", 0)
    doc.add_paragraph(date.today().isoformat())
    skipped: list[int] = []
    for pid in ordered:
        run = current_run(conn, pid) if pid in names else None
        if run is None:
            skipped.append(pid)
            continue
        view = build_extraction_view(conn, pid, run["id"], fields, current_hash or run["prompt_hash"])
        doc.add_heading(clean(view["paper"]["filename"]), 2)
        header = doc.add_paragraph(clean(_header_line(view)))
        if view["out_of_date"]:
            header.add_run(" (older prompt)")
        for f in view["fields"]:
            _answer(doc, f["label"], f, include_evidence, own_note_ok=True)
        if view["limitations"]:
            doc.add_heading("Limitations", 3)
            for lim in view["limitations"]:
                mark = " (edited by you)" if lim["review"] == "edited" else ""
                doc.add_paragraph(clean(f"{lim['value']} [{lim['kind']}]{mark}"))
                if lim["note"]:
                    doc.add_paragraph(clean("Your note: " + lim["note"]))
                if include_evidence:
                    _quotes(doc, lim["evidence"])
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue(), skipped
