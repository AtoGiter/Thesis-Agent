# Architecture

The code is split into layers. A layer may import only from layers below it.

```
api        thesis_agent/api        HTTP routes and the static page
  |
jobs       thesis_agent/jobs       background work (planned)
  |
stages     thesis_agent/stages     ingest, parse, chunking, prompts, extract
  |
providers  thesis_agent/providers  model backends (base, ollama)      store  thesis_agent/store  SQLite access
  \                                 /
core       thesis_agent/core       schema, quotes, guard, budget, policy
```

## Dependency rule

`api -> jobs -> stages -> providers/store -> core`

`core` imports nothing from the other layers; `tests/test_layout.py` enforces this.
`config.py`, `folder_picker.py` and `extract_cli.py` sit at the package top level.

## Recipes

- Change the database: add a numbered file in `store/migrations/` (`NNN_name.sql`, or `NNN_name.py` exposing `run(conn)`). Never edit an applied one. Each runs once in its own transaction and is recorded in `schema_version`; `connect()` applies pending ones.
- Results tables: `runs` (one extraction attempt per paper, with `prompt_hash` and status), `claims` (one row per field value or `limitation`, ordered by `position`), `evidence` (supporting passages of a claim, first is the main one), `chunk_results` (raw per-chunk output) and `reviews` (approve/edit/note on a claim) live in migration 002 and are read and written through `store/runs.py` (no function commits on its own beyond its own `with conn:` block). Migration 003 imported the old one-row-per-paper `extractions` table; that table stays but is unused. `current_run` is the latest run with status `done`. Extraction creates one run per attempt (skipped and failed attempts included, unchanged skips and refused or unreadable papers excepted) and never writes `extractions`. Each model reply that parsed as a JSON object is saved to `chunk_results` (with the sha256 of the chunk text) before it is merged; a run that ended `interrupted` (timeout, Ollama down, Ctrl-C) is resumed by the next `extract_paper` call with the same paper, model and prompt hash, which reuses the run row, skips the saved chunks and merges them exactly like live replies. A bug-failed run is never resumed, `force` ignores saved chunks, and if any saved chunk's sha differs from the current chunking (changed `chunk_chars`, parser output or paper) a fresh run starts instead.
- Add or reword a field: edit `config/fields.yaml` (loaded by `thesis_agent/fields.py`).
- Tables: `stages/parse.py` renders every table PyMuPDF finds as a `[[TABLE n]]` Markdown block appended to the page text (bump `PARSER_VERSION` when parsed text changes); `core/quotes.py` verifies a quote containing `|` as one table row.
- Change the prompt: edit `config/prompts/system.md` or `config/fields.yaml`; the version updates by itself.
- Add a job type: background jobs live in table `jobs` (migration 004) and run on one worker thread in `jobs/runner.py` (own sqlite connection, one job at a time). `JobRunner._run_job` dispatches on the job's `type`: add a branch and a `_run_<type>` method that loads its config once, updates `progress_json` (commit after each update), checks `self._cancelled(job_id)` / `self._stop` between steps and ends through `self._finish`. Then add the type to `JOB_TYPES` in `api/routes_jobs.py`. Startup marks leftover `running` jobs and runs `interrupted`. Start the server only when no command-line extraction is running; after a crash or restart the server marks leftover running jobs and runs as interrupted, and the next extraction resumes them.

- API contract: the API contract is the tests in `tests/test_api_contract.py`; add a field to a response model (`api/schemas.py`) and its test together.
- Paper routes live in `api/routes_papers.py`: each handler is served on `/api/v1/...` and, hidden from the docs, on its old path (legacy aliases kept for compatibility; the page calls only `/api/v1/...`).

### Restyle: edit `static/css/tokens.css`

Every colour, size, radius, font and spacing value is a CSS custom property there (light values on `:root`, dark values in the `prefers-color-scheme: dark` block and the `[data-theme="dark"]` block). `components.css` only references tokens; do not add colours to it.

### Add a view: add a file in `static/js/views/` and register it in `main.js`

Export a function `(params) => void` that renders into `#app` (build nodes with `el()` from `components/el.js`; never use innerHTML), then call `register("name", fn)` in `static/js/main.js`. It is reachable at `#/name`. The package-data glob already ships `static/js/views/*.js`.
