"""build_docx: the Word export, read back with python-docx."""
import io
import time
from datetime import date

import pytest
from docx import Document

from thesis_agent.core.schema import Claim, Evidence, ExtractionRecord
from thesis_agent.fields import FieldSpec
from thesis_agent.stages.export_docx import build_docx, clean
from thesis_agent.store.reviews import add_own_note, add_review
from thesis_agent.store.runs import create_run, finish_run

FIELDS = [FieldSpec(name="solver", label="Solver", group="Method", question="Which solver?"),
          FieldSpec(name="horizon", label="Horizon", group="Method", question="Which horizon?"),
          FieldSpec(name="gap", label="Gap", group="Method", question="Which gap?")]


def claim(value, quote="the quote", page=2, kind="author-stated", verified=True, extra=()):
    ev = [Evidence(quote=quote, page=page), *[Evidence(quote=q, page=p) for q, p in extra]]
    return Claim(value=value, quote=quote, page=page, verified=verified, kind=kind, evidence=ev)


def add_paper(conn, filename):
    cur = conn.execute("INSERT INTO papers (sha256, path, filename) VALUES (?, ?, ?)",
                       (filename, "/x/" + filename, filename))
    conn.commit()
    return cur.lastrowid


def add_run(conn, pid, fields=None, limitations=(), sector="energy", model="qwen3:14b", h="abc123", status="done",
            stats=None):
    rec = ExtractionRecord(fields=fields if fields is not None else {"solver": claim("HiGHS"), "horizon": None, "gap": None},
                           limitations=list(limitations), sector=sector,
                           stats=stats if stats is not None else {"verified": 3, "rejected": 1})
    rid = create_run(conn, pid, "ollama", model, h)
    finish_run(conn, rid, status, rec, None)
    return rid


def texts(data):
    doc = Document(io.BytesIO(data))
    return doc, [p.text for p in doc.paragraphs]


def export(conn, ids, fields=FIELDS, **kw):
    data, skipped = build_docx(conn, ids, fields, **kw)
    doc, paras = texts(data)
    return doc, paras, skipped


def test_one_section_per_paper_with_field_labels_in_order(conn):
    a, b = add_paper(conn, "a.pdf"), add_paper(conn, "b.pdf")
    add_run(conn, a), add_run(conn, b)
    doc, paras, skipped = export(conn, [a, b])
    heads = [p.text for p in doc.paragraphs if p.style.name == "Heading 2"]
    assert heads == ["a.pdf", "b.pdf"] and skipped == []
    first = paras[paras.index("a.pdf"):paras.index("b.pdf")]
    labels = [t for t in first if t in ("Solver", "Horizon", "Gap")]
    assert labels == ["Solver", "Horizon", "Gap"]
    bold = [p.text for p in doc.paragraphs if p.runs and p.runs[0].bold]
    assert "Solver" in bold
    assert any(t.startswith("Read by qwen3:14b · prompt abc123 · ") and
               t.endswith("3 answers verified, 1 rejected · sector: energy") for t in paras)


def test_evidence_quotes_and_pages_present_when_included_and_absent_when_not(conn):
    a = add_paper(conn, "a.pdf")
    add_run(conn, a, {"solver": claim("HiGHS", "we use HiGHS", 4, extra=[("second passage", 7)]),
                      "horizon": None, "gap": None})
    _, with_ev, _ = export(conn, [a], include_evidence=True)
    joined = "\n".join(with_ev)
    assert "we use HiGHS" in joined and "p. 4" in joined and "second passage" in joined and "p. 7" in joined
    doc, without, _ = export(conn, [a], include_evidence=False)
    joined = "\n".join(without)
    assert "we use HiGHS" not in joined and "p. 4" not in joined and "HiGHS" in joined
    quotes = [p for p in doc.paragraphs if "p. " in p.text]
    assert quotes == []
    ev = [p for p in Document(io.BytesIO(build_docx(conn, [a], FIELDS)[0])).paragraphs if "we use HiGHS" in p.text][0]
    assert ev.paragraph_format.left_indent and ev.runs[0].italic


def test_edited_answer_shows_edited_value_and_is_marked(conn):
    a = add_paper(conn, "a.pdf")
    rid = add_run(conn, a)
    cid = conn.execute("SELECT id FROM claims WHERE run_id = ? AND field = 'solver'", (rid,)).fetchone()[0]
    add_review(conn, cid, "edit", "Gurobi", None)
    _, paras, _ = export(conn, [a])
    assert "Gurobi (edited by you)" in paras
    assert "HiGHS" not in "\n".join(paras)


def test_own_note_is_labelled(conn):
    a = add_paper(conn, "a.pdf")
    rid = add_run(conn, a)
    add_own_note(conn, rid, "gap", "I read it in table 2")
    _, paras, _ = export(conn, [a])
    assert "I read it in table 2 (my own note)" in paras
    i = paras.index("Gap")
    assert paras[i + 1] == "I read it in table 2 (my own note)"


def test_note_on_a_field_is_shown_as_your_note(conn):
    a = add_paper(conn, "a.pdf")
    rid = add_run(conn, a)
    cid = conn.execute("SELECT id FROM claims WHERE run_id = ? AND field = 'solver'", (rid,)).fetchone()[0]
    add_review(conn, cid, "note", None, "check page 5")
    _, paras, _ = export(conn, [a])
    assert "Your note: check page 5" in paras


def test_papers_without_a_finished_run_are_skipped_and_reported(conn):
    a, b, c = add_paper(conn, "a.pdf"), add_paper(conn, "b.pdf"), add_paper(conn, "c.pdf")
    add_run(conn, a)
    add_run(conn, b, status="failed")
    doc, paras, skipped = export(conn, [a, b, c])
    assert skipped == [b, c]
    assert "b.pdf" not in paras and "a.pdf" in paras


def test_german_umlauts_and_ligatures_survive(conn):
    a = add_paper(conn, "ä.pdf")
    add_run(conn, a, {"solver": claim("Prädiktive Regelung für Größe ﬁnden", "Übergänge ﬂießen", 1),
                      "horizon": None, "gap": None})
    _, paras, _ = export(conn, [a])
    joined = "\n".join(paras)
    assert "Prädiktive Regelung für Größe ﬁnden" in joined and "Übergänge ﬂießen" in joined and "ä.pdf" in paras


def test_control_characters_in_a_quote_do_not_crash_the_export(conn):
    a = add_paper(conn, "a.pdf")
    add_run(conn, a, {"solver": claim("val\x00ue\x0b", "bad\x00quo\x0bte\x1f\x0c ok", 3), "horizon": None, "gap": None})
    _, paras, _ = export(conn, [a])
    joined = "\n".join(paras)
    assert "badquote ok" in joined.replace("\n", "") and "value" in joined
    assert not any(ch in joined for ch in "\x00\x0b\x1f\x0c")


BAD = "\x00\x0b\x1f\x0c"


@pytest.mark.parametrize("where", ["note", "file name", "model name", "sector"])
def test_control_characters_in_any_text_do_not_crash_the_export(conn, where):
    a = add_paper(conn, "a" + BAD + ".pdf" if where == "file name" else "a.pdf")
    rid = add_run(conn, a, model="qw" + BAD + "en" if where == "model name" else "qwen3:14b",
                  sector="en" + BAD + "ergy" if where == "sector" else "energy")
    if where == "note":
        cid = conn.execute("SELECT id FROM claims WHERE run_id = ? AND field = 'solver'", (rid,)).fetchone()[0]
        add_review(conn, cid, "note", None, "che" + BAD + "ck")
    data, skipped = build_docx(conn, [a], FIELDS)
    assert skipped == []
    joined = "\n".join(p.text for p in Document(io.BytesIO(data)).paragraphs)
    assert not any(ch in joined for ch in BAD)
    assert {"note": "check", "file name": "a.pdf", "model name": "qwen", "sector": "energy"}[where] in joined


def test_field_subset_and_order_follow_the_arguments(conn):
    a = add_paper(conn, "a.pdf")
    add_run(conn, a)
    _, paras, _ = export(conn, [a], [FIELDS[2], FIELDS[0]])
    assert [t for t in paras if t in ("Solver", "Horizon", "Gap")] == ["Gap", "Solver"]


def test_out_of_date_paper_is_noted(conn):
    a, b = add_paper(conn, "a.pdf"), add_paper(conn, "b.pdf")
    add_run(conn, a, h="old"), add_run(conn, b, h="new")
    _, paras, _ = export(conn, [a, b], current_hash="new")
    old = [t for t in paras if t.startswith("Read by") and "prompt old" in t]
    new = [t for t in paras if t.startswith("Read by") and "prompt new" in t]
    assert "(older prompt)" in "\n".join(paras[paras.index("a.pdf"):paras.index("b.pdf")])
    assert old and new and "(older prompt)" not in "\n".join(paras[paras.index("b.pdf"):])


def test_not_stated_text_for_unanswered_field(conn):
    a = add_paper(conn, "a.pdf")
    add_run(conn, a)
    _, paras, _ = export(conn, [a])
    assert paras[paras.index("Horizon") + 1] == "Not stated in this paper."


def test_limitations_section_with_kind_labels(conn):
    a = add_paper(conn, "a.pdf")
    rid = add_run(conn, a, limitations=[claim("ignores losses", "no losses here", 5),
                                        claim("small data", "only ten", 6, kind="agent-inferred")])
    lid = conn.execute("SELECT id FROM claims WHERE run_id = ? AND field = 'limitation' ORDER BY id", (rid,)).fetchone()[0]
    add_review(conn, lid, "edit", "ignores all losses", None)
    doc, paras, _ = export(conn, [a])
    assert "Limitations" in paras
    tail = paras[paras.index("Limitations"):]
    assert "ignores all losses [author-stated] (edited by you)" in tail
    assert "small data [agent-inferred]" in tail
    assert any("no losses here" in t and "p. 5" in t for t in tail)
    _, bare, _ = export(conn, [a], include_evidence=False)
    assert not any("no losses here" in t for t in bare)


def test_papers_sorted_by_file_name(conn):
    ids = [add_paper(conn, n) for n in ("c.pdf", "a.pdf", "b.pdf")]
    for i in ids:
        add_run(conn, i)
    doc, _, _ = export(conn, ids)
    assert [p.text for p in doc.paragraphs if p.style.name == "Heading 2"] == ["a.pdf", "b.pdf", "c.pdf"]


def test_hostile_html_text_is_plain_text_in_the_document(conn):
    a = add_paper(conn, "a.pdf")
    add_run(conn, a, {"solver": claim("<img src=x onerror=alert(1)>", "<script>x</script>", 1), "horizon": None, "gap": None})
    data, _ = build_docx(conn, [a], FIELDS)
    _, paras = texts(data)
    assert "<img src=x onerror=alert(1)>" in paras
    assert any("<script>x</script>" in t for t in paras)


def test_document_has_core_properties_and_date(conn):
    a = add_paper(conn, "a.pdf")
    add_run(conn, a)
    data, _ = build_docx(conn, [a], FIELDS)
    doc, paras = texts(data)
    assert doc.core_properties.title == "Thesis results" and doc.core_properties.author == "Thesis Agent"
    assert paras[0] == "Thesis results" and paras[1] == date.today().isoformat()


def test_newlines_in_a_value_become_line_breaks(conn):
    a = add_paper(conn, "a.pdf")
    add_run(conn, a, {"solver": claim("line one\r\nline two\rline three"), "horizon": None, "gap": None})
    _, paras, _ = export(conn, [a])
    assert "line one\nline two\nline three" in paras


def test_large_export_of_50_papers_is_fast(conn):
    ids = []
    for i in range(50):
        pid = add_paper(conn, f"p{i:02d}.pdf")
        add_run(conn, pid, {f.name: claim(f"value {i} {f.name}", "quote " * 20, 3, extra=[("more", 4)]) for f in FIELDS},
                limitations=[claim("lim", "q", 1)])
        ids.append(pid)
    t0 = time.time()
    data, skipped = build_docx(conn, ids, FIELDS)
    assert time.time() - t0 < 15 and skipped == []
    doc = Document(io.BytesIO(data))
    assert len([p for p in doc.paragraphs if p.style.name == "Heading 2"]) == 50


def test_clean_strips_lone_surrogates_and_controls():
    assert clean("a\ud800b\x00c\x1fd\ufffee\tf\r\ng") == "abcde\tf\ng"
