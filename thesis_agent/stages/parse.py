"""Parse a paper's PDF into per-page text, cached once per file (keyed by SHA-256)."""
import json
import os
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pymupdf

PARSER_VERSION = 2  # bump when the parsed text changes; older caches are re-parsed once


class ScannedPaperError(Exception):
    """The PDF has no text layer; OCR is not set up yet."""


@dataclass
class ParsedPaper:
    paper_id: int
    sha256: str
    pages: list[str]  # index 0 is page 1


def render_table(rows: list[list[str | None]]) -> str:
    """Markdown rows with a header separator after the first row; cells whitespace-collapsed."""
    def cell(c: str | None) -> str:
        return " ".join((c or "").split()).replace("|", "\\|")

    lines = ["| " + " | ".join(cell(c) for c in row) + " |" for row in rows]
    if lines:
        lines.insert(1, "| " + " | ".join("---" for _ in rows[0]) + " |")
    return "\n".join(lines)


def page_tables_markdown(page) -> str:
    """Every table PyMuPDF finds on the page as a [[TABLE n]] block; "" if none or detection fails."""
    try:
        blocks = [f"[[TABLE {n}]]\n{render_table(t.extract())}\n[[/TABLE]]"
                  for n, t in enumerate(page.find_tables().tables, start=1)]
    except Exception:
        return ""
    return "\n".join(blocks)


def _page_text(page) -> str:
    text = page.get_text()
    tables = page_tables_markdown(page)
    return f"{text}\n{tables}\n" if tables else text


def _extract_pages(path: Path) -> list[str]:
    """The single seam where a better parser (Docling) can replace PyMuPDF later."""
    doc = pymupdf.open(path)
    try:
        return [_page_text(page) for page in doc]
    finally:
        doc.close()


def load_cached(cache_dir: Path, sha256: str) -> ParsedPaper | None:
    f = Path(cache_dir) / f"{sha256}.json"
    if not f.is_file():
        return None
    try:  # a corrupt, truncated or foreign cache file counts as missing: the paper is parsed again
        data = json.loads(f.read_text(encoding="utf-8"))
        version = data["parser_version"]
        if isinstance(version, bool) or not isinstance(version, int) or version < PARSER_VERSION:
            return None
        pages, paper_id, sha = data["pages"], data["paper_id"], data["sha256"]
        if not isinstance(pages, list) or not all(isinstance(p, str) for p in pages):
            return None
        return ParsedPaper(paper_id, sha, pages)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _write_cache(path: Path, payload: dict) -> None:
    """Write next to the target, then os.replace: a crash never leaves a half-written cache file."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def parse_paper(conn: sqlite3.Connection, paper_id: int, cache_dir: Path) -> ParsedPaper:
    row = conn.execute(
        "SELECT sha256, path, is_scanned, readable FROM papers WHERE id = ?", (paper_id,)
    ).fetchone()
    if row is None:
        raise KeyError(paper_id)
    if not row["readable"]:
        raise ValueError(f"Paper {paper_id} is unreadable (corrupt or password-protected).")
    if row["is_scanned"]:
        raise ScannedPaperError(f"Paper {paper_id} is a scan; OCR is not set up yet.")
    cached = load_cached(cache_dir, row["sha256"])
    if cached is not None:
        return cached
    parsed = ParsedPaper(paper_id, row["sha256"], _extract_pages(Path(row["path"])))
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    _write_cache(cache_dir / f"{row['sha256']}.json",
                 {"parser_version": PARSER_VERSION, "paper_id": parsed.paper_id, "sha256": parsed.sha256,
                  "pages": parsed.pages})
    conn.execute("UPDATE papers SET parsed_at = ? WHERE id = ?", (datetime.now().isoformat(), paper_id))
    conn.commit()
    return parsed
