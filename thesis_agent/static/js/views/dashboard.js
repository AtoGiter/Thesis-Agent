// The two dashboards (spec sections 11 and 13): Research and Thesis. `dashboardBoard` draws one dashboard (gauges
// group, then readouts group; hidden widgets left out) and keeps it fresh: it loads on mount, again when the window
// gets focus and after a job finishes (the job bar's `jobsFinished` in store.js), and redraws when the page
// language changes. The home page uses it for its bottom area; `dashboardView` is the full page
// (#/dashboard/research, #/dashboard/thesis). Words are allowed inside the widgets; the rest stays symbols.
import { del, get, post, put } from "../api.js";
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
import { editStrip, editToggle, plain } from "../components/panel/edit-bar.js";
import { isManual, manualInline, quietly, widgetControls } from "../components/panel/widget-editor.js";
import { openCatalog } from "../components/panel/catalog-dialog.js";
import { fieldLabel, projectCard } from "../components/panel/project-data.js";
import { subscribe, state } from "../store.js";
import { toggleTheme } from "../theme.js";

export const KINDS = ["research", "thesis"];
const API = "/api/v1/dashboards";
const ALERT_MS = 1000;

// `getKind()`: which dashboard to show. `all`: load both with one GET (the home page switches without a request).
// `projectOpen`: whether the Project data card (Thesis only) starts unfolded.
// Edit mode (task D3): `pencil` is the symbol button that toggles it; the host puts it in its bar. While editing,
// a strip (add widget, reset dashboard) and per-widget controls show; every change is one request whose answer
// (the whole dashboard) is drawn at once; a failure redraws the last good state (rollback) with a plain message.
export function dashboardBoard(getKind, { all = false, projectOpen = true } = {}) {
  const root = el("div", "dash-board");
  const stripHost = el("div", "dash-strip-host");
  const projectHost = el("div", "dash-project-host");
  const widgetsHost = el("div", "dash-widgets");
  root.append(stripHost, projectHost, widgetsHost);
  const data = {};
  const last = new Map();  // widget id -> the number shown, so a fresh value counts up from there
  const msgs = new Map();  // widget id -> {text, field, since}: the plain message of its last failed save
  let confirming = null;  // the manual widget whose delete confirmation is open (kept across redraws)
  let nextFocus = null;  // after a hide or delete: the fid to focus once the answer is drawn ("add": the Add button)
  let error = null;
  let drawn = null;
  let stripDrawn = null;
  let stripMsg = null;
  let stops = [];
  let seq = 0;
  let editing = false;
  let projectAsked = false;
  let dialog = null;
  let chain = Promise.resolve();
  let alive = true;
  const note = el("p", "dash-note");
  note.setAttribute("role", "status");

  const pencil = editToggle(() => {
    editing = !editing;
    pencil.set(editing);
    if (!editing && dialog) dialog.close();
    draw(true);
  });
  const project = projectCard({ open: projectOpen, onChange: () => { load(); if (editing) draw(true); } });

  // Does a thesis plan exist (its dates win over Project data)? The dashboard answer says so (`plan_exists`);
  // "unknown" until an answer came (the notes then name both sources).
  function planState() {
    const d = data[getKind()] || data.thesis;
    return d && typeof d.plan_exists === "boolean" ? (d.plan_exists ? "yes" : "no") : "unknown";
  }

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

  // One write at a time, in order. The answer is the whole dashboard; a load in flight is outdated by it.
  function queue(job) {
    chain = chain.then(job, job);
    return chain;
  }

  // `field`: the one setting the request changes (its message is shown beside it); `focusAfter`: a fid to focus
  // once the answer is drawn (the widget's own control is gone after a hide or delete).
  function write(request, w, field = null, focusAfter = null) {
    return queue(async () => {
      seq += 1;
      try {
        const d = await request();
        if (!alive) return false;
        data[d.kind] = d;
        if (w) msgs.delete(w.id); else stripMsg = null;
        error = null;
        if (focusAfter) nextFocus = focusAfter;
        draw(true);
        return true;
      } catch (e) {
        if (!alive) return false;
        if (w) msgs.set(w.id, { text: plain(e, pageLang()), field }); else stripMsg = plain(e, pageLang());
        draw(true);  // the last good state again: the inputs show the stored values
        return false;
      }
    });
  }

  function addFromDialog(body) {
    return queue(async () => {
      seq += 1;
      try {
        const d = await post(API + "/" + getKind() + "/widgets", body);
        if (!alive) return null;
        data[d.kind] = d;
        draw(true);
        return null;
      } catch (e) {
        return plain(e, pageLang());
      }
    });
  }

  function openAdd(opener) {
    const d = data[getKind()];
    if (!d || dialog) return;
    dialog = openCatalog({ dashboard: d, lang: pageLang(), opener,
      onAddKey: (key) => addFromDialog({ key }), onAddManual: (manual) => addFromDialog({ manual }) });
    dialog.addEventListener("close", () => { dialog = null; });
  }

  function context(kind, lang) {
    const base = API + "/" + kind + "/widgets/";
    return {
      lang,
      planState: planState(),
      projectFields: project.fields(),
      fieldLabel: (f) => fieldLabel(f, lang),
      save: (w, patch) => {
        const keys = Object.keys(patch);
        return write(() => put(base + w.id, patch), w, keys.length === 1 ? keys[0] : null,
          patch.visible === false ? neighbour(w) : null);
      },
      move: (w, delta) => write(() => post(base + w.id + "/move", { delta }), w),
      reset: (w) => write(() => post(base + w.id + "/reset"), w),
      remove: (w) => { confirming = null; return write(() => del(base + w.id), w, null, neighbour(w)); },
      fail: (w, text, field = null) => { msgs.set(w.id, { text, field }); draw(true); },
      messageFor: (w, field) => message(w, field),
      confirming,
      confirm: (id) => { confirming = id; },
    };
  }

  // The control to focus when `w` leaves the board: the next widget's first control, else the one before, else Add.
  function neighbour(w) {
    const cells = [...widgetsHost.querySelectorAll(".dash-cell")];
    const i = cells.findIndex((c) => c.dataset.id === String(w.id));
    const other = cells[i + 1] || cells[i - 1];
    return other ? other.dataset.id + ":earlier" : "add";
  }

  // A widget's failed-save message: beside its field (`field`) or for the whole widget (null), linked to it.
  let used = new Set();
  function message(w, field) {
    const m = msgs.get(w.id);
    if (!m || (m.field || null) !== (field || null) || used.has(w.id)) return null;
    used.add(w.id);
    const line = errorLine(m.text, "dash-msg");
    line.id = "dash-msg-" + w.id;
    // role="alert" while it is new (a redraw within the first second, such as the Project data arriving, keeps it);
    // after that a redraw shows it as plain text, so it is not announced again
    const now = performance.now();
    if (m.since === undefined) m.since = now;
    if (now - m.since < ALERT_MS) line.setAttribute("role", "alert"); else line.removeAttribute("role");
    return line;
  }

  // Pointer drag (edit mode): drop a widget on another one; the moves are the same one-step moves the buttons
  // make (the keyboard path), sent one after another.
  let dragged = null;
  function dragging(cell, card, w, shown, ctx) {
    card.draggable = true;
    card.addEventListener("dragstart", (ev) => {
      dragged = w.id;
      ev.dataTransfer.effectAllowed = "move";
      ev.dataTransfer.setData("text/plain", String(w.id));
    });
    card.addEventListener("dragend", () => { dragged = null; });
    cell.addEventListener("dragover", (ev) => { if (dragged !== null && dragged !== w.id) ev.preventDefault(); });
    cell.addEventListener("drop", (ev) => {
      ev.preventDefault();
      const from = shown.findIndex((x) => x.id === dragged), to = shown.findIndex((x) => x.id === w.id);
      const src = shown[from];
      dragged = null;
      if (from < 0 || to < 0 || from === to) return;
      const delta = to > from ? 1 : -1;
      for (let i = 0; i < Math.abs(to - from); i += 1) ctx.move(src, delta);
    });
  }

  function group(name, widgets, lang, shown, ctx) {
    const g = el("section", "dash-group");
    g.dataset.group = name;
    const grid = el("div", "dash-grid dash-grid-" + name);
    for (const w of widgets) {
      const made = w.display === "gauge" ? gauge(w, { lang, from: last.get(w.id) }) : readout(w, { lang });
      stops.push(made.stop);
      const cell = el("div", "dash-cell");
      cell.dataset.key = w.key;
      cell.dataset.id = String(w.id);
      cell.append(made.root);
      if (isManual(w)) cell.append(manualInline(w, ctx));
      if (editing) {
        cell.append(widgetControls(w, ctx));
        dragging(cell, made.root, w, shown, ctx);
      }
      if (msgs.has(w.id) && !used.has(w.id)) {  // no field of its own shown: the message goes under the widget
        const m = msgs.get(w.id);
        const line = message(w, m.field) || (() => { m.field = null; return message(w, null); })();
        if (line) cell.append(line);
      }
      grid.append(cell);
      if (isNum(w.value && w.value.value)) last.set(w.id, w.value.value);
    }
    g.append(el("h3", "dash-group-title", word(name, lang)), grid);
    return g;
  }

  function draw(force = false) {
    const kind = getKind();
    const lang = pageLang();
    const d = data[kind];
    if ((editing || kind === "thesis") && !projectAsked) {
      projectAsked = true;
      project.load().then(() => { if (alive && editing) draw(true); });
    }
    root.dataset.kind = kind;
    root.classList.toggle("editing", editing);
    const fields = project.fields();
    const key = [kind, lang, d ? JSON.stringify(d) : "", d ? "" : error ? "e" + error.message : "", editing,
      fields ? fields.map((f) => f.key + ":" + f.label).join(",") : "", JSON.stringify([...msgs].map(([id, m]) => [id, m.text, m.field])), confirming].join("|");
    if (force || key !== drawn) { drawn = key; build(d, lang, kind); }
    // the strip: only rebuilt when its words change (an open confirmation step survives other saves)
    const stripKey = editing && d ? lang + "|" + kind + "|" + (stripMsg || "") : "";
    if (stripKey !== stripDrawn) {
      stripDrawn = stripKey;
      stripHost.replaceChildren(...(stripKey ? [editStrip({ lang, message: stripMsg, onAdd: openAdd,
        onReset: () => write(() => post(API + "/" + kind + "/reset")) })] : []));
    }
    // the Project data card belongs to the Thesis dashboard
    if (kind === "thesis") {
      if (project.root.parentNode !== projectHost) projectHost.replaceChildren(project.root);
      project.update(lang, planState());
    } else if (projectHost.firstChild) {
      projectHost.replaceChildren();
    }
    // a failed refresh keeps the numbers already shown and says so; the next focus retries
    const failed = !!(d && error);
    if (failed && !note.isConnected) root.prepend(note);
    if (!failed) note.remove();
    note.textContent = word("refreshFailed", lang);
  }

  function build(d, lang, kind) {
    stops.forEach((s) => s());
    stops = [];
    const active = document.activeElement;
    const focused = widgetsHost.contains(active) ? active.dataset.fid : null;
    // drafts: text typed but not confirmed yet (Enter or blur) is kept as it is, never saved by the redraw
    const drafts = new Map();
    for (const i of widgetsHost.querySelectorAll("input[data-fid]")) {
      if (i.dataset.sent !== undefined && i.value !== i.dataset.sent) {
        drafts.set(i.dataset.fid, { value: i.value, start: i.selectionStart, end: i.selectionEnd });
      }
    }
    if (!d) {
      widgetsHost.replaceChildren(...(error ? [errorLine(word("loadFailed", lang) + ": " + plain(error, lang), "dash-error")] : []));
      return;
    }
    const shown = (d.widgets || []).filter((w) => w.visible);
    const gauges = shown.filter((w) => w.display === "gauge");
    const reads = shown.filter((w) => w.display !== "gauge");
    const ctx = context(kind, lang);
    const parts = [];
    if (gauges.length) parts.push(group("gauges", gauges, lang, shown, ctx));
    if (reads.length) parts.push(group("readouts", reads, lang, shown, ctx));
    if (!parts.length) parts.push(el("p", "dash-empty", word("empty", lang)));
    quietly(() => widgetsHost.replaceChildren(...parts));
    used = new Set();
    const find = (fid) => widgetsHost.querySelector(`[data-fid="${CSS.escape(fid)}"]`);
    for (const [fid, draft] of drafts) {
      const input = find(fid);
      if (input) input.value = draft.value;
    }
    const target = nextFocus === "add" ? stripHost.querySelector(".dash-add") : find(nextFocus || focused || "");
    nextFocus = null;
    if (target) {
      target.focus();
      const draft = drafts.get(target.dataset.fid);
      if (draft && draft.start !== null) target.setSelectionRange(draft.start, draft.end);
    }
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
    pencil: pencil.root,
    load,
    draw,
    destroy() {
      alive = false;
      seq += 1;
      if (dialog) dialog.close();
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
  const head = el("div", "dash-page-head");
  head.append(heading, board.pencil);
  const cab = el("div", "panel-cab dash-cab");
  cab.append(head, board.root);
  page.append(tools, cab);
  app.replaceChildren(page);
  return () => {
    board.destroy();
    langWatch.disconnect();
    hideTip();
    document.body.classList.remove("on-panel");
  };
}
