// The side editor of the timeline's edit mode (spec section 15, task PL4): one native <dialog> for a work package,
// a milestone, a phase, a new phase, a new milestone and the plan settings. Words are allowed (the timeline page).
//
// Saving: every field saves on its own, on Enter or when it is left (a select or a check box when it changes),
// with ONE request carrying only that key. A failure puts the old value back and shows the server's plain message
// beside the field. Typing that was not confirmed is never saved by anything else: the dialog is not rebuilt by a
// refresh of the chart, a field that is no longer on the page (or belongs to an earlier opening) never saves, and
// Escape puts the stored value back before the dialog closes. When the dialog closes the focus goes to the element
// `back()` names (the bar, milestone or button that opened it), never to <body>. Texts are data: textContent and
// .value only.
import { el } from "../el.js";
import { icon } from "./icons.js";
import { confirmStep } from "./edit-bar.js";
import { planTasks, textOf } from "./plan-calc.js";

export const EDIT_WORDS = {
  edit: { en: "Edit", de: "Bearbeiten" },
  editMode: { en: "Edit the plan", de: "Plan bearbeiten" },
  undo: { en: "Undo", de: "Rückgängig" },
  undoName: { en: "Undo the last change", de: "Letzte Änderung rückgängig machen" },
  undone: { en: "The last change was undone.", de: "Die letzte Änderung wurde rückgängig gemacht." },
  nothingToUndo: { en: "Nothing to undo.", de: "Nichts rückgängig zu machen." },
  addPhase: { en: "Add phase", de: "Phase hinzufügen" },
  addMilestone: { en: "Add milestone", de: "Meilenstein hinzufügen" },
  addTask: { en: "Add work package", de: "Arbeitspaket hinzufügen" },
  settings: { en: "Plan settings", de: "Planeinstellungen" },
  close: { en: "Close", de: "Schließen" },
  add: { en: "Add", de: "Hinzufügen" },
  code: { en: "Code", de: "Kürzel" },
  nameDe: { en: "Name (German)", de: "Name (Deutsch)" },
  nameEn: { en: "Name (English)", de: "Name (Englisch)" },
  resultDe: { en: "Result (German)", de: "Ergebnis (Deutsch)" },
  resultEn: { en: "Result (English)", de: "Ergebnis (Englisch)" },
  phase: { en: "Phase", de: "Phase" },
  start: { en: "Start", de: "Beginn" },
  end: { en: "End", de: "Ende" },
  progress: { en: "Progress (0 to 100 %)", de: "Fortschritt (0 bis 100 %)" },
  notes: { en: "Notes", de: "Notizen" },
  date: { en: "Date", de: "Datum" },
  reached: { en: "Reached", de: "Erreicht" },
  reachedFor: { en: "{c} reached", de: "{c} erreicht" },
  planStart: { en: "Plan start (a Monday)", de: "Planbeginn (ein Montag)" },
  weeks: { en: "Number of weeks", de: "Anzahl Wochen" },
  nonWorking: { en: "Non-working weeks (week numbers, for example 12, 13)", de: "Nicht-Arbeitswochen (Wochennummern, zum Beispiel 12, 13)" },
  stand: { en: "As-of date", de: "Stand" },
  titleDe: { en: "Title (German)", de: "Titel (Deutsch)" },
  titleEn: { en: "Title (English)", de: "Titel (Englisch)" },
  subtitleDe: { en: "Subtitle (German)", de: "Untertitel (Deutsch)" },
  subtitleEn: { en: "Subtitle (English)", de: "Untertitel (Englisch)" },
  weeksBad: { en: "Write week numbers separated by commas, for example 12, 13.",
    de: "Wochennummern durch Komma getrennt schreiben, zum Beispiel 12, 13." },
  earlier: { en: "Move earlier", de: "Nach vorn" },
  later: { en: "Move later", de: "Nach hinten" },
  earlierFor: { en: "Move {c} earlier", de: "{c} nach vorn" },
  laterFor: { en: "Move {c} later", de: "{c} nach hinten" },
  deleteTask: { en: "Delete work package", de: "Arbeitspaket löschen" },
  deletePhase: { en: "Delete phase", de: "Phase löschen" },
  deleteMilestone: { en: "Delete milestone", de: "Meilenstein löschen" },
  deleteAsk: { en: "Delete {c}? Undo brings it back.", de: "{c} löschen? Rückgängig holt es zurück." },
  deleteYes: { en: "Yes, delete", de: "Ja, löschen" },
  editPhase: { en: "Edit phase {c}", de: "Phase {c} bearbeiten" },
  newPhase: { en: "New phase", de: "Neue Phase" },
  newMilestone: { en: "New milestone", de: "Neuer Meilenstein" },
  newTask: { en: "New work package in phase {c}", de: "Neues Arbeitspaket in Phase {c}" },
  added: { en: "{c} was added.", de: "{c} wurde hinzugefügt." },
  deleted: { en: "{c} was deleted.", de: "{c} wurde gelöscht." },
  notSaved: { en: "Not saved: {r}", de: "Nicht gespeichert: {r}" },
  moved: { en: "{c}: {p}", de: "{c}: {p}" },
  barHint: { en: "Edit mode: the arrow keys move it by one week, Shift with an arrow key moves its end, Enter opens the editor.",
    de: "Bearbeitungsmodus: Die Pfeiltasten verschieben um eine Woche, Umschalt mit Pfeiltaste verschiebt das Ende, Eingabe öffnet den Editor." },
  msHint: { en: "Edit mode: the arrow keys move it by one week, Enter opens the editor.",
    de: "Bearbeitungsmodus: Die Pfeiltasten verschieben um eine Woche, Eingabe öffnet den Editor." },
};

// One word in a language; "{c}" / "{p}" / "{r}" filled in (the parts stay text: only ever put into textContent).
export function ew(key, lang, parts = {}) {
  const pair = EDIT_WORDS[key];
  const text = pair ? pair[lang] ?? pair.en : "";
  return text.replace(/\{(\w)\}/g, (m, k) => (k in parts ? String(parts[k]) : m));
}

const pathOf = (kind, code) => "/api/v1/plan/" + kind + (code === undefined ? "" : "/" + encodeURIComponent(code));
let uid = 0;

// `save(method, path, body)` -> Promise<{ ok, plan, message }> (queued by the page, one request at a time);
// `plan()` -> the plan as shown; `lang()` -> the plan language; `onClosed(target)` gives the focus back.
export function planEditor({ host, save, plan, lang, onClosed }) {
  const dialog = el("dialog", "dash-dialog tl-dialog");
  const titleEl = el("h2", "tl-dialog-title");
  titleEl.id = "tl-dialog-title-" + (++uid);
  dialog.setAttribute("aria-labelledby", titleEl.id);
  const closeBtn = el("button", "panel-btn tl-dialog-close");
  closeBtn.type = "button";
  closeBtn.append(icon("close"));
  const head = el("div", "dash-dialog-head");
  head.append(titleEl, closeBtn);
  const body = el("div", "tl-dialog-body");
  const status = el("p", "tl-dialog-status");
  status.setAttribute("role", "status");
  dialog.append(head, body, status);
  host.append(dialog);

  let session = 0;
  let back = null;  // () => the element to focus after closing
  let current = null;  // { kind, code }

  // Closing (button, Escape or after a delete) puts the focus back at once, not when the "close" event comes.
  let closed = true;
  function finish() {
    if (closed) return;
    closed = true;
    session += 1;
    current = null;
    const target = back ? back() : null;
    back = null;
    body.replaceChildren();
    onClosed(target);
  }
  function closeNow() {
    if (dialog.open) dialog.close();
    finish();
  }
  closeBtn.addEventListener("click", closeNow);
  dialog.addEventListener("cancel", (ev) => { ev.preventDefault(); closeNow(); });
  // a late "close" event of an earlier closing must not close a dialog opened again since
  dialog.addEventListener("close", () => { if (!dialog.open) finish(); });

  const L = () => lang();
  const findTask = (code) => (plan().tasks || []).find((t) => t.code === code);
  const findMs = (code) => (plan().milestones || []).find((m) => m.code === code);
  const findPhase = (code) => (plan().phases || []).find((p) => p.code === code);

  function open(kind, code, heading, backFn) {
    session += 1;
    current = { kind, code };
    back = backFn;
    dialog.lang = L();
    titleEl.textContent = heading;
    closeBtn.setAttribute("aria-label", ew("close", L()));
    closeBtn.title = ew("close", L());
    status.textContent = "";
    body.replaceChildren();
    return session;
  }

  function show(first) {
    closed = false;
    if (!dialog.open) dialog.showModal();
    if (first) first.focus();
  }

  // ---- one field: label, control, a message beside it; saves only its own key ----
  // `read(entity)` -> the stored value as the control shows it; `parse(text)` -> the value to send (or throws a
  // plain Error); `send(value)` -> {method, path, body}.
  function field(mine, { label, key, type = "text", rows = 0, options = null, read, parse = (v) => v, send, wide = false }) {
    const id = "tl-f-" + (++uid);
    const wrap = el("div", "tl-field" + (wide ? " tl-field-wide" : ""));
    const lab = el("label", "tl-field-label", label);
    lab.htmlFor = id;
    let ctrl;
    if (options) {
      ctrl = el("select", "dash-input tl-input");
      for (const [value, text] of options) {
        const o = el("option", null, text);
        o.value = value;
        ctrl.append(o);
      }
    } else if (rows) {
      ctrl = el("textarea", "dash-input tl-input");
      ctrl.rows = rows;
    } else {
      ctrl = el("input", "dash-input tl-input");
      ctrl.type = type;
      if (type === "checkbox") ctrl.className = "tl-check";
    }
    ctrl.id = id;
    ctrl.dataset.key = key;
    const msg = el("span", "tl-field-msg");
    msg.id = id + "-msg";
    ctrl.setAttribute("aria-describedby", msg.id);
    const isCheck = type === "checkbox";
    let base = read();
    const put = (v) => { if (isCheck) ctrl.checked = Boolean(v); else ctrl.value = v; };
    const value = () => (isCheck ? ctrl.checked : ctrl.value);
    put(base);
    let inFlight = null;

    function fail(text) {
      msg.textContent = text;
      msg.setAttribute("role", "alert");
      wrap.classList.add("failed");
    }
    function clear() {
      msg.textContent = "";
      msg.removeAttribute("role");
      wrap.classList.remove("failed");
    }

    async function commit() {
      // a field of an earlier opening, or one no longer on the page, never saves
      if (mine !== session || !ctrl.isConnected || !dialog.open) return;
      const v = value();
      if (v === base || v === inFlight) return;
      let sendValue;
      try {
        sendValue = parse(v);
      } catch (e) {
        put(base);
        fail(e.message);
        return;
      }
      inFlight = v;
      const req = send(sendValue);
      const res = await save(req.method, req.path, req.body);
      inFlight = null;
      if (mine !== session) return;
      if (res.ok) {
        const now = read();
        base = now;
        if (value() === v) put(now);  // the stored form (trimmed text, normalised list)
        clear();
      } else {
        if (value() === v) put(base);
        fail(res.message);
      }
    }

    if (isCheck || options) ctrl.addEventListener("change", commit);
    else ctrl.addEventListener("blur", commit);
    ctrl.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !isCheck && !options && !(rows && ev.shiftKey)) {
        ev.preventDefault();
        commit();
      } else if (ev.key === "Escape") {
        put(base);  // unconfirmed typing is dropped, never saved by the blur of the closing dialog
      }
    });
    if (isCheck) {
      const row = el("div", "tl-check-row");
      lab.prepend(ctrl);
      row.append(lab);
      wrap.append(row, msg);
    } else {
      wrap.append(lab, ctrl, msg);
    }
    wrap.control = ctrl;
    return wrap;
  }

  const grid = (...parts) => {
    const g = el("div", "tl-fields");
    g.append(...parts);
    return g;
  };

  function textButton(text, cls, label) {
    const b = el("button", "dash-btn " + (cls || ""), text);
    b.type = "button";
    if (label) b.setAttribute("aria-label", label);
    return b;
  }

  function say(text, failed = false) {
    status.textContent = text;
    status.classList.toggle("failed", failed);
    if (failed) status.setAttribute("role", "alert");
    else status.setAttribute("role", "status");
  }

  // A delete button with its confirmation step; `run()` -> Promise<res>; on success `after(res)`.
  function deleteRow(mine, word, code, run, after) {
    const row = el("div", "tl-dialog-actions");
    const b = textButton(ew(word, L()), "tl-delete");
    let step = null;
    b.addEventListener("click", () => {
      if (step) { step.focus(); return; }
      step = confirmStep({
        question: ew("deleteAsk", L(), { c: code }), yes: ew("deleteYes", L()), lang: L(), back: b,
        onDone: () => { step = null; b.hidden = false; },
        onYes: async () => {
          const res = await run();
          if (mine !== session) return;
          if (res.ok) after(res);
          else { say(ew("notSaved", L(), { r: res.message }), true); b.focus(); }
        },
      });
      b.hidden = true;
      b.after(step.root);
      step.focus();
    });
    row.append(b);
    return row;
  }

  // Swap the order with the neighbour (positions are the server's own; two requests in one queued step).
  function moveButtons(mine, code, kind, siblings, focusAfter) {
    const row = el("div", "tl-dialog-actions");
    const up = textButton(ew("earlier", L()), "tl-earlier", ew("earlierFor", L(), { c: code }));
    const down = textButton(ew("later", L()), "tl-later", ew("laterFor", L(), { c: code }));
    function refresh() {
      const list = siblings();
      const i = list.findIndex((x) => x.code === code);
      up.disabled = i <= 0;
      down.disabled = i < 0 || i >= list.length - 1;
    }
    async function go(dir, btn) {
      const list = siblings();
      const i = list.findIndex((x) => x.code === code);
      const other = list[i + dir];
      if (!other) return;
      const me = list[i];
      let a = Number(other.position), b = Number(me.position);
      if (a === b) { a = dir < 0 ? b - 1 : b + 1; }  // equal positions: nudge so the order really changes
      const res = await save("SWAP", null, [[pathOf(kind, me.code), { position: a }], [pathOf(kind, other.code), { position: b }]]);
      if (mine !== session) return;
      refresh();
      if (!res.ok) say(ew("notSaved", L(), { r: res.message }), true);
      else say("");
      const target = btn.disabled ? (btn === up ? down : up) : btn;
      (target.disabled ? focusAfter() : target).focus();
    }
    up.addEventListener("click", () => go(-1, up));
    down.addEventListener("click", () => go(1, down));
    refresh();
    row.append(up, down);
    return row;
  }

  const phaseOptions = () => (plan().phases || []).map((p) => [p.code, p.code + " · " + textOf(p, "name", L())]);
  const textField = (mine, kind, code, find, key, label, opts = {}) => field(mine, {
    label, key, ...opts,
    read: () => { const x = find(code); return x ? String(x[key] ?? "") : ""; },
    send: (v) => ({ method: "PUT", path: pathOf(kind, code), body: { [key]: v } }),
  });
  const intOrText = (v) => (/^\s*-?\d+\s*$/.test(v) ? Number(v) : v);

  // ---- a work package ----
  function openTask(code, backFn) {
    const t = findTask(code);
    if (!t) return;
    const mine = open("task", code, t.code + " · " + textOf(t, "name", L()), backFn);
    const F = (key, label, opts) => textField(mine, "tasks", code, findTask, key, label, opts);
    const fields = grid(
      F("name_de", ew("nameDe", L()), { wide: true }), F("name_en", ew("nameEn", L()), { wide: true }),
      F("result_de", ew("resultDe", L()), { rows: 2, wide: true }), F("result_en", ew("resultEn", L()), { rows: 2, wide: true }),
      F("phase", ew("phase", L()), { options: phaseOptions() }),
      F("progress", ew("progress", L()), { type: "number", parse: intOrText }),
      F("start", ew("start", L()), { type: "date" }), F("end", ew("end", L()), { type: "date" }),
      F("notes", ew("notes", L()), { rows: 2, wide: true }));
    const prog = fields.querySelector("[data-key='progress']");
    prog.min = "0";
    prog.max = "100";
    const siblings = () => { const now = findTask(code); return now ? planTasks(plan()).filter((x) => x.phase === now.phase) : []; };
    const moves = moveButtons(mine, code, "tasks", siblings, () => fields.querySelector("[data-key='name_de']"));
    // the focus after a delete: the next bar of the same phase, else the previous, else the phase's edit button
    let gone = null;
    const del = deleteRow(mine, "deleteTask", code, () => {
      const list = siblings().map((x) => x.code);
      const i = list.indexOf(code);
      gone = { deletedTask: code, neighbour: list[i + 1] || list[i - 1] || null, phase: (findTask(code) || t).phase };
      return save("DELETE", pathOf("tasks", code));
    }, () => {
      back = () => gone;
      closeNow();
    });
    body.append(fields, moves, del);
    show(fields.querySelector("[data-key='name_de']"));
  }

  // ---- a milestone ----
  function openMilestone(code, backFn) {
    const m = findMs(code);
    if (!m) return;
    const mine = open("milestone", code, m.code + " · " + textOf(m, "name", L()), backFn);
    const F = (key, label, opts) => textField(mine, "milestones", code, findMs, key, label, opts);
    const done = field(mine, {
      label: ew("reached", L()), key: "done", type: "checkbox",
      read: () => { const x = findMs(code); return Boolean(x && x.done); },
      send: (v) => ({ method: "PUT", path: pathOf("milestones", code), body: { done: Boolean(v) } }),
    });
    const fields = grid(
      F("name_de", ew("nameDe", L()), { wide: true }), F("name_en", ew("nameEn", L()), { wide: true }),
      F("result_de", ew("resultDe", L()), { rows: 2, wide: true }), F("result_en", ew("resultEn", L()), { rows: 2, wide: true }),
      F("date", ew("date", L()), { type: "date" }), done);
    const del = deleteRow(mine, "deleteMilestone", code, () => save("DELETE", pathOf("milestones", code)), () => {
      back = () => ({ deletedMilestone: code });
      closeNow();
    });
    body.append(fields, del);
    show(fields.querySelector("[data-key='name_de']"));
  }

  // ---- an "add" form: the fields are kept until Add is pressed; nothing is sent before ----
  function addForm(mine, specs, makeBody, path, onAdded) {
    const form = el("form", "tl-add");
    const inputs = {};
    const g = el("div", "tl-fields");
    for (const [key, label, type] of specs) {
      const id = "tl-f-" + (++uid);
      const wrap = el("div", "tl-field");
      const lab = el("label", "tl-field-label", label);
      lab.htmlFor = id;
      const i = el("input", "dash-input tl-input");
      i.type = type || "text";
      i.id = id;
      i.dataset.key = key;
      inputs[key] = i;
      wrap.append(lab, i);
      g.append(wrap);
    }
    const msg = el("p", "tl-field-msg tl-add-msg");
    const go = textButton(ew("add", L()), "tl-add-go");
    go.type = "submit";
    form.append(g, go, msg);
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      if (mine !== session || !form.isConnected) return;
      const values = Object.fromEntries(Object.entries(inputs).map(([k, i]) => [k, i.value.trim()]));
      go.disabled = true;
      const res = await save("POST", path, makeBody(values));
      if (mine !== session) return;
      go.disabled = false;
      if (res.ok) {
        msg.removeAttribute("role");
        msg.textContent = "";
        onAdded(values, inputs);
      } else {
        msg.setAttribute("role", "alert");
        msg.textContent = ew("notSaved", L(), { r: res.message });
        (inputs.code || go).focus();
      }
    });
    form.inputs = inputs;
    return form;
  }

  // ---- a phase: names, order, delete, and adding a work package to it ----
  function openPhase(code, backFn) {
    const p = findPhase(code);
    if (!p) return;
    const mine = open("phase", code, ew("editPhase", L(), { c: code }), backFn);
    const F = (key, label, opts) => textField(mine, "phases", code, findPhase, key, label, opts);
    const fields = grid(F("name_de", ew("nameDe", L()), { wide: true }), F("name_en", ew("nameEn", L()), { wide: true }));
    const moves = moveButtons(mine, code, "phases", () => plan().phases || [], () => fields.querySelector("[data-key='name_de']"));
    const del = deleteRow(mine, "deletePhase", code, () => save("DELETE", pathOf("phases", code)), () => {
      back = () => ({ deletedPhase: code });
      closeNow();
    });
    const h = el("h3", "tl-dialog-sub", ew("newTask", L(), { c: code }));
    const add = addForm(mine, [["code", ew("code", L())], ["name_de", ew("nameDe", L())], ["name_en", ew("nameEn", L())],
      ["start", ew("start", L()), "date"], ["end", ew("end", L()), "date"]],
    (v) => ({ code: v.code, kind: "plan", phase: code, name_de: v.name_de, name_en: v.name_en, start: v.start || null, end: v.end || null }),
    pathOf("tasks"), (v, inputs) => {
      say(ew("added", L(), { c: v.code }));
      for (const i of Object.values(inputs)) i.value = "";
      inputs.code.focus();
    });
    body.append(fields, moves, del, h, add);
    show(fields.querySelector("[data-key='name_de']"));
  }

  function newPhase(backFn) {
    const mine = open("new-phase", null, ew("newPhase", L()), backFn);
    const add = addForm(mine, [["code", ew("code", L())], ["name_de", ew("nameDe", L())], ["name_en", ew("nameEn", L())]],
      (v) => ({ code: v.code, name_de: v.name_de, name_en: v.name_en }), pathOf("phases"), (v) => {
        back = () => ({ addedPhase: v.code });
        closeNow();
      });
    body.append(add);
    show(add.inputs.code);
  }

  function newMilestone(backFn) {
    const mine = open("new-milestone", null, ew("newMilestone", L()), backFn);
    const add = addForm(mine, [["code", ew("code", L())], ["date", ew("date", L()), "date"], ["name_de", ew("nameDe", L())],
      ["name_en", ew("nameEn", L())]],
    (v) => ({ code: v.code, date: v.date || null, name_de: v.name_de, name_en: v.name_en }), pathOf("milestones"), (v) => {
      back = () => ({ addedMilestone: v.code });
      closeNow();
    });
    body.append(add);
    show(add.inputs.code);
  }

  // ---- the plan settings: start Monday, weeks, non-working weeks, as-of date, titles ----
  function openSettings(backFn) {
    const mine = open("settings", null, ew("settings", L()), backFn);
    const st = () => plan().settings || {};
    const S = (key, label, opts = {}) => field(mine, {
      label, key, ...opts,
      read: opts.read || (() => String(st()[key] ?? "")),
      send: (v) => ({ method: "PUT", path: pathOf("settings"), body: { [key]: v } }),
    });
    const fields = grid(
      S("start", ew("planStart", L()), { type: "date" }),
      S("weeks", ew("weeks", L()), { type: "number", parse: intOrText }),
      S("non_working_weeks", ew("nonWorking", L()), {
        wide: true,
        read: () => (st().non_working_weeks || []).join(", "),
        parse: (v) => {
          const parts = v.split(/[\s,;]+/).filter(Boolean);
          if (!parts.every((x) => /^\d+$/.test(x))) throw new Error(ew("weeksBad", L()));
          return parts.map(Number);
        },
      }),
      S("stand", ew("stand", L()), { type: "date", parse: (v) => v || null }),
      S("title_de", ew("titleDe", L()), { wide: true }), S("title_en", ew("titleEn", L()), { wide: true }),
      S("subtitle_de", ew("subtitleDe", L()), { wide: true }), S("subtitle_en", ew("subtitleEn", L()), { wide: true }));
    fields.querySelector("[data-key='weeks']").min = "1";
    body.append(fields);
    show(fields.querySelector("[data-key='start']"));
  }

  return {
    openTask, openMilestone, openPhase, newPhase, newMilestone, openSettings,
    isOpen: () => dialog.open,
    current: () => current,
    close: closeNow,
    destroy: () => { back = null; session += 1; closed = true; if (dialog.open) dialog.close(); dialog.remove(); },
    element: dialog,
  };
}
