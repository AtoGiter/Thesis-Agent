// The controls of one widget in edit mode (spec section 11; task D3): move earlier/later, hide (built-in) or delete
// (manual, with a confirmation step), show as gauge or number, rename, target / scale min / scale max / unit, reset
// to the catalog defaults, and for a manual widget the target taken from a Project data number field. Manual
// widgets also get an inline value + note form that works OUTSIDE edit mode too (`manualInline`).
// Every field saves on Enter or when it loses focus, with ONE request holding only that key, and only when the
// value really changed; the board (views/dashboard.js) rolls back and shows the plain message when a save fails.
// Dates are never asked here: the date KPIs read the plan (while it exists) or the Project data card.
import { el } from "../el.js";
import { confirmStep, says, textButton } from "./edit-bar.js";
import { title, unitMark, word } from "./widget.js";

// What "Reset widget" restores for a built-in KPI. MIRRORS api/kpis.py widget_defaults(): the dashboard API does
// not send a shown widget's defaults, so the page keeps this copy and a test compares the two
// (tests/test_ui_dashboard_edit.py::test_builtin_defaults_mirror_the_catalog).
export const BUILTIN_DEFAULTS = {
  reading_target: { display: "gauge", unit: "%", scale_min: 0, scale_max: 100, target: null },
  fields_answered: { display: "gauge", unit: "%", scale_min: 0, scale_max: 100, target: null },
  quotes_verified: { display: "gauge", unit: "%", scale_min: 0, scale_max: 100, target: null },
  reviewed: { display: "gauge", unit: "%", scale_min: 0, scale_max: 100, target: null },
  reading_pace: { display: "gauge", unit: "/wk", scale_min: 0, scale_max: 5, target: null },
  papers_total: { display: "digital", unit: "papers", scale_min: null, scale_max: null, target: null },
  papers_unread: { display: "digital", unit: "papers", scale_min: null, scale_max: null, target: null },
  answers: { display: "digital", unit: "answers", scale_min: null, scale_max: null, target: null },
  quotes: { display: "digital", unit: "quotes", scale_min: null, scale_max: null, target: null },
  last_extraction: { display: "digital", unit: null, scale_min: null, scale_max: null, target: null },
  top_solver: { display: "digital", unit: "papers", scale_min: null, scale_max: null, target: null },
  long_books_unread: { display: "digital", unit: "papers", scale_min: null, scale_max: null, target: null },
  time_used: { display: "gauge", unit: "%", scale_min: 0, scale_max: 100, target: null },
  schedule_performance: { display: "gauge", unit: "%", scale_min: 0, scale_max: 150, target: 100 },
  progress: { display: "gauge", unit: "%", scale_min: 0, scale_max: 100, target: null },
  planned_progress: { display: "gauge", unit: "%", scale_min: 0, scale_max: 100, target: null },
  milestones_met: { display: "gauge", unit: "%", scale_min: 0, scale_max: 100, target: null },
  tasks_done: { display: "gauge", unit: "%", scale_min: 0, scale_max: 100, target: null },
  days_left: { display: "digital", unit: "days", scale_min: null, scale_max: null, target: null },
  deadline: { display: "digital", unit: null, scale_min: null, scale_max: null, target: null },
  start: { display: "digital", unit: null, scale_min: null, scale_max: null, target: null },
  tasks_open: { display: "digital", unit: "tasks", scale_min: null, scale_max: null, target: null },
};

// Where a built-in KPI takes its inputs from (shown as one sentence instead of a conflicting date field).
const DATE_KPIS = ["time_used", "days_left", "deadline", "start"];
const PLAN_KPIS = ["schedule_performance", "progress", "planned_progress", "milestones_met", "tasks_done", "tasks_open"];

export const isManual = (w) => String(w.key || "").startsWith("manual:");

// The stored unit as the API takes it back: a word unit arrives as {en, de} and is stored by its English key.
function rawUnit(w) {
  return w.unit && typeof w.unit === "object" ? (w.unit.en ?? null) : (w.unit ?? null);
}

// "2,5" or "2.5" -> 2.5; "" -> null; anything else -> undefined (refused before a request).
export function parseNumber(text) {
  const t = String(text).trim();
  if (!t) return null;
  if (!/^[+-]?(\d+([.,]\d*)?|[.,]\d+)([eE][+-]?\d+)?$/.test(t)) return undefined;
  const n = Number(t.replace(",", "."));
  return Number.isFinite(n) ? n : undefined;
}

const numText = (v) => (v === null || v === undefined ? "" : String(v));

// The patch that brings `w` back to its defaults: only the keys that differ (nothing when it already is).
export function resetPatch(w) {
  const patch = {};
  if (isManual(w)) {
    const want = { display: "gauge", scale_min: 0, scale_max: w.target || 100 };
    for (const [k, v] of Object.entries(want)) if (w[k] !== v) patch[k] = v;
    return patch;
  }
  const d = BUILTIN_DEFAULTS[w.key];
  if (!d) return patch;
  if (w.display !== d.display) patch.display = d.display;
  if (w.label !== null && w.label !== undefined) patch.label = null;
  if (rawUnit(w) !== d.unit) patch.unit = d.unit;
  for (const k of ["scale_min", "scale_max", "target"]) if ((w[k] ?? null) !== d[k]) patch[k] = d[k];
  if (w.config && Object.keys(w.config).length) patch.config = {};
  return patch;
}

// Save on Enter or blur, once per real change. `read()` turns the text into the value to send (undefined: refused
// with `ctx.fail`), `send(value)` makes the request.
function commitOnChange(input, original, read, send) {
  let committed = original;
  function commit() {
    const text = input.value.trim();
    if (text === committed.trim()) return;
    const value = read(text);
    if (value === undefined) return;
    committed = text;
    send(value);
  }
  input.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); commit(); } });
  input.addEventListener("change", commit);
}

function field(w, ctx, key, words, value, opts = {}) {
  const lang = ctx.lang;
  const box = el("label", "dash-ctl-field");
  const input = el("input", "dash-input");
  input.type = "text";
  input.value = value;
  input.dataset.field = key;
  input.dataset.fid = w.id + ":" + key;
  if (opts.numeric) input.inputMode = "decimal";
  if (opts.placeholder) input.placeholder = opts.placeholder;
  input.setAttribute("aria-label", says("fieldFor", lang, { f: word(words, lang), t: title(w, lang) }));
  box.append(el("span", "dash-ctl-word", word(words, lang)), input);
  const read = opts.numeric
    ? (text) => { const n = parseNumber(text); if (n === undefined) ctx.fail(w, word("notANumber", lang)); return n; }
    : (text) => text || null;
  commitOnChange(input, value, read, (v) => ctx.save(w, { [key]: v }));
  return box;
}

function act(w, ctx, name, text, label) {
  const b = textButton(text, "dash-btn", label);
  b.dataset.act = name;
  b.dataset.fid = w.id + ":" + name;
  return b;
}

function sourceNote(w, ctx) {
  let key = null;
  if (DATE_KPIS.includes(w.key)) {
    key = { yes: "srcPlanDates", no: "srcProjectDates" }[ctx.planState] || "srcEither";
  } else if (PLAN_KPIS.includes(w.key)) key = "srcPlan";
  else if (w.key === "reading_target") key = "srcTarget";
  return key ? el("p", "dash-ctl-source", word(key, ctx.lang)) : null;
}

// ctx: { lang, planState ("yes" | "no" | "unknown"), projectFields (list or null), save(w, patch), move(w, delta),
//        remove(w), fail(w, text) }
export function widgetControls(w, ctx) {
  const lang = ctx.lang;
  const t = title(w, lang);
  const manual = isManual(w);
  const ctl = el("div", "dash-ctl");
  ctl.setAttribute("role", "group");
  ctl.setAttribute("aria-label", t);

  const row = el("div", "dash-ctl-row");
  const earlier = act(w, ctx, "earlier", word("earlier", lang), says("earlierFor", lang, { t }));
  const later = act(w, ctx, "later", word("later", lang), says("laterFor", lang, { t }));
  earlier.addEventListener("click", () => ctx.move(w, -1));
  later.addEventListener("click", () => ctx.move(w, 1));
  row.append(earlier, later);
  if (manual) {
    const del = act(w, ctx, "delete", word("del", lang), says("deleteFor", lang, { t }));
    del.addEventListener("click", () => {
      if (ctl.querySelector(".dash-confirm")) return;
      const step = confirmStep({ question: says("deleteAsk", lang, { t }), yes: word("deleteYes", lang), lang, back: del,
        onYes: () => ctx.remove(w) });
      row.after(step.root);
      step.focus();
    });
    row.append(del);
  } else {
    const hide = act(w, ctx, "hide", word("hide", lang), says("hideFor", lang, { t }));
    hide.addEventListener("click", () => ctx.save(w, { visible: false }));
    row.append(hide);
  }
  const reset = act(w, ctx, "reset", word("resetWidget", lang), says("resetWidgetFor", lang, { t }));
  reset.addEventListener("click", () => {
    const patch = resetPatch(w);
    if (Object.keys(patch).length) ctx.save(w, patch);
  });
  row.append(reset);

  const show = el("div", "dash-ctl-show");
  show.setAttribute("role", "group");
  show.setAttribute("aria-label", says("showAsFor", lang, { t }));
  show.append(el("span", "dash-ctl-word", word("showAs", lang)));
  for (const [display, words, label] of [["gauge", "asGauge", "asGaugeFor"], ["digital", "asDigital", "asDigitalFor"]]) {
    const b = act(w, ctx, display, word(words, lang), says(label, lang, { t }));
    b.setAttribute("aria-pressed", String(w.display === display));
    b.addEventListener("click", () => { if (w.display !== display) ctx.save(w, { display }); });
    show.append(b);
  }

  const fields = el("div", "dash-ctl-fields");
  fields.append(
    field(w, ctx, "label", "label", w.label || "", { placeholder: lang === "de" ? w.title_de : w.title_en }),
    field(w, ctx, "unit", "unit", unitMark(w, lang)),
    field(w, ctx, "target", "targetField", numText(w.target), { numeric: true }),
    field(w, ctx, "scale_min", "scaleMin", numText(w.scale_min), { numeric: true }),
    field(w, ctx, "scale_max", "scaleMax", numText(w.scale_max), { numeric: true }));
  if (manual && ctx.projectFields) fields.append(targetFrom(w, ctx));

  ctl.append(row, show, fields);
  const note = sourceNote(w, ctx);
  if (note) ctl.append(note);
  return ctl;
}

// A manual widget's target from a Project data number field (used while the widget has no target of its own).
function targetFrom(w, ctx) {
  const lang = ctx.lang;
  const box = el("label", "dash-ctl-field dash-ctl-wide");
  const select = el("select", "dash-input");
  select.dataset.field = "target_from";
  select.dataset.fid = w.id + ":target_from";
  select.setAttribute("aria-label", says("fieldFor", lang, { f: word("targetFrom", lang), t: title(w, lang) }));
  const none = el("option", null, word("none", lang));
  none.value = "";
  select.append(none);
  for (const f of ctx.projectFields.filter((f) => f.type === "number")) {
    const o = el("option", null, ctx.fieldLabel(f));
    o.value = f.key;
    select.append(o);
  }
  const current = (w.config && w.config.target_from) || "";
  select.value = current;
  select.addEventListener("change", () => {
    const config = { ...(w.config || {}) };
    if (select.value) config.target_from = select.value; else delete config.target_from;
    ctx.save(w, { config });
  });
  box.append(el("span", "dash-ctl-word", word("targetFrom", lang)), select);
  return box;
}

// The inline value (and optional note) of a manual widget: shown in and outside edit mode.
export function manualInline(w, ctx) {
  const lang = ctx.lang;
  const t = title(w, lang);
  const form = el("div", "dash-manual");
  const value = el("label", "dash-ctl-field");
  const vin = el("input", "dash-input");
  vin.type = "text";
  vin.inputMode = "decimal";
  vin.value = numText(w.manual_value);
  vin.dataset.field = "manual_value";
  vin.dataset.fid = w.id + ":manual_value";
  vin.setAttribute("aria-label", says("fieldFor", lang, { f: word("value", lang), t }));
  commitOnChange(vin, vin.value,
    (text) => { const n = parseNumber(text); if (n === undefined) ctx.fail(w, word("notANumber", lang)); return n; },
    (v) => ctx.save(w, { manual_value: v }));
  value.append(el("span", "dash-ctl-word", word("value", lang)), vin);
  const note = el("label", "dash-ctl-field dash-ctl-wide");
  const nin = el("input", "dash-input");
  nin.type = "text";
  nin.value = w.manual_note || "";
  nin.dataset.field = "manual_note";
  nin.dataset.fid = w.id + ":manual_note";
  nin.setAttribute("aria-label", says("fieldFor", lang, { f: word("note", lang), t }));
  commitOnChange(nin, nin.value, (text) => text || null, (v) => ctx.save(w, { manual_note: v }));
  note.append(el("span", "dash-ctl-word", word("note", lang)), nin);
  form.append(value, note);
  return form;
}
