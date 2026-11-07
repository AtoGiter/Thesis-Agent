from pathlib import Path

import fitz
import pytest

from thesis_agent.db import connect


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
