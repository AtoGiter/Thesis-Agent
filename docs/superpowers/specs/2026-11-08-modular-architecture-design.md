# Thesis Agent: modular, editable architecture (design)

Date: 2026-11-08. Builds on `2026-11-07-thesis-agent-design.md` (the thesis-workflow spec) and the code on branches
`extraction-engine` and `evidence-view`. This document is about **how the software is organised**, so that it is easy to
upgrade, maintain and edit (backend and UI/UX). It does not change the research rules.

## 1. Intent

The owner is a beginner with git, servers and APIs and will keep changing this tool for months: new fields, better
prompts, other models, a nicer page. Today every such change touches Python code in several places. The goal is that
the common changes become **edits to a plain file or a click in the UI**, and the rare changes touch **one small module**.

## 2. What hurts today (observed in the code)

| Pain | Where |
|---|---|
| The list of extracted fields is Python code (`schema.py`), copied into the prompt (`prompts.py`) and into the page | `schema.py`, `prompts.py`, `index.html` |
| Prompt version is a hand-bumped string (`"v2"`), easy to forget | `prompts.py` |
| One 300-line HTML file holds all CSS, markup and logic | `static/index.html` |
| A paper's whole result is one JSON blob in one row; no history, no per-field re-run, no editing | `extractions.record_json` |
| Extraction only runs from the command line and takes 12+ minutes with no progress and no resume | `extract_cli.py` |
| The model provider is chosen by an `if` in the CLI | `extract_cli.py` |
| No way to correct a wrong answer in the UI | none |
| Database changes are `CREATE TABLE IF NOT EXISTS` only | `db.py` |

## 3. Goals, non-goals, anti-goals

**Goals**
- Add, rename or reword a field by editing one file or one form, without code changes.
- Every run is reproducible and comparable (which model, which prompt text, which fields).
- Swap or add a model provider without touching the pipeline.
- Long jobs run in the background, show progress, survive a restart, and can be resumed.
- The owner can correct or approve any answer in the UI; the model's original answer is never lost.
- The UI can be restyled or extended by editing small files, with **no build step** (no npm).
- Each change type has a written recipe ("how to add X") in `ARCHITECTURE.md`.

**Non-goals**: multi-user accounts, hosting on the internet, a JavaScript framework rewrite, replacing FastAPI or SQLite.

**Anti-goals (a failure even if it works)**: any change that lets an unverified quote reach the results; any path that
sends a confidential or unreviewed paper to a remote provider; configuration so flexible that a typo silently produces an
empty extraction; a UI that needs the owner to run build tools.

## 4. Layers

```
config/            fields.yaml, pipeline.yaml, prompts/system.md   <- edited by owner (file or UI)
thesis_agent/
  core/            schema models, quotes (verification), policy (confidentiality, budget)   <- fixed rules, no plugins
  providers/       one file per model backend + registry (ollama, later claude)
  stages/          ingest, parse, extract, verify, synthesize : each  run(paper, ctx) -> StageResult
  store/           migrations/ (numbered .sql), repositories (papers, runs, claims, evidence, reviews)
  jobs/            job table, worker thread, progress events
  api/             FastAPI routers, versioned under /api/v1, pydantic response models
  static/          css/tokens.css, css/components.css, js/ (ES modules, no build)
```

Rule of dependency: `api -> jobs -> stages -> providers/store -> core`. `core` imports nothing else. A stage never talks
to HTTP; the API never talks to a model.

## 5. Decisions

### 5.1 Fields and prompts become data (the biggest win)
- `config/fields.yaml`: for each field `name`, `label`, `group`, `question`, optional `hint`, `required_named_entity`
  (e.g. solver must name software), `enabled`. Order in the file is the order on the page.
- `config/prompts/system.md`: the system prompt as a template with `{fields}` and `{sectors}` placeholders.
- **Prompt version = short hash of (system.md + fields.yaml)**, computed by code. Editing a question automatically creates
  a new version; nothing to remember. The old hand-bumped `PROMPT_VERSION` goes away.
- Startup validation: unknown keys, duplicate names, empty questions, or two fields with the same question stop the
  server with one plain-English error naming the file and line.
- A **Fields page** in the UI edits `fields.yaml` (reorder, reword, enable/disable, add) and shows which papers are now
  out of date ("extracted with an older prompt"). Saving writes the file; git still tracks it.

### 5.2 Storage: normalised, migrated, with history
- Numbered migrations in `store/migrations/001_*.sql`, applied at start, tracked in `schema_version`.
- Tables: `papers`, `runs` (provider, model, prompt hash, fields hash, started, finished, status), `claims`
  (run, field, value, kind, status), `evidence` (claim, quote, page, verified, position), `reviews`
  (claim, action, edited_value, note, time), `jobs`, `job_events`.
- A re-run creates a **new run**; old runs stay, so prompt v2 and v3 can be compared side by side. "Current" = latest
  finished run per paper.
- The existing `extractions.record_json` is imported once by migration `00X` into the new tables.
- **Human edits live in `reviews`, never over the model's claim.** The page shows the edited value, with "model said: ..."
  one click away. A claim edited by hand with no quote is allowed only if the owner marks it "my own note" (clearly labelled,
  excluded from the quote-verified count).

### 5.3 Providers as plugins
- `providers/base.py` keeps the existing `LLMProvider` protocol. `providers/registry.py`: `register("ollama", OllamaProvider)`.
  `pipeline.yaml` names the provider and model (`provider: ollama`, `model: qwen3:14b`, `think: false`, `timeout_s`,
  `num_ctx`). Adding Claude later = one new file plus one line in the registry.
- Policy (`core/policy.py`) wraps every provider call and is **not** configurable: confidential papers never reach a
  remote provider, a remote provider is blocked while the monthly cap is 0.

### 5.4 Stages and jobs
- Each stage is a small class with the same shape; `pipeline.yaml` lists the order. Today: parse, extract. Later:
  synthesize, matrix. The verify step stays inside extract and cannot be switched off.
- Extraction results are saved **per chunk** as they arrive, so a crash or a 300 s timeout resumes at the next chunk
  instead of restarting a 12-minute run.
- Jobs: `POST /api/v1/jobs {type: "extract", paper_ids, force}` returns at once; a worker thread runs them one at a time
  (the GPU is the bottleneck); the page polls `GET /api/v1/jobs/{id}` for "chunk 3 of 5, paper 2 of 14", with Cancel.
  The CLI stays and uses the same code.

### 5.5 API
- Everything under `/api/v1`, with pydantic response models so the contract is visible in `/docs` (FastAPI's built-in
  page). Contract tests pin the JSON shape the UI depends on. Existing routes are kept as aliases until the UI moves.

### 5.6 UI/UX: modules and tokens, no build step
- `static/index.html` becomes a thin shell. Code in `static/js/`: `api.js`, `store.js` (state), `router.js` (hash routes),
  `components/` (field-card, evidence-window, chip, job-bar, dialog), `views/` (papers, results, fields, review).
  Plain ES modules; the browser loads them directly.
- `css/tokens.css` holds every colour, size, radius and font as CSS variables, with light and dark values. Restyling =
  editing that one file.
- Views: **Papers** (existing), **Results** (per paper, the field cards with the expandable evidence window, edit and
  approve buttons, "model said" toggle, run picker to compare prompt versions), **Fields** (edit questions), **Jobs**
  (progress). Accessibility: every control keyboard-reachable, native `<details>` for the evidence arrow.
- Playwright tests per view, headless in CI and headed on request for the owner.

### 5.7 Maintainability aids
- `ARCHITECTURE.md` with a recipe each for: add a field, change a question, add a provider, add a stage, add a view,
  restyle, add a migration. Each recipe lists the exact files to touch and the test that must pass.
- `pytest` stays the single check command; a `make check` (or `scripts/check`) runs tests plus config validation.
- Decision log (`docs/decisions/`) for choices like "no build step", so they are not re-argued.

### 5.8 Export to Word
- One click on the Papers page ("Export to Word") builds a `.docx` with the result fields of every selected paper (or every
  extracted paper when none is selected): per paper a section with each field's answer, and optionally the quotes with page
  numbers. Your edited answers appear instead of the model's, marked "(edited by you)"; own notes are marked "(my own note)".
- Papers with no finished run are left out and reported; papers read with an older prompt are noted as such.
- The file is built locally and downloaded by the browser; nothing is sent anywhere. Library: `python-docx` (my call).
- The layout lives in one file (`stages/export_docx.py`), with a recipe for changing it.

### 5.9 Tables
- Tables are rendered as Markdown blocks (`[[TABLE n]]`) next to the page text, so the model can read results whether they sit in
  running text or in a table. A quote may be a table row; it is verified cell by cell against a single row of a table on that
  page (numbers exact, order kept). Tables split across pages and scanned (image) tables are not handled yet.

## 6. Constraints that do not change
Verbatim, code-verified quote with page for every model claim; default-deny for confidential papers; free mode with
cap 0 and a 10 EUR ceiling; English and German; Apple Calendar for the planner; UI work shown in a headed Playwright
window; no `git push` unless the owner says so.

## 7. Order of work (each step shippable, tests green before the next)
1. **Config as data**: `fields.yaml`, `system.md`, hash version, validation. (smallest, biggest payoff)
2. **Migrations and normalised store**, import of the existing record, run history.
3. **Jobs**: per-chunk saving, resume, worker, progress API, CLI on the same code.
4. **UI modules and tokens**: split the page, add Results and Jobs views.
5. **Review and edit**: reviews table, edit/approve in the Results view.
6. **Fields editor page** and out-of-date indicators.
7. **Provider registry** and `pipeline.yaml`.
8. **Word export** of the result fields.
9. `ARCHITECTURE.md` recipes finished alongside each step and verified at the end.

## 8. My calls (the owner has not decided these)
- No JS build step or framework; plain ES modules. (Beginner-friendly; revisit only if the UI outgrows it.)
- YAML for config (comments allowed, easy to read), edited also through the UI.
- Prompt version is a content hash, not a number.
- SQLite stays; migrations are plain SQL files.
- One job at a time.
- The Fields editor writes `fields.yaml` directly (git shows every change).

## 9. Open for the builder
Exact table columns and indexes; how the worker survives a server restart (mark running jobs "interrupted" on start);
the exact YAML validation messages; the visual design of the Results and Fields views (a mockup comes before step 4).
