# Architecture

The code is split into layers. A layer may import only from layers below it.

```
api        thesis_agent/api        HTTP routes and the static page
  |
jobs       thesis_agent/jobs       background work (planned)
  |
stages     thesis_agent/stages     ingest, parse, chunking, prompts, extract
  |
providers  thesis_agent/providers  model backends (base, ollama, registry)      store  thesis_agent/store  SQLite access
  \                                 /
core       thesis_agent/core       schema, quotes, guard, budget, policy
```

## Dependency rule

`api -> jobs -> stages -> providers/store -> core`

`core` imports nothing from the other layers; `tests/test_layout.py` enforces this.
`config.py`, `pipeline.py`, `folder_picker.py` and `extract_cli.py` sit at the package top level.

## Recipes

- Change the database: add a numbered file in `store/migrations/` (`NNN_name.sql`, or `NNN_name.py` exposing `run(conn)`). Never edit an applied one. Each runs once in its own transaction and is recorded in `schema_version`; `connect()` applies pending ones.
- Results tables: `runs` (one extraction attempt per paper, with `prompt_hash` and status), `claims` (one row per field value or `limitation`, ordered by `position`), `evidence` (supporting passages of a claim, first is the main one), `chunk_results` (raw per-chunk output) and `reviews` (approve/edit/note on a claim) live in migration 002 and are read and written through `store/runs.py` (no function commits on its own beyond its own `with conn:` block). Migration 003 imported the old one-row-per-paper `extractions` table; that table stays but is unused. `current_run` is the latest run with status `done`. Extraction creates one run per attempt (skipped and failed attempts included, unchanged skips and refused or unreadable papers excepted) and never writes `extractions`. Each model reply that parsed as a JSON object is saved to `chunk_results` (with the sha256 of the chunk text) before it is merged; a run that ended `interrupted` (timeout, Ollama down, Ctrl-C) is resumed by the next `extract_paper` call with the same paper, model and prompt hash, which reuses the run row, skips the saved chunks and merges them exactly like live replies. A bug-failed run is never resumed, `force` ignores saved chunks, and if any saved chunk's sha differs from the current chunking (changed `chunk_chars`, parser output or paper) a fresh run starts instead.
- Add a provider: one file in `providers/` plus one `register` line. Write a class with `name`, `model`, `remote` and `complete_json(system, user)`, then call `register("name", lambda settings, model: MyProvider(...))` in `providers/registry.py`; `make_provider(name, model, settings)` builds it for the CLI and the job runner (`create_app(provider_factory=...)` still overrides this in tests). The policy wrapper is unchanged: a provider whose `remote` is true is refused for confidential or unreviewed papers and while `monthly_cap_eur` is 0, however it was registered. `/api/v1/models` lists Ollama models only.
- Change a setting: edit `config/pipeline.yaml` (provider, model, think, timeout_s, num_ctx, chunk_chars, max_pages, ollama_host; loaded by `thesis_agent/pipeline.py`, unknown keys are refused), or set a `THESIS_...` environment variable, which wins. Order: environment, then `.env`, then `pipeline.yaml`, then built-in defaults. A missing file means defaults; a broken one stops the CLI (exit 2), the server and each job with a plain message.
- Add or reword a field, or change a question: use the Fields page or edit `config/fields.yaml` (loaded and written by `thesis_agent/fields.py`); papers read with older questions are marked out of date.
- Tables: `stages/parse.py` renders every table PyMuPDF finds as a `[[TABLE n]]` Markdown block appended to the page text (bump `PARSER_VERSION` when parsed text changes); `core/quotes.py` verifies a quote containing `|` as one table row.
- Change the prompt: edit `config/prompts/system.md` or `config/fields.yaml`; the version updates by itself.
- Add a job type: background jobs live in table `jobs` (migration 004) and run on one worker thread in `jobs/runner.py` (own sqlite connection, one job at a time). `JobRunner._run_job` dispatches on the job's `type`: add a branch and a `_run_<type>` method that loads its config once, updates `progress_json` (commit after each update), checks `self._cancelled(job_id)` / `self._stop` between steps and ends through `self._finish`. Then add the type to `JOB_TYPES` in `api/routes_jobs.py`. Startup marks leftover `running` jobs and runs `interrupted`. Start the server only when no command-line extraction is running; after a crash or restart the server marks leftover running jobs and runs as interrupted, and the next extraction resumes them.

- API contract: the API contract is the tests in `tests/test_api_contract.py`; add a field to a response model (`api/schemas.py`) and its test together.
- Paper routes live in `api/routes_papers.py`: each handler is served on `/api/v1/...` and, hidden from the docs, on its old path (legacy aliases kept for compatibility; the page calls only `/api/v1/...`).
- Change the Word layout: edit `stages/export_docx.py` (`build_docx`, python-docx; every string passes through `clean()` to drop characters XML cannot hold). The data comes from `stages/views.py` (`build_extraction_view`), the same effective view the results page uses, so edits, own notes and notes need no extra code. `POST /api/v1/exports/docx` (`api/routes_export.py`) builds the file in memory and writes nothing to disk.

### Restyle: edit `static/css/tokens.css`

Every colour, size, radius, font and spacing value is a CSS custom property there (light values on `:root`, dark values in the `prefers-color-scheme: dark` block and the `[data-theme="dark"]` block). `components.css` only references tokens; do not add colours to it.

### Add a view: add a file in `static/js/views/` and register it in `main.js`

Export a function `(params) => void | (() => void)` that renders into `#app` (build nodes with `el()` from `components/el.js`; never use innerHTML), then call `register("name", fn)` in `static/js/main.js`. It is reachable at `#/name` (a numeric second segment arrives as `params.id`; anything else is dropped). Add a `<a data-route="name">` to the nav in `index.html` if it needs a menu entry. The package-data glob already ships `static/js/views/*.js`.

- Unmount: if the view starts timers, requests that touch the DOM afterwards, or store subscriptions, return a cleanup function; the router calls it before the next view renders. Async code must check the DOM is still there (`if (!$("msg")) return`).
- Job bar: `components/job-bar.js` lives in the header of every view. Call `trackJob(jobId)` after `POST /api/v1/jobs`; it polls `GET /api/v1/jobs/{id}` every 2 s (one request at a time, paused while the page is hidden, stopped when the job ends), and on finish bumps `state.jobsFinished` in `store.js`. A view that shows data a job changes does `subscribe(refresh)` and returns the unsubscribe function as its cleanup (see `views/papers.js`, `views/results.js`, `views/jobs.js`). At page load the bar attaches to the newest queued or running job.
- Model list: `GET /api/v1/models` (`api/routes_models.py`) asks the local Ollama app for its models with a 2 s timeout. Tests set `app.state.http_transport = httpx.MockTransport(...)` so no real Ollama is contacted. The `Model` input in `components/model-control.js` remembers its choice in `localStorage` (guarded; the page works with storage blocked).

## Reviews never overwrite the model's answer

- A review (approve, edit, note) is a row in `reviews` that points at a claim. No code path updates or deletes a model claim because of a review.
- The page and API show the effective value: the latest edit if there is one, else the model's value. `model_value` is always sent too, and the page keeps "model said: ..." one click away.
- The state label comes from the latest edit or approve. An edit after an approve is "edited"; an approve after an edit is "approved" but the value stays the edited text. Notes change neither.
- A field the model left empty can get the author's own note: a claim with `supporting_note` set, no evidence, `verified = 0`. `store.runs.load_record` skips these rows, so the model's record, its stats and the verified count stay model-only.
- A new extraction run is a new set of claims and starts without reviews; an older run keeps its reviews and stays viewable. Re-saving the claims of an existing run (`save_record`) would delete its reviews, so only a new run is ever written.
