# Foundation and Ingest Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local web server that scans a folder of PDFs, reports what is in it, lets the owner mark each paper confidential or unclassified, caches parsed text, and refuses to ever hand a non-cleared paper to an API caller.

**Architecture:** A Python package `thesis_agent` with one module per responsibility (config, db, inventory, guard, budget, parse, api) over a single SQLite file. FastAPI serves a JSON API and one plain HTML page. No model/API calls yet; the guards that will protect those calls are built first.

**Tech Stack:** Python 3.11, FastAPI, uvicorn, pydantic-settings, SQLite (stdlib `sqlite3`), PyMuPDF (`fitz`, inventory), Docling (parsing), langdetect, pytest, httpx.

**Spec:** `docs/superpowers/specs/2026-11-07-thesis-agent-design.md` (sections 4, 5, 5a, 6, 8 stage 1 and 2)

## Global Constraints

- Python 3.11 (installed at `/Library/Frameworks/Python.framework/Versions/3.11/bin/python3`); use a `.venv` in the repo root.
- PDFs, `.env`, `data/` are never committed (already in `.gitignore`).
- Papers must handle English and German.
- Every paper has a confidentiality state in `{"unreviewed","confidential","unclassified"}`; new papers start `unreviewed`.
- Only `unclassified` papers may ever be sent to an API. `unreviewed` and `confidential` are both blocked.
- **Free mode (owner's choice):** monthly API budget cap defaults to 0 euro (`monthly_cap_eur = 0.0`), enforced in code, so any paid API call is blocked until the owner raises it. The owner's eventual ceiling is 10 euro per month. Everything in this plan uses free, open-source tools only.
- Parsed text is cached once per paper (keyed by file SHA-256) and never re-parsed unless the file changes.
- Thesis PDFs are read, never moved or modified. The server binds to `127.0.0.1` only.
- The owner is a beginner: every task ends with a command the owner could run to see it working, and the README gets a "what this does" line for each new command.

## Review Focus

- Password-protected PDF: recorded as `readable=False`, scan does not crash.
- Corrupt or zero-byte PDF: same; counted under `unreadable`.
- Same PDF under two names or in two folders: stored once (SHA-256), counted under `duplicates`.
- Folder path with spaces and non-ASCII characters (the owner's Drive path is `Drive L1/Cell 2/...`): works.
- Re-running the scan after adding files: idempotent, existing classifications are never reset.
- A scanned PDF (no text layer): flagged `scanned`, not silently parsed to empty text.
- A paper whose title is mixed English and German: gets one dominant language, no crash.
- Empty or missing folder: clear error message, not a stack trace.

## File Structure

```
pyproject.toml                      dependencies, pytest config
README.md                           (modify) how to run, one line per command
thesis_agent/__init__.py
thesis_agent/config.py              Settings, get_settings
thesis_agent/db.py                  connect, schema
thesis_agent/inventory.py           probe_pdf, scan_folder, ScanReport
thesis_agent/guard.py               confidentiality rules
thesis_agent/budget.py              BudgetGuard
thesis_agent/parse.py               parse_paper (Docling, cached)
thesis_agent/api.py                 FastAPI app, routes, serves static page
thesis_agent/static/index.html      papers table and classify buttons
tests/conftest.py                   fixtures: tmp db, generated sample PDFs
tests/test_*.py                     one file per module
```

---

### Task 1: Project skeleton, settings, health endpoint

**Files:**
- Create: `pyproject.toml`, `thesis_agent/__init__.py`, `thesis_agent/config.py`, `thesis_agent/api.py`, `tests/test_api_health.py`
- Modify: `README.md`

**Interfaces:**
- Produces: `Settings(db_path: Path = Path("data/thesis.db"), cache_dir: Path = Path("data/cache"), papers_dir: Path | None = None, monthly_cap_eur: float = 0.0)` read from env prefix `THESIS_` and `.env`; `get_settings() -> Settings` (cached); `create_app(settings: Settings | None = None) -> FastAPI`; module-level `app = create_app()`.

- [ ] **Step 1: Write the failing test** `test_health_ok`: `TestClient(create_app(Settings(db_path=tmp/"t.db"))).get("/health").json() == {"status": "ok"}`; and `test_defaults`: `Settings().monthly_cap_eur == 0.0`.
- [ ] **Step 2: Create the environment.** Run `python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"` with dependencies fastapi, uvicorn, pydantic-settings, pymupdf, langdetect, docling (runtime) and pytest, httpx (dev) declared in `pyproject.toml`. Docling is large (several hundred MB); tell the owner this before installing.
- [ ] **Step 3: Run** `.venv/bin/pytest tests/test_api_health.py -v`. Expected: FAIL (module missing).
- [ ] **Step 4: Implement** `Settings`, `get_settings`, `create_app` with `GET /health`.
- [ ] **Step 5: Run** the same command. Expected: 2 passed.
- [ ] **Step 6: Verify by hand.** `.venv/bin/uvicorn thesis_agent.api:app --host 127.0.0.1 --port 8000`, open `http://127.0.0.1:8000/health`, expect `{"status":"ok"}`. Add the command and its meaning to README.
- [ ] **Step 7: Commit** `feat: project skeleton with health endpoint`.

### Task 2: SQLite storage

**Files:**
- Create: `thesis_agent/db.py`, `tests/conftest.py`, `tests/test_db.py`

**Interfaces:**
- Produces: `connect(db_path: Path) -> sqlite3.Connection` (creates parent dir and schema if missing, `row_factory = sqlite3.Row`, foreign keys on). Tables:
  - `papers(id INTEGER PK, sha256 TEXT UNIQUE NOT NULL, path TEXT NOT NULL, filename TEXT NOT NULL, pages INTEGER, text_chars INTEGER, language TEXT, is_scanned INTEGER NOT NULL DEFAULT 0, readable INTEGER NOT NULL DEFAULT 1, confidentiality TEXT NOT NULL DEFAULT 'unreviewed' CHECK (confidentiality IN ('unreviewed','confidential','unclassified')), parsed_at TEXT)`
  - `spend(id INTEGER PK, at TEXT NOT NULL, eur REAL NOT NULL, note TEXT NOT NULL)`
- `tests/conftest.py` fixtures: `conn` (temp db), `make_pdf(path, text, pages=1)` helper writing a real text PDF with PyMuPDF, `make_scanned_pdf(path)` writing a PDF page containing only an image.

- [ ] **Step 1: Write failing tests** `test_schema_created`, `test_confidentiality_default_is_unreviewed` (insert with no value, read back `'unreviewed'`), `test_confidentiality_check_rejects_bad_value` (`sqlite3.IntegrityError`), `test_sha256_unique`.
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_db.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `connect` with the schema above.
- [ ] **Step 4: Run** the same command. Expected: 4 passed.
- [ ] **Step 5: Commit** `feat: sqlite schema for papers and spend`.

### Task 3: PDF probe and folder inventory

**Files:**
- Create: `thesis_agent/inventory.py`, `tests/test_inventory.py`

**Interfaces:**
- Consumes: `connect`, tables from Task 2.
- Produces:
  - `PdfProbe` dataclass: `pages: int | None`, `text_chars: int`, `language: str | None`, `encrypted: bool`, `readable: bool`.
  - `probe_pdf(path: Path) -> PdfProbe` (never raises; failures yield `readable=False`).
  - `file_sha256(path: Path) -> str`.
  - `ScanReport` dataclass: `total: int` (distinct papers in db after scan), `new: int`, `duplicates: int`, `scanned: int`, `unreadable: int`, `by_language: dict[str, int]`.
  - `scan_folder(folder: Path, conn: sqlite3.Connection) -> ScanReport` (recursive, case-insensitive `.pdf`, raises `FileNotFoundError` with a plain message if the folder is missing). A paper is `is_scanned` when `text_chars / pages < 100`. Language from the first 3000 characters of text via `langdetect` (stored as `"en"`, `"de"`, or other code; `None` when no text). Seed `langdetect.DetectorFactory.seed = 0` for determinism.

- [ ] **Step 1: Write failing tests** using `make_pdf` and `make_scanned_pdf`: `test_probe_english_text` (`language == "en"`, `readable`), `test_probe_german_text` (`language == "de"`), `test_probe_scanned_has_low_text`, `test_probe_corrupt_file_unreadable` (random bytes named `x.pdf`), `test_probe_zero_byte_unreadable`, `test_probe_encrypted_pdf` (`encrypted is True`, `readable is False`), `test_scan_counts` (3 files: 1 en, 1 de, 1 scanned, expect `new == 3`, `scanned == 1`, `by_language == {"en": 1, "de": 1}`), `test_scan_duplicate_file_stored_once` (same bytes, two names: `total == 1`, `duplicates == 1`), `test_scan_is_idempotent_and_keeps_classification` (scan, set one paper `unclassified` by SQL, scan again, `new == 0` and the label is still `unclassified`), `test_scan_path_with_spaces_and_umlauts` (folder `"Drive L1/Cell 2/Prüfung"`), `test_scan_missing_folder_message` (`pytest.raises(FileNotFoundError, match="not found")`).
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_inventory.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `probe_pdf`, `file_sha256`, `scan_folder` as specified. Insert with `INSERT OR IGNORE` on `sha256`; never update `confidentiality` on an existing row.
- [ ] **Step 4: Run** the same command. Expected: all pass.
- [ ] **Step 5: Commit** `feat: pdf probe and folder inventory`.

### Task 4: Confidentiality guard

**Files:**
- Create: `thesis_agent/guard.py`, `tests/test_guard.py`

**Interfaces:**
- Consumes: `papers` table.
- Produces:
  - `Confidentiality = Literal["unreviewed", "confidential", "unclassified"]`.
  - `class ConfidentialPaperError(Exception)` (message names the paper id and its state).
  - `set_confidentiality(conn, paper_id: int, label: Confidentiality) -> None` (`ValueError` on unknown label, `KeyError` on unknown id).
  - `assert_sendable(conn, paper_id: int) -> None` (raises `ConfidentialPaperError` unless the label is `"unclassified"`; `KeyError` on unknown id).
  - `sendable_ids(conn) -> list[int]`.
  - Rule: **every future function that sends paper text to an API must call `assert_sendable` first.** State this in the module docstring.

- [ ] **Step 1: Write failing tests:** `test_unreviewed_blocked`, `test_confidential_blocked`, `test_unclassified_allowed`, `test_unknown_id_raises_keyerror`, `test_bad_label_raises_valueerror`, `test_sendable_ids_only_unclassified`, `test_label_can_be_tightened_back_to_confidential`.
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_guard.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the functions above.
- [ ] **Step 4: Run** the same command. Expected: all pass.
- [ ] **Step 5: Commit** `feat: confidentiality guard (default deny)`.

### Task 5: Budget guard

**Files:**
- Create: `thesis_agent/budget.py`, `tests/test_budget.py`

**Interfaces:**
- Consumes: `spend` table, `Settings.monthly_cap_eur`.
- Produces:
  - `class BudgetExceeded(Exception)` (message states cap, spent, and requested amounts in euro).
  - `class BudgetGuard(conn: sqlite3.Connection, cap_eur: float, now: Callable[[], datetime] = datetime.now)` with `spent_this_month() -> float` (calendar month of `now()`), `remaining() -> float`, `check(estimated_eur: float) -> None` (raises when `spent + estimated > cap`), `record(eur: float, note: str) -> None`.

- [ ] **Step 1: Write failing tests:** `test_check_passes_under_cap`, `test_check_blocks_when_estimate_exceeds_remaining` (spent 9.50, estimate 0.60, `BudgetExceeded`), `test_exact_cap_allowed` (spent 9.00, estimate 1.00 passes), `test_spend_resets_next_month` (inject `now`), `test_record_accumulates`, `test_negative_amounts_rejected` (`ValueError`).
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_budget.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `BudgetGuard`; store `at` as ISO timestamp from the injected clock.
- [ ] **Step 4: Run** the same command. Expected: all pass.
- [ ] **Step 5: Commit** `feat: monthly budget guard`.

### Task 6: Cached PDF parsing

**Files:**
- Create: `thesis_agent/parse.py`, `tests/test_parse.py`

**Interfaces:**
- Consumes: `papers` row, `Settings.cache_dir`.
- Produces:
  - `ParsedPaper` dataclass: `paper_id: int`, `sha256: str`, `pages: list[str]` (index 0 is page 1).
  - `parse_paper(conn, paper_id: int, cache_dir: Path) -> ParsedPaper`. Cache file `cache_dir/<sha256>.json`. If it exists, load it and do not parse again. Scanned papers raise `ScannedPaperError` (message says OCR is not set up yet). Sets `papers.parsed_at`. Uses Docling, one text string per page. If Docling cannot give per-page text, fall back to PyMuPDF text for that page.
  - `load_cached(cache_dir: Path, sha256: str) -> ParsedPaper | None`.

- [ ] **Step 1: Write failing tests:** `test_parse_returns_one_string_per_page` (3-page generated PDF, `len(pages) == 3`, page 2 contains its marker word), `test_parse_writes_cache`, `test_second_call_does_not_reparse` (monkeypatch the Docling converter with a counter; counter stays 1), `test_scanned_paper_raises`, `test_parse_german_umlauts_survive` (page text contains `"Wärmespeicher"`).
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_parse.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `parse_paper` and `load_cached`. Keep the Docling call behind a small private function so the test can replace it.
- [ ] **Step 4: Run** the same command. Expected: all pass.
- [ ] **Step 5: Commit** `feat: cached pdf parsing`.

### Task 7: API routes and papers page

**Files:**
- Modify: `thesis_agent/api.py`
- Create: `thesis_agent/static/index.html`, `tests/test_api_papers.py`

**Interfaces:**
- Consumes: `scan_folder`, `set_confidentiality`, `Settings`.
- Produces routes (JSON):
  - `POST /scan` body `{"folder": str | null}` (null uses `Settings.papers_dir`; neither set gives HTTP 400 "No papers folder set"); returns `ScanReport` as a dict; missing folder gives HTTP 404 with the plain message.
  - `GET /papers` returns a list of `{id, filename, pages, language, is_scanned, readable, confidentiality}` ordered by filename.
  - `POST /papers/{id}/confidentiality` body `{"label": "confidential" | "unclassified" | "unreviewed"}`; returns the updated row; unknown id is 404; bad label is 422.
  - `GET /` serves `static/index.html`: a table of papers with a "Scan folder" button, a count summary (total, scanned, unreadable, by language, how many still `unreviewed`), and per-row buttons "Confidential" and "OK to send". Plain HTML and `fetch`, no framework.
- The API never returns file contents or absolute paths.

- [ ] **Step 1: Write failing tests:** `test_scan_then_list` (generated folder with 2 PDFs), `test_scan_without_folder_is_400`, `test_scan_missing_folder_is_404`, `test_classify_updates_row`, `test_classify_unknown_id_404`, `test_classify_bad_label_422`, `test_list_hides_absolute_paths` (response text does not contain the tmp folder path), `test_index_page_served` (`GET /` returns 200 and contains `"Scan folder"`).
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_api_papers.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the routes and the page.
- [ ] **Step 4: Run** the whole suite `.venv/bin/pytest -v`. Expected: all pass.
- [ ] **Step 5: Verify by hand.** Start the server (Task 1 command), open `http://127.0.0.1:8000/`, scan a small test folder, and mark one paper confidential. Confirm the summary updates.
- [ ] **Step 6: Commit** `feat: scan and classify papers through the web page`.

### Task 8: First real scan (owner session)

**Files:**
- Modify: `README.md`

- [ ] **Step 1:** With the owner, choose the real papers folder (Zotero storage or an exported folder) and start the server with `THESIS_PAPERS_DIR` set to it.
- [ ] **Step 2:** Run the scan from the page. Record the totals (count, scanned, unreadable, languages) in the README under "Corpus status", without file names of confidential papers.
- [ ] **Step 3:** Owner classifies a first batch of papers. Confirm the `unreviewed` count falls.
- [ ] **Step 4: Commit** `docs: record first corpus inventory`; push to GitHub.

---

## Self-review notes

- **Spec coverage:** stage 1 (skeleton) is Task 1; stage 2 (ingest, parsed cache) is Tasks 3 and 6; the confidential flag and default deny (5a) is Task 4; the budget cap in code (5a) is Task 5; the inventory scan before extraction (5a) is Tasks 3, 7 and 8. Deferred to later plans: Zotero metadata import, OCR for scanned papers, extraction, quote verification, matrix, chat, planner, voice, new-paper queue, hosting.
- **Types:** `Confidentiality` labels, `papers` columns, and `Settings` fields are named identically in Tasks 1 to 7.
- **Proportion:** each task gives signatures, test names and values; no function bodies.
