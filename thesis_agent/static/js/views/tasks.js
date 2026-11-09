// The task management page #/tasks (spec section 15). Words are allowed here (a data-heavy page, the same
// exception as the dashboards); the rest follows the panel: black base, white faces, ONE accent (progress and
// focus), tokens only, overdue drawn as a shape. One list of the plan's work packages plus the owner's free tasks
// (read a paper, search a topic, note), KPI cards from GET /api/v1/plan/stats, a "this week and overdue" strip,
// filters, an add form for free tasks, mark done, delete (free tasks only), and undo of the last change.
//
// Saving: every change is ONE request (progress: POST /plan/tasks/{code}/progress; notes: PUT /plan/tasks/{code};
// add, delete, undo); requests go one at a time, in order, and each answer is the whole plan. Until its answer
// comes, a change shows as a "wish" over the stored value, so a slow earlier answer never overwrites a newer
// edit; a failure drops the wish (the stored value shows again) and says why in one plain sentence. A load that
// was in flight when a change started is outdated by it. Typing that was not confirmed (Enter or leaving the
// field) is kept across every redraw and never saved by one. After a redraw the focus goes back to the same
// control (data-fid), else to its row's number field, else to the page heading: never to <body>.
// "Today" (this week, overdue) is the browser's own date (tests fix the browser clock).
import { del, get, post, put } from "../api.js";
import { el } from "../components/el.js";
import { errorLine } from "../components/panel/sym.js";
import { icon } from "../components/panel/icons.js";
import { attachTip, hideTip, retitleTips } from "../components/panel/tooltip.js";
import { CONTROL_WORDS, pageLang } from "../components/panel/words.js";
import { legendButton } from "../components/panel/legend.js";
import { panelNav } from "../components/panel/nav.js";
import { fmt, isNum } from "../components/panel/widget.js";
import { plain } from "../components/panel/edit-bar.js";
import { quietly } from "../components/panel/widget-editor.js";
import { FREE_KINDS, focusTasks, inWeek, isOverdue, overdueMark, statusOf, taskName, taskRow, todayIso, tsays, tw,
  weekOf } from "../components/panel/task-row.js";
import { toggleTheme } from "../theme.js";

const PLAN = "/api/v1/plan";
const PAPERS = "/api/v1/papers";
const KPIS = [["schedule_performance", "%"], ["progress", "%"], ["planned_progress", "%"], ["milestones", ""],
  ["tasks_done", "%"], ["time_used", "%"]];
const STATUSES = ["todo", "doing", "done"];
const KINDS = ["plan", ...FREE_KINDS];
const COLUMNS = ["colCode", "colName", "colPhase", "colStart", "colEnd", "colStatus", "colProgress", "colNotes", "colActions"];
const TITLE_MAX = 200;

const taskPath = (code) => PLAN + "/tasks/" + encodeURIComponent(code);

export function tasksView() {
  const app = document.getElementById("app");
  document.body.classList.add("on-panel");
  let lang = pageLang();
  let plan = null;
  let stats = null;
  let loadError = null;
  let statsError = null;
  const papers = new Map();  // paper id -> file name
  let paperList = [];
  let seq = 0;
  let statSeq = 0;
  let token = 0;
  let alive = true;
  let chain = Promise.resolve();
  const progWish = new Map();  // code -> { value, token }: a progress change whose answer has not come yet
  const notesWish = new Map();
  let confirming = null;  // the free task whose delete confirmation is open (kept across redraws)
  let nextFocus = null;
  let adding = false;
  const filters = { phase: "", status: "", kind: "", week: false, overdue: false };

  // ---- tools: page symbols (home first), theme, legend ----
  const theme = el("button", "panel-btn panel-theme");
  theme.type = "button";
  theme.append(icon("theme"));
  attachTip(theme, CONTROL_WORDS.theme);
  theme.addEventListener("click", () => toggleTheme());
  const end = el("div", "panel-tools-end");
  end.append(theme, legendButton());
  const tools = el("div", "panel-tools");
  tools.append(panelNav({ home: true }), end);

  // ---- the cabinet ----
  const title = el("h2", "tasks-title");
  title.id = "tasks-title";
  title.tabIndex = -1;  // the last resort for the focus (never <body>)
  const undoBtn = el("button", "dash-btn tasks-undo");
  undoBtn.type = "button";
  undoBtn.dataset.fid = "undo";
  undoBtn.disabled = true;
  undoBtn.addEventListener("click", () => {
    write(() => post(PLAN + "/undo"), { focus: "undo", fail: "notUndone" });
  });
  const head = el("div", "tasks-head");
  head.append(title, undoBtn);
  const msgHost = el("div", "tasks-msg");
  const kpiHost = el("section", "tasks-kpis");
  const focusHost = el("section", "tasks-focus");
  const addForm = buildForm();
  const filterHost = el("div", "tasks-filters");
  filterHost.setAttribute("role", "group");
  const table = el("table", "tasks-table");
  const thead = el("thead");
  const tbody = el("tbody");
  table.append(thead, tbody);
  const scroll = el("div", "tasks-scroll");
  scroll.append(table);
  const emptyLine = el("p", "tasks-empty");
  emptyLine.hidden = true;
  const cab = el("div", "panel-cab tasks-cab");
  cab.append(head, msgHost, kpiHost, focusHost, addForm.root, filterHost, scroll, emptyLine);
  const page = el("section", "tasks-page");
  page.setAttribute("aria-labelledby", title.id);
  page.append(tools, cab);
  app.replaceChildren(page);

  // ---- messages: one plain sentence with a cross symbol, dashed outline (panel.css), role="alert" ----
  function say(text) { msgHost.replaceChildren(errorLine(text, "tasks-msg-line")); }
  function unsay() { msgHost.replaceChildren(); }

  // ---- what is shown: the stored plan with the pending wishes on top ----
  function shownTasks() {
    if (!plan) return [];
    return plan.tasks.map((t) => {
      const p = progWish.has(t.code) ? progWish.get(t.code).value : t.progress;
      const n = notesWish.has(t.code) ? notesWish.get(t.code).value : t.notes;
      return { ...t, progress: p, status: statusOf(p), notes: n };
    });
  }

  // ---- loading ----
  // A load never runs while a save is queued or running (its answer could be older than the save's): it is
  // deferred until the queue is empty. A load already in flight is outdated when a save starts and again when
  // the save's answer arrives.
  async function load() {
    if (busy > 0) { loadAfter = true; return; }
    const mine = ++seq;
    try {
      const p = await get(PLAN);
      if (mine !== seq || !alive) return;
      plan = p;
      if (loadError) unsay();
      loadError = null;
    } catch (e) {
      if (mine !== seq || !alive) return;
      loadError = e;
      say(tw("loadFailed", lang) + ": " + plain(e, lang));
    }
    drawAll();
    page.dataset.ready = "1";
  }

  async function loadStats() {
    const mine = ++statSeq;
    try {
      const s = await get(PLAN + "/stats");
      if (mine !== statSeq || !alive) return;
      stats = s;
      statsError = null;
    } catch (e) {
      if (mine !== statSeq || !alive) return;
      statsError = e;
    }
    drawKpis();
  }

  async function loadPapers() {
    try {
      const list = await get(PAPERS);
      if (!alive) return;
      paperList = (Array.isArray(list) ? list : []).slice().sort((a, b) => a.id - b.id);  // by number
      papers.clear();
      for (const p of paperList) papers.set(p.id, p.filename);
      addForm.papers();
      drawRows();
    } catch (e) {
      if (alive) addForm.note(tw("papersFailed", lang) + ": " + plain(e, lang), false);
    }
  }

  // ---- saving: one request at a time, in order; the answer is the whole plan ----
  let busy = 0;  // saves queued or running
  let loadAfter = false;  // a load was asked for while busy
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

  // `wishes`: [[map, code, value]] shown until the answer comes; `focus`: the control to focus afterwards.
  function write(request, { wishes = [], focus = null, fail = "notSaved" } = {}) {
    const mine = ++token;
    for (const [map, code, value] of wishes) map.set(code, { value, token: mine });
    return queue(async () => {
      seq += 1;  // a load in flight is outdated by this answer
      let ok = false;
      try {
        const p = await request();
        seq += 1;  // and again now: a load that started meanwhile answers with older data
        if (!alive) return false;
        plan = p;
        ok = true;
        unsay();
      } catch (e) {
        if (!alive) return false;
        say(tsays(fail, pageLang(), { r: plain(e, pageLang()) }));
      }
      for (const [map, code] of wishes) if (map.get(code) && map.get(code).token === mine) map.delete(code);
      if (focus) nextFocus = focus;
      drawRows();
      if (ok) loadStats();
      return ok;
    });
  }

  const saveProgress = (code, n, focus = null) =>
    write(() => post(taskPath(code) + "/progress", { progress: n }), { wishes: [[progWish, code, n]], focus });
  const saveNotes = (code, text) =>
    write(() => put(taskPath(code), { notes: text }), { wishes: [[notesWish, code, text]] });

  function removeTask(t) {
    confirming = null;
    const codes = [...tbody.querySelectorAll("tr.tasks-row")].map((r) => r.dataset.code);
    const i = codes.indexOf(t.code);
    const other = codes[i + 1] || codes[i - 1];
    write(() => del(taskPath(t.code)), { focus: other ? other + ":num" : "add:title" });
  }

  // ---- focus ----
  const find = (fid) => (fid ? page.querySelector(`[data-fid="${CSS.escape(fid)}"]`) : null);
  function focusFid(fid) {
    const target = find(fid);
    if (!target || target.disabled || target.hidden) return false;
    target.focus();
    return document.activeElement === target;
  }
  function settleFocus(target, hadFocus) {
    if (target && focusFid(target)) return;
    if (target && focusFid(target.split(":")[0] + ":num")) return;
    const now = document.activeElement;  // a control that was just disabled may still hold the focus for a moment
    if ((hadFocus || target) && (!page.contains(now) || now.disabled)) title.focus();
  }

  // ---- drawing ----
  function drawKpis() {
    const cards = KPIS.map(([key, unit]) => {
      const card = el("div", "tasks-kpi");
      card.dataset.kpi = key;
      const value = el("div", "tasks-kpi-value");
      let text = "–";
      let number = false;
      if (stats && key === "milestones") {
        text = stats.milestones_met + " / " + stats.milestones_total;
      } else if (stats) {
        number = isNum(stats[key]);
        text = fmt(stats[key], lang);
      }
      value.append(el("span", "tasks-kpi-num", text));
      if (unit && number) value.append(el("small", "tasks-kpi-unit", unit));
      card.append(value, el("div", "tasks-kpi-label", tw(key, lang)));
      return card;
    });
    kpiHost.setAttribute("aria-label", tw("kpis", lang));
    const parts = [...cards];
    if (statsError) parts.push(errorLine(tw("statsFailed", lang) + ": " + plain(statsError, lang), "tasks-msg-line tasks-kpi-msg"));
    kpiHost.replaceChildren(...parts);
  }

  function drawFocus(tasks, today) {
    const list = focusTasks(tasks, today);
    const h = el("h3", "tasks-sub", tw("focus", lang));
    h.id = "tasks-focus-title";
    focusHost.setAttribute("aria-labelledby", h.id);
    const parts = [h];
    if (!list.length) parts.push(el("p", "tasks-focus-empty", tw("focusEmpty", lang)));
    else {
      const ul = el("ul", "tasks-focus-list");
      for (const t of list) {
        const li = el("li", "tasks-focus-item");
        li.dataset.code = t.code;
        const b = el("button", "tasks-focus-go");
        b.type = "button";
        b.dataset.fid = "focus:" + t.code;
        if (isOverdue(t, today)) b.append(overdueMark(lang));
        b.append(el("span", "tasks-focus-code", t.code), el("span", "tasks-focus-name", taskName(t, lang)));
        b.title = tsays("focusGo", lang, { t: t.code });
        b.addEventListener("click", () => goTo(t.code));
        li.append(b);
        ul.append(li);
      }
      parts.push(ul);
    }
    focusHost.replaceChildren(...parts);
  }

  // From the strip to the row: the filters are cleared when they hide it.
  function goTo(code) {
    if (!tbody.querySelector(`tr[data-code="${CSS.escape(code)}"]`)) {
      Object.assign(filters, { phase: "", status: "", kind: "", week: false, overdue: false });
      drawFilters(true);
      drawRows();
    }
    const target = find(code + ":num");
    if (target) { target.focus(); target.scrollIntoView({ block: "center" }); }
  }

  let headDrawn = null;
  function drawHead() {
    if (headDrawn === lang) return;
    headDrawn = lang;
    title.textContent = tw("title", lang);
    undoBtn.replaceChildren(icon("auto"), el("span", null, tw("undo", lang)));
    const tr = el("tr");
    for (const key of COLUMNS) {
      const th = el("th", null, tw(key, lang));
      th.scope = "col";
      tr.append(th);
    }
    thead.replaceChildren(tr);
    emptyLine.textContent = tw("empty", lang);
    filterHost.setAttribute("aria-label", tw("filters", lang));
  }

  let filtersDrawn = null;
  function drawFilters(force = false) {
    const phases = plan ? plan.phases : [];
    const key = lang + "|" + JSON.stringify(phases);
    if (!force && key === filtersDrawn) return;
    filtersDrawn = key;
    const focused = filterHost.contains(document.activeElement) ? document.activeElement.dataset.fid : null;
    const select = (cls, fid, label, options, value, onChange) => {
      const s = el("select", "dash-input tasks-filter " + cls);
      s.dataset.fid = fid;
      s.setAttribute("aria-label", label);
      for (const [v, text] of options) {
        const o = el("option", null, text);
        o.value = v;
        s.append(o);
      }
      s.value = value;
      s.addEventListener("change", () => { onChange(s.value); drawRows(); });
      return s;
    };
    const toggle = (cls, fid, word, prop) => {
      const b = el("button", "dash-btn tasks-filter " + cls, tw(word, lang));
      b.type = "button";
      b.dataset.fid = fid;
      b.setAttribute("aria-pressed", String(filters[prop]));
      b.addEventListener("click", () => {
        filters[prop] = !filters[prop];
        b.setAttribute("aria-pressed", String(filters[prop]));
        drawRows();
      });
      return b;
    };
    const phaseName = (p) => (lang === "de" ? p.name_de || p.name_en : p.name_en || p.name_de);
    filterHost.replaceChildren(
      select("tasks-f-phase", "f:phase", tw("colPhase", lang),
        [["", tw("anyPhase", lang)], ...phases.map((p) => [p.code, p.code + " · " + phaseName(p)])],
        filters.phase, (v) => { filters.phase = v; }),
      select("tasks-f-status", "f:status", tw("colStatus", lang),
        [["", tw("anyStatus", lang)], ...STATUSES.map((s) => [s, tw(s, lang)])], filters.status, (v) => { filters.status = v; }),
      select("tasks-f-kind", "f:kind", tw("kind", lang),
        [["", tw("anyKind", lang)], ...KINDS.map((k) => [k, tw(k, lang)])], filters.kind, (v) => { filters.kind = v; }),
      toggle("tasks-f-week", "f:week", "thisWeek", "week"),
      toggle("tasks-f-overdue", "f:overdue", "overdue", "overdue"));
    if (focused) focusFid(focused);
  }

  function passes(t, today, mon, sun) {
    if (filters.phase && t.phase !== filters.phase) return false;
    if (filters.status && t.status !== filters.status) return false;
    if (filters.kind && t.kind !== filters.kind) return false;
    if (filters.week && !inWeek(t, mon, sun)) return false;
    if (filters.overdue && !isOverdue(t, today)) return false;
    return true;
  }

  function drawRows() {
    const active = document.activeElement;
    const hadFocus = page.contains(active) && active !== title;
    const focused = hadFocus && active.dataset ? active.dataset.fid || null : null;
    // drafts: text typed but not confirmed yet is kept as it is, never saved by the redraw
    const drafts = new Map();
    for (const i of tbody.querySelectorAll("input[data-fid]")) {
      if (i.dataset.sent !== undefined && i.value !== i.dataset.sent) {
        drafts.set(i.dataset.fid, { value: i.value, start: i.type === "text" ? i.selectionStart : null,
          end: i.type === "text" ? i.selectionEnd : null });
      }
    }
    const today = todayIso();
    const [mon, sun] = weekOf(today);
    const tasks = shownTasks();
    undoBtn.disabled = !plan || !plan.undo_count;
    const ctx = {
      lang, today, phases: plan ? plan.phases : [], papers, confirming,
      onProgress: (t, n) => saveProgress(t.code, n),
      onInvalid: () => say(tw("progressRange", pageLang())),
      onNotes: (t, text) => saveNotes(t.code, text),
      onDone: (t) => saveProgress(t.code, 100, t.code + ":done"),
      onDelete: (t) => removeTask(t),
      onConfirm: (code) => { confirming = code; },
    };
    const rows = tasks.filter((t) => passes(t, today, mon, sun)).map((t) => taskRow(t, t, ctx));
    quietly(() => {
      drawFocus(tasks, today);
      tbody.replaceChildren(...rows);
    });
    for (const r of rows) if (r.reopen) r.reopen();
    emptyLine.hidden = !plan || rows.length > 0;
    for (const [fid, draft] of drafts) {
      const input = find(fid);
      if (input) input.value = draft.value;
    }
    const target = nextFocus || focused;
    nextFocus = null;
    settleFocus(target, hadFocus);
    const draft = target ? drafts.get(target) : null;
    if (draft && draft.start !== null && document.activeElement && document.activeElement.dataset.fid === target) {
      document.activeElement.setSelectionRange(draft.start, draft.end);
    }
  }

  function drawAll() {
    drawHead();
    drawFilters();
    drawKpis();
    addForm.label();
    drawRows();
  }

  // ---- the add form: a free task (kind, title, optional dates, optional paper for "read a paper") ----
  function buildForm() {
    const root = el("form", "tasks-add");
    root.noValidate = true;
    const h = el("h3", "tasks-sub");
    h.id = "tasks-add-title";
    root.setAttribute("aria-labelledby", h.id);
    const field = (name, control) => {
      const box = el("label", "tasks-add-field");
      const word = el("span", "tasks-add-word");
      control.name = name;
      control.dataset.fid = "add:" + name;
      control.classList.add("dash-input");
      if (name === "title") box.classList.add("tasks-add-title-field");
      box.append(word, control);
      return { box, word, control };
    };
    const kind = field("kind", el("select"));
    const titleF = field("title", el("input"));
    titleF.control.type = "text";
    titleF.control.maxLength = TITLE_MAX;
    const start = field("start", el("input"));
    start.control.type = "date";
    const endF = field("end", el("input"));
    endF.control.type = "date";
    const paper = field("paper", el("select"));
    const submit = el("button", "dash-btn tasks-add-submit");
    submit.type = "submit";
    submit.dataset.fid = "add:submit";
    const msg = el("p", "tasks-form-msg");
    const grid = el("div", "tasks-add-grid");
    grid.append(kind.box, titleF.box, start.box, endF.box, paper.box, submit);
    root.append(h, grid, msg);

    function note(text, failed) {
      msg.textContent = text;
      msg.classList.toggle("failed", !!failed);
      if (failed) msg.setAttribute("role", "alert"); else msg.setAttribute("role", "status");
    }
    function syncPaper() {
      paper.control.disabled = kind.control.value !== "read_paper";
      if (paper.control.disabled) paper.control.value = "";
    }
    function fillPapers() {
      const keep = paper.control.value;
      const none = el("option", null, tw("noPaper", lang));
      none.value = "";
      const opts = [none, ...paperList.map((p) => {
        const o = el("option", null, p.id + " · " + p.filename);
        o.value = String(p.id);
        return o;
      })];
      paper.control.replaceChildren(...opts);
      paper.control.value = keep && papers.has(Number(keep)) ? keep : "";
    }
    function label() {
      h.textContent = tw("add", lang);
      kind.word.textContent = tw("kind", lang);
      titleF.word.textContent = tw("taskTitle", lang);
      start.word.textContent = tw("start", lang);
      endF.word.textContent = tw("end", lang);
      paper.word.textContent = tw("paper", lang);
      submit.replaceChildren(icon("plus"), el("span", null, tw("addButton", lang)));
      const keep = kind.control.value || FREE_KINDS[0];
      kind.control.replaceChildren(...FREE_KINDS.map((k) => {
        const o = el("option", null, tw(k, lang));
        o.value = k;
        return o;
      }));
      kind.control.value = keep;
      fillPapers();
      syncPaper();
    }
    kind.control.addEventListener("change", syncPaper);

    // the next free code: T1, T2, ... (codes are unique across plan and free tasks)
    function nextCode() {
      const codes = new Set((plan ? plan.tasks : []).map((t) => t.code));
      let n = 1;
      for (const c of codes) {
        const m = /^T(\d{1,6})$/.exec(c);
        if (m) n = Math.max(n, Number(m[1]) + 1);
      }
      while (codes.has("T" + n)) n += 1;
      return "T" + n;
    }

    root.addEventListener("submit", (ev) => {
      ev.preventDefault();
      if (adding || !plan) return;
      const l = pageLang();
      const pid = paper.control.value ? Number(paper.control.value) : null;
      const name = (titleF.control.value.trim() || (pid !== null ? papers.get(pid) || "" : "")).slice(0, TITLE_MAX);
      if (!name) {
        note(tw("titleNeeded", l), true);
        titleF.control.focus();
        return;
      }
      // the owner's title in both languages (same text): the DE/EN switch and the PDF never show an empty name
      const body = { code: nextCode(), kind: kind.control.value, name_de: name, name_en: name };
      if (start.control.value) body.start = start.control.value;
      if (endF.control.value) body.end = endF.control.value;
      if (body.kind === "read_paper" && pid !== null) body.paper_id = pid;
      adding = true;
      queue(async () => {
        seq += 1;
        let ok = false;
        try {
          let p;
          try {
            p = await post(PLAN + "/tasks", body);
          } catch (e) {
            // the code was taken meanwhile (another window): read the plan again and try once more with a fresh code
            if (e.status !== 422 || !/already exists/.test(e.message)) throw e;
            plan = await get(PLAN);
            body.code = nextCode();
            p = await post(PLAN + "/tasks", body);
          }
          seq += 1;  // a load that started meanwhile answers with older data
          if (!alive) return;
          plan = p;
          ok = true;
          titleF.control.value = "";
          start.control.value = "";
          endF.control.value = "";
          paper.control.value = "";
          note(tw("added", pageLang()), false);
        } catch (e) {
          if (!alive) return;
          note(tsays("notSaved", pageLang(), { r: plain(e, pageLang()) }), true);
        } finally {
          adding = false;
        }
        nextFocus = ok ? "add:title" : null;
        drawRows();
        if (ok) loadStats();
      });
    });

    return { root, label, note, papers: fillPapers };
  }

  // ---- refresh: window focus; language change ----
  const onFocus = () => { load(); loadStats(); };
  window.addEventListener("focus", onFocus);
  const langWatch = new MutationObserver(() => {
    const now = pageLang();
    if (now === lang) return;
    lang = now;
    drawAll();
    retitleTips();
  });
  langWatch.observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });

  drawHead();
  drawKpis();
  addForm.label();
  load();
  loadStats();
  loadPapers();

  return () => {
    alive = false;
    seq += 1;
    statSeq += 1;
    window.removeEventListener("focus", onFocus);
    langWatch.disconnect();
    hideTip();
    document.body.classList.remove("on-panel");
  };
}
