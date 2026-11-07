"""Browser test: results panel with an expandable evidence window under each field."""
import json
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from playwright.sync_api import sync_playwright

from tests.conftest import make_lang_pdf
from tests.fakes import FakeProvider
from thesis_agent.api import create_app
from thesis_agent.config import Settings
from thesis_agent.store.db import connect
from thesis_agent.fields import load_fields
from thesis_agent.stages.extract import extract_paper
from thesis_agent.stages.ingest import scan_folder

PAGE = "Method. We solve a linear program with the HiGHS solver over a rolling horizon of twenty-four hours."


@pytest.fixture
def results_url(tmp_path):
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c")
    make_lang_pdf(tmp_path / "p" / "a.pdf", [PAGE])
    conn = connect(settings.db_path)
    scan_folder(tmp_path / "p", conn)
    reply = json.dumps({"fields": {"solver": {"value": "HiGHS", "evidence": [
        {"quote": "solve a linear program with the HiGHS solver", "page": 1}]}}, "limitations": [], "sector": None})
    extract_paper(conn, 1, FakeProvider([reply]), settings,
                  fields=load_fields(settings.fields_path), template=settings.template_path.read_text())
    conn.close()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(settings), host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            httpx.get(base + "/health")
            break
        except httpx.HTTPError:
            time.sleep(0.1)
    yield base
    server.should_exit = True


def test_evidence_is_hidden_until_the_arrow_is_clicked(results_url):
    with sync_playwright() as p:
        browser = p.chromium.launch()
        pg = browser.new_page()
        pg.goto(results_url)
        pg.click("text=View results")
        pg.wait_for_selector("#detail.on")
        solver = pg.locator(".field", has_text="solver").first
        assert "HiGHS" in solver.inner_text()
        quote = solver.locator("blockquote.quote")
        assert not quote.is_visible()
        solver.locator("details.evidence summary").click()
        assert quote.is_visible()
        assert "solve a linear program with the HiGHS solver" in quote.inner_text()
        assert "Page 1" in quote.inner_text()
        assert "Not stated in this paper." in pg.locator(".field", has_text="economics").first.inner_text()
        browser.close()
