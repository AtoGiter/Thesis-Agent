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

## Extraction (stage 3)

- `.venv/bin/python -m thesis_agent.extract_cli --paper 3 --model NAME` : reads one paper with a local Ollama model and stores methods, findings and limitations, each with an exact quote and page that the code has checked against the PDF. `NAME` is the model shown by `ollama list`.
- `.venv/bin/python -m thesis_agent.extract_cli --all --model NAME` : the same for every paper (books over 80 pages and scanned files are skipped and reported).
- Add `--force` to run a paper again. Claims whose quote is not found in the paper are dropped and counted as `rejected`.
- `ollama list` : shows the models downloaded on your Mac. `ollama ps` : shows which model is loaded right now.
- Extraction runs fully on your Mac (free, nothing is sent anywhere). A 12-page paper can take several minutes; each model call times out after 300 seconds.
- The request sets `think: false`, because `qwen3` models otherwise "think" for minutes before answering and hit the timeout (found 2026-11-08, first run on paper 5).

## The 16 extracted fields (prompt v2)

Each field has its own question (listed in `thesis_agent/schema.py`, shown on the results page), and one passage of the paper can back only one field.

- Whole-paper: contribution (what is new), methodology (mathematical and physical approach), main results, outlook and future work.
- Model details: formulation, objective, solver (a named solver only), horizon and timestep, forecasting, system assets, setting and sector, process constraints, fuels and emissions, metrics and definitions, economics, validation and baseline.
- Plus limitations, each labeled `author-stated` or `agent-inferred`. A field the paper does not answer stays "not stated".
- Every answer lists one to four verified passages (quote + page). An answer that rests only on page 1 (usually the abstract) loses to an answer from the body; its page-1 passage stays as extra evidence. Reference-list pages are never sent to the model.

## Results page

Start the server, open http://127.0.0.1:8000/ and press **View results** on an extracted paper. Under each field, click the arrow ("Based on N passages") to see the quotes and pages the answer comes from.

## Extraction status

- Model: `qwen3:14b` (9.3 GB, local via Ollama).
- Run 1 (paper 5, thinking on): failed, model took longer than 300 seconds. Nothing stored.
- Run 2 (paper 5, `think: false`): done in 12.6 minutes, 43 claims verified, 12 rejected, 0 chunk errors. Draft quality notes (owner verdict pending): solver field only says MILP (no solver named); economics and forecasting are thin; one junk limitation came from the references page; the same quote backs several fields.
- Remaining papers (`--all`): not run yet.

## Voice (experimental)

- Install the voice packages with `pip install -e ".[voice]"`.
- Download the speech model once (about 547 MiB, saved to `~/.thesis-agent/models/`) with `python scripts/download_whisper_model.py`.
- Start the push-to-talk demo with `python -m thesis_agent.voice.cli`, then press Enter, speak, and press Enter again.
- The first run asks macOS for microphone permission for the Terminal app (System Settings > Privacy & Security > Microphone); click Allow.
- Start the demo in the Terminal app (an interactive window with a keyboard), not through a tool that has no keyboard; without one it stops with a short message.
- The default voices are Stephanie (English) and Markus (German), both the Enhanced versions installed on the Mac.
- To use other voices, set `THESIS_VOICE_EN` / `THESIS_VOICE_DE` or pass `--voice-en NAME` / `--voice-de NAME` (flags win); `say -v '?'` lists the installed voices.
- The demo only repeats what you said and pretends to delete a note; it changes no data.
