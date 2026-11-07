# Voice in the page (design)

Date: 2026-11-08. Builds on `2026-11-07-thesis-agent-design.md` (goal G4, rule "voice never edits data without confirmation"),
`2026-11-08-modular-architecture-design.md` (layers, API v1, jobs) and the voice module on branch `voice-module`
(`thesis_agent/voice/`: Whisper speech-to-text, macOS `say` voices, `VoiceSession` with confirmation).

## 1. Intent
The owner wants to talk to the tool from the page: press a microphone button, ask "Which solver does the food-plant paper use?",
hear a short spoken answer (Stephanie in English, Markus in German) and SEE the full answer with the quotes and page numbers it
comes from. Typing the same question must work too. Spoken answers are short; evidence is always shown on screen.

## 2. Goals, non-goals, anti-goals
**Goals**: voice and typed questions about the extracted results; answers only from stored, code-verified results (never invented);
English and German (answer in the language asked); evidence shown from the stored quotes; "extract paper X" / "extract all unread
papers" by voice or typing, only after a spoken or clicked yes; everything local.
**Non-goals (this plan)**: wake word and hands-free mode; free-form chat/summaries written by a language model; voice for the planner;
browser-side audio capture (hosted use) — the design keeps a seam for it.
**Anti-goals**: an answer that is not backed by stored evidence; any change of data or start of work without confirmation;
audio saved to disk or sent anywhere; a page that silently does nothing when the microphone or model is missing.

## 3. Decisions
- **The server records and speaks on the same Mac** (my call). The button calls `POST /api/v1/voice/start` and `/stop`; the Python
  server records from the default microphone (`sounddevice`), transcribes with the Whisper model already downloaded, answers, and plays
  the reply with `say`/`afplay`. No browser audio formats, no browser microphone permission, reuses the reviewed voice code. The
  response also carries the text so the page shows it. Hosted use later = a new capture/playback adapter, not a rewrite.
- **One dialogue engine for voice and typing**: `VoiceSession.handle_text(text, language)` (the part of a turn after speech-to-text).
  The typed Ask box and the microphone both go through it, so the confirmation rules cannot diverge.
- **The "brain" is retrieval, not a chatbot** (my call): a rule-based assistant resolves which paper and which field a question means
  (numbers like "paper five"/"Paper fünf", distinctive title words, and field words/aliases from `config/fields.yaml`), then answers
  from the stored values, with the stored quotes as sources. If it is unsure it asks ("Which one: …?") — it never guesses. A language
  model for routing can be added later behind the same function.
- **Aliases live in `fields.yaml`** (optional `aliases:` list per field, English and German), so the owner can teach new words in the
  Fields page without code.
- **Actions only through confirmation**: "extract paper 3", "extract all unread papers", "cancel the job" create a pending action; the
  page shows Yes/No buttons AND listens for spoken yes/ja; only then the job runner is called. Typing "yes"/"ja" works too.
- **Conversations are in memory** (30 min idle timeout), never written to the database; audio is never written to disk (the temporary
  `say` file is deleted).
- Speech models load once at first use (about 8 s) and stay loaded; GPU is shared with Ollama, so a running extraction slows voice
  answers (documented; not blocked).

## 4. Constraints that do not change
Verbatim, code-verified quotes only; confidential/unreviewed rules for providers (voice uses no provider); free mode; English + German;
tokens-only styling, `textContent` only; no JS build step; explicit-path commits; no push without the owner's word.

## 5. Open for the builder
Exact German phrasing tables; number-word coverage (1-30 is enough to start); how the microphone level is shown (optional).
