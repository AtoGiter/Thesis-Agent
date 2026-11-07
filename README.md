# thesis-agent

Web-based planner and synthesis agent for my B-Thesis on an Intelligent Energy
Management System (LP-based Model Predictive Control) for a ceramic brick plant.

Status: project setup. Design document comes next.

## Commands

- `python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"` : creates a private Python environment and installs the project into it.
- `.venv/bin/uvicorn thesis_agent.api:app --host 127.0.0.1 --port 8000` : starts the server on your Mac only; open http://127.0.0.1:8000/health to see it is alive.
- `.venv/bin/pytest` : runs all tests.
- Open http://127.0.0.1:8000/ while the server runs: the papers page (scan a folder, mark papers Confidential or OK to send).
- `THESIS_PAPERS_DIR="/path/to/pdfs" .venv/bin/uvicorn ...` : starts the server with your papers folder preset, so Scan folder needs no path typed.
- `.venv/bin/playwright install chromium` : one-time download of the test browser (about 100 MB), used to watch the page in a real browser window.

## Corpus status

First scan of Zotero storage (2026-11-07): 14 PDFs, all readable with a text layer, all English, 0 duplicates, 0 scanned. Papers are classified Confidential / OK to send on the papers page; nothing is sent to any API in this version.
