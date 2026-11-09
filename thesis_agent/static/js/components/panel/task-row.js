// One task of the plan (spec section 15): the date rules shared by the tasks page and the home agenda (today,
// this week, overdue, the focus list), the task's name in the page language, the overdue marker (a SHAPE: an
// outlined diamond drawn in ink, never a colour) and the table row of #/tasks. Words are allowed on the tasks
// page; everything is set with textContent / setAttribute, never parsed as markup.
import { el } from "../el.js";
import { icon } from "./icons.js";
import { attachTip } from "./tooltip.js";
import { TASK_WORDS, pageLang } from "./words.js";
import { confirmStep } from "./edit-bar.js";
import { commitOnChange } from "./widget-editor.js";
import { progressInput } from "./progress-input.js";

export const KIND_SYMBOL = { plan: "calendar", read_paper: "book", search_topic: "search", note: "edit" };
export const FREE_KINDS = ["read_paper", "search_topic", "note"];
const OPEN_END = "9999-12-31";

export const tw = (key, lang = pageLang()) => {
  const pair = TASK_WORDS[key];
  return pair ? String(pair[lang] ?? pair.en) : "";
};

// "{t}" / "{r}" / "{n}" in a word -> the given texts (data stays text).
export function tsays(key, lang, parts = {}) {
  return tw(key, lang).replace(/\{(\w)\}/g, (m, k) => (k in parts ? String(parts[k]) : m));
}

const pad = (n) => String(n).padStart(2, "0");
const iso = (d) => d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate());

// Today in the browser's own calendar (YYYY-MM-DD). Tests fix the browser clock (Playwright's clock API).
export function todayIso(now = new Date()) { return iso(now); }

// Monday and Sunday (YYYY-MM-DD) of the week that holds `day`.
export function weekOf(day) {
  const [y, m, d] = day.split("-").map(Number);
  const date = new Date(y, m - 1, d, 12);
  const back = (date.getDay() + 6) % 7;
  const mon = new Date(y, m - 1, d - back, 12);
  const sun = new Date(y, m - 1, d - back + 6, 12);
  return [iso(mon), iso(sun)];
}

export const statusOf = (progress) => (progress >= 100 ? "done" : progress > 0 ? "doing" : "todo");

const isDone = (t) => t.status === "done" || t.progress >= 100;
const dated = (t) => !!(t.start || t.end);

// Overdue: its end has passed and it is not done.
export function isOverdue(t, today) { return !isDone(t) && !!t.end && t.end < today; }

// Overlaps the week [mon, sun]: a task with only a start runs on (open end).
export function inWeek(t, mon, sun) {
  if (!dated(t)) return false;
  const first = t.start || t.end, last = t.end || OPEN_END;
  return first <= sun && last >= mon;
}

// The focus list (the "this week" strip and the home agenda): open tasks that are overdue, overlap this week, or
// are free tasks without any date. Plan order.
export function focusTasks(tasks, today) {
  const [mon, sun] = weekOf(today);
  return (tasks || []).filter((t) => !isDone(t) && (isOverdue(t, today) || inWeek(t, mon, sun) || !dated(t)));
}

// The name in the page language, else the other language.
export function taskName(t, lang = pageLang()) {
  return (lang === "de" ? t.name_de || t.name_en : t.name_en || t.name_de) || "";
}

// YYYY-MM-DD -> DD.MM.YYYY; nothing -> "–".
export function shortDate(value) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value || "");
  return m ? m[3] + "." + m[2] + "." + m[1] : "–";
}

// The overdue marker: an outlined diamond (CSS shape), named for screen readers.
export function overdueMark(lang = pageLang()) {
  const m = el("span", "task-overdue");
  m.setAttribute("role", "img");
  m.setAttribute("aria-label", tw("overdue", lang));
  return m;
}

// The kind of a free task as its symbol (the word is its name and tooltip).
export function kindMark(kind, lang = pageLang()) {
  const k = el("span", "tasks-kind");
  k.setAttribute("role", "img");
  k.append(icon(KIND_SYMBOL[kind] || "agenda"));
  attachTip(k, TASK_WORDS[kind] || TASK_WORDS.note);
  k.setAttribute("aria-label", tw(kind, lang));
  return k;
}

function cell(cls, text) {
  const c = el("td", cls);
  if (text !== undefined) c.textContent = text;
  return c;
}

// One table row. `view` = { progress, notes } as shown (a pending save's value wins over the stored one);
// `ctx` = { lang, today, phases, papers, confirming, onProgress(t, n), onInvalid(), onNotes(t, text),
// onDone(t), onDelete(t), onConfirm(code|null) }. Every control carries data-fid = "<code>:<act>" so a redraw
// can give the focus back to the same control.
export function taskRow(t, view, ctx) {
  const { lang } = ctx;
  const progress = view.progress;
  const status = statusOf(progress);
  const name = taskName(t, lang);
  const row = el("tr", "tasks-row");
  row.dataset.code = t.code;
  row.dataset.kind = t.kind;
  row.dataset.status = status;

  const code = cell("tasks-code-cell");
  if (isOverdue({ ...t, progress, status }, ctx.today)) code.append(overdueMark(lang));
  code.append(el("span", "tasks-code", t.code));

  const nameCell = cell("tasks-name-cell");
  nameCell.append(el("span", "tasks-name", name));
  if (t.kind === "read_paper" && t.paper_id !== null && t.paper_id !== undefined) {
    const a = el("a", "tasks-paper", tsays("paperN", lang, { n: t.paper_id }));
    a.href = "#/papers/" + t.paper_id;
    const file = ctx.papers && ctx.papers.get(t.paper_id);
    if (file) a.title = file;
    nameCell.append(a);
  }

  const phase = cell("tasks-phase-cell");
  if (t.kind === "plan") {
    const p = el("span", "tasks-plate", t.phase || "");
    const ph = (ctx.phases || []).find((x) => x.code === t.phase);
    if (ph) p.title = (lang === "de" ? ph.name_de || ph.name_en : ph.name_en || ph.name_de) || "";
    phase.append(p);
  } else {
    phase.append(kindMark(t.kind, lang));
  }

  const pill = el("span", "tasks-status", tw(status, lang));
  pill.dataset.status = status;
  const statusCell = cell("tasks-status-cell");
  statusCell.append(pill);

  const prog = progressInput({ value: progress, fid: t.code, lang,
    label: tsays("progressFor", lang, { t: t.code }), sliderLabel: tsays("sliderFor", lang, { t: t.code }),
    onCommit: (n) => ctx.onProgress(t, n), onInvalid: () => ctx.onInvalid() });
  const progCell = cell("tasks-progress-cell");
  progCell.append(prog);

  const notes = el("input", "tasks-notes");
  notes.type = "text";
  notes.value = view.notes;
  notes.maxLength = 2000;
  notes.dataset.fid = t.code + ":notes";
  notes.setAttribute("aria-label", tsays("notesFor", lang, { t: t.code }));
  commitOnChange(notes, view.notes, (text) => text, (text) => ctx.onNotes(t, text));
  const notesCell = cell("tasks-notes-cell");
  notesCell.append(notes);

  const acts = cell("tasks-acts");
  const done = el("button", "dash-btn tasks-done");
  done.type = "button";
  done.dataset.act = "done";
  done.dataset.fid = t.code + ":done";
  done.append(icon("check"), el("span", null, tw("markDone", lang)));
  done.setAttribute("aria-label", tsays("markDoneFor", lang, { t: t.code }));
  done.disabled = status === "done";
  done.addEventListener("click", () => ctx.onDone(t));
  acts.append(done);
  if (t.kind !== "plan") {  // plan tasks are deleted on the timeline page, never here
    const del = el("button", "dash-btn tasks-delete", tw("del", lang));
    del.type = "button";
    del.dataset.act = "delete";
    del.dataset.fid = t.code + ":delete";
    del.setAttribute("aria-label", tsays("deleteFor", lang, { t: t.code }));
    const ask = () => {
      const step = confirmStep({ question: tsays("deleteAsk", lang, { t: name || t.code }), yes: tw("deleteYes", lang),
        lang, back: del, fid: t.code + ":confirm",
        onYes: () => ctx.onDelete(t), onDone: () => { ctx.onConfirm(null); del.hidden = false; } });
      del.hidden = true;
      del.after(step.root);
      return step;
    };
    del.addEventListener("click", () => { ctx.onConfirm(t.code); ask().focus(); });
    acts.append(del);
    if (ctx.confirming === t.code) row.reopen = ask;  // a redraw keeps an open confirmation
  }

  row.append(code, nameCell, phase, cell("tasks-start", shortDate(t.start)), cell("tasks-end", shortDate(t.end)),
    statusCell, progCell, notesCell, acts);
  return row;
}
