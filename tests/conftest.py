from pathlib import Path

import pymupdf as fitz
import pytest

from thesis_agent.store.db import connect


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "test.db")
    yield c
    c.close()


def make_pdf(path: Path, text: str, pages: int = 1) -> Path:
    """Write a real text PDF; page i contains `text` followed by 'PAGE<i>'."""
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_textbox(fitz.Rect(50, 50, 550, 780), f"{text}\nPAGE{i + 1}", fontsize=10)
    doc.save(path)
    doc.close()
    return path


def make_scanned_pdf(path: Path) -> Path:
    """Write a PDF whose only page content is an image (no text layer)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    page = doc.new_page()
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 100, 100), False)
    pix.clear_with(200)
    page.insert_image(fitz.Rect(50, 50, 300, 300), pixmap=pix)
    doc.save(path)
    doc.close()
    return path


def make_encrypted_pdf(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    doc.new_page().insert_textbox(fitz.Rect(50, 50, 550, 780), "secret", fontsize=10)
    doc.save(path, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="u", owner_pw="o")
    doc.close()
    return path


EN = (
    "The model predictive controller minimizes primary energy consumption while "
    "maximizing the self-sufficiency of the plant by using linear programming. "
) * 6
DE = (
    "Der modellprädiktive Regler minimiert den Primärenergieverbrauch und erhöht "
    "gleichzeitig die Eigenversorgung der Anlage durch lineare Optimierung. "
) * 6


def make_mixed_pdf(path: Path, text_pages: int, image_pages: int) -> Path:
    """Text pages first, then image-only pages (e.g. a scanned article with a text cover)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    for i in range(text_pages):
        doc.new_page().insert_textbox(fitz.Rect(50, 50, 550, 780), f"{EN}\nPAGE{i + 1}", fontsize=10)
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 100, 100), False)
    pix.clear_with(200)
    for _ in range(image_pages):
        doc.new_page().insert_image(fitz.Rect(50, 50, 300, 300), pixmap=pix)
    doc.save(path)
    doc.close()
    return path


def make_lang_pdf(path: Path, texts: list[str]) -> Path:
    """One page per entry in `texts`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    for t in texts:
        doc.new_page().insert_textbox(fitz.Rect(50, 50, 550, 780), t, fontsize=10)
    doc.save(path)
    doc.close()
    return path
