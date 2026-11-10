# thesis-agent

Web-based planner and synthesis agent for my B-Thesis on an Intelligent Energy
Management System (LP-based Model Predictive Control) for a ceramic brick plant.

It reads scientific papers (PDFs) with a language model that runs on your own Mac and answers a fixed list of questions about each one, every answer with an exact quote and page number checked against the PDF. You review and correct the answers in a web page and export them to Word. For how the code is organised, see `ARCHITECTURE.md`.

## Install

You need Python 3.11 and, for extraction, the Ollama app with a model downloaded (`ollama list` shows your models).

`python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"` : creates a private Python environment and installs the project into it.

### After updating the code

Run `.venv/bin/pip install -e ".[dev]"` again. The new version needs two more libraries (pyyaml and python-docx), and this command installs them.

### Old and new code on one database

The new version adds tables to `data/thesis.db` and imports the old results once. The old version keeps working on the same file, but results made by one version are not visible to the other, so do not alternate: keep one version. If you have two databases (for example one made by the overnight or another copy of the program, and the real one), choose the one you want to keep: first make a backup copy of `data/thesis.db`, then copy the file you want to keep over `data/thesis.db`.

## Start the server

`.venv/bin/uvicorn thesis_agent.api.app:app --host 127.0.0.1 --port 8000` : starts the server on your Mac only (the path `thesis_agent.api.app:app` names the app). Open http://127.0.0.1:8000/health to see it is alive, http://127.0.0.1:8000/ for the control panel and http://127.0.0.1:8000/#/papers for the papers page.

`THESIS_PAPERS_DIR="/path/to/pdfs" .venv/bin/uvicorn ...` : starts the server with your papers folder preset (use the same options as above in place of `...`), so Scan folder needs no path typed.

## Commands

| Command | What it does |
|---|---|
| `python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"` | creates a private Python environment and installs the project into it |
| `.venv/bin/uvicorn thesis_agent.api.app:app --host 127.0.0.1 --port 8000` | starts the server on your Mac only; open http://127.0.0.1:8000/health to see it is alive |
| `scripts/check` | checks the config files, then runs all tests (the tests alone: `.venv/bin/pytest -q -W ignore`) |
| `.venv/bin/python -m thesis_agent.check_config` | checks `config/fields.yaml`, `config/pipeline.yaml` and `config/prompts/system.md` and prints one line (`Config OK: ...`) or the problem |
| `THESIS_PAPERS_DIR="/path/to/pdfs" .venv/bin/uvicorn ...` | starts the server with your papers folder preset, so Scan folder needs no path typed |
| `.venv/bin/playwright install chromium` | one-time download of the test browser (about 100 MB), used to watch the page in a real browser window |
| `.venv/bin/python -m thesis_agent.extract_cli --paper 3 --model NAME` | reads one paper with a local Ollama model; `NAME` is the model shown by `ollama list` |
| `.venv/bin/python -m thesis_agent.extract_cli --all --model NAME` | the same for every paper (books over 80 pages and scanned files are skipped and reported) |
| `ollama list` | shows the models downloaded on your Mac |
| `ollama ps` | shows which model is loaded right now |

Open http://127.0.0.1:8000/#/papers while the server runs: the papers page (scan a folder, mark papers Confidential or OK to send). The page is plain ES modules and CSS under `thesis_agent/static/` (colours and sizes in `css/tokens.css`). While the server runs, http://127.0.0.1:8000/docs is FastAPI's built-in page that lists every API call and lets you try it.

## Config files

- `config/fields.yaml`: the questions asked of every paper (16 today). To change them use the Fields page (papers read with older questions are marked "out of date"), or edit the file.
- `config/prompts/system.md`: the instructions sent to the model. The prompt version (a short hash stored with each run) updates by itself when this file or a field changes.
- `config/pipeline.yaml`: how papers are read: which model backend, how long one call may take, how much text per call, the page limit. It has a short comment on every line. Edit it and restart the app. A `THESIS_...` variable, for example `THESIS_MAX_PAGES`, wins; then `.env`, then `config/pipeline.yaml`, then built-in defaults. If a file has a typo, the app says which file and which setting is wrong and does not start.

## Extracting papers

Each field has its own question (listed in `config/fields.yaml`, shown on the results page), and one passage of the paper can back only one field.

- Whole-paper fields: contribution (what is new), methodology (mathematical and physical approach), main results, outlook and future work.
- Model details: formulation, objective, solver (a named solver only), horizon and timestep, forecasting, system assets, setting and sector, process constraints, fuels and emissions, metrics and definitions, economics, validation and baseline.
- Plus limitations, each labeled `author-stated` or `agent-inferred`. A field the paper does not answer stays "not stated".
- Every answer lists one to four verified passages (quote + page). An answer that rests only on page 1 (usually the abstract) loses to an answer from the body; its page-1 passage stays as extra evidence. Reference-list pages are never sent to the model. Claims whose quote is not found in the paper are dropped and counted as `rejected`.

**From the page.** Choose a model in the **Model** box (the list comes from Ollama), then press **Extract** on a paper, or tick papers and press **Extract selected**. Progress shows at the top of every page, and the **Jobs** page lists every run. One job runs at a time.

**From the command line.** `.venv/bin/python -m thesis_agent.extract_cli --paper 3 --model NAME` reads one paper and stores methods, findings and limitations, each with an exact quote and page that the code has checked against the PDF. Use `--all` for every paper and add `--force` to run a paper again.

**From the server with curl.** With the server running, this starts extraction of every readable paper in the background (use your model name from `ollama list`):

`curl -X POST http://127.0.0.1:8000/api/v1/jobs -H 'Content-Type: application/json' -d '{"type": "extract", "model": "NAME"}'`

It answers with `{"id": 1}`. Look at progress with `curl http://127.0.0.1:8000/api/v1/jobs/1`, stop it with `curl -X POST http://127.0.0.1:8000/api/v1/jobs/1/cancel`. Add `"paper_ids": [3, 5]` to pick papers and `"force": true` to run them again.

**Models.** Extraction runs fully on your Mac (free, nothing is sent anywhere). A 12-page paper can take several minutes; each model call times out after 1200 seconds (`timeout_s` in `config/pipeline.yaml`). The request sets `think: false`, because `qwen3` models otherwise "think" for minutes before answering and hit the timeout (found 2026-11-08, first run on paper 5).

**Stopping and resuming.** If the server stops during a job, the job is marked interrupted and a new job resumes the saved work. Start the server only when no command-line extraction is running; after a crash or restart the server marks leftover running jobs and runs as interrupted, and the next extraction resumes them.

**The control panel (home page).** http://127.0.0.1:8000/ opens a black control panel drawn with symbols only; hover a symbol for half a second (or Tab to it) to see its word, and the "?" button lists every symbol in English and German. The big button in the middle talks to the assistant (the same microphone as the header button; the ring around it shows ready, listening, thinking, speaking, waiting for a yes, or an error, and stays still if your Mac is set to reduce motion). The keyboard symbol under it opens a box to type a question (Enter sends); answers appear below it. Left knob: answer language (A = English, Ä = German, arrows = automatic); levers: read answers aloud, read quotes aloud (wake word: coming soon). Right knob: rules only or thinking mode (planner: coming soon); levers: confirm before actions (always on), show sources open, planner (coming soon). Every change is saved at once and kept after a restart; if a save fails the switch moves back and the panel says why. The symbols at the top left open the Papers, Fields and Jobs pages. The model you type in the Model box on the Papers page is also stored as the default model for spoken and typed questions.

**Ask about your papers.** The Ask box under the menu answers typed questions in English or German from the stored results only, with the quotes and pages under each answer ("Sources"; "The model's sources" when you edited the value). Nothing is changed or started without a Yes. Conversations live in memory and end after 30 minutes idle.

**Ask by voice.** The microphone button (in the Ask panel, and a small one next to the menu) starts listening; press it again to send. Space or Enter toggles it, Escape stops the spoken answer. The page shows "I heard: ..." above the answer, which has the same quotes and Yes/No buttons as a typed one, and spoken and typed questions share one conversation. If voice is not available the button is disabled and the reason is shown next to it; typing keeps working. If the microphone is blocked, allow it in System Settings > Privacy & Security > Microphone.

## Reviewing and editing answers

Start the server, open http://127.0.0.1:8000/#/papers and press **View results** on an extracted paper. Under each field, click the arrow ("Based on N passages") to see the quotes and pages the answer comes from.

On a paper's results page each answer has Approve, Edit and Add note buttons: your edit is shown instead of the model's answer (the model's original stays one click away under "model said"), and a field the model left empty can get your own note. A review never changes what the model said.

## Exporting to Word

On the papers page tick the papers and press **Export to Word** (or **Export all to Word** for every paper with results); untick "Include quotes and page numbers" for a shorter document.

## Exporting the plan as a PDF

On the timeline page (http://127.0.0.1:8000/#/timeline) press the page symbol ("Export PDF") at the top right, choose **Deutsch** or **English** and whether the bars show the progress fill and the today marker, then press **Export**. The server prints the stored plan (title, as-of date, Gantt chart, milestones, phases at a glance, work packages and results; A4 landscape with page numbers) with its own headless Chromium, saves it in `~/Documents/ThesisAgent/exports/` as `Zeitplan-Bachelorarbeit-YYYY-MM-DD-de.pdf` or `Thesis-Schedule-YYYY-MM-DD-en.pdf` (an existing file is never overwritten: `-2`, `-3`, ... is added) and the browser downloads it too; the dialog shows where it was saved. No model and no network are used. Another folder: `THESIS_EXPORT_DIR=/path/to/folder`.

The PDF needs Playwright and its Chromium, an optional extra: `.venv/bin/pip install -e ".[pdf]"` and then `.venv/bin/playwright install chromium` (the `dev` extra already includes Playwright). Without them the dialog says so and offers **Print from the browser**, which prints the timeline page black on white.

## Running the tests

`scripts/check` checks the config files and then runs all tests. The browser tests need `.venv/bin/playwright install chromium` once.

## Troubleshooting

- **Extraction does nothing or fails at once.** Ollama is probably not running: start the Ollama app and check that `ollama list` shows your model.
- **"Address already in use" when starting the server.** Another server already uses port 8000. Stop it, or start this one with `--port 8001` (and use that port in the addresses above).
- **The app or a command stops with a message about a file.** The message names the file and the setting; fix it (or run `.venv/bin/python -m thesis_agent.check_config`) and start again.
- **Tests are slow while an extraction runs.** The model uses most of the machine; run the tests when no extraction is running.

## Notes

The voice module (experimental, command line only for now) is described in the Voice section below.

Corpus status (first scan of Zotero storage, 2026-11-07): 14 PDFs, all readable with a text layer, all English, 0 duplicates, 0 scanned. Papers are classified Confidential / OK to send on the papers page; nothing is sent to any API in this version.

Extraction status (dated notes): model `qwen3:14b` (9.3 GB, local via Ollama). Run 1 (paper 5, thinking on) failed, the model took longer than the then 300-second limit; nothing stored. Run 2 (paper 5, `think: false`) was done in 12.6 minutes, 43 claims verified, 12 rejected, 0 chunk errors; draft quality notes (owner verdict pending): solver field only says MILP (no solver named); economics and forecasting are thin; one junk limitation came from the references page; the same quote backs several fields. Papers that have not been extracted yet: run extraction from the Papers page; see the Jobs page for progress.

## Voice (experimental)

- Install the voice packages with `pip install -e ".[voice]"`.
- Download the speech model once (about 547 MiB, saved to `~/.thesis-agent/models/`) with `python scripts/download_whisper_model.py`.
- Start the push-to-talk demo with `python -m thesis_agent.voice.cli`, then press Enter, speak, and press Enter again.
- The first run asks macOS for microphone permission for the Terminal app (System Settings > Privacy & Security > Microphone); click Allow.
- Start the demo in the Terminal app (an interactive window with a keyboard), not through a tool that has no keyboard; without one it stops with a short message.
- The default voices are Stephanie (English) and Markus (German), both the Enhanced versions installed on the Mac.
- To use other voices, set `THESIS_VOICE_EN` / `THESIS_VOICE_DE` or pass `--voice-en NAME` / `--voice-de NAME` (flags win); `say -v '?'` lists the installed voices.
- Spoken replies have no length limit by default (0): the whole answer is read, with your edit / approval marks but without quotes or page numbers. To cap it, set `THESIS_VOICE_MAX_SPOKEN_CHARS=900` (120 to 5000 characters, about 900 characters is 75 seconds): a longer answer is then read as whole sentences and ends with "More on screen."; the page always shows the full text. Escape stops a long answer at any time.
- A question you asked by voice that needs thinking is answered in two steps: "Let me think about that." at once, then the finished brainstorm is read aloud (a failure is read as one short sentence). It is never read over the microphone or other speech: then the page shows "Not read aloud: the microphone was busy." Typed questions are never read aloud. `THESIS_VOICE_SPEAK_REPLIES=false` turns all reading aloud off (the page still shows every answer).
- The demo only repeats what you said and pretends to delete a note; it changes no data.
