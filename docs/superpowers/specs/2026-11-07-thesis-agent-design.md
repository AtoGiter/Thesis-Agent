# Thesis Agent: Design

Date: 2026-11-07
Owner: AtoGiter (beginner with GitHub, servers and APIs; wants guidance at each step)
Status: DRAFT v2 (builder review done, owner answers added), awaiting owner approval. Nothing is built until approved.

Items marked **(owner)** were decided by the owner. Items marked **(my call)**
are the author's choices and can be changed.

## 1. Intent and why

The owner is writing a B-Thesis on an Intelligent Energy Management System
(IEMS) for a ceramic brick factory with onsite renewables. A linear-programming
Model Predictive Controller (MPC) allocates energy at each time step to
minimize primary energy consumption and maximize self-sufficiency percentage,
which reduces fossil fuel use and brings an economic benefit **(owner)**.

The literature is large (hundreds of PDFs). The owner needs a web-based agent
that does three jobs:

1. **Synthesis:** scan the PDFs, extract methodologies, findings and
   limitations, and build a thematic synthesis matrix **(owner)**.
2. **Thinking partner:** link the owner's own ideas to the papers and to the
   current state of the art, and act as a brainstorming partner **(owner)**.
3. **Planner:** keep the thesis plan, tasks and deadlines **(owner)**.

It must work hands-free by voice as well as by typing **(owner)**.

The central risk is a fluent but unfounded answer (invented citations or
misattributed findings). The design is built around preventing that.

## 2. Goals

- G1. Every extracted claim carries paper, page and a verbatim quote that is
  checked against the source text by code, not by the model.
- G2. A matrix of papers by themes, exportable to a spreadsheet and Markdown.
- G3. A conversation (typed or voice) in which an idea is answered as
  supported, contradicted, or a possible gap, each with citations.
- G4. Hands-free voice: wake word, voice-activity detection, interruption.
- G5. A planner that turns conversation into tasks and knows the thesis
  structure and deadlines.
- G6. Persistent memory: research questions, decisions and rejected ideas
  survive between sessions.
- G7. A review queue of newly published papers on the owner's themes.
- G8. Web-based, with its GitHub repo and deployment explained step by step.

## 3. Non-goals

- Writing thesis prose. The agent produces evidence and matrices; the owner
  writes.
- Replacing the owner's judgment on what counts as a gap or contribution.
- Building or running the MPC optimizer itself.
- Multi-user accounts or public access (single owner for now) **(my call)**.

## 4. Anti-goals (a failure even if it technically works)

- A citation, quote or number the agent cannot trace to a source passage.
- Silent changes to the corpus or matrix (new papers and edits need approval).
- Blending the owner's ideas, the literature, and the agent's inference
  without labels.
- A brainstorming partner that agrees with everything.
- Confidential or unpublished papers leaving the owner's control without the
  owner knowing.

## 5. Rules (apply everywhere)

1. **Traceability.** Every claim: paper id, page, exact quote. No quote means
   rejected. A script verifies the quote exists in the parsed text.
2. **Extract, then synthesize.** Stage 1 fills a schema per paper. Stage 2
   builds the matrix only from validated stage 1 records.
3. **"Not stated" over guessing.** Missing fields stay empty. Limitations are
   tagged `author-stated` or `agent-inferred`.
4. **Three labels on every statement:** `owner idea`, `literature (cited)`,
   `agent inference`.
5. **Sector tag per paper:** `same sector` (ceramics/bricks),
   `analogous process industry` (cement, glass, steel, food drying),
   `building/other`. This shows how thin direct evidence is.
6. **Approval gates:** themes, new papers and matrix edits change only after
   owner confirmation (spoken or typed).
7. **Argue against me is the default** in brainstorming. One question at a
   time. Divergent and critical modes can be switched.
8. **Reproducibility log:** every run records model, prompt version, date.
9. **Voice never edits data without confirmation.**
10. **Secrets** (API keys) live in a `.env` file that is never committed.

## 5a. Owner answers and resulting decisions

| Topic | Owner said | Decision |
|---|---|---|
| Papers | Zotero or a papers folder, count unknown, English and German | Stage 2 begins with an **inventory scan** (count, size, scanned vs text, language) before any extraction. Import from a Zotero export (BibTeX or CSL-JSON plus the PDF folder) or a plain folder (my call). Parser and extraction prompts must handle English and German. |
| Confidentiality | Mix of confidential and unclassified | Every paper has a `confidential` flag. **Confidential papers are never sent to the API** (my call, safest default). They are listed by metadata the owner types, and optionally processed later by a local model. Unclassified papers go to the API. The first import marks everything `unreviewed`, and nothing is sent until the owner has classified it. |
| Budget | Up to 10 euro per month; **start with a free version (0 euro)** | Start at a 0 euro cap (free tools only; paid features stay locked) and raise to at most 10 euro later. Enforced **in code**: a hard cap stops API calls at the limit. A cost estimate is shown before every batch. Use the cheapest suitable model for extraction, prompt caching and the batch API, and cache parsed text so no paper is paid for twice. Brainstorming and synthesis use the stronger model sparingly. If the estimate for the corpus exceeds the cap, the agent proposes a cheaper plan (fewer fields, abstract-first screening). |
| Voice language | Mix of English and German | Speech recognition must be multilingual with automatic language detection per utterance. Answers are given in the language the owner spoke (my call). |
| Planner | Owner tells the agent; connected to a calendar | Thesis structure and deadlines come from conversation and are stored in the planner. Calendar sync is two-way with **Apple Calendar** (owner's choice). The agent proposes events and creates them only after confirmation. Integration route (my call, decided at the planner stage): CalDAV via iCloud with an app-specific password while the app runs on the Mac, or macOS Calendar access for a local-only version. Hosting online later may limit which route works. |

Builder-check calls (all my calls):

- **Quote verification:** matching normalizes spacing, hyphenation and ligatures. Quotes from tables or equations are flagged `table-derived` and checked more loosely, and the flag is shown to the owner.
- **Spot-check:** sample about 10 percent of records. Pass mark is at most 5 percent wrong. The owner reviews the sample in the review page. On failure, fix the prompt or switch parser and re-run that batch before moving on.
- **Hosted login:** single password, EU hosting preferred.
- **New-paper queue:** on demand first, weekly schedule later.
- **Voice when hosted:** the browser captures audio and wake-word detection stays on the device. Speech recognition may need a cloud service, so this trade-off is flagged again at stage 7 and stage 9. Confidential material is never spoken into a cloud path without the owner knowing.

## 6. Architecture

One agent core, several front ends. Voice is a layer, not a second brain.

```
 Browser (web app: chat, matrix, planner, voice)
        |  HTTPS
 Backend server (Python, FastAPI)  <-- the "server API"
        |
 Agent core (Claude API with tools)
        |
 Tools: ingest_pdf, extract_record, search_corpus, build_matrix,
        verify_quote, link_idea, plan_*, memory_*, find_new_papers
        |
 Storage: SQLite (records, plan, memory) + vector index + parsed-text cache
```

Choices that are **my call** (changeable):

- Language and server: Python 3.11 and FastAPI. Python is already installed
  and is the standard for PDF and data work.
- Web front end: a simple page first (plain HTML and JavaScript), upgraded
  later if needed. This keeps the first version beginner-friendly.
- Model: Claude through the Anthropic API. A cheaper model for per-paper
  extraction, a stronger one for synthesis and brainstorming.
- Storage: SQLite plus a vector extension (for example sqlite-vec). Local and
  inspectable.
- Tool layer exposed in a way that works with the Claude Agent SDK and MCP,
  so the same tools can serve the web app and Claude Code.
- PDF parsing: Docling or Marker (keeps tables and equations), with OCR only
  for scanned files. Parsed text is cached once per paper.
- Voice: pipeline of local speech-to-text (Whisper-class, English and
  German), the agent, and text-to-speech. Wake word and voice-activity
  detection run locally, with a mute switch. Push-to-talk ships first;
  hands-free follows. Spoken answers are short; evidence is shown on screen.
  A realtime speech-to-speech model is a later option if the pipeline feels
  too slow.
- Deployment: develop on the owner's Mac first. Hosting online (a small
  cloud service) comes after the app works locally, with HTTPS and a login.

## 7. Extraction schema (starting point, owner can edit)

Per paper, each field with quote and page:

- Optimization: formulation (LP, MILP, nonlinear, stochastic), objective,
  single or multi-objective, solver.
- MPC: prediction horizon, control horizon, time step, receding horizon
  handling.
- Forecasting: what is forecast (PV, load, price, weather), method, accuracy.
- System: assets (PV, battery, heat pump, thermal storage, CHP, grid),
  setting (building, industry, sector tag).
- Process: kiln and dryer coupling, quality constraints, production-schedule
  coupling, constraint levels.
- Fuel and emissions: fuels displaced, CO2 and carbon-price treatment.
- Metrics: primary energy factors, definitions of self-sufficiency and
  self-consumption, cost.
- Economics: savings, investment, payback (or "not reported").
- Validation: simulation or real site, baseline (for example rule-based),
  reported improvement.
- Limitations: `author-stated` and `agent-inferred`, kept separate.

Starting themes (proposed from the owner's topic, to be approved):
LP/MILP versus nonlinear or stochastic MPC; uncertainty handling; thermal and
electrical coupling; linearization tradeoffs; metric definitions (a likely
inconsistency across papers); rule-based versus MPC baselines; deployment
versus simulation only; industrial versus building EMS; waste heat recovery
and thermal storage; techno-economic evaluation. State-of-the-art watchlist:
learning-based and reinforcement-learning hybrids, data-driven MPC, digital
twins.

## 8. Build order

Each stage ends with something the owner can see working and a commit.

1. Repo and backend skeleton (a "hello" server, run locally).
2. PDF ingest and parsed-text cache, tested on 5 to 10 owner PDFs.
3. Extraction with quote verification and a small review page.
4. Synthesis matrix, themes, export.
5. Chat with idea linking and the three labels.
6. Planner and persistent memory.
7. Voice: push-to-talk, then hands-free.
8. New-paper review queue (OpenAlex, Semantic Scholar, arXiv).
9. Put it online (hosting, HTTPS, login).

Stages are planned and built one at a time, with a spot-check of about 10 %
of extracted records against the PDFs before moving on.

## 9. Constraints

- The owner is new to GitHub, servers and APIs. Every new concept (API key,
  environment variable, port, deployment) is explained when first used.
- PDFs and `.env` never go to GitHub (`.gitignore` already blocks them).
- The repo `AtoGiter/Thesis-Agent` is private.
- API usage costs money. The agent shows a cost estimate before large batch
  runs, and a monthly budget cap is set by the owner **(my call)**.
- The owner's thesis files stay in Drive and are read, not moved.

## 10. Left to the builder

- Exact libraries and versions within the choices above.
- Database table layout and file organization.
- Web page layout and styling.
- Prompt wording, provided the rules in section 5 hold.
- Choice of wake-word and text-to-speech engines.
- Which hosting service to use at stage 9.
