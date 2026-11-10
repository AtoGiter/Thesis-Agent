# Architecture

## What the program is

thesis-agent reads scientific papers (PDF files) with a language model that runs on your own Mac (through the Ollama app) and answers a fixed list of questions about each one, for example "which solver is used?". Every answer comes with exact quotes and page numbers, and the code checks each quote against the PDF text, so an answer whose quote is not in the paper is dropped.

You use it in a web page served from your own computer: scan a folder of PDFs, start an extraction, read and correct the answers, and export them to Word. The same extraction also runs from the command line. Nothing is sent to any outside service. Voice input is on a separate branch and is not part of this program.

## Layers and the dependency rule

The code is split into layers. A layer may import only from layers below it.

```
api        thesis_agent/api        web routes (FastAPI) and the page
 |
voice      thesis_agent/voice      microphone, Whisper speech-to-text, `say` text-to-speech, dialogue session
assistant  thesis_agent/assistant  answers questions from stored results (rule-based); imports core, store, fields
 |
jobs       thesis_agent/jobs       background work, one job at a time
 |
stages     thesis_agent/stages     ingest, parse, chunking, prompts, extract, views, export_docx
 |
providers  thesis_agent/providers  model backends     store  thesis_agent/store  SQLite access
 |                                 |
core       thesis_agent/core       schema, quotes, guard, budget, policy, errors
```

`api -> jobs -> stages -> providers/store -> core`; `voice` and `assistant` sit beside `jobs`: they never import `api` or `jobs` (the page's routes connect them to the job runner), `voice` imports only `core`, the standard library and itself, and `assistant` may import `core`, `store` and `fields`.

Three rules are enforced by a test (`tests/test_layout.py`): `core` imports nothing from the layers above it, `providers` import only `core`, and `voice` and `assistant` never import `api` or `jobs`. The other arrows (for example, `stages` do not import `api`) are held by convention and by review. The spoken-reply cap is one optional setting (`voice_max_spoken_chars`, default 0 = no limit, `THESIS_VOICE_MAX_SPOKEN_CHARS=900` sets a cap of 120 to 5000 characters); its default lives in `thesis_agent/core/limits.py`, the assistant gets it as the `spoken_max` argument and the voice session as `max_spoken_chars`. A thinking job started by a spoken question is marked `voice_originated`; when it ends, the API layer's `on_done` callback (`speak_thinking_reply`) reads it aloud with `VoiceService.speak_async`, which speaks only when the service is idle (else the polled result carries `read_aloud: false`). The job thread holds no lock during that call; `voice_speak_replies` (default true) switches all reading aloud off. With a cap, longer answers are spoken as whole sentences and end with "More on screen."; `say` gets the text on stdin and no player or `say` call has a timeout. Next to the layers, `thesis_agent/config.py` (settings), `thesis_agent/pipeline.py` (reads `config/pipeline.yaml`), `thesis_agent/fields.py` (reads and writes `config/fields.yaml`), `thesis_agent/check_config.py`, `thesis_agent/folder_picker.py` and `thesis_agent/extract_cli.py` sit at the top of the package. The page itself is plain HTML, CSS and JavaScript in `thesis_agent/static/` (no build step).

## Where the data lives

The database is one SQLite file, `data/thesis.db` (not in git). Its tables:

| Table | What it holds |
|---|---|
| `papers` | one row per PDF found by a scan: path, pages, language, Confidential / OK to send label |
| `runs` | one extraction attempt for one paper: model, prompt version (`prompt_hash`), status, error |
| `claims` | one row per answered field (and per limitation) of a run, in order |
| `evidence` | the quotes and pages behind a claim; the first one is the main one |
| `chunk_results` | the raw model reply for each piece of text of a run, kept so an interrupted run can resume |
| `reviews` | your approve, edit and note actions; each points at a claim |
| `jobs` | background jobs (type, parameters, status, progress) |
| `spend` | money spent on paid model calls (stays empty while only the local model is used) |
| `schema_version` | names of the migration files already applied |
| `extractions` | legacy: the old one-row-per-paper results; migration 003 copied them into `runs` and `claims`, and nothing reads or writes the table any more |

Parsed PDF text is cached under `data/cache/`.

## Config files

- `config/fields.yaml`: the questions asked of every paper (name, label, group, question, optional hint, enabled). Edited on the Fields page or by hand.
- `config/prompts/system.md`: the instructions sent to the model. It must contain the placeholders `{fields}` and `{sectors}`, which the code fills in.
- `config/prompts/thinking.md`: the instructions for the thinking layer. It must contain `{material}` and `{language}`.
- `config/pipeline.yaml`: which provider and model, timeout, context size, text per call, page limit.

Order of precedence for a setting: a `THESIS_...` environment variable, then the `.env` file, then `config/pipeline.yaml`, then the built-in default in `thesis_agent/config.py`. A missing file means defaults; a broken file stops the command-line run, the server and each job with a plain message that names the file. Run `.venv/bin/python -m thesis_agent.check_config` to check all three files at once (`scripts/check` does this before the tests).

## API contract

The API is documented while the server runs, at http://127.0.0.1:8000/docs. The shape of every response is pinned by the tests in `tests/test_api_contract.py`. Paper routes are served on `/api/v1/...` and, hidden from the docs, on their old paths (kept for compatibility; the page calls only `/api/v1/...`).

## Recipes

Each recipe lists the files to touch and the test that must pass afterwards. Run everything with `scripts/check`.

### Add or reword a field

1. Use the Fields page, or edit `config/fields.yaml` (read and written by `thesis_agent/fields.py`). A field needs a unique `name` (lower case, digits, underscores), a `label`, a `group` and a `question`.
2. A hand-edited file in which every field is switched off still opens on the Fields page, with a warning, so you can switch one on and save; extraction jobs, the command-line run and `check_config` refuse it with "At least one field must be enabled." until then. Nothing else changes: the prompt, the results page, the API and the Word export follow the file. The prompt version changes, so papers read with the older questions are marked "out of date" until extracted again.
3. Tests: `tests/test_fields.py`, `tests/test_api_fields.py`, and `tests/test_recipes.py` (`test_adding_a_field_in_yaml_appears_in_prompt_and_api`).

### Change the prompt

1. Edit `config/prompts/system.md`. Keep `{fields}` and `{sectors}`; the JSON braces in the text are literal.
2. The code in `thesis_agent/stages/prompts.py` builds the prompt and its version (a short hash of the text plus every enabled field's name and question), which updates by itself. Disabled fields do not change it.
3. Run `.venv/bin/python -m thesis_agent.check_config`, then the tests: `tests/test_prompts.py`.

### Add a provider

A provider is a model backend. Write a class with `name`, `model`, `remote` and `complete_json(system, user)` in a new file in `thesis_agent/providers/` (see `thesis_agent/providers/ollama.py`). Import only from `core`.

1. Register it in `thesis_agent/providers/registry.py` with `register("name", lambda settings, model: MyProvider(...))`.
2. Select it with `provider: name` in `config/pipeline.yaml`. `make_provider(name, model, settings)` builds it for the command line and the job runner.
3. The policy in `thesis_agent/core/policy.py` is fixed: a provider whose `remote` is true is refused for confidential or unreviewed papers and while `monthly_cap_eur` is 0, however it was registered. The policy trusts the flag, so a factory that reports `remote=False` for a service that is in fact remote bypasses it; keeping `remote` true for every non-local backend is the registrant's responsibility. `/api/v1/models` lists Ollama models only.
4. Names are normalised with `strip().lower()` when registering and looking up (and for the `provider:` value), so `Claude ` and `claude` are the same provider. If a factory raises, `make_provider` reports it as a plain `ConfigError` ("The provider "name" could not be started: ...") naming the provider.
5. Tests: `tests/test_registry.py` and `tests/test_recipes.py` (`test_registering_a_fake_provider_makes_it_selectable`). In tests, `create_app(provider_factory=...)` still overrides the registry.

### Change a setting

1. Edit `config/pipeline.yaml` (provider, model, think, timeout_s, num_ctx, chunk_chars, max_pages, ollama_host, and the thinking settings thinking_enabled, thinking_provider, thinking_model, thinking_max_context_chars) and restart the app. Unknown keys are refused.
2. A `THESIS_...` environment variable (for example `THESIS_MAX_PAGES`) wins over the file; order: environment, `.env`, `config/pipeline.yaml`, built-in defaults.
3. To add a new setting: add its key and check to `thesis_agent/pipeline.py`, and the matching field to `thesis_agent/config.py` (also in `PIPELINE_FIELDS`).
4. Tests: `tests/test_pipeline.py`, and `.venv/bin/python -m thesis_agent.check_config` (`tests/test_check_config.py`).

### Add a job type

Background jobs live in the table `jobs` and run one at a time on one worker thread in `thesis_agent/jobs/runner.py`, which has its own database connection.

1. In `JobRunner._run_job`, add a branch for the new `type` and a `_run_<type>` method. It loads its config once, updates `progress_json` (commit after each update), checks `self._cancelled(job_id)` and `self._stop` between steps, and ends through `self._finish`.
2. Add the type to `JOB_TYPES` in `thesis_agent/api/routes_jobs.py`.
3. Start the server only when no command-line extraction is running. After a crash or restart the server marks leftover `running` jobs and runs as `interrupted`, and the next extraction resumes them.
4. Resume rules: a run that ended `interrupted` (timeout, Ollama down, Ctrl-C, cancel) is resumed by the next extraction of the same paper, model and prompt hash. It reuses the run, skips the chunks saved in `chunk_results` and merges them like live replies. A run that failed because of a bug is never resumed, `force` ignores saved chunks, and if a saved chunk no longer matches the current chunking (changed `chunk_chars`, parser or paper) a fresh run starts.
5. Tests: `tests/test_jobs.py` and `tests/test_api_jobs.py`.

### Add a view

A view is a page of the web app, for example Papers or Jobs.

1. Add a file in `thesis_agent/static/js/views/` that exports a function `(params) => void | (() => void)` rendering into `#app`. Build nodes with `el()` from `thesis_agent/static/js/components/el.js`; never use innerHTML.
2. Register it in `thesis_agent/static/js/main.js` with `register("name", fn)`. It is reachable at `#/name`. The router (`thesis_agent/static/js/router.js`) passes the view one object: a second segment that is a plain number of 1 to 9 digits arrives as `params.id` (a string, for example `#/papers/3` gives `{ id: "3" }`); anything else is dropped and the view gets `{}`. Add a `<a data-route="name">` to the nav in `thesis_agent/static/index.html` if it needs a menu entry. The package-data glob in `pyproject.toml` already ships `static/js/views/*.js`.
3. If the view starts timers, requests or store subscriptions, return a cleanup function; the router calls it before the next view. Async code must check the DOM is still there. A view with unsaved edits calls `setGuard(fn)` (cleared on unmount): with the Navigation API a cancelled leave adds no history entry; in browsers without it each entry carries an index in `history.state`, so staying returns to the exact entry for link clicks, Back and Forward, and a forward entry may remain only after a link-click cancel.
4. The job bar (`thesis_agent/static/js/components/job-bar.js`) sits in the header of every view: call `trackJob(jobId)` after `POST /api/v1/jobs`. It polls `GET /api/v1/jobs/{id}` every 2 s, one request at a time (the next poll is scheduled only when the previous one ended), pauses while the browser tab is hidden, and on page load attaches to the newest job if that is queued or running. A view that shows data a job changes does `subscribe(refresh)` (from `thesis_agent/static/js/store.js`) and returns the unsubscribe function as its cleanup.
5. The model list comes from `GET /api/v1/models` (`thesis_agent/api/routes_models.py`), which asks Ollama with a 2 s timeout; tests set `app.state.http_transport` to an `httpx.MockTransport`. The Model box (`thesis_agent/static/js/components/model-control.js`) remembers its choice in `localStorage`, guarded so the page works with storage blocked.
6. Test: `tests/test_ui_shell.py` (a headless browser; needs `.venv/bin/playwright install chromium` once).

### Restyle

Every colour, size, radius, font and spacing value is a CSS custom property in `thesis_agent/static/css/tokens.css` (light values on `:root`, dark values in the `prefers-color-scheme: dark` block and the `[data-theme="dark"]` block). `thesis_agent/static/css/components.css` only references tokens; do not add colours there. Test: `tests/test_ui_shell.py`.

### Change the database

1. Add a numbered file in `thesis_agent/store/migrations/`: `NNN_name.sql`, or `NNN_name.py` exposing `run(conn)`. Take the next free number; never edit one that was already applied.
2. Each file runs once in its own transaction and is recorded in `schema_version`; `connect()` (`thesis_agent/store/db.py`) applies pending ones, `thesis_agent/store/migrations.py` does the work. A `.py` migration runs inside the runner's transaction, so its `run(conn)` must never commit, roll back or call `executescript` (which commits first); it only executes statements, and the runner commits or rolls back. The package-data list in `pyproject.toml` already covers `store/migrations/*.sql` and `store/migrations/*.py`, so a new file ships without further changes.
3. Read and write the new data in `thesis_agent/store/runs.py` or `thesis_agent/store/reviews.py` (no function commits beyond its own `with conn:` block).
4. Tests: `tests/test_migrations.py` (its expected list of migration names needs the new one) and `tests/test_recipes.py` (`test_new_migration_file_is_applied`).

### Change the Word layout

1. Edit `thesis_agent/stages/export_docx.py` (`build_docx`, using python-docx). Every string passes through `clean()`, which drops characters XML cannot hold.
2. The data comes from `build_extraction_view` in `thesis_agent/stages/views.py`, the same effective view the results page uses, so edits and notes need no extra code.
3. `POST /api/v1/exports/docx` (`thesis_agent/api/routes_export.py`) builds the file in memory and writes nothing to disk. The response carries `X-Exported-Papers` (how many papers are in the file) and `X-Skipped-Papers` (ids left out because they have no finished run); the papers page reads both.
4. Tests: `tests/test_export_docx.py`, `tests/test_api_export.py`.

### Change the PDF layout

1. Edit `thesis_agent/api/plan_pdf.py`: `build_plan_html` builds one self-contained print page from the stored plan (GET /api/v1/plan's shape); the look is the `CSS` string and the six SVG fill patterns (`_pattern_defs`), every word is in `WORDS` (German and English, one table), the page header and footer (title, "Seite x von y" / "Page x of y") in `header_footer`. Keep it paper-friendly: black, white and grey plus ONE accent (`ACCENT`, only for the progress fill and the today marker), phases told apart by letter plates and patterns, system fonts only, no script and no URL, and every plan text through `html.escape`. Weeks use the plan store's helpers (`thesis_agent/store/plan.py`), so they match the timeline page.
2. `render_pdf` prints it with headless Chromium through Playwright (optional extra `pdf` in `pyproject.toml`; `playwright install chromium`): A4 landscape, backgrounds on, every request the page tries is aborted. The whole render runs under a hard watchdog (`TIMEOUT_S`, 60 s: the driver is killed, `PdfTimeout`, a 504), and closing the browser never hides the first error. Missing Playwright or Chromium raises `PdfUnavailable`, which the route answers with a 503 that names the install commands; the page then offers "Print from the browser" (the `@media print` rules in `thesis_agent/static/css/panel.css` and `thesis_agent/static/css/tokens.css`).
3. `POST /api/v1/plan/pdf` (`thesis_agent/api/routes_plan.py`, a sync route, one export at a time) saves the file in `export_dir` (`THESIS_EXPORT_DIR`, default `~/Documents/ThesisAgent/exports`) with `save_new`, which never overwrites, and returns it with `Content-Disposition` and `X-Saved-To` (the path, percent-encoded). The dialog is `thesis_agent/static/js/components/panel/export-dialog.js`.
4. Tests: `tests/test_plan_pdf.py` (the builder, the endpoint, and real PDFs read back with PyMuPDF; `test_pdf_is_a_valid_a4_landscape_pdf_in_german` skips when Chromium is missing) and `tests/test_ui_export.py` (`test_export_dialog_lets_choose_language_and_downloads`, `test_print_fallback_button_present_when_503`).

### Teach the page a new API field

1. Add the key to the response model in `thesis_agent/api/schemas.py` and fill it where the response is built (for results: `thesis_agent/stages/views.py`; elsewhere the route in `thesis_agent/api/`).
2. Add the key to its pinned list in `tests/test_api_contract.py`, in the same change.
3. Show it in the page: for an answer, `thesis_agent/static/js/components/field-card.js` or `thesis_agent/static/js/views/results.js`. Calls to the API go through `thesis_agent/static/js/api.js`.
4. Tests: `tests/test_api_contract.py` and the browser test `tests/test_ui_results.py`.

### Teach the assistant a word

1. Add it to `aliases:` in `config/fields.yaml`, on the field it should mean (for example `aliases: [software, optimizer, Löser]` on `solver`). English and German words both go in the same list; matching ignores case, umlauts (`Loeser` finds `Löser`) and plural endings, and whole words only. Aliases are not part of the prompt or its version hash (`thesis_agent/stages/prompts.py` uses only name and question), so editing them never marks papers out of date. The Fields page does not show aliases; saving from it keeps the aliases the file has for each field name (`thesis_agent/api/routes_fields.py`).
2. The words are read by `resolve_fields` in `thesis_agent/assistant/resolve.py`; `thesis_agent/assistant/answers.py` builds the answer from the current run, and every sentence it says is in both languages in `thesis_agent/assistant/messages.py` (add a new sentence to both tables). Paper numbers ("paper five", "Paper fünf") and question words ("summarise", "Einschränkungen") live in `resolve.py` and `answers.py`.
3. Tests: `tests/test_assistant_resolve.py` (`test_field_aliases_from_fields_yaml_are_used`), `tests/test_assistant_answers.py`, and `tests/test_fields.py` (`test_shipped_fields_have_english_and_german_aliases` pins at least two English and one German alias per shipped field; add the new word there if it must never be lost).

### The thinking layer ("think with me")

Questions no rule answers, analytical ones ("the most used solver", "compare", "why", "gap", "recommend", German "am häufigsten", "vergleiche", "warum", "Lücke", "empfiehl") and "think about… / überlege… / brainstorm…" come back from `answer()` with `needs_thinking`. Rule answers are never replaced. `POST /api/v1/ask` then returns at once with `thinking: {id}` and "Let me think about that."; the page polls `GET /api/v1/ask/thinking/{id}` (`state` running, done, failed or cancelled; `label` "Brainstorm, not verified") and may `POST /api/v1/ask/thinking/{id}/cancel` (a typed "cancel" in the same conversation does the same).

- `thesis_agent/assistant/thinking.py` (pure): routing words, the material (current-run values with the owner's reviews, one stored quote per value while room allows, trimmed to `thinking_max_context_chars`), a tally of the named fields computed by the program, the prompt, and reading the reply (cited papers not in the material are dropped).
- `thesis_agent/api/thinking.py`: one job at a time in its own thread with its own read-only connection; provider from `providers.registry.make_provider`, then `core.policy.ensure_allowed` for every paper in the material, a refusal of remote providers until spend is metered, then one call. Cancelling shows "cancelled" at once, but a new question waits (409) until the abandoned call has returned. Nothing is written to the database; the conversation lock is not held while the model runs.
- The prompt is `config/prompts/thinking.md`; it must contain `{material}` and `{language}` (checked at start and by `check_config`).
- Settings (`config/pipeline.yaml` or `THESIS_...`): `thinking_enabled` (true), `thinking_provider` (null: the pipeline provider), `thinking_model` (null: the pipeline model, else the one chosen on the page), `thinking_max_context_chars` (24000).
- Tests: `tests/test_thinking_context.py`, `tests/test_api_thinking.py` (a fake provider registered in the registry; no model is ever called by the tests).

### Plug in a paid model for thinking

Today thinking refuses every provider whose `remote` is true ("Thinking with a paid or remote model is not available yet: its cost is not metered. Use the local model."), in `thesis_agent/api/thinking.py`, after the policy check. The monthly cap alone does not hold spending in euros: `ensure_allowed` is called with an estimate of 0 EUR and nothing is recorded in `spend`, so with a cap above 0 a paid model would be called without being counted. To lift the refusal, all of this is needed:

1. A provider file in `thesis_agent/providers/` (see "Add a provider") with `remote` true, plus a way to estimate the cost of one call before it is made (from the prompt length and the model's price) and to report the real cost afterwards.
2. Register it in `thesis_agent/providers/registry.py` with `register("name", lambda settings, model: MyProvider(...))`, and set `thinking_provider: name` and `thinking_model: <its model>` in `config/pipeline.yaml` (extraction keeps using `provider:`).
3. In `thesis_agent/api/thinking.py`: pass the estimate to `ensure_allowed(..., estimated_eur=...)`, and after the call record the real cost with `BudgetGuard.record` through a short-lived write connection used only for the `spend` table (the thinking job's own connection stays read-only; no other table is written). Then remove the remote refusal. Keep the policy call: unreviewed and confidential papers stay refused, and so does any call while `monthly_cap_eur` is 0.
4. Raise the cap (`THESIS_MONTHLY_CAP_EUR=5`, or `monthly_cap_eur` in `.env`), and mark as "OK to send" (`unclassified`) only the papers you are willing to send. One unreviewed or confidential paper in the material refuses the whole question.
5. Tests: `tests/test_api_thinking.py` (`test_remote_provider_with_unreviewed_papers_is_refused_by_policy`, `test_paid_provider_is_locked_at_cap_zero`, `test_remote_provider_is_refused_until_spend_is_metered`; replace the last with tests for the estimate and the recorded spend). Run `.venv/bin/python -m thesis_agent.check_config`: the "Effective" line names the thinking provider and model.

### Add a panel switch

The knobs and switches of the home page are stored in SQLite (table `panel_settings`, key/value, JSON values), never in `config/*.yaml`, and the server reads them live on every request, so a change applies at the next question without a restart.

1. Store key and validation: add the key and its default to `PANEL_DEFAULTS` in `thesis_agent/store/panel.py` and its check to `_check` (a refusal raises `PanelSettingsError` with a plain-English message; the route turns it into a 422). A switch that must never change goes in `LOCKED` (and the route's `LOCKED` dict); one that is only drawn, dimmed, goes in `COMING_SOON` in `thesis_agent/api/routes_panel.py` and is not stored. Add the key to `PanelSettingsOut` in `thesis_agent/api/schemas.py` and to its pinned list in `tests/test_api_contract.py`. No migration is needed for a new key.
2. A config default: if an environment setting already decides the same thing (as `THESIS_VOICE_SPEAK_REPLIES` does for `read_aloud`), map it in `live_settings` in `thesis_agent/api/routes_panel.py`; a key never stored then reads as that default, and a stored value wins.
3. Where the server reads it: only the API layer reads settings, through `live_settings(conn, state.settings)` (per turn in `turn()` in `thesis_agent/api/routes_assistant.py`; on its own connection through `read_panel(state)` for speech and finished thinking jobs). Pass the value down as a plain argument: `answer(..., thinking_allowed=..., read_quotes=...)` in `thesis_agent/assistant/answers.py`, a method of the `Dialogues` door for the voice service (`speak_replies()`, `language_hint()` in `thesis_agent/voice/service.py`). The assistant and the voice layer never import the store's panel module or the API (`tests/test_layout.py`). A page-only preference (like `show_sources`) needs no server code.
4. The icon: draw a symbol in the panel's one icon set, `icons.js` under static/js/components/panel (one stroke weight, no emoji) with its `aria-label`, its tooltip word, and its English and German words in the legend.
5. The knob or lever: add it to its bank in the panel view, `panel.js` under static/js/views (knob for a choice of values, lever for on/off); it reads `GET /api/v1/panel/settings` and writes with `PUT /api/v1/panel/settings` (only the changed key), and shows the stored value the server returns.
6. Tests: `tests/test_panel_settings.py` (store and route), `tests/test_panel_behaviour.py` (the server honours the switch, read live on the next request), and the panel's browser test.

## Tables, reviews and out-of-date papers

- Tables in PDFs: `thesis_agent/stages/parse.py` renders every table PyMuPDF finds as a `[[TABLE n]]` Markdown block appended to the page text (bump `PARSER_VERSION` when parsed text changes). `thesis_agent/core/quotes.py` verifies a quote containing `|` as one table row.
- Runs: extraction creates one run per attempt (skipped and failed attempts included; unchanged skips and refused or unreadable papers excepted) and never writes `extractions`. `current_run` is the latest run with status `done`. Each model reply that parsed as a JSON object is saved to `chunk_results` (with the sha256 of the chunk text) before it is merged.
- Out of date: every run stores the prompt version it used. A paper whose current run has a different version than the present prompt is marked "out of date" on the papers page and in the API.

### Reviews never overwrite the model's answer

- A review (approve, edit, note) is a row in `reviews` that points at a claim. No code path updates or deletes a model claim because of a review.
- The page and API show the effective value: the latest edit if there is one, else the model's value. `model_value` is always sent too, and the page keeps "model said: ..." one click away.
- The state label comes from the latest edit or approve. An edit after an approve is "edited"; an approve after an edit is "approved" but the value stays the edited text. Notes change neither.
- A field the model left empty can get your own note: a claim with `supporting_note` set, no evidence, `verified = 0`. `store.runs.load_record` skips these rows, so the model's record, its stats and the verified count stay model-only.
- A new extraction run is a new set of claims and starts without reviews; an older run keeps its reviews and stays viewable. Re-saving the claims of an existing run (`save_record`) would delete its reviews, so only a new run is ever written.

## Decisions

- [0001 No JavaScript build step](docs/decisions/0001-no-js-build-step.md)
- [0002 Fields are data](docs/decisions/0002-fields-as-data.md)
- [0003 Runs are history and reviews never overwrite](docs/decisions/0003-runs-are-history-and-reviews-never-overwrite.md)
- [0004 One background job at a time, and resume](docs/decisions/0004-one-background-job-and-resume.md)
- [0005 Provider registry and a fixed policy](docs/decisions/0005-provider-registry-and-fixed-policy.md)
- [0006 Word export is built in memory](docs/decisions/0006-word-export-built-in-memory.md)
