# Thesis Agent: system description

## 1. Purpose and scope
A web-based planner and literature-synthesis agent for a B-Thesis on an Intelligent Energy Management System (LP-based Model Predictive Control) for a ceramic brick plant. It runs entirely on one Mac, with no cloud service in the loop.

Rules built into the design:
- **Free mode:** no paid model is called (spend cap 0, ceiling 10 EUR a month if that is ever changed).
- **Confidentiality:** a paper is sent to an outside API only if its label allows it. Today every paper is read locally.
- **Human in the loop:** nothing is changed or started, by typing or by voice, without an explicit Yes.
- **Languages:** English and German, in the interface and in speech.

## 2. Overview
```
 Browser (control panel, pages)  <-- HTTP, 127.0.0.1 only -->  FastAPI server (uvicorn)
                                                                  |
        voice (Whisper STT, macOS `say` TTS)    assistant (rule-based answers, optional thinking)
                                                                  |
                       jobs (one background job at a time) --> stages (ingest, parse, chunk, extract, export)
                                                                  |
                                    providers (Ollama, local)     store (SQLite)     core (schema, quote check, guard)
```

## 3. Components
| Layer | Folder | Role |
|---|---|---|
| Page | `thesis_agent/static/` | Plain HTML, CSS and JavaScript, no build step (control panel, Papers, Fields, Jobs, Library, Timeline) |
| API | `thesis_agent/api/` | FastAPI routes for papers, fields, jobs, review, export, assistant, voice, panel settings, plan and PDF |
| Voice | `thesis_agent/voice/` | Microphone capture, Whisper speech-to-text, macOS text-to-speech, dialogue session |
| Assistant | `thesis_agent/assistant/` | Answers questions from stored results with sources; optional thinking mode; actions need a Yes |
| Jobs | `thesis_agent/jobs/` | Runs background work, one job at a time, resumable |
| Stages | `thesis_agent/stages/` | Ingest, PDF parse, chunking, prompts, extraction, views, Word export |
| Providers | `thesis_agent/providers/` | Model backends (Ollama today) behind a registry and a fixed policy |
| Store | `thesis_agent/store/` | SQLite access with numbered migrations |
| Core | `thesis_agent/core/` | Schema, quote verification, confidentiality guard, budget, policy, errors |

A layer may import only from layers below it. Tests enforce the key rules (`tests/test_layout.py`).

## 4. Main data flow: reading a paper
1. **Scan:** PDFs are found in the Zotero folder and recorded as papers, with page count, language and label.
2. **Parse and chunk:** the text is extracted per page (reference pages are dropped) and cut into pieces.
3. **Extract:** a local model (`qwen3:14b`, `think: false`) answers each field of `config/fields.yaml` (16 today) for each piece.
4. **Verify:** the code checks each quote against the PDF text. A claim whose quote is not found is dropped and counted as rejected.
5. **Store:** claims and their evidence (quote and page) are saved against a run. Raw replies are kept so an interrupted job resumes.
6. **Review:** you approve, edit or add notes. A review never overwrites what the model said.
7. **Export:** Word report, dataset CSV files and the plan PDF.

## 5. Data
One SQLite file (`~/thesis-data/thesis.db` for this installation), not in git. Tables: `papers`, `runs`, `claims`, `evidence`, `chunk_results`, `reviews`, `jobs`, `spend`, `schema_version`. Runs are history, so a re-run never deletes an older result. Parsed text is cached beside the database.

## 6. Configuration
`config/fields.yaml` (questions), `config/prompts/system.md` and `thinking.md` (model instructions), `config/pipeline.yaml` (model, timeouts, limits). Precedence: `THESIS_...` environment variable, then `.env`, then YAML, then the built-in default. A broken file stops the program with a message naming the file.

## 7. Technology
Python 3.11, FastAPI and uvicorn, SQLite, Ollama with `qwen3:14b`, Whisper (`ggml-large-v3-turbo-q5_0`) for speech recognition, macOS `say` (voices Stephanie and Markus) for speech output, python-docx for Word, headless Chromium (Playwright) for the plan PDF, pytest and Playwright for tests (1681 passing at the last full run).

## 8. Deployment
Local only: the server listens on `127.0.0.1:8810` and is not reachable from other devices. Start it from the Terminal app so that macOS grants microphone access. The model runs in the Ollama app on the same Mac.

## 9. Security and privacy
- Listens on the local address only.
- Papers marked unreviewed are blocked from any remote provider; remote providers are refused for thinking until spend is metered.
- Voice recordings are processed on the Mac and are not kept.
- The database is excluded from git. Back it up by copying the file.

## 10. Decisions and limits
Design decisions are recorded in `docs/decisions/0001` to `0006` (no JavaScript build step, fields as data, runs as history, one background job with resume, provider registry with fixed policy, Word export built in memory). Not built yet: thesis-progress KPIs, custom KPIs, the 4 long books (over 80 pages), and a hosted database such as Postgres. A move to Postgres would be its own project.

For code layout and change recipes, see `ARCHITECTURE.md`. For daily use, see `docs/USER_GUIDE.md`.
