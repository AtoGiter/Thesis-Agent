"""Parse a paper's PDF into per-page text, cached once per file (keyed by SHA-256)."""
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pymupdf


class ScannedPaperError(Exception):
    """The PDF has no text layer; OCR is not set up yet."""


@dataclass
class ParsedPaper:
    paper_id: int
    sha256: str
    pages: list[str]  # index 0 is page 1


def _extract_pages(path: Path) -> list[str]:
    """The single seam where a better parser (Docling) can replace PyMuPDF later."""
    doc = pymupdf.open(path)
    try:
        return [page.get_text() for page in doc]
    finally:
        doc.close()


def load_cached(cache_dir: Path, sha256: str) -> ParsedPaper | None:
    f = Path(cache_dir) / f"{sha256}.json"
    if not f.is_file():
        return None
    data = json.loads(f.read_text(encoding="utf-8"))
    return ParsedPaper(data["paper_id"], data["sha256"], data["pages"])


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
    (cache_dir / f"{row['sha256']}.json").write_text(
        json.dumps({"paper_id": parsed.paper_id, "sha256": parsed.sha256, "pages": parsed.pages},
                   ensure_ascii=False),
        encoding="utf-8",
    )
    conn.execute("UPDATE papers SET parsed_at = ? WHERE id = ?", (datetime.now().isoformat(), paper_id))
    conn.commit()
    return parsed
