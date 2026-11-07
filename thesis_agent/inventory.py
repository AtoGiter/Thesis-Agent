"""Probe PDFs and record an inventory of a papers folder (read-only on the files)."""
import hashlib
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf as fitz
from langdetect import DetectorFactory, detect

DetectorFactory.seed = 0
SCANNED_CHARS_PER_PAGE = 100
LANG_SAMPLE_CHARS = 3000
MIN_CHARS_FOR_LANGUAGE = 50


@dataclass
class PdfProbe:
    pages: int | None
    text_chars: int
    language: str | None
    encrypted: bool
    readable: bool


@dataclass
class ScanReport:
    total: int
    new: int
    duplicates: int
    scanned: int
    unreadable: int
    by_language: dict[str, int] = field(default_factory=dict)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_pdf(path: Path) -> PdfProbe:
    """Never raises: any failure yields readable=False."""
    try:
        doc = fitz.open(path)
    except Exception:
        return PdfProbe(None, 0, None, False, False)
    try:
        if doc.needs_pass:
            return PdfProbe(doc.page_count, 0, None, True, False)
        text = "".join(page.get_text() for page in doc).strip()
        language = None
        if len(text) >= MIN_CHARS_FOR_LANGUAGE:
            try:
                language = detect(text[:LANG_SAMPLE_CHARS])
            except Exception:
                language = None
        return PdfProbe(doc.page_count, len(text), language, False, True)
    except Exception:
        return PdfProbe(None, 0, None, False, False)
    finally:
        doc.close()


def scan_folder(folder: Path, conn: sqlite3.Connection) -> ScanReport:
    folder = Path(folder)
    if not folder.is_dir():
        raise FileNotFoundError(f"Folder not found: {folder}")
    seen: set[str] = set()
    new = duplicates = 0
    for path in sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf"):
        try:
            sha = file_sha256(path)
        except OSError:
            continue
        if sha in seen:
            duplicates += 1
            continue
        seen.add(sha)
        if conn.execute("SELECT 1 FROM papers WHERE sha256 = ?", (sha,)).fetchone():
            continue
        probe = probe_pdf(path)
        is_scanned = int(
            probe.readable and bool(probe.pages) and probe.text_chars / probe.pages < SCANNED_CHARS_PER_PAGE
        )
        conn.execute(
            "INSERT INTO papers (sha256, path, filename, pages, text_chars, language, is_scanned, readable) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (sha, str(path.resolve()), path.name, probe.pages, probe.text_chars,
             probe.language, is_scanned, int(probe.readable)),
        )
        new += 1
    conn.commit()
    total, scanned, unreadable = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(is_scanned),0), COALESCE(SUM(1-readable),0) FROM papers"
    ).fetchone()
    by_language = {
        r["language"]: r["n"]
        for r in conn.execute(
            "SELECT language, COUNT(*) AS n FROM papers WHERE language IS NOT NULL GROUP BY language"
        )
    }
    return ScanReport(total, new, duplicates, scanned, unreadable, by_language)
