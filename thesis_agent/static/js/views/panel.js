// The control-panel home page (#/): nameplates, a voice bank (language knob, read-aloud and read-quotes levers),
// the talk button inside its state ring with the display strip below it, a brain bank (mode knob, confirm lever
// locked on, show-sources lever), the agenda (this week's open tasks and the overdue ones, as symbol rows with the
// task titles as data, linking to #/tasks) and one of the two dashboards (views/dashboard.js).
// Symbols only: the words are in the tooltips and accessible names; the owner's own data (answers, quotes, titles)
// and the words inside the dashboard widgets (spec section 11) are the only visible words.
// Switches read GET /api/v1/panel/settings and save ONE key per PUT (never the whole object: the GET shows the
// effective read_aloud, echoing it back would pin the environment default). A failed save rolls back and says
// why. The talk button, the header mic and the Ask panel all draw from the one voice controller.
import { get, put } from "../api.js";
import { el } from "../components/el.js";
import { icon } from "../components/panel/icons.js";
import { attachTip, hideTip, retitleTips } from "../components/panel/tooltip.js";
import { plain as plainIn } from "../components/panel/edit-bar.js";
import { CONTROL_WORDS, POSITION_WORDS, pageLang } from "../components/panel/words.js";
import { legendButton } from "../components/panel/legend.js";
import { panelNav } from "../components/panel/nav.js";
import { dashboardBoard, KINDS } from "./dashboard.js";
import { knob } from "../components/panel/knob.js";
import { lever } from "../components/panel/lever.js";
import { mountRing } from "../components/panel/ring.js";
import { subscribe, toggle, view as voice } from "../components/voice-controller.js";
import { voiceLabel } from "../components/voice-button.js";
import { setSourcesOpen } from "../components/answer-card.js";
import { data } from "../components/panel/sym.js";
import { KIND_SYMBOL, focusTasks, isOverdue, overdueMark, taskName, todayIso, tw } from "../components/panel/task-row.js";
import { toggleTheme } from "../theme.js";

const SETTINGS = "/api/v1/panel/settings";
const PLAN = "/api/v1/plan";
const AGENDA_MAX = 10;
const OFFLINE = "Could not reach the server. Is the app still running?";
const SERVER_ERROR = "Something went wrong. Please try again.";
const STATE_SYMBOL = { ready: "microphone", listening: "waveform", thinking: "dots", speaking: "speaker",
  confirm: "shield-check", error: "cross" };
const STATE_WORDS = { ready: POSITION_WORDS["state-ready"], listening: POSITION_WORDS["state-listening"],
  thinking: POSITION_WORDS["state-thinking"], speaking: POSITION_WORDS["state-speaking"],
  confirm: CONTROL_WORDS["state-confirm"], error: CONTROL_WORDS["state-error"] };
const ROW = ["ready", "listening", "thinking", "speaking"];

function plain(e) {
  if (e.status === undefined) return OFFLINE;
  return e.status >= 500 ? SERVER_ERROR : e.message;
}

function plate(symbol, words, cls = "panel-plate") {
  const p = el("div", cls);
  p.setAttribute("role", "img");
  p.append(icon(symbol));
  attachTip(p, words);
  return p;
}

// The dashboard shown in the bottom area: kept in memory only (a reload starts with Research; no localStorage).
let homeKind = "research";

export function panelView() {
  const app = document.getElementById("app");
  const ask = document.getElementById("ask");
  const askHome = { parent: ask.parentNode, next: ask.nextSibling };
  document.body.classList.add("on-panel");

  // ---- tools: page symbols, theme, legend ----
  const nav = panelNav();
  const theme = el("button", "panel-btn panel-theme");
  theme.type = "button";
  theme.append(icon("theme"));
  attachTip(theme, CONTROL_WORDS.theme);
  const tools = el("div", "panel-tools");
  const right = el("div", "panel-tools-end");
  right.append(theme, legendButton());
  tools.append(nav, right);

  // ---- message line (plain English; only when something failed) ----
  const message = el("p", "panel-message");
  message.id = "panel-message";
  message.setAttribute("role", "alert");
  let messageFrom = null;
  // an error is a reason: a cross symbol, the plain sentence, a dashed outline (panel.css), role="alert"
  const say = (text, from) => {
    if (message.textContent !== text) message.replaceChildren(icon("cross"), el("span", "error-text", text));
    messageFrom = from;
  };
  const unsay = (from) => { if (messageFrom === from) { message.replaceChildren(); messageFrom = null; } };

  // ---- settings: one key per PUT, one PUT in flight per key, the newest wish wins, rollback on failure ----
  const controls = {};
  const confirmed = {};
  const wanted = {};
  const sending = {};
  const applied = { show_sources: setSourcesOpen };

  function save(key, value) {
    wanted[key] = value;
    if (applied[key]) applied[key](value);
    if (!sending[key]) send(key);
  }

  async function send(key) {
    if (wanted[key] === confirmed[key]) return;
    const value = wanted[key];
    sending[key] = true;
    try {
      await put(SETTINGS, { [key]: value });
      confirmed[key] = value;
      unsay("settings");
    } catch (e) {
      wanted[key] = confirmed[key];
      if (confirmed[key] !== undefined) {  // nothing confirmed yet (settings not loaded): nothing to roll back to
        controls[key].set(confirmed[key]);
        if (applied[key]) applied[key](confirmed[key]);
      }
      say("Not saved: " + plain(e), "settings");
    } finally { sending[key] = false; }
    if (wanted[key] !== confirmed[key]) send(key);
  }

  const pos = (value, symbol, key, dim = false) => ({ value, symbol, words: POSITION_WORDS[key], dim });
  controls.language = knob({ id: "language", words: CONTROL_WORDS.language, value: "auto",
    positions: [pos("en", "letter-a", "lang-en"), pos("de", "letter-ae", "lang-de"), pos("auto", "auto", "lang-auto")],
    onChange: (v) => save("language", v) });
  controls.mode = knob({ id: "mode", words: CONTROL_WORDS.mode, value: "think",
    positions: [pos("rules", "rules", "mode-rules"), pos("think", "brain", "mode-think"), pos("plan", "calendar", "mode-plan", true)],
    onChange: (v) => save("mode", v) });
  const sw = (id, symbol, opts = {}) => lever({ id, symbol, words: CONTROL_WORDS[id], onChange: (v) => save(id, v), ...opts });
  controls.read_aloud = sw("read_aloud", "speaker", { checked: true });
  controls.read_quotes = sw("read_quotes", "quote");
  controls.show_sources = sw("show_sources", "source");
  const wake = sw("wake_word", "ear", { dim: true });
  const confirmLock = sw("confirm_actions", "shield-check", { checked: true, locked: true });  // a safety rule, not stored
  const planner = sw("planner", "calendar", { dim: true });

  function bank(words, capSymbol, dial, levers) {
    const s = el("section", "panel-bank");
    s.setAttribute("aria-label", words[pageLang()]);
    const row = el("div", "panel-levers");
    row.append(...levers.map((l) => l.root));
    s.append(plate(capSymbol, dial === controls.language ? CONTROL_WORDS.language : CONTROL_WORDS.mode, "panel-cap"), dial.root, row);
    return s;
  }
  const left = bank(CONTROL_WORDS.voice, "globe", controls.language, [controls.read_aloud, controls.read_quotes, wake]);
  const brain = bank(CONTROL_WORDS.brain, "sliders", controls.mode, [confirmLock, controls.show_sources, planner]);

  // ---- centre: ring, talk button, state row, live region, display strip ----
  const canvas = el("canvas", "panel-ring");
  canvas.setAttribute("aria-hidden", "true");
  const talk = el("button", "panel-talk");
  talk.type = "button";
  talk.setAttribute("aria-describedby", message.id);
  const face = el("span", "panel-face");
  talk.append(face);
  attachTip(talk, { en: "", de: "" });
  talk.addEventListener("click", () => toggle());
  const dial = el("div", "panel-dial");
  dial.append(canvas, talk);
  const states = el("div", "panel-states");
  states.setAttribute("aria-hidden", "true");  // the live region below says the state
  const stateSyms = ROW.map((s) => {
    const sym = el("span", "panel-state");
    sym.dataset.stateSymbol = s;
    sym.append(icon(STATE_SYMBOL[s]));
    attachTip(sym, STATE_WORDS[s]);
    states.append(sym);
    return sym;
  });
  const live = el("div", "panel-live sr-only");
  live.setAttribute("aria-live", "polite");
  const keyboard = el("button", "panel-btn panel-keyboard");
  keyboard.type = "button";
  keyboard.setAttribute("aria-expanded", "false");
  keyboard.setAttribute("aria-controls", "ask");
  keyboard.append(icon("keyboard"));
  attachTip(keyboard, CONTROL_WORDS.keyboard);
  const strip = el("div", "panel-strip");
  const stripBar = el("div", "panel-strip-bar");
  stripBar.append(keyboard, message);
  strip.append(stripBar, ask);  // the one Ask panel moves in (and back out when the page is left)
  keyboard.addEventListener("click", () => {
    const open = !strip.classList.contains("typing");
    strip.classList.toggle("typing", open);
    keyboard.setAttribute("aria-expanded", String(open));
    if (open) document.getElementById("ask-input")?.focus();
  });
  const centre = el("section", "panel-centre");
  centre.setAttribute("aria-label", CONTROL_WORDS.assistant[pageLang()]);
  centre.append(dial, states, live, strip);

  // ---- agenda: the same open tasks as the "this week" strip of #/tasks (task-row.js focusTasks) ----
  // Symbol rows: kind symbol, overdue diamond (a shape), code and title (the owner's data), a progress bar;
  // the words are the row's accessible name. Each row links to the tasks page.
  const agenda = el("section", "panel-well panel-agenda");
  agenda.setAttribute("aria-label", CONTROL_WORDS.agenda[pageLang()]);
  const agendaOpen = el("a", "panel-btn agenda-open");
  agendaOpen.href = "#/tasks";
  agendaOpen.append(icon("expand"));
  attachTip(agendaOpen, CONTROL_WORDS.agendaOpen);
  const agendaHead = el("div", "agenda-head");
  agendaHead.append(plate("agenda", CONTROL_WORDS.agenda), agendaOpen);
  const agendaList = el("ul", "agenda-list");
  agenda.append(agendaHead, agendaList);
  let agendaSeq = 0;
  function agendaRow(t, today, lang) {
    const li = el("li", "agenda-item");
    const a = el("a", "agenda-row");
    a.href = "#/tasks";
    a.dataset.code = t.code;
    const name = taskName(t, lang);
    const overdue = isOverdue(t, today);
    a.setAttribute("aria-label", [t.code, name, tw(t.kind, lang), overdue ? tw("overdue", lang) : "",
      t.progress + " %"].filter(Boolean).join(", "));
    const kind = el("span", "agenda-kind");
    kind.setAttribute("aria-hidden", "true");
    kind.append(icon(KIND_SYMBOL[t.kind] || "agenda"));
    const mark = overdue ? overdueMark(lang) : el("span", "agenda-nomark");
    mark.setAttribute("aria-hidden", "true");
    const bar = el("span", "agenda-bar");
    bar.setAttribute("aria-hidden", "true");
    const fill = el("i");
    fill.style.setProperty("--panel-task-progress", String(Math.max(0, Math.min(100, Number(t.progress) || 0))));
    bar.append(fill);
    a.append(kind, mark, data("span", "agenda-code", t.code), data("span", "agenda-title", name), bar);
    li.append(a);
    return li;
  }
  function drawAgenda(tasks) {
    const today = todayIso();
    const lang = pageLang();
    const list = focusTasks(tasks, today);
    const items = list.slice(0, AGENDA_MAX).map((t) => agendaRow(t, today, lang));
    if (list.length > AGENDA_MAX) {
      const more = el("li", "agenda-more");
      const n = el("a", "agenda-more-link", "+" + (list.length - AGENDA_MAX));
      n.href = "#/tasks";
      attachTip(n, CONTROL_WORDS.agendaMore);
      more.append(n);
      items.push(more);
    }
    if (!list.length) {
      const clear = el("li", "agenda-clear");
      clear.setAttribute("role", "img");
      clear.append(icon("check"));
      attachTip(clear, CONTROL_WORDS.agendaClear);
      items.push(clear);
    }
    agendaList.replaceChildren(...items);
  }
  let agendaTasks = null;
  let agendaError = null;
  function showAgenda() {
    if (agendaTasks) drawAgenda(agendaTasks);
    if (agendaError) {
      const lang = pageLang();
      say(CONTROL_WORDS.agendaFailed[lang] + ": " + plainIn(agendaError, lang), "agenda");
    } else unsay("agenda");
  }
  async function loadAgenda() {
    const mine = ++agendaSeq;
    try {
      const plan = await get(PLAN);
      if (mine !== agendaSeq) return;
      agendaTasks = plan.tasks;
      agendaError = null;
    } catch (e) {
      if (mine !== agendaSeq) return;
      agendaError = e;
    }
    showAgenda();
  }
  const onFocus = () => loadAgenda();
  window.addEventListener("focus", onFocus);
  // the agenda's words (row names, tooltips, its error) follow the page language
  const agendaLang = new MutationObserver(() => { showAgenda(); retitleTips(agenda); });
  agendaLang.observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });

  // ---- dashboard: one at a time, a two-way switch (magnifier = Research, book = Thesis), open-full-page ----
  const dashboard = el("section", "panel-dashboard");
  dashboard.setAttribute("aria-label", CONTROL_WORDS.dashboard[pageLang()]);
  const board = dashboardBoard(() => homeKind, { all: true, projectOpen: false });
  const dashSwitch = el("div", "dash-switch");
  dashSwitch.setAttribute("role", "group");
  dashSwitch.dataset.tipEn = CONTROL_WORDS.dashboard.en;  // a name only (retitled with the page language); the
  dashSwitch.dataset.tipDe = CONTROL_WORDS.dashboard.de;  // two symbols inside carry their own tooltips
  dashSwitch.setAttribute("aria-label", CONTROL_WORDS.dashboard[pageLang()]);
  const open = el("a", "panel-btn dash-open");
  open.append(icon("expand"));
  attachTip(open, CONTROL_WORDS.openFull);
  const choices = KINDS.map((kind) => {
    const b = el("button", "dash-switch-btn");
    b.type = "button";
    b.dataset.dash = kind;
    b.append(icon(kind === "thesis" ? "book" : "search"));
    attachTip(b, CONTROL_WORDS[kind]);
    b.addEventListener("click", () => { homeKind = kind; showKind(); });
    return b;
  });
  dashSwitch.append(...choices);
  function showKind() {
    choices.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.dash === homeKind)));
    open.href = "#/dashboard/" + homeKind;
    board.draw();
  }
  showKind();
  const dashBar = el("div", "dash-bar");
  const dashEnd = el("div", "dash-bar-end");
  dashEnd.append(board.pencil, open);  // the pencil toggles edit mode (task D3)
  dashBar.append(dashSwitch, dashEnd);
  dashboard.append(dashBar, board.root);

  // ---- the cabinet ----
  const top = el("div", "panel-row panel-top");
  top.append(plate("speaker", CONTROL_WORDS.voice), plate("microphone", CONTROL_WORDS.assistant), plate("brain", CONTROL_WORDS.brain));
  const main = el("div", "panel-row panel-main");
  main.append(left, centre, brain);
  const cab = el("div", "panel-cab");
  for (const corner of ["a", "b", "c", "d"]) cab.append(el("i", "panel-br " + corner));
  cab.append(top, main, agenda, dashboard);
  const home = el("section", "panel-home");
  home.setAttribute("aria-label", "Control panel");
  home.append(tools, cab);
  app.replaceChildren(home);

  // ---- the dial's state: the voice controller first, then what the strip shows ----
  const ring = mountRing(canvas);
  theme.addEventListener("click", () => { toggleTheme(); ring.redraw(); });
  let shown = null;
  function derive() {
    if (voice.state !== "idle") return voice.state;
    if (voice.error || (!voice.available && !voice.checking) || strip.querySelector(".ask-error")) return "error";
    if (strip.querySelector(".confirm-card button:not(:disabled)")) return "confirm";
    if (strip.querySelector(".thinking-card[aria-busy='true']")) return "thinking";
    return "ready";
  }
  function update() {
    const s = derive();
    if (s === shown) return;
    shown = s;
    ring.set(s);
    talk.dataset.symbol = STATE_SYMBOL[s];
    face.replaceChildren(icon(STATE_SYMBOL[s]));
    stateSyms.forEach((sym) => sym.classList.toggle("on", sym.dataset.stateSymbol === s));
    // only what the voice controller does not announce itself: a waiting yes/no and a typed question's thinking
    const own = s === "confirm" || (s === "thinking" && voice.state === "idle");
    live.textContent = own ? STATE_WORDS[s][pageLang()] : "";
  }
  const watch = new MutationObserver(update);
  watch.observe(strip, { childList: true, subtree: true, attributes: true, attributeFilter: ["aria-busy", "disabled"] });
  const unsubscribe = subscribe((v) => {
    const [pressed, label] = voiceLabel(v);
    talk.dataset.voiceState = v.state;
    if (v.checking) talk.dataset.checking = "1"; else delete talk.dataset.checking;
    talk.disabled = !v.available && !v.retry;
    talk.setAttribute("aria-pressed", pressed);
    talk.setAttribute("aria-label", label);
    talk.dataset.tipEn = label;
    talk.dataset.tipDe = label;
    if (v.available && v.state === "thinking") talk.setAttribute("aria-disabled", "true"); else talk.removeAttribute("aria-disabled");
    const why = v.error || (!v.available && !v.checking ? v.reason : "");
    if (why) say(why, "voice"); else unsay("voice");
    update();
  });

  loadAgenda();

  // ---- load the stored switches ----
  get(SETTINGS).then((st) => {
    for (const key of ["language", "mode", "read_aloud", "read_quotes", "show_sources"]) {
      if (wanted[key] !== undefined) continue;  // already turned by the owner: that wish wins
      confirmed[key] = st[key];
      controls[key].set(st[key]);
    }
    setSourcesOpen(controls.show_sources.get());
  }).catch((e) => say("Could not load the settings: " + plain(e), "settings"))
    .finally(() => { home.dataset.ready = "1"; });

  return () => {
    agendaSeq += 1;
    agendaLang.disconnect();
    window.removeEventListener("focus", onFocus);
    board.destroy();
    unsubscribe();
    watch.disconnect();
    ring.destroy();
    hideTip();
    strip.classList.remove("typing");
    askHome.parent.insertBefore(ask, askHome.next);
    document.body.classList.remove("on-panel");
  };
}
