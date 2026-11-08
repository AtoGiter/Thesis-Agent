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
