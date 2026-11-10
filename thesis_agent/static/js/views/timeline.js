// The timeline page #/timeline (spec section 15). Words are allowed here (a data-heavy page, like the tasks page
// and the dashboards); the rest follows the panel: black base, white faces, ONE accent (progress, today, reached
// milestones, focus), phases told apart by letter plates and fill patterns, tokens only, textContent only.
//
// Header (subtitle, stand date, title), the plan's own DE/EN switch (independent of the interface language;
// remembered in memory while the app runs, never stored), legend, Gantt chart, the three tables. The plan is loaded
// on mount and again whenever the window gets the focus; a redraw happens only when the plan, the language or today
// changed, and a focused bar keeps its focus.
//
// Edit mode (PL4; the pencil): drag and keyboard on the chart (gantt-edit.js), the side editor (plan-editor.js),
// add phase / milestone, plan settings, undo. Saving: one request at a time, in order; each answer is the whole
// plan. A moved bar or milestone shows as a "wish" over the stored plan until its answer comes, so a slow earlier
// answer never overwrites a newer edit; a failure drops the wish (the stored value shows again) and says why in one
// plain sentence. Keyboard steps are coalesced: only the last position is saved. A load never runs while a save is
// queued or running, and one in flight is outdated by a save.
import { del, get, post, put } from "../api.js";
import { el } from "../components/el.js";
import { errorLine } from "../components/panel/sym.js";
import { icon } from "../components/panel/icons.js";
import { attachTip, hideTip, retitleTips } from "../components/panel/tooltip.js";
import { CONTROL_WORDS, pageLang } from "../components/panel/words.js";
import { legendButton } from "../components/panel/legend.js";
import { panelNav } from "../components/panel/nav.js";
import { plain } from "../components/panel/edit-bar.js";
import { ganttChart, ganttLegend } from "../components/panel/gantt.js";
import { ganttTip } from "../components/panel/gantt-tip.js";
import { planTables } from "../components/panel/plan-tables.js";
import { ddmmyyyy, localToday, planTasks, textOf, tlw } from "../components/panel/plan-calc.js";
import { ganttEdit } from "../components/panel/gantt-edit.js";
import { ew, planEditor } from "../components/panel/plan-editor.js";
import { toggleTheme } from "../theme.js";
import { exportButton } from "../components/panel/export-dialog.js";

const PLAN = "/api/v1/plan";
const LANGS = [["de", "Deutsch", "langDe"], ["en", "English", "langEn"]];

const KEY_WAIT = 450;  // ms of quiet after the last arrow key before the bar's new period is saved

let remembered = null;  // the plan language chosen on this page (memory only)

export function timelineView() {
  const app = document.getElementById("app");
  document.body.classList.add("on-panel");
  let lang = remembered || pageLang();
  let plan = null;
  let failed = null;
  let drawn = null;
  let seq = 0;
  let alive = true;
  // edit mode (PL4)
  let editing = false;
  const taskWish = new Map();  // code -> { start, end, token }: a moved bar whose answer has not come yet
  const msWish = new Map();    // code -> { patch, token }: a moved / reached milestone
  const timers = new Map();    // "t:code" / "m:code" -> a waiting (coalesced) keyboard save
  let token = 0;
  let busy = 0;                // saves queued or running
  let loadAfter = false;       // a load was asked for while busy
  let chain = Promise.resolve();

  // ---- tools: page symbols (home first), theme, legend ----
  const theme = el("button", "panel-btn panel-theme");
  theme.type = "button";
  theme.append(icon("theme"));
  attachTip(theme, CONTROL_WORDS.theme);
  theme.addEventListener("click", () => toggleTheme());
  const end = el("div", "panel-tools-end");
  end.append(exportButton(() => lang), theme, legendButton());
  const tools = el("div", "panel-tools");
  tools.append(panelNav({ home: true }), end);

  // ---- the plan's language switch ----
  const langGroup = el("div", "tl-lang");
  langGroup.setAttribute("role", "group");
  const globe = icon("globe");
  globe.classList.add("panel-icon-sm");
  langGroup.append(globe);
  const langBtns = LANGS.map(([code, word]) => {
    const b = el("button", "tl-lang-btn", word);
    b.type = "button";
    b.lang = code;
    b.dataset.lang = code;
    b.addEventListener("click", () => {
      if (lang === code) return;
      lang = code;
      remembered = code;
      draw();
    });
    langGroup.append(b);
    return b;
  });
  // ---- edit mode: the pencil (with its word: this page has words) and the tools shown while editing ----
  const editBtn = el("button", "dash-btn tl-edit-toggle");
  editBtn.type = "button";
  editBtn.dataset.fid = "edit";
  editBtn.setAttribute("aria-pressed", "false");
  const editWord = el("span", "tl-edit-word");
  editBtn.append(icon("edit"), editWord);
  const tool = (cls) => {
    const b = el("button", "dash-btn " + cls);
    b.type = "button";
    b.dataset.fid = cls;
    return b;
  };
  const undoBtn = tool("tl-undo");
  const addPhaseBtn = tool("tl-add-phase");
  const addMsBtn = tool("tl-add-ms");
  const settingsBtn = tool("tl-settings");
  addPhaseBtn.append(icon("plus"), el("span"));
  addMsBtn.append(icon("plus"), el("span"));
  const editTools = el("div", "tl-edit-tools");
  editTools.hidden = true;
  editTools.append(undoBtn, addPhaseBtn, addMsBtn, settingsBtn);
  const editBar = el("div", "tl-edit-bar");
  editBar.append(editBtn, editTools);
  const editStatus = el("p", "tl-edit-status");
  editStatus.setAttribute("role", "status");
  const editMsg = el("div", "tl-edit-msg");
  const top = el("div", "tl-top");
  top.append(editBar, langGroup);

  // ---- the cabinet ----
  const eyebrow = el("p", "tl-eyebrow");
  const title = el("h2", "tl-title");
  title.id = "tl-title";
  title.tabIndex = -1;  // the last place the focus can go back to (never <body>)
  const header = el("header", "tl-header");
  header.append(eyebrow, title);
  const msgHost = el("div", "tl-msg");
  const content = el("div", "tl-content");
  const cab = el("div", "panel-cab tl-cab");
  cab.append(top, header, msgHost, editMsg, editStatus, content);
  const page = el("section", "tl-page");
  page.setAttribute("aria-labelledby", title.id);
  page.append(tools, cab);
  app.replaceChildren(page);
  const tip = ganttTip(cab);

  // ---- edit mode: what is shown is the stored plan with the pending wishes on top ----
  function shown() {
    if (!plan || (!taskWish.size && !msWish.size)) return plan;
    return {
      ...plan,
      tasks: plan.tasks.map((t) => (taskWish.has(t.code) ? { ...t, start: taskWish.get(t.code).start, end: taskWish.get(t.code).end } : t)),
      milestones: plan.milestones.map((m) => (msWish.has(m.code) ? { ...m, ...msWish.get(m.code).patch } : m)),
    };
  }

  function sayEdit(text) { editMsg.replaceChildren(errorLine(text, "tasks-msg-line tl-msg-line")); }
  function unsayEdit() { editMsg.replaceChildren(); }
  function announce(text) { editStatus.textContent = text; }

  // one request at a time, in order
  function queue(job) {
    busy += 1;
    const run = async () => {
      try { return await job(); } finally {
        busy -= 1;
        if (busy === 0 && loadAfter && alive) { loadAfter = false; load(); }
      }
    };
    chain = chain.then(run, run);
    return chain;
  }

  // `request()` -> the whole plan. Resolves { ok, plan } or { ok: false, error, message }; never throws.
  function write(request) {
    return queue(async () => {
      seq += 1;  // a load in flight is outdated by this answer
      try {
        const p = await request();
        seq += 1;  // and again now: a load that started meanwhile answers with older data
        if (alive) { plan = p; failed = null; }
        return { ok: true, plan: p };
      } catch (e) {
        loadAfter = true;  // a refused change of two steps (a swap) may have saved its first step: reload
        return { ok: false, error: e, message: plain(e, lang) };
      }
    });
  }

  const taskPath = (code) => PLAN + "/tasks/" + encodeURIComponent(code);
  const msPath = (code) => PLAN + "/milestones/" + encodeURIComponent(code);

  // the side editor's saves (one key per request; a swap is two PUTs in one queued step)
  async function save(method, path, body) {
    const res = await write(async () => {
      if (method === "SWAP") {
        let p = null;
        for (const [one, patch] of body) p = await put(one, patch);
        return p;
      }
      if (method === "PUT") return put(path, body);
      if (method === "POST") return post(path, body);
      return del(path);
    });
    if (res.ok) unsayEdit();
    draw();
    return res;
  }

  // A waiting keyboard save runs `KEY_WAIT` ms after the last key; a drag or click saves at once.
  function schedule(key, debounce, fn) {
    clearTimeout(timers.get(key));
    timers.delete(key);
    if (!debounce) { fn(); return; }
    timers.set(key, setTimeout(() => { timers.delete(key); fn(); }, KEY_WAIT));
  }
  function flushAll() {
    for (const [key, id] of [...timers]) {
      clearTimeout(id);
      timers.delete(key);
      if (key.startsWith("t:")) flushTask(key.slice(2));
      else flushMs(key.slice(2));
    }
  }

  // Saves the LATEST wish of a bar when its turn comes (so a run of keys is one request); a newer wish made while
  // the request runs stays and is saved by its own turn; a failure drops only the wish it sent.
  function flushOne(map, code, pathOf, bodyOf, same) {
    queue(async () => {
      const w = map.get(code);
      if (!w || !alive) return;
      const mine = w.token;
      if (same(w)) { map.delete(code); draw(); return; }
      seq += 1;
      try {
        const p = await put(pathOf(code), bodyOf(w));
        seq += 1;
        if (!alive) return;
        plan = p;
        if (map.get(code) && map.get(code).token === mine) map.delete(code);
        unsayEdit();
      } catch (e) {
        if (!alive) return;
        if (map.get(code) && map.get(code).token === mine) map.delete(code);
        sayEdit(ew("notSaved", lang, { r: plain(e, lang) }));
        loadAfter = true;
      }
      draw();
    });
  }
  const storedTask = (code) => (plan ? plan.tasks.find((t) => t.code === code) : null);
  const storedMs = (code) => (plan ? plan.milestones.find((m) => m.code === code) : null);
  const flushTask = (code) => flushOne(taskWish, code, taskPath, (w) => ({ start: w.start, end: w.end }), (w) => {
    const t = storedTask(code);
    return Boolean(t) && t.start === w.start && t.end === w.end;
  });
  const flushMs = (code) => flushOne(msWish, code, msPath, (w) => ({ ...w.patch }), (w) => {
    const m = storedMs(code);
    return Boolean(m) && Object.entries(w.patch).every(([k, v]) => m[k] === v);
  });

  function changeTask(code, period, { debounce }) {
    taskWish.set(code, { start: period.start, end: period.end, token: ++token });
    draw();
    schedule("t:" + code, debounce, () => flushTask(code));
  }
  function changeMs(code, patch, { debounce }) {
    const before = msWish.get(code);
    msWish.set(code, { patch: { ...(before ? before.patch : {}), ...patch }, token: ++token });
    draw();
    schedule("m:" + code, debounce, () => flushMs(code));
  }

  const sel = (cls, code) => cab.querySelector(`${cls}[data-code="${CSS.escape(code)}"]`);
  function refocus(target) {
    let node = null;
    if (typeof target === "string") node = cab.querySelector(target);
    else if (target && target.deletedTask) {
      node = (target.neighbour && sel(".tl-bar", target.neighbour))
        || cab.querySelector(`.tl-phase-edit[data-phase="${CSS.escape(target.phase || "")}"]`);
    } else if (target && target.deletedPhase) node = cab.querySelector(".tl-phase-edit") || addPhaseBtn;
    else if (target && target.deletedMilestone) node = cab.querySelector(".tl-ms") || addMsBtn;
    else if (target && target.addedPhase) node = cab.querySelector(`.tl-phase-edit[data-phase="${CSS.escape(target.addedPhase)}"]`);
    else if (target && target.addedMilestone) node = sel(".tl-ms", target.addedMilestone);
    if (!node || !node.isConnected || node.hidden) node = editing ? editBtn : title;
    node.focus();
  }

  const editor = planEditor({ host: page, save, plan: () => shown(), lang: () => lang, onClosed: (t) => refocus(t) });
  const edit = ganttEdit({
    root: cab, plan: () => shown(), lang: () => lang, announce, hideTip: () => tip.hide(),
    onTask: changeTask, onMilestone: changeMs,
    onDragEnd: () => draw(),
    onOpen(kind, code) {
      flushAll();
      if (kind === "task") editor.openTask(code, () => `.tl-bar[data-code="${CSS.escape(code)}"]`);
      else if (kind === "milestone") editor.openMilestone(code, () => `.tl-ms[data-code="${CSS.escape(code)}"]`);
      else editor.openPhase(code, () => `.tl-phase-edit[data-phase="${CSS.escape(code)}"]`);
    },
  });

  editBtn.addEventListener("click", () => {
    editing = !editing;
    edit.set(editing);
    editTools.hidden = !editing;
    editBtn.setAttribute("aria-pressed", String(editing));
    if (!editing) announce("");
    draw();
  });
  undoBtn.addEventListener("click", async () => {
    flushAll();
    const res = await write(() => post(PLAN + "/undo"));
    if (!alive) return;
    if (res.ok) { unsayEdit(); announce(ew("undone", lang)); }
    else if (res.error && res.error.status === 409) { unsayEdit(); announce(ew("nothingToUndo", lang)); }
    else sayEdit(ew("notSaved", lang, { r: res.message }));
    draw();
  });
  addPhaseBtn.addEventListener("click", () => { flushAll(); editor.newPhase(() => ".tl-add-phase"); });
  addMsBtn.addEventListener("click", () => { flushAll(); editor.newMilestone(() => ".tl-add-ms"); });
  settingsBtn.addEventListener("click", () => { flushAll(); editor.openSettings(() => ".tl-settings"); });

  function labelEdit() {
    editWord.textContent = ew("edit", lang);
    editBtn.setAttribute("aria-label", ew("editMode", lang));
    editBtn.title = ew("editMode", lang);
    undoBtn.textContent = ew("undo", lang);
    undoBtn.setAttribute("aria-label", ew("undoName", lang));
    addPhaseBtn.lastChild.textContent = ew("addPhase", lang);
    addMsBtn.lastChild.textContent = ew("addMilestone", lang);
    settingsBtn.textContent = ew("settings", lang);
  }

  function labelSwitch() {
    const ui = pageLang();
    langGroup.setAttribute("aria-label", tlw("planLang", ui));
    for (const b of langBtns) {
      b.setAttribute("aria-pressed", String(b.dataset.lang === lang));
      b.title = tlw(LANGS.find((x) => x[0] === b.dataset.lang)[2], ui);
    }
  }

  function draw(force = false) {
    if (edit.dragging()) return;  // never under a drag: it draws again when the drag ends
    const today = localToday();
    const plan = shown();  // the stored plan with the pending edits on top
    const key = JSON.stringify([lang, today, plan, failed ? String(failed.message) : null, editing]);
    if (!force && key === drawn) return;
    drawn = key;
    cab.lang = lang;
    labelSwitch();
    labelEdit();
    // keep the focus on the same bar, milestone or edit control across the redraw
    const active = document.activeElement;
    const inChart = active && content.contains(active) && active.dataset;
    const keep = !inChart ? null
      : active.dataset.fid ? `[data-fid="${CSS.escape(active.dataset.fid)}"]`
        : active.dataset.code ? (active.classList.contains("tl-ms") ? ".tl-ms" : ".tl-bar") + `[data-code="${CSS.escape(active.dataset.code)}"]` : null;
    msgHost.replaceChildren(...(failed ? [errorLine(tlw("loadFailed", lang) + ": " + plain(failed, lang), "tasks-msg-line tl-msg-line")] : []));
    if (!plan) {
      title.textContent = tlw("page", lang);
      eyebrow.textContent = "";
      content.replaceChildren();
      return;
    }
    const st = plan.settings;
    title.textContent = textOf(st, "title", lang) || tlw("page", lang);
    const sub = textOf(st, "subtitle", lang);
    const stand = st.stand ? tlw("stand", lang) + " " + ddmmyyyy(st.stand) : "";
    eyebrow.textContent = [sub, stand].filter(Boolean).join(" · ");
    const gh = el("h3", "tl-h", tlw("gantt", lang));
    gh.id = "tl-h-gantt";
    const gantt = el("section", "tl-section tl-gantt");
    gantt.setAttribute("aria-labelledby", gh.id);
    gantt.append(gh, ganttLegend(plan, lang), ganttChart(plan, { lang, today }), el("p", "tl-note", tlw("note", lang)));
    if (!planTasks(plan).length) gantt.append(el("p", "tl-empty", tlw("empty", lang)));
    content.replaceChildren(gantt, ...planTables(plan, lang));
    edit.decorate(gantt);
    tip.rebind();
    if (keep) {
      const again = cab.querySelector(keep);
      if (again) again.focus({ preventScroll: true });
    }
  }

  async function load() {
    if (busy > 0) { loadAfter = true; return; }
    const mine = ++seq;
    try {
      const p = await get(PLAN);
      if (mine !== seq || !alive) return;
      plan = p;
      failed = null;
    } catch (e) {
      if (mine !== seq || !alive) return;
      failed = e;
    }
    draw();
    page.dataset.ready = "1";
  }

  const onFocus = () => load();
  window.addEventListener("focus", onFocus);
  // the interface language changes the tooltips of the symbols and the switch's names, not the plan
  const langWatch = new MutationObserver(() => { retitleTips(); labelSwitch(); });
  langWatch.observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });

  draw(true);
  load();

  return () => {
    flushAll();  // a waiting keyboard move is a confirmed change: it is still saved
    alive = false;
    seq += 1;
    edit.destroy();
    editor.destroy();
    window.removeEventListener("focus", onFocus);
    langWatch.disconnect();
    tip.destroy();
    hideTip();
    document.body.classList.remove("on-panel");
  };
}
