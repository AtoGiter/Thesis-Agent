// The two dashboards (spec sections 11 and 13): Research and Thesis. `dashboardBoard` draws one dashboard (gauges
// group, then readouts group; hidden widgets left out) and keeps it fresh: it loads on mount, again when the window
// gets focus and after a job finishes (the job bar's `jobsFinished` in store.js), and redraws when the page
// language changes. The home page uses it for its bottom area; `dashboardView` is the full page
// (#/dashboard/research, #/dashboard/thesis). Words are allowed inside the widgets; the rest stays symbols.
import { get } from "../api.js";
import { el } from "../components/el.js";
import { errorLine } from "../components/panel/sym.js";
import { icon } from "../components/panel/icons.js";
import { attachTip, hideTip, retitleTips } from "../components/panel/tooltip.js";
import { CONTROL_WORDS, pageLang } from "../components/panel/words.js";
import { legendButton } from "../components/panel/legend.js";
import { panelNav } from "../components/panel/nav.js";
import { gauge } from "../components/panel/gauge.js";
import { readout } from "../components/panel/readout.js";
import { isNum, word } from "../components/panel/widget.js";
import { subscribe, state } from "../store.js";
import { toggleTheme } from "../theme.js";

export const KINDS = ["research", "thesis"];
const API = "/api/v1/dashboards";
const OFFLINE = { en: "Could not reach the server. Is the app still running?",
  de: "Der Server ist nicht erreichbar. Läuft die App noch?" };
const SERVER_ERROR = { en: "Something went wrong. Please try again.", de: "Etwas ist schiefgegangen. Bitte erneut versuchen." };

function plain(e, lang) {
  if (e.status === undefined) return OFFLINE[lang];
  return e.status >= 500 ? SERVER_ERROR[lang] : e.message;
}

// `getKind()`: which dashboard to show. `all`: load both with one GET (the home page switches without a request).
export function dashboardBoard(getKind, { all = false } = {}) {
  const root = el("div", "dash-board");
  const data = {};
  const last = new Map();  // widget id -> the number shown, so a fresh value counts up from there
  let error = null;
  let drawn = null;
  let stops = [];
  let seq = 0;
  const note = el("p", "dash-note");
  note.setAttribute("role", "status");

  async function load() {
    const mine = ++seq;
    const kind = getKind();
    try {
      if (all) {
        const body = await get(API);
        if (mine !== seq) return;
        for (const d of body.dashboards || []) data[d.kind] = d;
      } else {
        const d = await get(API + "/" + kind);
        if (mine !== seq) return;
        data[kind] = d;
      }
      error = null;
    } catch (e) {
      if (mine !== seq) return;
      error = e;
    }
    draw();
    root.dataset.ready = "1";
  }

  function group(name, widgets, lang) {
    const g = el("section", "dash-group");
    g.dataset.group = name;
    const grid = el("div", "dash-grid dash-grid-" + name);
    for (const w of widgets) {
      const made = w.display === "gauge" ? gauge(w, { lang, from: last.get(w.id) }) : readout(w, { lang });
      stops.push(made.stop);
      grid.append(made.root);
      if (isNum(w.value && w.value.value)) last.set(w.id, w.value.value);
    }
    g.append(el("h3", "dash-group-title", word(name, lang)), grid);
    return g;
  }

  function draw() {
    const kind = getKind();
    const lang = pageLang();
    const d = data[kind];
    const key = kind + "|" + lang + "|" + (d ? JSON.stringify(d) : "") + "|" + (d ? "" : error ? "e" + error.message : "");
    root.dataset.kind = kind;
    if (key !== drawn) { drawn = key; build(d, lang); }
    // a failed refresh keeps the numbers already shown and says so; the next focus retries
    const failed = !!(d && error);
    if (failed && !note.isConnected) root.prepend(note);
    if (!failed) note.remove();
    note.textContent = word("refreshFailed", lang);
  }

  function build(d, lang) {
    stops.forEach((s) => s());
    stops = [];
    if (!d) {
      root.replaceChildren(...(error ? [errorLine(word("loadFailed", lang) + ": " + plain(error, lang), "dash-error")] : []));
      return;
    }
    const shown = (d.widgets || []).filter((w) => w.visible);
    const gauges = shown.filter((w) => w.display === "gauge");
    const reads = shown.filter((w) => w.display !== "gauge");
    const parts = [];
    if (gauges.length) parts.push(group("gauges", gauges, lang));
    if (reads.length) parts.push(group("readouts", reads, lang));
    if (!parts.length) parts.push(el("p", "dash-empty", word("empty", lang)));
    root.replaceChildren(...parts);
  }

  // refresh: window focus, a finished job, a language change
  const onFocus = () => load();
  window.addEventListener("focus", onFocus);
  let jobs = state.jobsFinished;
  const unsubscribe = subscribe((s) => { if (s.jobsFinished !== jobs) { jobs = s.jobsFinished; load(); } });
  const langWatch = new MutationObserver(() => { draw(); retitleTips(); });
  langWatch.observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });

  load();
  return {
    root,
    load,
    draw,
    destroy() {
      seq += 1;
      window.removeEventListener("focus", onFocus);
      unsubscribe();
      langWatch.disconnect();
      stops.forEach((s) => s());
      stops = [];
    },
  };
}

// The full page: the icon menu, the dashboard's name and the whole dashboard.
export function dashboardView(params = {}) {
  const kind = KINDS.includes(params.name) ? params.name : "research";
  const app = document.getElementById("app");
  document.body.classList.add("on-panel");
  const theme = el("button", "panel-btn panel-theme");
  theme.type = "button";
  theme.append(icon("theme"));
  attachTip(theme, CONTROL_WORDS.theme);
  theme.addEventListener("click", () => toggleTheme());
  const end = el("div", "panel-tools-end");
  end.append(theme, legendButton());
  const tools = el("div", "panel-tools");
  tools.append(panelNav({ home: true }), end);
  const words = kind === "thesis" ? CONTROL_WORDS.thesisDash : CONTROL_WORDS.researchDash;
  const heading = el("h2", "dash-page-title");
  const board = dashboardBoard(() => kind);
  const page = el("section", "dash-page");
  page.setAttribute("aria-labelledby", "dash-page-title");
  heading.id = "dash-page-title";
  const sym = el("span", "dash-page-sym");
  sym.setAttribute("aria-hidden", "true");
  sym.append(icon(kind === "thesis" ? "book" : "search"));
  const name = el("span", null, words[pageLang()]);
  heading.append(sym, name);
  const langWatch = new MutationObserver(() => { name.textContent = words[pageLang()]; });
  langWatch.observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });
  const cab = el("div", "panel-cab dash-cab");
  cab.append(heading, board.root);
  page.append(tools, cab);
  app.replaceChildren(page);
  return () => {
    board.destroy();
    langWatch.disconnect();
    hideTip();
    document.body.classList.remove("on-panel");
  };
}
