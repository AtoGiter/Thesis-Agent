# Control-panel home page (design)

Date: 2026-11-08. Builds on `2026-11-08-voice-in-page-design.md` (voice, assistant, thinking layer), `2026-11-08-modular-architecture-design.md`
(layers, API v1, no-build-step UI, tokens) and the approved mockup `panel-v3.html` (kept in `docs/design/control-panel-mockup.html`).

## 1. Intent
The owner wants the tool to open on a **control panel**, like an old black power-station switchboard (reference photo: black panel,
analogue gauges, engraved nameplates, a round selector dial, lever switches, lamps) but drawn in a calm, minimalistic, slightly
futuristic way. In the middle: one big button to talk to the assistant. On its left and right: switches and knobs that turn features of the
assistant on or off (language, spoken replies, thinking mode, ...). Below: an agenda of things to do (papers to read, topics to search).
At the bottom: a dashboard of the research data as gauges. The page should feel like an instrument, not a form.

## 2. Goals, non-goals, anti-goals
**Goals**
- Home route `#/` is the panel. Existing pages (Papers, Results, Fields, Jobs) stay reachable and unchanged in this plan.
- Every knob and switch is REAL: it changes behaviour of the assistant and is stored. Features that do not exist yet are shown dimmed
  with a "coming soon" tooltip, never as a working-looking fake.
- The talk button, its state ring and the answer display reuse the voice controller, ask panel, answer card and thinking card already built.
- The agenda holds real tasks (read a paper, search a topic, free text), is editable by hand and by the assistant (confirmed actions).
- The dashboard gauges show real numbers from the database.
- Light and dark theme; keyboard and screen-reader usable; works without the microphone (typing stays possible).

**Non-goals (this plan)**: a literature search engine (a "search topic" task is only a note until a search feature exists), the planner/
calendar mode (switch dimmed), a wake word, drag-and-drop of agenda items, restyling the other pages, mobile-first layout (it must not
break on a phone, but the desktop panel is the design target).

**Anti-goals**: a switch that looks active but does nothing; colour as the only signal; words where the owner asked for symbols; a page
that animates without respecting `prefers-reduced-motion`; any change to data without the existing confirmation rule; building a UI toolkit.

## 3. Decisions
**Owner's decisions (2026-11-08)**
- The design of `panel-v3.html` is approved in general.
- **Only two colours.** My reading (the owner may correct it): colour 1 = the black/graphite family (surfaces, plus white and grey as its
  tints for text and lines); colour 2 = ONE accent (ice blue in the dark theme, a deeper blue in the light theme). The amber option, the
  green "ok" lamps, and orange warnings are removed from the panel. Error and warning states are shown by SHAPE and MOTION (a cross symbol,
  a dashed outline, a slow blink that stops with reduced motion), never by a third colour.
- **Symbols instead of words, no emojis.** Labels on the panel are drawn SVG symbols (own small icon set, inline, one stroke weight), never
  emoji characters. Every symbol has an accessible name (`aria-label`) and a tooltip with the word on hover and keyboard focus, and a "?" button
  opens a legend listing every symbol with its word (English and German). Content that is data stays words: paper titles, task text, quotes,
  answers. Language codes `EN` and `DE` may stay as two-letter codes on the knob.

**My calls (the owner has not decided these)**
- **Settings are stored in SQLite** in a new `panel_settings` key/value table (numbered migration) read through a small `store/panel.py`, served by
  `GET/PUT /api/v1/panel/settings`; they apply at once (no restart) and survive restarts. They are NOT written to `config/*.yaml` (those are
  edited-by-hand files for fields and pipeline).
- **Real switches in phase 1** (left bank: Voice; right bank: Brain):
  - Language knob: `en` / `de` / `auto`. `auto` = detect from the words (current behaviour); `en`/`de` force the answer language, the speech
    recogniser language and the voice (Stephanie / Markus). Applies to typed and spoken turns.
  - Read answers aloud (on/off) = `voice_speak_replies` (exists from V11b).
  - Read quotes aloud (on/off): when on, the spoken form appends each source quote with its page; default off.
  - Mode knob: `rules` (only stored-result answers) / `think` (rules + thinking layer, default) / `plan` (dimmed, coming soon).
  - Show sources (on/off): whether answers open with the sources list expanded (page-only preference, stored in the same table).
  - Confirm before actions: shown ON and LOCKED (a safety rule; tooltip explains); not stored, not changeable.
  - Wake word and Planner: dimmed placeholders with "coming soon" (no storage).
- **State ring around the talk button** (symbol states): ready (breathing ring), listening (waveform ripple), thinking (rotating comet),
  speaking (outward ripple), plus symbols for confirm-needed and error. The ring is a `<canvas>`; with `prefers-reduced-motion` it is static and
  the state is shown by the symbol in the button only.
- **Answer display**: a "display" strip under the dial shows the newest answer (answer card / thinking card), with a keyboard icon that
  reveals the typed Ask field. The full Ask panel is reused inside the strip, not rewritten.
- **Agenda** = a `tasks` table (kind `read_paper` | `search_topic` | `note`, title, optional paper id, status `open` | `done`, created/done
  timestamps; no due dates in phase 2): a paper task is auto-suggested for every paper not yet read; the owner can add, tick and delete;
  the assistant can add and complete tasks through the existing confirmed-action mechanism ("add a task: ...", "mark ... done"), and
  "extract paper N" completes the matching read task when the extraction finishes.
- **Dashboard** = four gauges fed by `GET /api/v1/panel/stats` (read-only): papers read of total; share of answers backed by a verified
  quote; share of papers whose solver tally's top entry is the same (shown as top solver name + count, as text on hover); jobs queued/running.
  Gauges are inline SVG, no chart library.
- **Home page code**: plain ES modules under `static/js/views/panel.js` and `static/js/components/panel/` (knob, lever, gauge, ring, icon,
  legend); icons in one `static/js/components/panel/icons.js`; CSS in a new `static/css/panel.css` using tokens only; two palette tokens
  (`--panel-ink` family and `--panel-accent`) added to `tokens.css` for light and dark, used only by the panel.
- **Phasing** (each phase shippable and reviewed): P1 home page, talk button, knobs/switches with real settings, icons and legend;
  P2 agenda; P3 dashboard; P4 (later, optional) bring the other pages to the same two colours.

## 4. Constraints that do not change
Verbatim, code-verified quotes only; confidentiality default-deny; free mode (cap 0); voice and assistant never change data without
confirmation; English and German; no JS build step; `textContent` only; tokens only; explicit-path commits; no push unless the owner
says so; the full suite passes after every task; the voice reply has no length limit.

## 5. Open for the builder
Icon drawings (the owner's taste: thin, geometric, consistent); exact gauge scales; tooltip and legend wording in English and German; how the
panel degrades on narrow screens; the final names of the setting keys and endpoints.

## 6. Calls settled after the builder check (mine; the owner may veto)
1. **Mode `rules`** skips the thinking layer entirely (the assistant answers only from stored results). When thinking is off and the rules cannot resolve a question, the reply is the standard "I can answer questions about the extracted results, for example ..." plus one line "Thinking mode is off." A new seam is needed in the assistant path (a `thinking_allowed` argument); it is part of P1 and tested.
2. **The language knob wins everywhere** when set to `en` or `de`: answer phrasing tables, Whisper language hint, the voice (Stephanie / Markus). Confirmation words stay bilingual always (yes/ja/no/nein accepted in both settings), so a confirmation can never break. `auto` keeps today's detection. The server reads the stored setting live on every request; the page does not send a language per request.
3. **"Read quotes aloud"** builds the spoken form on the server from the stored, code-verified quotes (never from model text), appended per source with its page; quotes are read as they are in the paper (language of the paper); no length limit (the existing optional cap still applies if set).
4. **"Paper read"** means the paper has a current finished (`done`) run. Agenda suggestions for unread papers are persisted as real `tasks` rows the first time the agenda loads; deleting one marks it `dismissed` (never re-suggested); a read-paper task becomes `done` automatically when the paper gets a done run.
5. **Gauge 2** counts extracted answers (claims) that carry a verified quote, over all current-run claims (own notes excluded). Conversations stay in memory; no answer logging.
6. **Gauge 3** is "top solver": the most common normalised value of the `solver` field across read papers (the thinking layer's tally helper, reused), shown as `N of M` (papers with a solver value); ties: the first alphabetically; no solver values: gauge shows 0 and the tooltip says so.
7. Page-only preferences (Show sources) live in the same stored settings; the typed Ask path no longer needs a language field.
8. **Assistant task commands** ("add a task: ...", "mark ... done", German equivalents) are in scope for P2, with the same ask-when-unsure disambiguation as papers (at most three titles listed) and confirmation before any change.
9. **Test bar:** Playwright screenshots of every ring state and both themes saved for the owner's review (not pixel-diff assertions), a Python test that every token pair used on the panel meets WCAG AA contrast, and tests for keyboard operation, accessible names, `prefers-reduced-motion` and "no colour outside the two palette tokens" (a scan of `panel.css`).
10. **The mockup is followed in spirit**: structure, two-colour rule and symbols rule are binding; pixel details are not. The mockup has no icons: the icon sheet (a page listing every symbol with its word) is shown to the owner at the end of P1 for approval and can be redrawn.

## 7. Owner revision (2026-11-08, after seeing the symbol mockup)
- **No aluminium.** Button and knob FACES are a shade of white (`--panel-btn-face`, a soft off-white with a gentle shading), the base/bezel/track behind them is black. No metallic gradients. In the light theme the roles invert (black faces on a white base).
- **No words on the panel at all.** Every label is a drawn symbol: nameplates (speaker, microphone, brain), language knob positions (`A` for English, `Ä` for German, a loop-arrows symbol for auto), mode knob positions (list-check = rules, brain = think, calendar = plan, dimmed), switches (speaker, quotation marks, waveform = wake word, shield-check = confirm, document = sources, calendar = planner), state row under the dial (microphone, waveform, dots, speaker), agenda plate (checklist), task kind (book, magnifier, brain), gauge plates (papers, shield-check, solver sun, layers). Status and counts are symbols and numbers only; the state is announced to screen readers through a visually hidden live region; tooltips carry the words on hover and focus. The only words left on the panel are the owner's own data: task titles.
- Approved mockup updated: `docs/design/control-panel-mockup.html` (v4).

## 8. Owner rule: the word appears after a 0.5-second hover (2026-11-08)
Hovering ANY symbol on the control panel (nameplates, knob positions, switches, state symbols, task-kind symbols, gauge plates, buttons) for 0.5 seconds shows its word in a small tooltip (white face on black, same two colours); moving away or pressing hides it at once. Keyboard focus shows the word immediately (no waiting: a keyboard user cannot hover), touch shows it on a long press, and every symbol keeps an accessible name for screen readers. The 0.5-second delay is one constant (`TIP_DELAY_MS = 500`) in `static/js/components/panel/tooltip.js`. Reference implementation: `docs/design/control-panel-mockup.html`. Task P1.3 builds it; its tests: `test_tooltip_appears_after_half_a_second_of_hover_not_before`, `test_tooltip_hides_on_leave_and_on_press`, `test_tooltip_shows_at_once_on_keyboard_focus`, `test_knob_positions_have_their_own_words`.

## 9. Owner revision (2026-11-08): KPI gauges, digital readouts, Library page
- **The job-queue gauge is removed.**
- **Gauges show KPIs of research and thesis progress, only those that exist.** Four gauges, each a percentage with its fraction in small print:
  1. *Papers read* = papers with a current finished run / all papers (research coverage).
  2. *Fields answered* = current-run claims with a non-empty value / (enabled fields x read papers) (completeness of what was extracted).
  3. *Quotes verified* = current-run claims with a code-verified quote / all current-run claims, own notes excluded (rigour).
  4. *Reviewed* = current-run claims the owner has approved or edited / all current-run claims (how much of the data the owner has checked).
  Thesis-progress KPIs (chapters written, words, milestones, deadlines) DO NOT EXIST yet because the thesis planner is not built; no gauge pretends otherwise. When the planner exists they get their own gauges (and the agenda completion rate = tasks done / tasks, added as a gauge in that step).
- **All other numbers are shown digitally**: a strip of seven-segment style readouts (drawn digits, the one accent colour, no words, a symbol plate each, tooltip words): papers total, papers unread, answers, quotes, open tasks, jobs running and queued, last extraction date (DD.MM), and the most used solver as a small data label with its count.
- **A new page "Library", reachable from the menu** (symbol: books; words only in the tooltip), lists the papers NUMBERED. The number is the paper id, the same number the assistant understands ("paper 5", "Paper fünf"). Each row: an engraved number plate, the title (data, in words), page count, a language code, and status symbols with lamps (read, reviewed share, confidentiality shield, scanned/unreadable); clicking a row opens that paper's results (existing Results view); a symbol filter row (read / unread / books-over-80-pages) and a keyboard-operable selection with an "extract" symbol button (confirmed through the existing job path, model from the stored panel setting). Same design rules as the home page: black base, white faces, ONE accent, no words except data, 0.5 s hover words, light and dark. The old words-based Papers page stays reachable until the Library page covers scan-folder, confidentiality marking, export and model choice, then it is restyled to match (P4).
- **Menu**: a minimal icon row on every page (home, library, fields, jobs, symbol sheet, legend), same tooltips.

## 10. Owner decision (2026-11-08): the full KPI set; gauge vs digital readout
Rule: a measurement that CHANGES over time is a gauge; fixed or counted data is a digital readout. All KPIs below are included. Inputs only the owner knows are stored as panel settings and entered through a small symbol-only settings dialog (calendar/flag/papers symbols with digit fields): `thesis_start` (date), `thesis_deadline` (date), `target_papers` (integer). Without them the dependent KPIs show dimmed with the "set it" symbol, never invented values.

**Gauges, research group** (plate symbol: magnifier):
1. Reading target % = papers read / `target_papers` (falls back to all papers when no target is set).
2. Fields answered % = current-run claims with a value / (enabled fields x read papers).
3. Quotes verified % = current-run claims with a code-verified quote / all current-run claims (own notes excluded).
4. Reviewed % = current-run claims with an approve or edit review / all current-run claims (own notes excluded).
5. Reading pace (/wk) = papers with a first finished run in the last 7 days / 1 week; scale 0..5 per week, tooltip shows the 4-week average.

**Gauges, thesis group** (plate symbol: book):
6. Time used % = days since `thesis_start` / days between start and deadline.
7. Schedule performance % = progress % / time used % x 100 (100 = on plan, above = ahead); progress % = reading target % until the planner provides writing progress; scale 0..150 with a mark at 100.
8. Tasks done % = agenda tasks done / all tasks (after P2; dimmed before).
9. Writing progress % = chapters/words against the plan: DIMMED "coming soon" until the thesis planner exists (no fake value).

**Digital readouts (seven-segment, symbol plate, tooltip words):** papers total, papers unread, answers, quotes, open tasks, days left (countdown to the deadline), deadline (DD.MM.YY), start (DD.MM.YY), target papers, last extraction (DD.MM), top solver (data label + count), long books over 80 pages not read.
**Layout:** research gauges in one row of five, thesis gauges in one row of four, readouts in a strip below; the layout drops to two columns on narrow screens.

## 11. Owner decision (2026-11-08): dashboards with words, two separate dashboards, editable from the page
- **Words are allowed inside the dashboard widgets** (labels, units, hints, edit controls) for clarity. This is the one exception to "no words on the panel"; the rest of the panel keeps symbols only. Two colours still apply (the accent and the black/white family); thresholds and targets are shown with marks and numbers, never extra colours.
- **Two separate dashboards**: *Research* (extraction and literature KPIs) and *Thesis* (progress and schedule KPIs). On the home page the bottom area shows one of them at a time with a two-way switch (symbols: magnifier / book, words in the widgets) and an "open full page" symbol; each also has its own full page `#/dashboard/research` and `#/dashboard/thesis` reachable from the icon menu.
- **Editable and customizable from the page** (pencil symbol toggles edit mode on a dashboard):
  - per widget: show/hide, move earlier/later (buttons plus drag where supported, keyboard operable), display as gauge or digital readout, rename the label, set target / scale min / scale max / unit, reset the widget;
  - add a widget from a catalog: every built-in KPI not currently shown, or a **manual KPI** (name, unit, current value, target; the owner types the value, optionally with a note; examples: chapters written 2 of 6, words 8,000 of 12,000, supervisor meetings 3 of 8). Manual KPIs are how thesis progress exists now, WITHOUT the planner (the writing-progress gauge becomes a manual KPI);
  - delete a manual widget; "reset dashboard to default".
  - time-based KPIs take their dates as widget settings (Time used: start date and deadline; Days left: deadline); the Reading target takes `target_papers`: no separate settings dialog.
- **Defaults** (what a fresh install shows), Research dashboard: gauges Reading target %, Fields answered %, Quotes verified %, Reviewed %, Reading pace (/wk); readouts papers total, not read yet, answers, quotes, last extraction, most used solver, long books not read. Thesis dashboard: gauges Time used %, Schedule performance %, Tasks done %, and manual widgets (Chapters written, Words written) added by the owner; readouts days left, deadline, start, open tasks. Widgets that lack their input (no dates, no target) show dimmed with "set it" and never invented values.
- **Storage**: `dashboards` and `dashboard_widgets` tables (numbered migration): widget = dashboard, key (built-in KPI key or `manual:<id>`), position, visible, display, label, target, scale_min, scale_max, unit, config JSON (dates etc.), manual value + note + updated_at for manual KPIs. Built-in KPI values are computed read-only from the database by a KPI catalog in the API layer (`api/kpis.py`); the catalog is the only place that knows how each KPI is computed (a new KPI = one catalog entry + one test). Validation is strict (known keys, numeric ranges, dates, label length 1..40); all writes are confirmed by the owner's click (no assistant or voice writes in this plan).
- **Phasing**: D1 store, API and KPI catalog; D2 the dashboards (views, gauges, digital readouts, home switch); D3 edit mode and manual KPIs. These replace P3.1 and P3.2 of Revision 2.

## 12. Owner decision (2026-11-09): the owner enters the project data once ("Project data")
The thesis dashboard has a **Project data** card (words allowed, pencil to edit) where the owner types the data the KPIs need, once; widgets read from it (single source of truth; it replaces the per-widget date fields of section 11):
- Built-in fields: thesis title, start date, end date (deadline), target papers, chapters planned, word target, supervisor (name), supervisor meetings planned, submission format notes (free text).
- **Custom fields** ("and so on"): the owner adds a field with a name, a type (date, number, text) and a value; any manual or computed widget can use a number/date field (a new widget can be pointed at a field: e.g. "Defence date" as a countdown, "Figures planned" as a target).
- Validation: dates are real calendar dates (entered as DD.MM.YYYY, stored ISO), end date after start date, numbers are non-negative, text is length-limited; plain messages; nothing is saved until the owner confirms the field (blur or Enter) and a failed save rolls back.
- Derived KPIs update at once: Time used % = days since start / days between start and end; Days left = end date minus today; Reading target uses target papers; Chapters / Words manual widgets get their targets from chapters planned / word target unless the widget overrides them; Supervisor meetings readout uses meetings planned.
- Storage: table `project_data(key TEXT PRIMARY KEY, label TEXT, type TEXT CHECK in ('date','number','text'), value TEXT, builtin INTEGER, position INTEGER, updated_at)`, seeded with the built-in fields (empty values, so dependent widgets show "set it" until filled); API `GET/PUT /api/v1/project-data` (partial: only the changed keys), `POST /project-data/fields` (custom field), `DELETE /project-data/fields/{key}` (custom only). The data lives only in the owner's database, is never sent to a model, and is excluded from any assistant context.

## 13. Owner decision (2026-11-09): minimal readouts
Digital readouts are plain numbers, NOT seven-segment digits: large white numerals (tabular figures, semibold, no glow, no accent colour) with the unit beside them in small grey text (papers, answers, quotes, days, tasks, meetings; dates and the last-extraction date have no unit), the widget title and its one-line hint on the left. Numbers have no leading zeros. In the light theme the numerals are black. Gauges keep their blue accent arc. Plan tasks D2 and D3 and the digit component (`digits.js`) become a plain `readout.js` accordingly (tests: `test_readout_shows_white_number_with_unit_beside_it`, `test_no_leading_zeros`, `test_dates_have_no_unit`).

## 14. Owner decision (2026-11-09): the owner defines the metric/logic of a KPI, including LLM-derived KPIs
The owner can create KPIs of their own and say how each is computed. Four kinds (a "New KPI" button in edit mode opens a builder; all kinds become ordinary widgets: gauge or readout, target, unit, label):
1. **Manual**: the owner types the value (section 11).
2. **Formula**: an expression over other KPIs and Project data, e.g. `reading_target / time_used * 100`, `words_written / days_since_start`. A small safe evaluator (own parser, NO `eval`): numbers, + - * / ( ), `min max round abs`, variables = KPI keys and numeric/date Project-data keys; division by zero and missing inputs give "set it", never an error; the expression is validated when saved and shown with its current inputs.
3. **Field filter** (code only): count or share of read papers (or claims) where a chosen extracted field matches a condition (contains text / equals / is not empty / does not state), e.g. "papers whose methodology contains rolling horizon / papers read". Fully deterministic, no model.
4. **LLM question** (the "connect it" part): the owner writes a criterion in plain language and chooses which extracted fields count as the material, e.g. "Does this paper report results from a real plant (not only simulation)?" with the answer type yes/no or a number, and the aggregation (count, share %, average). The assistant evaluates it **per paper** over that paper's stored, code-verified answers and quotes (never the PDF, never other papers), through the existing provider registry and policy (local `qwen3:14b` by default; thinking_provider/model settings; a remote or paid provider stays refused until spend is metered; unreviewed/confidential papers are never sent to a remote provider). The model returns per paper `{answer, evidence}`; **the aggregation (count, share, average) is computed by code**, not by the model; evidence must point at stored quotes of that paper (anything else is dropped).
   - Honesty rules: every LLM-derived value and widget carries the label "LLM-derived, not verified" and a drill-down listing each paper's answer with its evidence quotes; the owner can **override** any per-paper answer (kept, shown as "your override", used in the aggregate); a widget never silently feeds another KPI's formula unless the owner selects it (formulas may reference LLM KPIs only with a visible marker).
   - Caching and cost: results are stored per paper keyed by the definition hash and the paper's current run; a KPI is **stale** (shown with a refresh symbol) when its definition or a paper's current run changed; evaluation runs only when the owner presses Compute (or "Compute stale"), as a background job (one model job at a time, with progress and Cancel, like thinking jobs); nothing recomputes on page load; the number of papers and an estimate ("about N minutes on the local model") are shown before starting.
- **Prompt and provider**: a prompt template file `config/prompts/kpi.md` with `{criterion}`, `{answer_type}` and `{material}` (validated like the other templates); the provider call goes through the registry and `core.policy.ensure_allowed` per paper; the model is asked for strict JSON; unreadable or out-of-range answers become "unclear" for that paper (counted separately, never guessed).
- **Storage**: `custom_kpis(id, kind, name, unit, definition JSON, created_at)`, `kpi_results(kpi_id, paper_id, run_id, definition_hash, answer, evidence JSON, source CHECK in ('llm','owner'), computed_at)`; widgets reference `custom:<id>`.
- **Phasing**: K1 definitions store, formula and field-filter evaluators and API; K2 the LLM evaluation job, cache, overrides and API; K3 the builder and drill-down UI. They come after D1-D3.

## 15. Owner decision (2026-11-09): task management and the thesis timeline plan
Reference: the owner's own schedule `Zeitplan Bachelorarbeit Entwurf.html` (German Gantt: 21 weeks from Monday 05.10.2026, six phases A-F, 27 work packages A1-F4, seven milestones M1-M7 with submission on Friday 26.02.2027, Christmas weeks W12-13 as a band, today marker, tooltips with period and result, three tables below). It is converted to `docs/design/plan-seed.json` (bilingual DE/EN; all texts editable). The dates invented in earlier mockups (06.10.26 - 05.04.27) are replaced by the real plan dates.
- **The plan is the single source of truth** for schedule data: tables `plan_settings` (start Monday, weeks, non-working weeks, stand date, titles DE/EN), `plan_phases`, `plan_tasks` (the work packages), `plan_milestones`; texts are stored in both languages. Project data start/end (section 12) are derived from the plan while a plan exists.
- **Task management page `#/tasks`** (words allowed: data-heavy page, same exception as the dashboards; owner may veto): one list of the plan's work packages plus the owner's free tasks (read a paper, search a topic, note). Columns: code, name, phase, start, end, status (not started / in progress / done), progress %, notes. Filters: phase, status, this week, overdue, kind. Quick progress entry, mark done, add/delete free tasks and plan tasks, link a read-task to a paper. Overdue is shown by shape (outlined row marker), not colour. A "this week" focus strip lists tasks overlapping the current week and overdue ones. The home agenda shows the same open tasks (this week + overdue + free tasks).
- **Schedule performance (earned value) replaces the earlier definition**: weight of a plan task = its planned working days; planned progress PV(today) = sum of weight x clamp(elapsed share of the task, 0..1) / sum of weights; actual progress EV = sum of weight x progress/100 / sum of weights (done = 100); Schedule performance % = EV / PV x 100 (100 = on plan, above = ahead; shown "–" before the start); further KPIs: Progress % (EV), Planned % (PV), Milestones met n of 7, Tasks done %, Time used % (days since the plan start / plan span). These feed the Thesis dashboard (section 11) and are computed only from plan tasks.
- **Timeline page `#/timeline`** keeps the structure and interactivity of the reference: header (title, subtitle, stand date), month row, week row (W-number, Monday date, calendar week), milestone row with diamonds, phase rows with phase bar and work-package rows with bars, non-working-weeks band, dashed today marker, tooltip with title, period (`W1-2 - 05.10. bis 16.10.`) and result on hover, focus and click, the legend, and the three tables (Milestones, Phases overview, Work packages and results). Additions: a progress fill inside each bar, DE/EN switch for the plan content (independent of the interface language), **edit mode** and **PDF export**.
- **Design** follows the control-panel guidelines: black base, white faces, ONE accent colour, no extra colours. Phases are told apart by their letter plate and by bar fill patterns (solid, hatch, dots, cross-hatch, double line, wide hatch) in white/grey tints, NOT by colours; progress fill, the today marker and focus are the accent; milestones are white diamonds; the non-working band is a darker band. Light theme inverted.
- **Edit mode** (pencil): drag a bar to move it or drag its ends to resize (snaps to whole days/weeks, shown live), keyboard alternative on a focused bar (Left/Right move by one week, Shift+Left/Right resize), a side editor for every field (names and results in both languages, phase, start, end, progress, notes), drag milestones, add/delete/reorder phases, tasks and milestones, change plan start and weeks, mark non-working weeks; undo for the last 20 changes; each change saves on its own and rolls back with a plain message on failure; validation (end not before start, inside the plan span or the span grows, unique codes).
- **PDF export in two languages**: an "Export PDF" button with a language choice (Deutsch / English) writes an A4 landscape PDF (title, stand date, the Gantt with progress and today marker as options, milestones table, phases overview, work packages with results; header/footer with page numbers; paper-friendly light version of the design) from stored data only, in the chosen language. It is rendered on the server by headless Chromium through Playwright (optional extra `pdf`; when missing, a plain message names the install command and a "print from the browser" fallback uses the same print stylesheet). File `Zeitplan-Bachelorarbeit-YYYY-MM-DD-de.pdf` (German) / `Thesis-Schedule-YYYY-MM-DD-en.pdf` (English; owner may veto: the English name is English on purpose) in `~/Documents/ThesisAgent/exports/` (never overwrites) and offered as a download. No model and no network are used.
- **Phasing** (replaces the earlier agenda tasks P2.1-P2.3 for plan tasks): PL1 plan store, API, seed and earned-value KPIs; PL2 tasks page; PL3 timeline page (view, tooltips, today, tables, language); PL4 timeline editing; PL5 PDF export. Voice commands for tasks (earlier P2.3) come after PL2.
