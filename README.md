# thesis-agent

Web-based planner and synthesis agent for my B-Thesis on an Intelligent Energy
Management System (LP-based Model Predictive Control) for a ceramic brick plant.

Status: project setup. Design document comes next.

## Commands

- `python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"` : creates a private Python environment and installs the project into it.
- `.venv/bin/uvicorn thesis_agent.api.app:app --host 127.0.0.1 --port 8000` : starts the server on your Mac only; open http://127.0.0.1:8000/health to see it is alive.
- `scripts/check` : runs all tests (same as `.venv/bin/pytest -q -W ignore`).
- Open http://127.0.0.1:8000/ while the server runs: the papers page (scan a folder, mark papers Confidential or OK to send). The page is plain ES modules and CSS under `thesis_agent/static/` (colours and sizes in `css/tokens.css`).
- On a paper's results page each answer has Approve, Edit and Add note buttons: your edit is shown instead of the model's answer (the model's original stays one click away under "model said"), and a field the model left empty can get your own note.
- To get your results into Word: on the papers page tick the papers and press **Export to Word** (or **Export all to Word** for every paper with results); untick "Include quotes and page numbers" for a shorter document.
- `THESIS_PAPERS_DIR="/path/to/pdfs" .venv/bin/uvicorn ...` : starts the server with your papers folder preset, so Scan folder needs no path typed.
- `.venv/bin/playwright install chromium` : one-time download of the test browser (about 100 MB), used to watch the page in a real browser window.

## Corpus status

First scan of Zotero storage (2026-11-07): 14 PDFs, all readable with a text layer, all English, 0 duplicates, 0 scanned. Papers are classified Confidential / OK to send on the papers page; nothing is sent to any API in this version.

## Extraction (stage 3)

- `.venv/bin/python -m thesis_agent.extract_cli --paper 3 --model NAME` : reads one paper with a local Ollama model and stores methods, findings and limitations, each with an exact quote and page that the code has checked against the PDF. `NAME` is the model shown by `ollama list`.
- `.venv/bin/python -m thesis_agent.extract_cli --all --model NAME` : the same for every paper (books over 80 pages and scanned files are skipped and reported).
- Add `--force` to run a paper again. Claims whose quote is not found in the paper are dropped and counted as `rejected`.
- `ollama list` : shows the models downloaded on your Mac. `ollama ps` : shows which model is loaded right now.
- Extraction runs fully on your Mac (free, nothing is sent anywhere). A 12-page paper can take several minutes; each model call times out after 300 seconds.
- The request sets `think: false`, because `qwen3` models otherwise "think" for minutes before answering and hit the timeout (found 2026-11-08, first run on paper 5).

## Starting extraction from the server (background jobs)

With the server running, this starts extraction of every readable paper in the background (use your model name from `ollama list`):

`curl -X POST http://127.0.0.1:8000/api/v1/jobs -H 'Content-Type: application/json' -d '{"type": "extract", "model": "NAME"}'`

It answers with `{"id": 1}`. Look at progress with `curl http://127.0.0.1:8000/api/v1/jobs/1`, stop it with `curl -X POST http://127.0.0.1:8000/api/v1/jobs/1/cancel`. Add `"paper_ids": [3, 5]` to pick papers and `"force": true` to run them again. One job runs at a time; if the server stops during a job, the job is marked interrupted and a new job resumes the saved work. Start the server only when no command-line extraction is running; after a crash or restart the server marks leftover running jobs and runs as interrupted, and the next extraction resumes them.

## The 16 extracted fields

To change what is asked, use the Fields page (papers read with older questions are marked "out of date"), or edit `config/fields.yaml` or `config/prompts/system.md`; the prompt version (a short hash stored with each extraction) updates by itself.

To change how papers are read (which model backend, how long one call may take, how much text per call, the page limit), edit `config/pipeline.yaml` and restart the app. It has a short comment on every line. A `THESIS_...` environment variable, for example `THESIS_MAX_PAGES`, wins over the file. If the file has a typo, the app says which line setting is wrong and does not start.

Each field has its own question (listed in `config/fields.yaml`, shown on the results page), and one passage of the paper can back only one field.

- Whole-paper: contribution (what is new), methodology (mathematical and physical approach), main results, outlook and future work.
- Model details: formulation, objective, solver (a named solver only), horizon and timestep, forecasting, system assets, setting and sector, process constraints, fuels and emissions, metrics and definitions, economics, validation and baseline.
- Plus limitations, each labeled `author-stated` or `agent-inferred`. A field the paper does not answer stays "not stated".
- Every answer lists one to four verified passages (quote + page). An answer that rests only on page 1 (usually the abstract) loses to an answer from the body; its page-1 passage stays as extra evidence. Reference-list pages are never sent to the model.

## Results page

You can also start extraction from the page: choose a model in the **Model** box (the list comes from Ollama), then press **Extract** on a paper, or tick papers and press **Extract selected**. Progress shows at the top of every page, and the **Jobs** page lists every run.

Start the server, open http://127.0.0.1:8000/ and press **View results** on an extracted paper. Under each field, click the arrow ("Based on N passages") to see the quotes and pages the answer comes from.

## Extraction status

- Model: `qwen3:14b` (9.3 GB, local via Ollama).
- Run 1 (paper 5, thinking on): failed, model took longer than 300 seconds. Nothing stored.
- Run 2 (paper 5, `think: false`): done in 12.6 minutes, 43 claims verified, 12 rejected, 0 chunk errors. Draft quality notes (owner verdict pending): solver field only says MILP (no solver named); economics and forecasting are thin; one junk limitation came from the references page; the same quote backs several fields.
- Remaining papers (`--all`): not run yet.

While the server runs, open http://127.0.0.1:8000/docs for FastAPI's built-in page that lists every API call and lets you try it.
