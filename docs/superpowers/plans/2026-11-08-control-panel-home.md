# Control-Panel Home Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A home page `#/` that looks and works like a minimalist black control panel: a big talk button in the middle, real knobs and switches left and right that change the assistant, an agenda of tasks below, and gauges with real data at the bottom.

**Architecture:** A small server side (settings store + API, tasks store + API, stats API, plus a few behaviours in the assistant/voice path that the switches control) and a new set of plain ES-module UI components (icons, knob, lever, ring, gauge, panel view) that reuse the existing voice controller, ask panel, answer card and thinking card. No build step, tokens only, `textContent` only.

**Tech Stack:** Python 3.11, FastAPI, SQLite (numbered migrations), pydantic, plain ES modules, inline SVG, one `<canvas>`, pytest + Playwright (headless).

**Spec:** `docs/superpowers/specs/2026-11-08-control-panel-home-design.md` (sections 3 and 6 are binding); approved look: `docs/design/control-panel-mockup.html` (structure, two-colour rule and symbols rule are binding, pixel details are not). Builds on `2026-11-08-voice-in-page-design.md`.

## Global Constraints

- **Two colours only:** the black/graphite family (white and grey are its tints) plus ONE accent (`--panel-accent`: ice blue in dark theme, deeper blue in light theme). No amber, green, orange or red anywhere on the panel; errors and warnings by shape and motion (cross symbol, dashed outline, slow blink), never colour alone.
- **No aluminium; no words on the panel:** button/knob faces are a shade of white on a black base (no metallic gradients; inverted in the light theme); NO visible words on the panel except the owner's own task titles; the dial state, counts and everything else are symbols and numbers; screen readers get the words through visually hidden text and tooltips (spec section 7).
- **Symbols instead of words, no emojis:** labels are inline SVG icons from one set (`static/js/components/panel/icons.js`), one stroke weight; every icon has `aria-label` and a tooltip with the word (hover and keyboard focus); a legend (English and German) lists all symbols. Data (titles, tasks, quotes, answers) stays words. `EN`/`DE` may stay as two-letter codes. No emoji characters in any panel file (a test scans for them).
- Every switch is REAL (changes behaviour and is stored) or visibly dimmed "coming soon"; the locked "confirm before actions" is shown on and cannot be changed.
- Panel settings live in SQLite (`panel_settings` key/value, numbered migration), read live per request; not in `config/*.yaml`.
- Light and dark theme; keyboard operable (knobs by arrow keys, switches by Space/Enter, Escape stops speech); `prefers-reduced-motion` makes the ring static; works without a microphone; plain-English errors.
- Existing rules: verbatim code-verified quotes only; confidentiality default-deny; free mode; voice/assistant never change data without confirmation; no JS build step; `textContent` only (never innerHTML); tokens only in CSS (no literal colours or sizes); layer rules in `tests/test_layout.py`; explicit-path commits (never `git add -A`); no `git push` unless the owner says so; the full suite passes after every task; the spoken reply has no length limit unless `voice_max_spoken_chars` is set.

## Review Focus

1. A switch that looks changed but is not stored, or stored but not honoured by the server (language, read aloud, read quotes, mode) (P1.1, P1.2, P1.4).
2. Forced language `en`/`de` vs German speech with the knob on `en`: confirmation words (yes/ja/no/nein) must work in both; no half-translated answers (P1.2).
3. "Rules" mode: the thinking layer is truly skipped (no model call, no job), with a plain note, never a 500 (P1.2).
4. Read-quotes-aloud speaks only stored verified quotes, never model text; own notes never spoken as quotes (P1.2).
5. Contrast, focus rings, accessible names and tooltips for symbol-only controls; reduced motion; two-colour scan of `panel.css` (P1.3, P1.4).
6. A suggested read-task deleted by the owner must never reappear; a read task becomes done when the paper gets a done run; hostile task text is shown as text (P2.1, P2.2).
7. Task commands by voice: ambiguity asks (max three titles), nothing changes without a yes (P2.3).
8. Gauges with zero papers, no solver values, no jobs: no division by zero, honest 0 (P3.1, P3.2).

---

## File Structure

```
thesis_agent/store/panel.py            settings key/value + tasks + stats queries (read/write helpers)
thesis_agent/store/migrations/         00N_panel_settings.sql, 00N+1_tasks.sql
thesis_agent/api/routes_panel.py       /api/v1/panel/settings, /panel/tasks, /panel/stats
thesis_agent/static/js/views/panel.js  home view
thesis_agent/static/js/components/panel/  icons.js knob.js lever.js ring.js gauge.js legend.js tooltip.js
thesis_agent/static/css/panel.css      panel styling (tokens only)
thesis_agent/static/css/tokens.css     + --panel-* tokens (light/dark)
```

---

### Task P1.1: Panel settings store and API

**Files:** create `thesis_agent/store/migrations/<next>_panel_settings.sql`, `thesis_agent/store/panel.py`, `thesis_agent/api/routes_panel.py`, `tests/test_panel_settings.py`, `tests/test_api_panel.py`; modify `api/app.py`, `api/schemas.py`, `tests/test_api_contract.py`.

**Interfaces:**
- Table `panel_settings(key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL)`.
- `store/panel.py`: `PANEL_DEFAULTS = {"language": "auto", "read_aloud": True, "read_quotes": False, "mode": "think", "show_sources": False}`; `get_settings(conn) -> dict` (defaults filled in), `set_settings(conn, patch: dict) -> dict` (validates: `language` in en/de/auto; `mode` in rules/think; booleans strict; unknown keys rejected with a plain message; `mode: "plan"` rejected "not available yet").
- API: `GET /api/v1/panel/settings` -> `PanelSettingsOut{language, read_aloud, read_quotes, mode, show_sources, locked: {confirm_actions: true}, coming_soon: ["wake_word","planner","mode_plan"]}`; `PUT /api/v1/panel/settings` body is a partial of the same keys -> the full settings; 422 plain errors; foreign Origin refused; first write per key sets `updated_at`.

- [ ] **Step 1:** Tests: `test_defaults_when_nothing_stored`; `test_set_then_get_roundtrip_and_survives_reconnect`; `test_invalid_language_mode_and_unknown_key_rejected_plainly`; `test_plan_mode_is_not_available`; `test_confirm_actions_cannot_be_changed` (PUT with `confirm_actions` -> 422 "locked"); `test_migration_is_idempotent_and_leaves_other_tables_alone`; API: `test_get_put_roundtrip`, `test_put_partial_keeps_other_keys`, `test_foreign_origin_refused`, `test_settings_keys_pinned`.
- [ ] **Step 2:** Run; expect failures. **Step 3:** Implement. **Step 4:** full suite. **Step 5:** commit `feat: panel settings store and api`.

### Task P1.2: The assistant honours the switches

**Files:** modify `thesis_agent/assistant/answers.py` (a `thinking_allowed: bool = True` argument; read-quotes spoken form), `thesis_agent/assistant/resolve.py` (language override), `thesis_agent/api/routes_assistant.py`, `thesis_agent/api/app.py`, `thesis_agent/voice/service.py` and `session.py` only for the language hint and voice selection plumbing, `tests/test_panel_behaviour.py` (new), plus updates to existing tests where a signature changes.

**Interfaces:** each request reads `get_settings(conn)` live. `language` = en/de forces: the answer phrasing language, the Whisper language hint (the voice service passes the hint to the recogniser), the TTS voice (Stephanie / Markus); `auto` keeps detection. Yes/no confirmation words stay bilingual. `mode: "rules"` passes `thinking_allowed=False`: `answer()` never returns `needs_thinking`; an unresolved question returns the standard "I can answer questions about the extracted results, for example ..." plus "Thinking mode is off." (EN/DE); no thinking job is created. `read_aloud` replaces the env-only `voice_speak_replies` check: effective value = stored setting if present, else the config default; it silences ALL speech (including "Let me think about that." and quick acknowledgements). `read_quotes`: when true, the SPOKEN form of an answer appends, per source, the stored verified quote and "page N" (EN) / "Seite N" (DE), built only from `Source.evidence`; own notes and the model-value-labelled quotes of edited values are spoken as "the model's source" not as support; default false. `show_sources` is page-only (returned in settings).

- [ ] **Step 1:** Tests: `test_forced_german_answers_in_german_for_english_text`; `test_forced_english_for_german_text`; `test_auto_keeps_detection`; `test_confirmation_words_work_in_both_languages_whatever_the_knob_says`; `test_forced_language_reaches_the_speech_recogniser_and_the_voice` (fake STT/TTS record the hint and voice); `test_rules_mode_never_starts_thinking_and_says_so`; `test_think_mode_still_routes_analytical_questions`; `test_read_aloud_off_silences_voice_replies_and_the_first_thinking_line`; `test_read_quotes_appends_stored_quotes_with_pages_to_spoken_only`; `test_read_quotes_never_speaks_own_notes_as_quotes`; `test_read_quotes_off_is_the_default_and_unchanged`; `test_settings_apply_on_the_next_request_without_restart`.
- [ ] **Step 2:** Run; expect failures. **Step 3:** Implement. **Step 4:** full suite (existing voice/ask/thinking tests stay green). **Step 5:** ARCHITECTURE.md recipe "Add a panel switch" (store key, validation, where the server reads it, the icon, the knob/lever); commit `feat: assistant and voice honour the panel switches`.

### Task P1.3: Symbols, tooltips and legend

**Files:** create `thesis_agent/static/js/components/panel/{icons,tooltip,legend}.js`, `thesis_agent/static/js/views/icon-sheet.js`, `tests/test_ui_icons.py`; modify `static/js/main.js` (route `#/icons`), `static/css/panel.css` (start), `static/css/tokens.css` (`--panel-*` tokens).

**Interfaces:** `icons.js` exports `icon(name) -> SVGElement` (built with `createElementNS`, no innerHTML) for at least: microphone, keyboard, speaker, quote, globe/language, brain (thinking), rules (list/check), shield-check (confirm), source/document, calendar (planner, dimmed), ear/wake, agenda (checklist), cross (error), check, spinner dots, waveform, gauge, papers, solver. All 24x24 viewBox, `stroke="currentColor"`, one stroke width token, no fill colours. `legend.js` exports `openLegend()`: a dialog (native `<dialog>`) listing each symbol with its word in English and German, opened by a "?" icon button, closed by Escape, focus returns. `tooltip.js`: `TIP_DELAY_MS = 500`; `attachTip(el, {en, de})` shows the word after the pointer rests on the symbol for 0.5 seconds (hides on leave/press/scroll), at once on keyboard focus, on long press for touch (no title-only reliance; spec section 8), `aria-label` set from the same text; language follows the page language. Tokens: `--panel-ink`, `--panel-surface`, `--panel-line`, `--panel-accent` for light and dark; only these two palette families.

- [ ] **Step 1:** Playwright tests (fake data): `test_every_icon_renders_as_svg_with_no_fill_colour_and_no_emoji`; `test_icon_sheet_page_lists_every_symbol_with_its_word_in_both_languages`; `test_legend_opens_with_the_question_mark_button_and_closes_on_escape_returning_focus`; `test_tooltip_appears_after_half_a_second_of_hover_not_before`; `test_tooltip_hides_on_leave_and_on_press`; `test_tooltip_shows_at_once_on_keyboard_focus`; `test_knob_positions_have_their_own_words`; `test_every_symbol_only_control_has_an_accessible_name`; Python: `test_panel_tokens_meet_wcag_aa_contrast_in_both_themes` (compute from tokens.css), `test_panel_files_contain_no_emoji_and_no_literal_colours_outside_tokens`, `test_panel_css_uses_only_the_two_palette_families`.
- [ ] **Step 2:** Run; expect failures. **Step 3:** Implement. **Step 4:** full suite. **Step 5:** commit `feat: panel symbols, tooltips and legend`. The controller shows the owner the icon sheet (`#/icons`) for approval after this task.

### Task P1.4: The panel home page

**Files:** create `thesis_agent/static/js/views/panel.js`, `static/js/components/panel/{knob,lever,ring}.js`, `tests/test_ui_panel.py`; modify `static/js/main.js` (route `#/` = panel; the old Papers view stays at `#/papers`), `static/index.html`, `static/css/panel.css`, `static/js/voice-controller.js` only through its existing public interface.

**Interfaces:** layout as in the mockup: nameplate icons across the top (voice, assistant, brain); left bank = language knob (EN / DE / auto-symbol), read-aloud lever, read-quotes lever; centre = the state ring `<canvas>` around the aluminium talk button (the existing shared voice controller drives it; states ready, listening, thinking, speaking, confirm-needed, error with symbols in the button and ring animation; reduced motion = static ring) with a display strip under it that hosts the existing Ask panel/answer card/thinking card and a keyboard icon revealing the typed field; right bank = mode knob (rules / think / plan dimmed), show-sources lever, confirm lever shown on and locked, planner and wake word dimmed. Controls read `GET /panel/settings` on load and write with `PUT` on change (optimistic, rolled back with a plain message on error); knobs are `role="slider"`-like with arrow-key operation and `aria-valuetext`; levers are `role="switch"` with `aria-checked`; locked/dimmed controls are `aria-disabled` with a tooltip. The existing header mic button stays in sync (one controller). Navigation to Papers/Results/Fields/Jobs stays reachable (a minimal nav icon row, words in tooltips). The agenda and dashboard regions exist as empty labelled placeholders (filled by P2/P3).

- [ ] **Step 1:** Playwright tests with the fake voice and thinking services: `test_home_route_shows_panel_with_talk_button_knobs_and_levers`; `test_switches_load_stored_settings_and_save_changes`; `test_failed_save_rolls_back_and_says_why_plainly`; `test_knob_operable_by_arrow_keys_and_announces_value`; `test_lever_toggles_by_space_and_enter_with_aria_checked`; `test_locked_and_coming_soon_controls_cannot_change_and_explain_why`; `test_talk_button_drives_ring_state_and_symbol_for_each_voice_state`; `test_ring_is_static_with_reduced_motion`; `test_answer_and_thinking_cards_render_in_the_display_strip`; `test_typed_field_reveals_with_keyboard_icon_and_enter_sends`; `test_header_mic_and_panel_button_never_disagree`; `test_light_and_dark_screenshots_saved` (saves PNGs of each state to `tests/artifacts/panel/`, git-ignored, no pixel assertions); no console errors; only `/api/v1/` calls; no innerHTML.
- [ ] **Step 2:** Run; expect failures. **Step 3:** Implement. **Step 4:** full suite. **Step 5:** README lines; commit `feat: control-panel home page`. The controller runs a headed/served walkthrough for the owner.

### Task P2.1: Tasks store and API

**Files:** create `store/migrations/<next>_tasks.sql`, extend `store/panel.py`, `api/routes_panel.py`, `tests/test_panel_tasks.py`, `tests/test_api_panel_tasks.py`.

**Interfaces:** table `tasks(id INTEGER PK, kind TEXT CHECK in ('read_paper','search_topic','note'), title TEXT NOT NULL, paper_id INTEGER NULL, status TEXT CHECK in ('open','done','dismissed') DEFAULT 'open', created_at TEXT, done_at TEXT NULL)`; `list_tasks(conn) -> list[Task]` (open first, then done; dismissed hidden); `ensure_read_tasks(conn)` creates ONE `read_paper` row per paper without a current done run and without any existing task row for it (including dismissed), and marks open `read_paper` tasks `done` for papers that now have a done run; API `GET /api/v1/panel/tasks` (calls `ensure_read_tasks`), `POST /panel/tasks {kind, title, paper_id?}` (title 1..200 chars, trimmed), `PATCH /panel/tasks/{id} {status}` (open|done), `DELETE /panel/tasks/{id}` (sets `dismissed`). Pinned key sets, Origin refusal, plain 404/422.

- [ ] **Step 1:** Tests: `test_unread_papers_get_one_read_task_each_and_not_twice`; `test_deleted_suggestion_never_reappears`; `test_read_task_becomes_done_when_paper_has_a_done_run`; `test_add_note_and_search_topic_tasks`; `test_title_validation_and_hostile_text_stored_as_text`; `test_patch_done_and_reopen`; `test_delete_marks_dismissed_and_hides`; `test_tasks_keys_pinned`; `test_foreign_origin_refused`; `test_migration_idempotent`.
- [ ] **Step 2-5:** run (fail), implement, full suite, commit `feat: agenda tasks store and api`.

### Task P2.2: Agenda on the panel

**Files:** create `static/js/components/panel/agenda.js`, `tests/test_ui_agenda.py`; modify `static/js/views/panel.js`, `static/css/panel.css`.

**Interfaces:** the agenda region lists tasks with an engraved nameplate icon (agenda symbol), a push-lamp per task (lit = open; click or Space toggles done via PATCH), a kind symbol (paper / search / note), delete (cross symbol, accessible name "remove"), and an add row (text field + kind picker by symbols + Enter). Title text via textContent. Open count shown as a number. Empty state: a calm line "Nothing to do." (data-free text allowed).

- [ ] **Step 1:** Tests: `test_agenda_lists_open_tasks_then_done`; `test_add_task_with_enter_and_picker`; `test_toggle_done_and_back`; `test_delete_removes_and_keeps_focus_sensible`; `test_hostile_task_text_is_escaped`; `test_keyboard_only_flow`; `test_errors_are_plain`; no console errors.
- [ ] **Step 2-5:** fail, implement, full suite, commit `feat: agenda on the control panel`.

### Task P2.3: Task commands by voice or typing

**Files:** create `thesis_agent/assistant/task_actions.py`, `tests/test_task_actions.py`; modify `assistant/actions.py` (new kinds `add_task`, `complete_task`, `remove_task`), `api/actions.py` (execution through the store), `tests/test_api_ask.py`.

**Interfaces:** `parse_task_action(text, language, conn) -> ActionRequest | None` for "add a task: read the Camacho book", "mark the Camacho task done", "remove ...", German: "neue Aufgabe: ...", "Aufgabe ... erledigt", "lösche Aufgabe ..."; title matching like papers (word overlap; several matches -> ask which, listing at most three; none -> plain "I found no task like that"); every action is a confirmed action (pending, needs yes); execution through `store/panel.py` helpers; the answer sentence confirms what changed.

- [ ] **Step 1:** Tests: `test_add_task_needs_confirmation_then_creates_exactly_one`; `test_complete_by_title`; `test_ambiguous_title_asks_which_listing_at_most_three`; `test_no_match_says_so`; `test_remove_marks_dismissed_after_yes`; `test_german_phrasing`; `test_no_yes_no_change`; `test_topic_change_drops_the_pending_task_action`.
- [ ] **Step 2-5:** fail, implement, full suite, commit `feat: task commands by voice`.

### Task P3.1: Dashboard stats API

**Files:** extend `store/panel.py` and `api/routes_panel.py`, `tests/test_panel_stats.py`, `tests/test_api_panel_stats.py`.

**Interfaces:** `GET /api/v1/panel/stats` -> `{papers: {read, total}, quotes: {verified, total}, solver: {name: str | null, papers: int, of: int}, jobs: {queued, running}}`: `read` = papers with a current done run; `quotes` = current-run claims (own notes excluded) with a verified quote over all such claims; `solver` = most common normalised `solver` value across read papers using the thinking layer's tally normaliser (ties: first alphabetically; none: `name: null, papers: 0, of: <papers with a done run>`); `jobs` from the jobs table. Read-only, pinned keys, no division in the API (the UI divides, guarded).

- [ ] **Step 1:** Tests: `test_stats_on_empty_database_are_zeros`; `test_papers_read_counts_current_done_runs_only`; `test_quotes_ratio_excludes_own_notes`; `test_solver_top_entry_and_tie_break_and_none`; `test_jobs_counts`; `test_stats_keys_pinned`; `test_stats_does_not_write`.
- [ ] **Step 2-5:** fail, implement, full suite, commit `feat: dashboard stats api`.

### Task P3.2: Gauges on the panel

**Files:** create `static/js/components/panel/gauge.js`, `tests/test_ui_gauges.py`; modify `static/js/views/panel.js`, `static/css/panel.css`.

**Interfaces:** four gauges (papers, quotes, solver, jobs) as inline SVG arcs with a thin needle and a number, an icon plate instead of a caption, `role="img"` with an `aria-label` that spells the numbers in words ("10 of 14 papers read"), hover/focus tooltip with the word, count-up animation only when motion is allowed, zero-safe (0 of 0 shows an empty arc and "0"), refresh on load and after a job finishes (reuse the jobs polling/event the job bar already has).

- [ ] **Step 1:** Tests: `test_gauges_show_the_four_numbers`; `test_aria_label_spells_out_the_numbers`; `test_zero_papers_and_no_solver_do_not_break`; `test_gauge_needle_angle_matches_the_value` (checks the transform for 0, 50, 100 percent); `test_reduced_motion_skips_the_animation`; `test_refresh_after_a_job_finishes`; no console errors.
- [ ] **Step 2-5:** fail, implement, full suite, commit `feat: dashboard gauges`.

---

## Revision 2 (owner, 2026-11-08): supersedes P3.1/P3.2 text where they differ

The job-queue gauge is removed; gauges are four research KPIs (spec section 9); other numbers become digital readouts; a numbered Library page joins the menu. Tasks below REPLACE P3.1 and P3.2 and ADD P3.3 and L1-L2 (P3.1/P3.2 text above is kept for history only).

### Task P3.1 (revised): KPI stats API

**Files:** extend `store/panel.py`, `api/routes_panel.py`; `tests/test_panel_stats.py`, `tests/test_api_panel_stats.py`.
**Interfaces:** `GET /api/v1/panel/stats` -> `{kpis: {papers_read: {n, of}, fields_answered: {n, of}, quotes_verified: {n, of}, reviewed: {n, of}}, readouts: {papers_total, papers_unread, answers, quotes, tasks_open, jobs_running, jobs_queued, last_extraction: str | null, top_solver: {name: str | null, count: int}}}`. Definitions exactly as spec section 9 (current finished run per paper; own notes excluded from quotes/reviewed denominators; `fields_answered` denominator = enabled fields x read papers from the loaded fields; no division in the API; empty database gives zeros and `last_extraction: null`; `tasks_open` is 0 until P2.1 exists). Read-only, keys pinned.
- [ ] **Step 1:** Tests: `test_empty_database_gives_zeros`; `test_papers_read_counts_current_done_runs_only`; `test_fields_answered_uses_enabled_fields_times_read_papers`; `test_quotes_verified_excludes_own_notes`; `test_reviewed_counts_approved_and_edited_claims_of_the_current_run`; `test_readouts_jobs_and_last_extraction_and_top_solver`; `test_stats_keys_pinned`; `test_stats_does_not_write`.
- [ ] **Step 2-5:** fail, implement, full suite, commit `feat: dashboard kpi stats api`.

### Task P3.2 (revised): KPI gauges and digital readouts on the panel

**Files:** create `static/js/components/panel/{gauge,digits}.js`, `tests/test_ui_gauges.py`; modify `static/js/views/panel.js`, `static/css/panel.css`.
**Interfaces:** four gauges as in the approved mockup (inline SVG arc + thin needle + large number with a blue unit mark `%`, the fraction in small print, `0` and `100` at the arc ends, an icon plate, `role=img` with an `aria-label` that spells the numbers in words, tooltip words); icons: papers, fields (list-check), shield-check, reviewed (check-eye or check); NO job-queue gauge. Below: a digital strip of seven-segment style readouts built from SVG segments (digits 0-9 only; colons/dots; the one accent colour; dim unlit segments), each with a symbol plate and tooltip words; the top solver as a small data label with its count. Zero-safe (0 of 0 shows an empty arc and `0`), count-up animation only when motion is allowed, refresh on load and after a job finishes.
- [ ] **Step 1:** Tests: `test_four_gauges_with_units_and_fractions_and_no_job_gauge`; `test_aria_labels_spell_out_the_numbers`; `test_zero_papers_and_empty_database_do_not_break`; `test_gauge_needle_angle_matches_the_value` (0, 50, 100); `test_digital_readouts_show_the_numbers_as_segments_with_symbol_plates`; `test_digits_render_every_0_to_9_and_unlit_segments_are_dim`; `test_reduced_motion_skips_the_animation`; `test_refresh_after_a_job_finishes`; no console errors; no words outside data; two-colour scan.
- [ ] **Step 2-5:** fail, implement, full suite, commit `feat: kpi gauges and digital readouts`.

### Task L1: Library page API

**Files:** extend `api/routes_panel.py` (or a `routes_library.py`), `store/panel.py`; `tests/test_api_library.py`.
**Interfaces:** `GET /api/v1/library` -> list ordered by id of `{id, title (file name), pages, language, confidentiality, readable, is_scanned, long_book: bool (pages > 80), read: bool, claims: int, reviewed: int}` using the current finished run; read-only; pinned keys; plain errors.
- [ ] **Steps:** tests `test_numbering_is_the_paper_id_in_order`; `test_read_and_review_counts_use_the_current_run`; `test_long_book_flag_above_80_pages`; `test_keys_pinned`; `test_library_does_not_write`; implement; full suite; commit `feat: library api`.

### Task L2: Library page and menu

**Files:** create `static/js/views/library.js`, `static/js/components/panel/{menu,plate,filter}.js`, `tests/test_ui_library.py`; modify `static/js/main.js` (route `#/library`, menu on every page), `static/css/panel.css`.
**Interfaces:** as spec section 9: numbered rows (engraved number plate = paper id), title as data, pages, language code, status symbols with lamps, symbol filter row, keyboard row selection, an extract symbol button (uses the existing confirmed job path and the stored panel `model`), click opens the paper's Results (existing route); the icon-row menu on every page; light and dark; no words except data; 0.5 s tooltips.
- [ ] **Step 1:** Playwright tests: `test_library_lists_papers_numbered_by_id`; `test_row_click_opens_the_results_view`; `test_filters_by_symbol_read_unread_books`; `test_extract_button_requires_a_selection_and_confirms_before_starting_a_job`; `test_menu_icon_row_navigates_between_home_library_fields_jobs`; `test_status_symbols_have_tooltip_words`; `test_keyboard_only_flow`; `test_hostile_title_text_is_escaped`; `test_no_words_outside_data_and_two_colour_scan`; screenshots light and dark; no console errors.
- [ ] **Step 2-5:** fail, implement, full suite, commit `feat: library page and menu`.

## Revision 3 (owner, 2026-11-08): dashboards with words, two dashboards, editable (spec section 11)

REPLACES P3.1 and P3.2 (both versions above are kept for history only). Library (L1, L2) and agenda (P2.x) stay as planned and come after.

### Task D1: Dashboard store, KPI catalog and API

**Files:** create `store/migrations/<next>_dashboards.sql`, extend `store/panel.py` (dashboards and widgets CRUD, read helpers), `api/kpis.py` (KPI catalog and computation), `api/routes_dashboards.py`, `tests/test_dashboards_store.py`, `tests/test_kpis.py`, `tests/test_api_dashboards.py`; modify `api/app.py`, `api/schemas.py`, `tests/test_api_contract.py`.
**Interfaces:** tables `dashboards(id, kind CHECK in ('research','thesis'), name)` seeded with the two dashboards and `dashboard_widgets(id, dashboard_id, key, position, visible, display CHECK in ('gauge','digital'), label, target, scale_min, scale_max, unit, config TEXT JSON, manual_value REAL NULL, manual_note TEXT NULL, updated_at)` seeded with the defaults of spec section 11 (a fresh database gets them on first read; seeding is idempotent). `api/kpis.py`: `CATALOG: dict[str, KpiDef]` where `KpiDef{key, title_en, title_de, dashboard_kind, default_display, default_unit, default_min, default_max, compute(conn, state, widget) -> KpiValue{value: float | None, n: float | None, of: float | None, text: str | None, missing: str | None}}`; built-in keys: `reading_target`, `fields_answered`, `quotes_verified`, `reviewed`, `reading_pace`, `papers_total`, `papers_unread`, `answers`, `quotes`, `last_extraction`, `top_solver`, `long_books_unread`, `time_used`, `schedule_performance`, `tasks_done` (0 of 0 until the tasks table exists), `tasks_open`, `days_left`, `deadline`, `start`. Definitions exactly as spec sections 9 and 10 (current finished run; own notes excluded from quote/review denominators; `schedule_performance` = progress % / time used % x 100 where progress % = reading_target %; widgets lacking their input return `missing` such as "set the deadline"; no division by zero anywhere; the catalog never writes). API: `GET /api/v1/dashboards` -> both dashboards with widgets and computed values; `GET /api/v1/dashboards/{kind}`; `PUT /api/v1/dashboards/{kind}/widgets/{id}` (partial: visible, display, label, target, scale_min, scale_max, unit, config, manual_value, manual_note); `POST /api/v1/dashboards/{kind}/widgets` {key | manual: {label, unit, value, target}}; `POST /dashboards/{kind}/widgets/{id}/move` {delta: -1|1}; `DELETE /dashboards/{kind}/widgets/{id}` (manual widgets deleted, built-in widgets hidden); `POST /dashboards/{kind}/reset`. Strict validation with plain 422 messages; foreign Origin refused on writes; pinned key sets.
- [ ] **Step 1:** Tests: store: `test_defaults_are_seeded_once_per_dashboard`; `test_move_reorders_positions_without_gaps`; `test_hidden_widget_stays_in_the_catalog_for_adding_back`; `test_manual_widget_crud`; `test_reset_restores_defaults_and_keeps_manual_widgets_choice` (reset removes manual widgets too: assert and document); `test_validation_rejects_unknown_keys_bad_numbers_bad_dates_long_labels`; kpis: one test per built-in KPI with a small fixture database (`test_reading_target_uses_target_papers_and_falls_back_to_all_papers`, `test_fields_answered_denominator_is_enabled_fields_times_read_papers`, `test_quotes_verified_excludes_own_notes`, `test_reviewed_counts_approve_and_edit`, `test_reading_pace_counts_first_finished_runs_in_the_last_7_days`, `test_time_used_from_start_and_deadline_and_missing_input_message`, `test_schedule_performance_ahead_and_behind_and_zero_time`, `test_days_left_and_deadline_readouts`, `test_top_solver_uses_the_thinking_tally_normaliser`, `test_empty_database_gives_zeros_not_errors`, `test_catalog_never_writes`); API: `test_get_put_post_move_delete_reset_roundtrip`, `test_foreign_origin_refused_on_writes`, `test_keys_pinned`, `test_manual_value_and_note_roundtrip`, `test_unknown_dashboard_kind_404`.
- [ ] **Step 2-5:** run (fail), implement, full suite, commit `feat: dashboards store, kpi catalog and api`.

### Task D1b (added 2026-11-09): Project data store and API (spec section 12)

**Files:** migration `<next>_project_data.sql`, extend `store/panel.py`, `api/routes_project_data.py`, `api/kpis.py` (KPIs read their inputs from project data: `time_used`, `days_left`, `deadline`, `start`, `reading_target`, `schedule_performance`, the manual-widget targets), tests `tests/test_project_data.py`, `tests/test_api_project_data.py`, updates to `tests/test_kpis.py`.
**Interfaces:** table and endpoints as in spec section 12; `GET /api/v1/project-data` -> `{fields: [{key, label, type, value, builtin, position}]}`; `PUT` takes a partial `{key: value, ...}` (validates per type: DD.MM.YYYY or ISO accepted for dates, stored ISO, end after start, numbers >= 0 integers or decimals, text <= 200 chars); `POST /project-data/fields {label, type}` (label 1..40, unique, key generated); `DELETE` only for custom fields; foreign Origin refused; never read by the assistant or sent to a provider (a test greps that no assistant/thinking context builder imports it).
- [ ] **Step 1:** tests: `test_builtin_fields_are_seeded_empty_and_ordered`; `test_put_partial_updates_only_the_given_keys`; `test_date_validation_formats_and_calendar_and_end_after_start`; `test_number_and_text_validation`; `test_custom_field_create_unique_label_and_delete_only_custom`; `test_failed_put_changes_nothing`; `test_kpis_use_project_data_time_used_days_left_reading_target`; `test_missing_data_makes_the_kpi_say_what_to_set`; `test_project_data_is_not_in_the_assistant_or_thinking_context`; API: `test_get_put_post_delete_roundtrip`, `test_foreign_origin_refused`, `test_keys_pinned`.
- [ ] **Step 2-5:** fail, implement, full suite, commit `feat: project data store and api`.

### Task D2: The two dashboards on the page

**Files:** create `static/js/views/dashboard.js`, `static/js/components/panel/{gauge,readout,widget}.js`, `tests/test_ui_dashboards.py`; modify `static/js/views/panel.js` (home bottom area: Research/Thesis switch, open-full-page symbol), `static/js/main.js` (routes `#/dashboard/research`, `#/dashboard/thesis`), icon menu entry, `static/css/panel.css`.
**Interfaces:** widgets render with WORDS (title, unit, hint; English and German from the catalog by page language) per spec section 11; gauges as in the approved mockup (SVG arc, thin needle, number with unit, fraction in small print, scale end marks from scale_min/max, a target mark when a target is set); readouts as plain white numerals with the unit beside them and the title and hint on the left (spec section 13); dimmed state with the `missing` text when an input is absent; `role=img` labels spelling the numbers; count-up animation only with motion allowed; refresh on load, on window focus and after a job finishes. The home switch is a two-way toggle (symbols) remembering the last choice in memory only.
- [ ] **Step 1:** Playwright tests (fake API data): `test_home_bottom_shows_research_dashboard_by_default_and_switches_to_thesis`; `test_full_pages_route_and_menu_entry`; `test_gauges_show_value_unit_fraction_target_mark_and_words`; `test_readout_shows_white_number_with_unit_beside_it`; `test_no_leading_zeros`; `test_dates_have_no_unit`; `test_missing_input_widget_is_dimmed_with_its_reason`; `test_aria_labels_spell_out_the_numbers`; `test_zero_and_empty_database_do_not_break`; `test_german_titles_follow_the_page_language`; `test_reduced_motion_skips_the_animation`; `test_hostile_manual_label_is_escaped`; two-colour and token scans; no console errors; the rest of the panel still shows no words.
- [ ] **Step 2-5:** fail, implement, full suite, commit `feat: research and thesis dashboards`.

### Task D3: Edit mode and manual KPIs

**Files:** create `static/js/components/panel/{edit-bar,widget-editor,catalog-dialog}.js`, `tests/test_ui_dashboard_edit.py`; modify `static/js/views/dashboard.js`, `static/css/panel.css`.
**Interfaces:** a pencil symbol toggles edit mode (on the home area and on the full pages); in edit mode each widget shows controls (move earlier/later buttons, plus drag where supported; hide; display gauge/digital; rename; target, scale min/max, unit; widget-specific settings such as start/deadline dates or target papers; reset widget); an add symbol opens a catalog dialog (native `<dialog>`) listing built-in KPIs not shown and a "new manual KPI" form (name, unit, current value, target); manual widgets have an inline number field to update the value (with an optional note) outside edit mode too; delete manual widgets; reset dashboard (with a confirmation step); all controls keyboard operable with words (this is the dashboard); changes save with one request each (only the changed keys), rollback with a plain message on failure.
- [ ] **Step 1:** tests: `test_pencil_toggles_edit_mode_and_shows_controls`; `test_move_buttons_and_keyboard_reorder_and_persist`; `test_hide_and_add_back_from_catalog`; `test_rename_target_and_scale_save_only_changed_keys`; `test_manual_kpi_create_update_and_delete`; `test_date_settings_for_time_used_drive_the_gauge`; `test_reset_dashboard_needs_confirmation`; `test_failed_save_rolls_back_with_a_plain_message`; `test_validation_messages_are_shown_plainly`; `test_dialog_focus_and_escape`; `test_hostile_text_is_escaped`; no console errors.
- [ ] **Step 2-5:** fail, implement, full suite, commit `feat: dashboard edit mode and manual kpis`.

## Revision 4 (owner, 2026-11-09): custom KPI logic incl. LLM-derived KPIs (spec section 14); after D1-D3

### Task K1: Custom KPI definitions, formula and field-filter evaluators

**Files:** migration `<next>_custom_kpis.sql`, `store/panel.py` (custom_kpis CRUD), `api/kpi_eval.py` (formula parser/evaluator, field-filter evaluator), extend `api/kpis.py` (catalog resolves `custom:<id>`), `api/routes_kpis.py`, tests `tests/test_formula.py`, `tests/test_field_filter.py`, `tests/test_api_custom_kpis.py`.
**Interfaces:** `parse_formula(text) -> Expr` and `evaluate(expr, variables: dict[str, float | None]) -> float | None` (own recursive-descent parser: numbers, + - * / ( ), unary minus, functions `min max round abs`, identifiers = KPI keys / numeric Project-data keys; unknown identifier -> `FormulaError("Unknown name ...")` at save time; None input -> None result with a `missing` list; division by zero -> None "cannot divide by zero"; max length 200, max depth 20; NO eval/exec/getattr: a test greps for them); `field_filter(conn, field, op, value, scope)` with op in contains/equals/not_empty/not_stated and scope papers|claims over current-run values (reviewed values as in assistant/values.py; case/accents-insensitive); API `GET/POST/PUT/DELETE /api/v1/custom-kpis` with strict validation and `POST /custom-kpis/preview` (evaluates a draft without saving, returns value and inputs); catalog resolves `custom:<id>` kinds manual/formula/field_filter.
- [ ] **Step 1:** tests: `test_formula_precedence_parentheses_unary_and_functions`; `test_formula_unknown_name_and_syntax_errors_are_plain`; `test_formula_missing_input_gives_none_and_names_it`; `test_division_by_zero_is_none_not_an_exception`; `test_formula_never_uses_eval_or_attribute_access` (hostile inputs like `__import__('os')`, `().__class__`, huge nesting, very long text); `test_field_filter_contains_equals_not_empty_not_stated`; `test_field_filter_uses_current_run_and_reviewed_values`; `test_custom_kpi_crud_and_validation`; `test_preview_does_not_save`; `test_foreign_origin_refused`; `test_keys_pinned`.
- [ ] **Step 2-5:** fail, implement, full suite, commit `feat: custom kpis with formula and field filter`.

### Task K2: LLM-derived KPIs (evaluation job, cache, overrides)

**Files:** migration `<next>_kpi_results.sql`, `config/prompts/kpi.md`, `api/kpi_llm.py` (context builder, job, parser), `api/routes_kpis.py` (jobs, results, override), `store/panel.py` (kpi_results), tests `tests/test_kpi_llm.py`, `tests/test_api_kpi_llm.py`; modify `config.py` (prompt path validated at startup like the thinking template; reuse `thinking_provider`/`thinking_model`).
**Interfaces:** `kind: "llm"` definition `{criterion, fields: [str], answer_type: "yes_no"|"number", aggregate: "count"|"share"|"average"}`; `build_kpi_context(conn, paper_id, fields) -> list[ContextRow]` (current-run values and ONE stored quote each; reuse the thinking context rules: own notes never quotes; hostile text delimited as data); the call goes through `providers.registry.make_provider` and `core.policy.ensure_allowed` for that paper (local always allowed; remote refused with the metering message); the model returns JSON `{answer, evidence: [row_ids]}`; evidence ids not in the context are dropped; out-of-range or unreadable answers are stored as `unclear`; `definition_hash = sha256(criterion + fields + answer_type)[:8]`; results stored per (kpi, paper, run); `POST /api/v1/custom-kpis/{id}/compute` starts a background job (one at a time, progress `paper N of M`, cancel, shares the thinking-job slot: a second gets a plain 409), returns `{job_id}`; `GET /custom-kpis/{id}/results` -> per-paper rows `{paper_id, paper, answer, evidence: [{quote, page}], source: llm|owner, stale}`; `PUT /custom-kpis/{id}/results/{paper_id}` owner override (answer only; stored with source owner, survives recomputation of the same definition hash); aggregation computed by code from results (count/share/average, `unclear` excluded and counted separately); the widget value carries `llm_derived: true` and `stale: bool`; estimate endpoint `GET /custom-kpis/{id}/estimate` -> `{papers, minutes}` (papers needing evaluation x a measured average, default 0.4 min per paper). Nothing recomputes on GET.
- [ ] **Step 1:** tests with a FAKE provider registered in the real registry (no Ollama): `test_compute_evaluates_each_read_paper_once_and_caches_by_definition_hash_and_run`; `test_changed_definition_or_new_run_makes_results_stale`; `test_aggregation_is_computed_by_code_not_by_the_model`; `test_evidence_not_in_the_context_is_dropped`; `test_unclear_and_malformed_answers_are_counted_separately`; `test_owner_override_is_used_in_the_aggregate_and_survives_recompute`; `test_unread_papers_are_never_evaluated`; `test_remote_provider_refused_with_the_metering_message`; `test_unreviewed_paper_never_sent_to_a_remote_provider` (policy test); `test_second_compute_while_running_is_409`; `test_cancel_and_progress`; `test_hostile_value_text_is_data_not_instructions`; `test_get_never_recomputes`; `test_estimate_counts_only_papers_needing_evaluation`; `test_kpi_prompt_template_requires_its_placeholders`; API keys pinned; foreign Origin refused.
- [ ] **Step 2-5:** fail, implement, full suite; ARCHITECTURE.md recipe "Add a KPI kind"; MANUAL-ONLY note (the owner judges real model quality: e.g. "Does this paper report results from a real plant?"); commit `feat: llm-derived kpis`.

### Task K3: KPI builder and drill-down UI

**Files:** `static/js/components/panel/{kpi-builder,drilldown}.js`, `tests/test_ui_kpi_builder.py`; modify `static/js/views/dashboard.js`.
**Interfaces:** in edit mode a "New KPI" button opens a native `<dialog>` builder with a kind chooser (Manual / Formula / Field filter / LLM question); Formula: expression field with live preview ("= 42.5" or the plain error and the missing inputs) and a variable list to click; Field filter: field, operator, value, scope with live preview; LLM question: criterion text, field checklist, answer type, aggregate, target, an estimate line ("12 papers, about 5 minutes on the local model"), a Compute button with progress and Cancel, then the result; words allowed (dashboard); LLM widgets show a visible "LLM-derived, not verified" tag and a stale refresh symbol; clicking a widget opens the drill-down: per-paper rows (number, title, answer, evidence quotes with pages), an override control per paper (yes/no/number) marked "your override", "Compute stale" button; keyboard operable, focus managed, textContent only.
- [ ] **Step 1:** tests: `test_builder_creates_each_kind_and_the_widget_appears`; `test_formula_preview_shows_value_and_plain_errors`; `test_llm_builder_shows_estimate_and_computes_with_progress_and_cancel` (fake service); `test_llm_widget_is_labelled_not_verified_and_stale_shows_refresh`; `test_drilldown_lists_papers_answers_and_quotes`; `test_override_is_marked_and_changes_the_aggregate`; `test_hostile_text_is_escaped`; `test_dialog_focus_and_escape`; no console errors.
- [ ] **Step 2-5:** fail, implement, full suite, commit `feat: kpi builder and drill-down`.

## Self-review notes

- **Spec coverage:** two colours + symbols -> P1.3, P1.4; real switches (language, read aloud, read quotes, mode, show sources, locked confirm, dimmed planner/wake word) -> P1.1, P1.2, P1.4; ring and talk button -> P1.4; display strip -> P1.4; agenda -> P2.1-P2.3; dashboard -> P3.1, P3.2; test bar (screenshots, contrast, keyboard, reduced motion) -> P1.3, P1.4; the other pages' restyle is P4 (not planned here).
- **Types:** `PanelSettingsOut`, `Task`, `ActionRequest` kinds, `/panel/*` endpoints named identically across tasks.
- **Order after P3:** the remaining voice-plan tasks V9 (Word export/open), V8 (aliases page, docs, end-to-end), the deferred-minor cleanup from the ledger, then the final whole-branch review.
- **Rulings (mine, for the owner to veto):** settings in SQLite not YAML; mode `plan` not selectable; `search_topic` tasks are notes until a search feature exists; suggestions persisted, deleted ones never come back.
