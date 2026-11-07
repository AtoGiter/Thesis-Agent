"""Probe PDFs and record an inventory of a papers folder (read-only on the files)."""
import hashlib
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf as fitz
from langdetect import DetectorFactory, detect

DetectorFactory.seed = 0
SCANNED_CHARS_PER_PAGE = 100
MIN_CHARS_FOR_LANGUAGE = 50
MAX_LANG_PAGES = 20
SCANNED_PAGE_SHARE = 0.25  # flag a file when this share of pages has no usable text


@dataclass
class PdfProbe:
    pages: int | None
    text_chars: int
    language: str | None
    encrypted: bool
    readable: bool
    low_text_pages: int = 0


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


def _dominant_language(page_texts: list[str]) -> str | None:
    """Majority vote over (up to MAX_LANG_PAGES evenly spaced) pages with enough text."""
    usable = [t for t in page_texts if len(t) >= MIN_CHARS_FOR_LANGUAGE]
    if len(usable) > MAX_LANG_PAGES:
        step = len(usable) / MAX_LANG_PAGES
        usable = [usable[int(i * step)] for i in range(MAX_LANG_PAGES)]
    votes: Counter[str] = Counter()
    for t in usable:
        try:
            votes[detect(t)] += 1
        except Exception:
            continue
    return votes.most_common(1)[0][0] if votes else None


def probe_pdf(path: Path) -> PdfProbe:
    """Never raises: any failure yields readable=False."""
    try:
        doc = fitz.open(path)
    except Exception:
        return PdfProbe(None, 0, None, False, False)
    try:
        if doc.needs_pass:
            return PdfProbe(doc.page_count, 0, None, True, False)
        page_texts = [page.get_text().strip() for page in doc]
        low = sum(1 for t in page_texts if len(t) < SCANNED_CHARS_PER_PAGE)
        return PdfProbe(
            doc.page_count, sum(len(t) for t in page_texts), _dominant_language(page_texts),
            False, True, low,
        )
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
        known = conn.execute("SELECT path FROM papers WHERE sha256 = ?", (sha,)).fetchone()
        if known:
            if not Path(known["path"]).exists():  # file moved or renamed: follow it, keep the label
                conn.execute(
                    "UPDATE papers SET path = ?, filename = ? WHERE sha256 = ?",
                    (str(path.resolve()), path.name, sha),
                )
            continue
        probe = probe_pdf(path)
        is_scanned = int(
            probe.readable and bool(probe.pages) and probe.low_text_pages / probe.pages >= SCANNED_PAGE_SHARE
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
