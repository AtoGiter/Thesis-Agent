# Modular Architecture Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the extraction tool into layers where fields, prompts, providers and UI are editable data or small modules, with run history, background jobs, in-UI review and a documented recipe for every kind of change.

**Architecture:** Keep FastAPI + SQLite + plain-JS UI. Move code into layers (`core`, `providers`, `stages`, `store`, `jobs`, `api`) in one mechanical step, then change behaviour one shippable task at a time. Fields and prompts become files under `config/`; results move to normalised tables with numbered migrations; extraction saves per chunk and runs as a background job.

**Tech Stack:** Python 3.11, FastAPI, SQLite, pydantic, PyYAML (new), pytest, Playwright (tests), plain ES modules (no build step).

**Spec:** `docs/superpowers/specs/2026-11-08-modular-architecture-design.md` (builds on `2026-11-07-thesis-agent-design.md`). Branch from `evidence-view`.

## Global Constraints

- Every model claim keeps a verbatim quote with page, verified by code; a claim with no verified passage is rejected. Verification cannot be configured away.
- Confidential or unreviewed papers never reach a remote provider; a remote provider is blocked while `monthly_cap_eur = 0` (ceiling 10 EUR/month). Policy sits around every provider call and is not configurable.
- Results in tables must be readable by the model: tables are rendered as Markdown blocks and table rows are quotable, verified cell by cell (Task 3A).
- Free mode default. English and German papers. Quotes stay in the paper's language.
- No JavaScript build step or framework; UI is plain ES modules loaded by the browser. All UI text is set with `textContent`, never `innerHTML`.
- Prompt version is a content hash of `config/prompts/system.md` + `config/fields.yaml`, never a hand-typed number.
- Human edits live in `reviews`, never over the model's claim; a note without a quote is labelled "my own note" and is excluded from the verified count.
- One background job runs at a time.
- Existing API paths keep working (as aliases) until the UI uses `/api/v1`.
- The owner is a beginner: each new command or setting is added to README with one plain-English line.
- Stage files with explicit paths (`git add <path>`), never `git add -A` (a stray `Thesis-Agent/` clone sits in the repo folder). No `git push` unless the owner says so.
- After every task: `.venv/bin/pytest -q -W ignore` passes in full.

## Review Focus

1. `fields.yaml` with a typo, duplicate name, duplicate question or empty question: the server and CLI stop with one plain message naming the file and the field (Task 2).
2. Server killed or model times out mid-paper: the job shows as `interrupted`, and re-running resumes at the first unfinished chunk, not from the start (Tasks 7, 8).
3. Migrations run twice, or on the owner's real database that already holds extractions: idempotent, no row lost, imported records identical (Tasks 4, 5).
4. A field question is edited while papers are already extracted: those papers are marked out of date, never silently mixed with new-prompt results (Task 13).
5. A quote or value containing `<script>` or HTML: shown as plain text (Tasks 10, 11).
6. A re-extraction after the owner edited a claim: the old run and its edits stay viewable; the new run starts without edits (Task 12).
7. Fields edited in the UI while a job is running: the running job uses the fields it started with (Task 13).
9. A table whose cells contain `|`, `None`, or numbers with `%` or a minus sign; `find_tables` failing on a page: the page still reads, no crash, a changed number in a quoted row is rejected (Task 3A).
8. Word export with a control character in a quote, a paper with no finished run, or nothing selected: no crash, skipped papers reported, empty selection refused (Task 15).

---

## File Structure

```
config/fields.yaml, config/pipeline.yaml, config/prompts/system.md
thesis_agent/core/        schema.py quotes.py guard.py budget.py policy.py
thesis_agent/providers/   base.py ollama.py registry.py
thesis_agent/stages/      ingest.py parse.py chunking.py prompts.py extract.py
thesis_agent/store/       db.py migrations.py migrations/*.sql|*.py runs.py reviews.py
thesis_agent/jobs/        runner.py
thesis_agent/api/         app.py routes_papers.py routes_jobs.py routes_fields.py routes_review.py
thesis_agent/config.py    Settings (+ pipeline.yaml overrides)   thesis_agent/fields.py  fields.yaml loader
thesis_agent/static/      index.html css/tokens.css css/components.css js/{api,store,router}.js js/components/*.js js/views/*.js
ARCHITECTURE.md  docs/decisions/  scripts/check
thesis_agent/stages/export_docx.py  thesis_agent/api/routes_export.py
```

---

### Task 1: Layer the code (mechanical move) and start ARCHITECTURE.md

**Files:** move with `git mv`, update imports in `thesis_agent/` and `tests/` only; create `ARCHITECTURE.md`, `docs/decisions/0001-no-js-build-step.md`, `scripts/check`.

**Interfaces:**
- Produces: import paths `thesis_agent.core.{schema,quotes,guard,budget,policy}`, `thesis_agent.providers.{base,ollama}`, `thesis_agent.stages.{ingest,parse,chunking,prompts,extract}`, `thesis_agent.store.db`, `thesis_agent.api.app` (`app`, `create_app` unchanged). `llm.py` splits: `LLMProvider`, `ProviderUnavailable` -> `providers/base.py`; `OllamaProvider` -> `providers/ollama.py`; `ensure_allowed` -> `core/policy.py`. `inventory.py` -> `stages/ingest.py`. `uvicorn thesis_agent.api.app:app` replaces `thesis_agent.api:app`.

- [ ] **Step 1:** Add `tests/test_layout.py::test_layer_modules_import` importing every path above, and `test_core_imports_nothing_above_it` (parse `core/*.py` with `ast`; assert no import of `providers`, `stages`, `store`, `jobs`, `api`).
- [ ] **Step 2:** Run it; expect ImportError.
- [ ] **Step 3:** Move and split the files, fix every import, keep behaviour identical. `thesis_agent/api/__init__.py` re-exports `app` and `create_app` so the old uvicorn path still works.
- [ ] **Step 4:** `scripts/check` runs `.venv/bin/pytest -q -W ignore`. `ARCHITECTURE.md` gets the layer diagram, the dependency rule (`api -> jobs -> stages -> providers/store -> core`) and an empty "Recipes" section; the decision record states why there is no build step. README: new uvicorn path and `scripts/check`.
- [ ] **Step 5:** Run `scripts/check`: all 194+ tests pass. Commit `refactor: layer the code`.

### Task 2: Fields as data (`config/fields.yaml`)

**Files:** Create `config/fields.yaml`, `thesis_agent/fields.py`, `tests/test_fields.py`; modify `pyproject.toml` (add `pyyaml`).

**Interfaces:**
- Produces: `FieldSpec` (pydantic: `name: str`, `label: str`, `group: str`, `question: str`, `hint: str = ""`, `enabled: bool = True`); `load_fields(path: Path) -> list[FieldSpec]` (enabled fields, file order); `class ConfigError(Exception)`; `Settings.fields_path: Path = Path("config/fields.yaml")`.
- `fields.yaml` is generated from the current 16 entries of `FIELD_NAMES` / `FIELD_QUESTIONS` (labels from the names, groups "whole paper" and "model details").

- [ ] **Step 1:** Tests: `test_shipped_fields_file_matches_current_16_fields`; `test_duplicate_name_raises_config_error` (message contains the file name and the duplicated name); `test_duplicate_question_raises`; `test_empty_question_raises`; `test_unknown_key_raises` (e.g. `quesiton:`); `test_disabled_field_is_left_out`; `test_missing_file_raises_with_plain_message`.
- [ ] **Step 2:** Run; expect failures.
- [ ] **Step 3:** Implement `load_fields` with `yaml.safe_load` and pydantic `extra="forbid"`; wrap every error in `ConfigError` naming the file and field. Write `config/fields.yaml`.
- [ ] **Step 4:** Run `tests/test_fields.py`: pass. No other code uses it yet.
- [ ] **Step 5:** ARCHITECTURE.md recipe "Add or reword a field: edit `config/fields.yaml`". Commit `feat: fields as data`.

### Task 3: Prompt template file and hash version

**Files:** Create `config/prompts/system.md`; modify `thesis_agent/stages/prompts.py`, `thesis_agent/core/schema.py`, `thesis_agent/stages/extract.py`, `thesis_agent/stages/extract_cli` (`thesis_agent/extract_cli.py`), tests that import `FIELD_NAMES`, `FIELD_QUESTIONS`, `PROMPT_VERSION`.

**Interfaces:**
- Consumes: `load_fields`, `FieldSpec` (Task 2).
- Produces: `build_system_prompt(template: str, fields: list[FieldSpec], sectors: tuple[str, ...]) -> str` (fills `{fields}` and `{sectors}`); `prompt_hash(template: str, fields: list[FieldSpec]) -> str` (first 8 hex of sha256 over the template and every enabled field's name and question); `build_user_prompt(chunk)` unchanged; `ExtractionRecord.empty(field_names: list[str])`; `extract_paper(..., fields: list[FieldSpec], template: str)`; stored `prompt_version` column now holds the hash. `FIELD_NAMES`, `FIELD_QUESTIONS`, `PROMPT_VERSION`, `SYSTEM_PROMPT` are removed; `ExtractionRecord` accepts any field names.

- [ ] **Step 1:** Tests: `test_hash_changes_when_a_question_changes`; `test_hash_changes_when_template_changes`; `test_hash_ignores_disabled_fields`; `test_hash_is_stable_across_calls`; `test_prompt_lists_every_enabled_field_question_once`; `test_extract_uses_fields_passed_in` (a 2-field list yields a record with exactly those keys); update existing prompt and extract tests to the new signatures.
- [ ] **Step 2:** Run; expect failures.
- [ ] **Step 3:** Move the current system prompt text into `config/prompts/system.md` with the two placeholders; implement the two functions; thread `fields` and `template` through `extract_paper` and the CLI (load once at start, `ConfigError` printed as one line, exit 2).
- [ ] **Step 4:** `scripts/check` passes.
- [ ] **Step 5:** README: "edit `config/fields.yaml` or `config/prompts/system.md`; the version updates by itself". Recipe "Change the prompt". Commit `feat: prompt template file and hash version`.

### Task 3A: Read tables as well as running text

**Files:** Modify `thesis_agent/stages/parse.py`, `thesis_agent/stages/chunking.py`, `thesis_agent/core/quotes.py`, `config/prompts/system.md`; create `tests/test_parse_tables.py`; modify `tests/test_chunking.py`, `tests/test_quotes.py`, `tests/test_prompts.py`.

**Interfaces:**
- Produces: `render_table(rows: list[list[str | None]]) -> str` and `page_tables_markdown(page) -> str` in `stages/parse.py`. For every table PyMuPDF's `page.find_tables()` finds, the page text gets an appended block `[[TABLE n]]` + Markdown rows (`| a | b |`, header separator after the first row, cells whitespace-collapsed, `None` -> empty, `|` inside a cell escaped as `\|`) + `[[/TABLE]]`. The original flattened page text stays as it is (numbers may then appear twice; that is accepted). A failure inside `find_tables` for one page is swallowed for that page only.
- `chunking.make_chunks`: a `[[TABLE n]]...[[/TABLE]]` block is never cut in the middle; an over-long page splits at block boundaries first.
- `core/quotes.verify_quote`: a quote that contains `|` is a table-row quote. It verifies when every non-empty cell of the quoted row appears, in order, in ONE row of a table block on that page (cells compared with the existing normalisation, numbers exact). Quotes without `|` keep the strict rule. The 20-character minimum still applies to the whole quote.
- System prompt gains one rule (and the template keeps its two placeholders): parts marked `[[TABLE n]]` are tables rendered as Markdown; results and comparisons are often only there; read the column headers; a row may be quoted exactly as shown; always state what a number compares (for example baseline versus new) and its unit.

- [ ] **Step 1:** Tests: `test_render_table_basic_markdown_with_header_separator`; `test_render_table_none_cells_and_pipes_in_cells`; `test_page_tables_markdown_from_fake_page_with_two_tables`; `test_find_tables_error_is_swallowed_for_that_page`; `test_real_pdf_with_ruled_table_yields_a_table_block` (draw a ruled table with PyMuPDF in the test; if the library cannot detect it, say so in the report and keep the fake-page tests); `test_table_block_never_split_across_chunks`; `test_table_row_quote_verifies_when_all_cells_in_one_row`; `test_table_row_quote_with_one_number_changed_is_rejected` ("21" -> "22"); `test_table_row_cells_must_be_in_order`; `test_cells_from_different_rows_do_not_verify`; `test_quote_without_pipe_still_strict`; `test_percent_and_minus_signs_in_cells_survive`; `test_prompt_explains_table_blocks`.
- [ ] **Step 2:** Run; expect failures.
- [ ] **Step 3:** Implement in the files above.
- [ ] **Step 4:** `scripts/check` passes. Then, from the main checkout's data (read-only), print the Markdown for page 10 of paper 5 (`~/thesis-agent/data/thesis.db`, paper id 5) into the report; it must contain a row with the `Runtime(days)` values 21 and 14 and the `7.77%` figure.
- [ ] **Step 5:** ARCHITECTURE.md note under "Add a stage": tables are rendered in `parse.py`. Commit `feat: read tables as markdown blocks`.

### Task 4: Migration runner with a baseline

**Files:** Create `thesis_agent/store/migrations.py`, `thesis_agent/store/migrations/001_baseline.sql`, `tests/test_migrations.py`; modify `thesis_agent/store/db.py`.

**Interfaces:**
- Produces: `apply_migrations(conn: sqlite3.Connection) -> list[str]` (names applied this call); table `schema_version(name TEXT PRIMARY KEY, applied_at TEXT)`; `connect(path)` calls `apply_migrations`. Migration files are `NNN_name.sql` (run in order) or `NNN_name.py` exposing `run(conn)`.
- `001_baseline.sql` creates `papers` and `extractions` exactly as today (`CREATE TABLE IF NOT EXISTS`), so an existing database is simply recorded as at 001.

- [ ] **Step 1:** Tests: `test_fresh_database_gets_all_tables`; `test_second_call_applies_nothing`; `test_existing_database_with_papers_keeps_rows_and_records_baseline`; `test_failed_migration_rolls_back_and_is_not_recorded`; `test_migrations_run_in_numeric_order`.
- [ ] **Step 2:** Run; expect failures.
- [ ] **Step 3:** Implement with one transaction per migration file.
- [ ] **Step 4:** `scripts/check` passes.
- [ ] **Step 5:** Recipe "Change the database: add a numbered file in `store/migrations/`". Commit `feat: numbered migrations`.

### Task 5: Normalised result tables and import of existing records

**Files:** Create `store/migrations/002_runs_claims.sql`, `store/migrations/003_import_records.py`, `thesis_agent/store/runs.py`, `tests/test_runs_store.py`.

**Interfaces:**
- Tables: `runs(id, paper_id, provider, model, prompt_hash, status CHECK IN ('running','done','failed','interrupted','skipped_long','skipped_scanned'), error, sector, stats_json, started_at, finished_at)`; `claims(id, run_id, field, kind, value, position, verified, supporting_note)` where `field` is a field name or `'limitation'`; `evidence(id, claim_id, quote, page, position)`; `chunk_results(run_id, chunk_index, raw_json, PRIMARY KEY(run_id, chunk_index))`; `reviews(id, claim_id, action CHECK IN ('approve','edit','note'), edited_value, note, created_at)`.
- `runs.py`: `create_run(conn, paper_id, provider, model, prompt_hash) -> int`; `finish_run(conn, run_id, status, record: ExtractionRecord | None, error: str | None) -> None`; `save_record(conn, run_id, record) -> None`; `load_record(conn, run_id) -> ExtractionRecord`; `current_run(conn, paper_id) -> sqlite3.Row | None` (latest run with status `done`); `list_runs(conn, paper_id) -> list[sqlite3.Row]`.
- `003` copies every `extractions` row into one `runs` row (+ claims, evidence from `record_json`, including old single quote/page claims as one evidence row). `extractions` is left in place, unused.

- [ ] **Step 1:** Tests: `test_record_round_trips_through_tables` (save then load equals original, evidence order kept); `test_current_run_is_latest_done`; `test_failed_run_never_becomes_current`; `test_import_copies_existing_extractions_exactly`; `test_import_twice_creates_no_duplicates`; `test_old_style_claim_without_evidence_imports_one_evidence_row`.
- [ ] **Step 2:** Run; expect failures.
- [ ] **Step 3:** Implement SQL and `runs.py`; the import records itself in `schema_version` so it runs once.
- [ ] **Step 4:** `scripts/check` passes.
- [ ] **Step 5:** Commit `feat: normalised runs, claims, evidence`.

### Task 6: Extraction writes runs; readers use `current_run`

**Files:** Modify `stages/extract.py`, `api/app.py` (extraction and papers routes), `extract_cli.py`, `tests/test_extract.py`, `tests/test_api_extraction.py`.

**Interfaces:**
- Consumes: Task 5 `runs.py`, Task 3 hash.
- `extract_paper(...)` signature unchanged; it now calls `create_run` before the first model call, `finish_run` at the end; the skip-if-unchanged check compares `prompt_hash` and `model` of `current_run`. `load_extraction(conn, paper_id)` returns `load_record(current_run)`. Skipped/failed statuses are stored as runs (`skipped_long`, `skipped_scanned`, `failed`); an unreadable PDF stores nothing, as today. `GET /papers/{id}/extraction` also returns `run_id`, `prompt_hash` and `out_of_date: bool` (`prompt_hash` differs from the current hash).

- [ ] **Step 1:** Update existing tests to read runs instead of `extractions`; add `test_rerun_creates_new_run_and_keeps_old` (two rows in `runs`, `current_run` is the newer), `test_failed_extraction_leaves_previous_current_run_untouched`, `test_extraction_endpoint_marks_out_of_date_after_prompt_change`.
- [ ] **Step 2:** Run; expect failures.
- [ ] **Step 3:** Implement; stop writing to `extractions`.
- [ ] **Step 4:** `scripts/check` passes.
- [ ] **Step 5:** Commit `feat: extraction creates runs with history`.

### Task 7: Per-chunk saving and resume

**Files:** Modify `stages/extract.py`, `store/runs.py`, `tests/test_extract.py`.

**Interfaces:**
- `runs.py`: `save_chunk(conn, run_id, index, raw_json: str) -> None`; `load_chunks(conn, run_id) -> dict[int, str]`; `find_resumable(conn, paper_id, model, prompt_hash) -> sqlite3.Row | None` (latest `interrupted` or `failed` run with the same model and hash).
- `extract_paper` saves each chunk's raw model JSON as soon as it is parsed; on `ProviderUnavailable` it sets the run `interrupted` (not `failed`) and returns status `failed` with the message; a later call with the same model and hash reuses that run, skips saved chunks (no model call for them) and merges all chunks as before.

- [ ] **Step 1:** Tests: `test_timeout_on_third_chunk_marks_run_interrupted_and_keeps_two_chunks`; `test_resume_calls_model_only_for_unfinished_chunks` (FakeProvider call count == chunks left); `test_resume_result_equals_uninterrupted_result`; `test_resume_not_used_when_prompt_hash_changed`; `test_force_ignores_saved_chunks`.
- [ ] **Step 2:** Run; expect failures.
- [ ] **Step 3:** Implement; merge logic stays in one function used by both paths.
- [ ] **Step 4:** `scripts/check` passes.
- [ ] **Step 5:** Commit `feat: save chunks and resume interrupted runs`.

### Task 8: Background jobs and API v1 jobs

**Files:** Create `thesis_agent/jobs/runner.py`, `store/migrations/004_jobs.sql`, `thesis_agent/api/routes_jobs.py`, `tests/test_jobs.py`, `tests/test_api_jobs.py`; modify `api/app.py`.

**Interfaces:**
- Table `jobs(id, type, params_json, status CHECK IN ('queued','running','done','failed','cancelled','interrupted'), progress_json, error, created_at, finished_at)`.
- `JobRunner(db_path: Path, settings: Settings)`: `start() -> None` (worker thread; marks leftover `running` jobs `interrupted` first), `stop() -> None`, `enqueue(job_type: str, params: dict) -> int`, `get(job_id) -> dict`, `cancel(job_id) -> None`. Job type `extract` with params `{paper_ids: list[int], model: str, force: bool}`; progress `{paper: int, papers: int, chunk: int, chunks: int, current: str}`. Fields and template are loaded at job start and held for the whole job.
- Routes: `POST /api/v1/jobs` -> `{id}`; `GET /api/v1/jobs`; `GET /api/v1/jobs/{id}`; `POST /api/v1/jobs/{id}/cancel`. The runner uses a provider factory passed into `create_app(settings, provider_factory=None)` so tests inject `FakeProvider`.

- [ ] **Step 1:** Tests: `test_enqueued_job_runs_to_done_with_fake_provider`; `test_two_jobs_run_one_after_the_other`; `test_progress_reports_paper_and_chunk`; `test_cancel_stops_between_chunks_and_keeps_saved_chunks`; `test_running_job_at_startup_becomes_interrupted`; `test_job_keeps_the_fields_it_started_with` (rewrite `fields.yaml` mid-job; run's `prompt_hash` is the start hash); `test_confidential_paper_with_remote_provider_fails_the_job_with_policy_message`; API tests for the four routes.
- [ ] **Step 2:** Run; expect failures.
- [ ] **Step 3:** Implement runner (single thread, one `sqlite3` connection per thread) and routes; `extract_cli` stays and calls `extract_paper` directly.
- [ ] **Step 4:** `scripts/check` passes.
- [ ] **Step 5:** Recipe "Add a job type". README: how to start extraction from the page. Commit `feat: background jobs`.

### Task 9: API v1 with response models and aliases

**Files:** Create `api/routes_papers.py`; modify `api/app.py`; create `tests/test_api_contract.py`.

**Interfaces:**
- All routes live under `/api/v1/...` with pydantic response models (`PaperOut`, `ExtractionOut`, `FieldOut`, `EvidenceOut`, `JobOut`, `RunOut`); the old paths (`/papers`, `/scan`, `/papers/{id}/extraction`, `/papers/{id}/confidentiality`, `/papers/confidentiality`, `/pick-folder`, `/health`) are registered as aliases of the same handlers. New: `GET /api/v1/papers/{id}/runs -> list[RunOut]` and `?run_id=` on the extraction route.

- [ ] **Step 1:** Contract tests pin exact key sets: `test_paper_out_keys`, `test_extraction_out_keys`, `test_job_out_keys`, `test_old_paths_return_the_same_json_as_v1`, `test_openapi_lists_v1_routes`, `test_extraction_for_chosen_run_id`.
- [ ] **Step 2:** Run; expect failures.
- [ ] **Step 3:** Move handlers into routers and declare `response_model`s; register aliases.
- [ ] **Step 4:** `scripts/check` passes.
- [ ] **Step 5:** ARCHITECTURE.md: "the API contract is the tests in `tests/test_api_contract.py`". Commit `refactor: api v1 contract`.

### Task 10: UI shell, tokens and the Papers view as modules

**Files:** Create `static/css/tokens.css`, `static/css/components.css`, `static/js/{api,store,router}.js`, `static/js/components/{chip,dialog}.js`, `static/js/views/papers.js`; rewrite `static/index.html` as a shell; serve `/static`.

**Interfaces:**
- `api.js`: `get(path)`, `post(path, body)`, `put(path, body)`, `patch(path, body)` (throws `Error(detail)`); `router.js`: `register(route: string, view: (params) => void)`, `go(route)`, hash routes `#/papers`, `#/papers/{id}`, `#/fields`, `#/jobs`; `store.js`: `state` plus `subscribe(fn)`; every colour, size, radius, font lives as a CSS variable in `tokens.css` with light and dark values; `components/el.js`-style helper `el(tag, cls, text)` uses `textContent` only.
- Behaviour of the Papers view is unchanged.

- [ ] **Step 1:** The existing `tests/test_ui_selection.py` and `tests/test_ui_evidence.py` are the parity tests. Add `test_no_inline_script_or_style_in_shell` (index.html has no `<style>` and its only `<script>` is `type="module"` with `src`), `test_tokens_define_dark_mode`, `test_quote_with_html_renders_as_text` (a claim quote `<img src=x onerror=...>` appears as text, no `img` element).
- [ ] **Step 2:** Run; new tests fail.
- [ ] **Step 3:** Split the page; no logic changes beyond moving code.
- [ ] **Step 4:** `scripts/check` passes (selection and evidence tests included).
- [ ] **Step 5:** Recipes "Restyle: edit `tokens.css`" and "Add a view". Show the owner the page in a headed Playwright window. Commit `refactor: ui as modules and tokens`.

### Task 11: Results and Jobs views, start extraction from the page

**Files:** Create `static/js/views/{results,jobs}.js`, `static/js/components/{field-card,evidence-window,job-bar}.js`; modify `views/papers.js`; tests `tests/test_ui_results.py`.

**Interfaces:**
- Results view `#/papers/{id}`: header (model, prompt hash, date, counts), a run picker (`<select>` of `GET /api/v1/papers/{id}/runs`), an "out of date" notice when `out_of_date`, one `field-card` per field (name, question, value, `evidence-window` = native `<details>` with the quotes and pages), limitations. Papers view gets an **Extract** button per paper and **Extract selected**; `job-bar` polls `GET /api/v1/jobs/{id}` every 2 s and shows "paper 2 of 14, chunk 3 of 5" with Cancel. Jobs view lists jobs.

- [ ] **Step 1:** Browser tests (with `provider_factory` fake): `test_extract_button_runs_job_and_shows_progress_then_results`; `test_run_picker_switches_between_two_runs`; `test_out_of_date_notice_after_fields_change`; `test_cancel_button_stops_job`; `test_evidence_stays_hidden_until_arrow_click` (moved from earlier test).
- [ ] **Step 2:** Run; expect failures.
- [ ] **Step 3:** Implement views and components.
- [ ] **Step 4:** `scripts/check` passes.
- [ ] **Step 5:** README. Headed demo for the owner. Commit `feat: results and jobs views`.

### Task 12: Review and edit (human corrections)

**Files:** Create `store/reviews.py`, `api/routes_review.py`, `static/js/components/review-bar.js`, `tests/test_reviews.py`, `tests/test_ui_review.py`; modify `ExtractionOut` and `field-card`.

**Interfaces:**
- `reviews.py`: `add_review(conn, claim_id: int, action: str, edited_value: str | None = None, note: str | None = None) -> int`; `effective_value(conn, claim_id) -> str` (latest `edit`, else model value). `PATCH /api/v1/claims/{claim_id}/review` body `{action: "approve"|"edit"|"note", edited_value?, note?}`. `FieldOut` gains `claim_id`, `model_value`, `review: "none"|"approved"|"edited"`, `own_note: str | None`. A `note` action on a field with no claim creates an own-note claim (no evidence, `verified = 0`) excluded from `stats.verified`.

- [ ] **Step 1:** Tests: `test_edit_keeps_model_value_and_shows_edited_value`; `test_approve_marks_reviewed`; `test_own_note_has_no_evidence_and_is_not_counted_verified`; `test_new_run_starts_without_reviews_and_old_run_keeps_them`; `test_edit_requires_non_empty_value`; browser `test_edit_then_model_said_toggle_shows_original`.
- [ ] **Step 2:** Run; expect failures.
- [ ] **Step 3:** Implement store, route and UI (Approve, Edit, "model said" toggle).
- [ ] **Step 4:** `scripts/check` passes.
- [ ] **Step 5:** Commit `feat: review and edit claims`.

### Task 13: Fields editor and out-of-date indicators

**Files:** Create `api/routes_fields.py`, `static/js/views/fields.js`, `tests/test_api_fields.py`, `tests/test_ui_fields.py`; add `Settings.template_path`.

**Interfaces:**
- `GET /api/v1/fields -> {fields: list[FieldSpec], prompt_hash: str, out_of_date_papers: int}`; `PUT /api/v1/fields` body `{fields: list[FieldSpec]}`: validates with the Task 2 rules, writes `config/fields.yaml` atomically (temp file then rename), returns the new hash; a validation problem returns 422 with the same plain message as `ConfigError`. The Papers view shows an "out of date" chip for papers whose current run has an older `prompt_hash`.

- [ ] **Step 1:** Tests: `test_put_fields_writes_file_and_changes_hash`; `test_put_duplicate_question_returns_422_and_file_unchanged`; `test_reorder_changes_file_order`; `test_papers_become_out_of_date_after_put`; `test_put_while_job_running_does_not_change_that_jobs_hash`; browser `test_edit_question_in_ui_marks_papers_out_of_date`.
- [ ] **Step 2:** Run; expect failures.
- [ ] **Step 3:** Implement route and Fields view (reorder, edit label/question, enable/disable, add).
- [ ] **Step 4:** `scripts/check` passes.
- [ ] **Step 5:** Commit `feat: fields editor`.

### Task 14: Provider registry and `pipeline.yaml`

**Files:** Create `providers/registry.py`, `config/pipeline.yaml`, `tests/test_registry.py`; modify `config.py`, `providers/ollama.py`, `extract_cli.py`, `jobs/runner.py`.

**Interfaces:**
- `register(name: str, factory: Callable[[Settings, str], LLMProvider]) -> None`; `make_provider(name: str, model: str, settings: Settings) -> LLMProvider` (unknown name raises `ConfigError` listing registered names); `ollama` is registered at import. `pipeline.yaml` keys: `provider`, `model`, `think`, `timeout_s`, `num_ctx`, `chunk_chars`, `max_pages`; they override `Settings` defaults; unknown keys raise `ConfigError`. `OllamaProvider(host, model, *, timeout_s, num_ctx, think: bool = False, transport=None)`.

- [ ] **Step 1:** Tests: `test_unknown_provider_lists_known_ones`; `test_registered_provider_is_used_by_make_provider`; `test_pipeline_yaml_overrides_settings`; `test_unknown_pipeline_key_raises`; `test_think_flag_sent_in_request`; `test_policy_still_blocks_remote_registered_provider_with_cap_zero`.
- [ ] **Step 2:** Run; expect failures.
- [ ] **Step 3:** Implement; CLI and runner call `make_provider` instead of constructing `OllamaProvider`.
- [ ] **Step 4:** `scripts/check` passes.
- [ ] **Step 5:** Recipe "Add a provider: one file in `providers/` plus one `register` line". README for `pipeline.yaml`. Commit `feat: provider registry and pipeline config`.

### Task 15: Export results to a Word document

**Files:** Create `thesis_agent/stages/export_docx.py`, `thesis_agent/api/routes_export.py`, `tests/test_export_docx.py`, `tests/test_ui_export.py`; modify `static/js/views/papers.js`, `pyproject.toml` (add `python-docx`).

**Interfaces:**
- Consumes: `current_run`, `load_record` (Task 5), `effective_value` and review state (Task 12), `FieldSpec` / `load_fields` (Task 2).
- Produces: `build_docx(conn: sqlite3.Connection, paper_ids: list[int], fields: list[FieldSpec], *, include_evidence: bool = True) -> tuple[bytes, list[int]]` (the `.docx` bytes and the ids that were skipped because they have no finished run); `POST /api/v1/exports/docx` body `{paper_ids: list[int] | null, include_evidence: bool, field_names: list[str] | null}` (`null` = every extracted paper / every enabled field) returns the file with `Content-Disposition: attachment; filename="thesis-results-YYYY-MM-DD.docx"` and an `X-Skipped-Papers` header listing skipped ids.
- Document layout: title and date; one section per paper (heading = file name; one line: model, prompt hash, run date, "N answers verified"); per field a bold label, the effective answer (edited answers marked "(edited by you)", own notes marked "(my own note)"), and, when `include_evidence`, each passage as an indented quote with "p. N"; then limitations with their label; then the sector. Papers whose run is out of date carry a visible "(older prompt)" note.

- [ ] **Step 1:** Tests (read the output back with `python-docx`): `test_one_section_per_paper_with_field_labels_in_order`; `test_evidence_quotes_and_pages_present_when_included_and_absent_when_not`; `test_edited_answer_shows_edited_value_and_is_marked`; `test_own_note_is_labelled`; `test_papers_without_a_finished_run_are_skipped_and_reported`; `test_german_umlauts_and_ligatures_survive`; `test_control_characters_in_a_quote_do_not_crash_the_export` (a NUL or `\x0b` in a quote is removed); `test_field_subset_and_order_follow_the_arguments`; `test_empty_selection_returns_400`; `test_out_of_date_paper_is_noted`; browser `test_export_button_downloads_a_docx_for_selected_papers`.
- [ ] **Step 2:** Run; expect failures.
- [ ] **Step 3:** Implement `build_docx` (strip characters XML cannot hold before writing), the route, and an **Export to Word** button in the Papers view (selected papers, or all extracted when none are ticked) with a small options row (include quotes: on/off).
- [ ] **Step 4:** `scripts/check` passes.
- [ ] **Step 5:** README line for the export; ARCHITECTURE.md recipe "Change the Word layout: edit `stages/export_docx.py`". Commit `feat: export results to Word`.

### Task 16: Finish ARCHITECTURE.md and verify the recipes

**Files:** Modify `ARCHITECTURE.md`, `README.md`; create `tests/test_recipes.py`.

- [ ] **Step 1:** Tests that execute the recipes so they cannot rot: `test_adding_a_field_in_yaml_appears_in_prompt_and_api` (temp `fields.yaml` with a 17th field flows to the prompt, the extraction record and `/api/v1/papers/{id}/extraction`); `test_registering_a_fake_provider_makes_it_selectable`; `test_new_migration_file_is_applied`; `test_architecture_md_has_a_recipe_for_each_change_type` (headings: add a field, change the prompt, add a provider, add a job type, add a view, restyle, change the database, change the Word layout).
- [ ] **Step 2:** Run; fix whatever fails by correcting the recipe text or the code the recipe names.
- [ ] **Step 3:** Final `scripts/check`; run one real paper through the UI with Ollama and show the owner results, progress bar, an edit, and the fields editor in a headed window. Commit `docs: architecture recipes verified by tests`.

---

### Task 17: Cleanup sweep A — documentation truth, configuration robustness, export and test fixes

**Files:** modify `config/pipeline.yaml` (comments only), `ARCHITECTURE.md`, `README.md`, `thesis_agent/check_config.py`, `thesis_agent/providers/registry.py`, `thesis_agent/config.py` (only if needed), `thesis_agent/fields.py`, `thesis_agent/api/routes_fields.py`, `thesis_agent/api/routes_export.py`, `thesis_agent/stages/export_docx.py`, `thesis_agent/static/js/views/papers.js`, `tests/test_ui_results.py`, plus the tests named below.

**Items (all recorded as Important/Minor findings in earlier reviews; each gets a test where it is behaviour):**
1. (Task 16, Important) `config/pipeline.yaml` comment about `max_pages` says over-long papers are "cut off"; correct to: `# Papers with more pages than this (books) are skipped and reported, not read.` (the shipped-file test compares values only; add a test that the comment no longer says "cut off").
2. (Task 16, Important) ARCHITECTURE.md "Change the database": add that a `.py` migration runs inside the runner's transaction and must never commit, roll back or call `executescript`, and one line that package-data already covers `store/migrations/*.sql` and `*.py`.
3. (Task 16) README `pipeline.yaml` bullet wording ("A `THESIS_…` variable wins, then `.env`, then `config/pipeline.yaml`, then built-in defaults"); ARCHITECTURE.md "layers" note says only core and providers rules are enforced by tests, the rest by convention; restore the job bar behaviour details (polls every 2 s, one request at a time, paused while the tab is hidden, attaches to the newest queued/running job on load) and the router-params note in the "Add a view" recipe; mention `.env` in the `pipeline.yaml` header comment.
4. (Task 16) `check_config.main`: catch every expected failure (`ConfigError`, `UnicodeDecodeError`, pydantic `ValidationError` from `Settings`, `OSError`) -> one plain line, exit 2; tests for a non-UTF-8 prompt file and `THESIS_MAX_PAGES=abc`; isolate `test_default_run_uses_the_shipped_files` from any `.env`; make the recipe-path test also check bare file names that look like `*.py` modules exist somewhere in the repo and that test function names mentioned in recipes exist.
5. (Task 14) `make_provider` wraps factory exceptions in `ConfigError` (plain message naming the provider); provider names are normalised with `strip().lower()` on registration and lookup; "Add a provider" recipe notes that a factory reporting `remote=False` for a remote service bypasses the policy (registrant's responsibility); test that `create_app` stops with `ConfigError` on a broken `pipeline.yaml`; test `.env` ranks above the yaml.
6. (Task 13) `load_all_fields` tolerates a hand-edited file whose fields are ALL disabled (the Fields page can display and repair it) while `load_fields`/PUT/`check_fields` still refuse; `GET /api/v1/fields` with a broken file returns the plain 422 as today but the page shows the message with a hint "fix the file or press Revert"; tests.
7. (Task 15) `X-Exported-Papers` response header with the exact exported count; the page uses it for "N papers exported"; after exporting, focus returns to the button that was pressed; remove the dead `own_note_ok` parameter and the unused `T` import; hoist `{f.name for f in fields}` out of the loop; add a parametrised control-character test for notes, file name, model name and sector; relax the 50-paper time bound to 15 s.
8. (Task 15, flaky) Make `tests/test_ui_results.py::test_cancelling_text_stays_until_the_job_ends` deterministic: wait for observable state (`wait_for_function` on `#job-bar .job-text` and the disabled Cancel button, or `expect_response` around the click that triggers the next poll) instead of timing assumptions; run the test 10 times in a row (loop in a throwaway shell command) and report the result.
9. (Task 12 quick wins) disable Approve while its request is pending; separate the save from the reload so a failed reload cannot cause a duplicate write on retry (show "Saved, but refreshing failed. Reload the page." instead).

- [ ] **Step 1:** Write the failing tests for items 1-9 (docs items 2, 3 by the recipe/README tests; behaviour items by unit/API/UI tests).
- [ ] **Step 2:** Run; expect failures. **Step 3:** Implement. **Step 4:** `scripts/check` passes in full. **Step 5:** commit `chore: cleanup sweep A`.

### Task 18: Cleanup sweep B — page behaviour and accessibility

**Files:** `thesis_agent/static/js/{api,router}.js`, `static/js/components/{job-bar,dialog,review-bar,field-editor-row}.js`, `static/js/views/{results,fields,papers}.js`, `thesis_agent/api/routes_models.py`, `thesis_agent/api/routes_papers.py`, `thesis_agent/store/{reviews,runs}.py`, tests.

**Items:**
1. (Task 13) `api.js`: turn FastAPI's list-shaped 422 `detail` into one plain sentence (join the `msg` fields, naming the field) instead of "Request failed"; the Fields page shows it.
2. (Task 13) Router guard: cancelling leaving the Fields page restores history without duplicate entries; a second hashchange while the "Leave without saving?" dialog is open does not stack a second dialog.
3. (Task 13) Field editor: a new row's title and Up/Down `aria-label`s follow the typed name; edits typed while a Save is in flight are kept (do not rebuild rows from the response blindly: merge), tests.
4. (Task 11) Job bar: after N (5) consecutive failed polls stop polling and show a plain message ("Lost contact with the server."); a 404 for the job id stops polling at once ("This job no longer exists."); do not rewrite the live region when the text is unchanged; polling resumes (re-attaches) after a bfcache restore (`pageshow`).
5. (Task 11) Results view: a request counter so a stale response can never overwrite a newer one (quick run switching, job-finished refresh); the run picker lists only runs with results (done), with the other runs shown as a disabled group "No results (failed/interrupted)".
6. (Task 11) Dialog: backdrop click is detected from the click position against the dialog rectangle (padding clicks inside the box do not dismiss).
7. (Task 11) `/api/v1/models`: a malformed `ollama_host` returns the plain "Could not read the list of models from Ollama." error instead of a 500.
8. (Task 12) Reviews: one query per run (grouped in Python) for review state, effective values and notes in the extraction view instead of about four queries per claim; a typed exception `FieldHasAnswer` instead of message-string matching for the 409; tests for "PATCH leaves the claim row unchanged (byte-identical row)", "edit identical to the model value", "stats.verified unchanged after an own note (UI)".
9. (Task 10) a one-line comment and test documenting that `classify` returns `out_of_date: false` and `extracted` as stored, and that the page re-fetches the list.

- [ ] **Step 1:** Failing tests for items 1-9. **Step 2:** Run; expect failures. **Step 3:** Implement. **Step 4:** `scripts/check` passes in full. **Step 5:** commit `chore: cleanup sweep B`.

---

## Self-review notes

- **Spec coverage:** 5.1 -> Tasks 2, 3, 13; 5.2 -> 4, 5, 6, 12; 5.3 -> 14 (policy stays in `core/policy.py`, Task 1); 5.4 -> 7, 8; 5.5 -> 9; 5.6 -> 10, 11; 5.7 -> 1 (skeleton), recipe step in 2, 3, 4, 8, 10, 14, 15 and the test in 16; 5.8 (Word export) -> 15; constraints -> Global Constraints.
- **Types:** `FieldSpec`, `ConfigError`, `prompt_hash`, `create_run`/`finish_run`/`save_record`/`load_record`/`current_run`, `JobRunner`, `make_provider` are named identically wherever used.
- **Rulings (mine, for the owner to veto):** layers are moved in one mechanical task rather than gradually; the old `extractions` table is left in place unused instead of dropped; a re-extraction starts without earlier reviews (old run keeps them); the runner uses one thread and one SQLite connection per thread.
- **Proportion:** tasks give signatures, test names and assertions; no function bodies.
