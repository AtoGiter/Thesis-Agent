import json

import pymupdf

from thesis_agent.stages.parse import page_tables_markdown, parse_paper, render_table
from tests.conftest import DE, EN, make_pdf
from thesis_agent.stages.ingest import scan_folder


class _Tab:
    def __init__(self, rows):
        self._rows = rows

    def extract(self):
        return self._rows


class _Page:
    def __init__(self, tables=None, error=None):
        self._tables, self._error = tables or [], error

    def find_tables(self):
        if self._error:
            raise self._error
        return type("T", (), {"tables": self._tables})()


def test_render_table_basic_markdown_with_header_separator():
    out = render_table([["a", "b"], ["1", "2"]])
    assert out.splitlines() == ["| a | b |", "| --- | --- |", "| 1 | 2 |"]


def test_render_table_none_cells_and_pipes_in_cells():
    out = render_table([["x |y", None], ["Runtime\n(days)", " 21  14 "]])
    assert out.splitlines() == ["| x \\|y |  |", "| --- | --- |", "| Runtime (days) | 21 14 |"]


def test_page_tables_markdown_from_fake_page_with_two_tables():
    page = _Page([_Tab([["a", "b"], ["1", "2"]]), _Tab([["c"], ["3"]])])
    out = page_tables_markdown(page)
    assert out.index("[[TABLE 1]]") < out.index("[[/TABLE]]") < out.index("[[TABLE 2]]")
    assert "| 1 | 2 |" in out and "| 3 |" in out and out.count("[[/TABLE]]") == 2


def test_find_tables_error_is_swallowed_for_that_page():
    assert page_tables_markdown(_Page(error=RuntimeError("boom"))) == ""


def test_real_pdf_with_ruled_table_yields_a_table_block(tmp_path, conn):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_textbox(pymupdf.Rect(72, 300, 520, 780), EN, fontsize=10)
    x0, y0, w, h = 72, 100, 100, 30
    cells = [["Case", "Hot", "Cold"], ["Runtime(days)", "21", "14"], ["Saving", "7.77%", "-36.35%"]]
    for r, row in enumerate(cells):
        for c, t in enumerate(row):
            rect = pymupdf.Rect(x0 + c * w, y0 + r * h, x0 + (c + 1) * w, y0 + (r + 1) * h)
            page.draw_rect(rect)
            page.insert_text((rect.x0 + 4, rect.y0 + 20), t, fontsize=10)
    (tmp_path / "papers").mkdir()
    doc.save(tmp_path / "papers" / "t.pdf")
    doc.close()
    scan_folder(tmp_path / "papers", conn)
    pid = conn.execute("SELECT id FROM papers").fetchone()[0]
    text = parse_paper(conn, pid, tmp_path / "cache").pages[0]
    assert "[[TABLE 1]]" in text and "[[/TABLE]]" in text
    assert "| Runtime(days) | 21 | 14 |" in text and "7.77%" in text and "-36.35%" in text


def test_old_cache_without_parser_version_is_reparsed(tmp_path, conn):
    (tmp_path / "papers").mkdir()
    make_pdf(tmp_path / "papers" / "a.pdf", EN)
    scan_folder(tmp_path / "papers", conn)
    row = conn.execute("SELECT id, sha256 FROM papers").fetchone()
    cache = tmp_path / "cache"
    cache.mkdir()
    f = cache / f"{row['sha256']}.json"
    f.write_text(json.dumps({"paper_id": row["id"], "sha256": row["sha256"], "pages": ["OLD"]}))
    parsed = parse_paper(conn, row["id"], cache)
    assert parsed.pages != ["OLD"] and "PAGE1" in parsed.pages[0]
    assert json.loads(f.read_text())["parser_version"] == 2


def test_render_table_rejoins_split_decimal_point():
    assert "| +7.77% |" in render_table([["d"], ["+7 .77%"]])
