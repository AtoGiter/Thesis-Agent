// Edit mode on the timeline's Gantt chart (spec section 15, task PL4): handles on the bar ends (accent), pointer
// drag to move a bar (whole weeks; the bar keeps its length in days) or to move one end (a start snaps to the
// Monday, an end to the Friday of the target week), a live readout of the new period while dragging, Escape
// cancels the drag and puts the bar back; the keyboard on a focused bar (Left/Right move by one week,
// Shift+Left/Right move the end by one week) and on a focused milestone (Left/Right); milestones are dragged to
// another week the same way; a click (or Enter) opens the side editor; a small check button beside a milestone
// marks it reached. Nothing is saved here: completed changes go to the callbacks, which queue the requests.
//
// All listeners are delegated on `root`, so a redraw of the chart never adds listeners. Text: textContent only.
import { el } from "../el.js";
import { icon } from "./icons.js";
import { addDays, dayDate, taskPeriod, taskWeeks, weekMonday, weekOf, planWeek, tlw } from "./plan-calc.js";
import { ew } from "./plan-editor.js";

const DRAG_PX = 4;     // a press becomes a drag after this many pixels
const GAP = 8;         // px between the bar and the readout

// The period of a task after a drag of `dw` weeks. edge: "move" | "start" | "end". Kept inside the plan.
export function draggedPeriod(settings, { start, end }, edge, dw) {
  const weeks = settings.weeks;
  const ws = weekOf(settings.start, start), we = weekOf(settings.start, end);
  if (dw === 0) return { start, end };
  if (edge === "move") {
    const d = Math.min(Math.max(dw, Math.min(0, 1 - ws)), Math.max(0, weeks - we));
    return { start: addDays(start, 7 * d), end: addDays(end, 7 * d) };
  }
  if (edge === "start") {
    const k = Math.min(Math.max(ws + dw, 1), Math.max(1, we));
    const s = weekMonday(settings.start, k);
    return { start: s > end ? start : s, end };
  }
  const k = Math.min(Math.max(we + dw, Math.max(1, ws)), weeks);
  const e = addDays(weekMonday(settings.start, k), 4);
  return { start, end: e < start ? start : e };
}

// One keyboard step: move the bar (or, with Shift, its end) by a week; null when it would leave the plan or end
// before the start.
export function keyPeriod(settings, { start, end }, dir, shift) {
  const inPlan = (d) => planWeek(settings, d) !== null;
  if (shift) {
    const e = addDays(end, 7 * dir);
    return e < start || !inPlan(e) ? null : { start, end: e };
  }
  const s = addDays(start, 7 * dir), e = addDays(end, 7 * dir);
  return inPlan(s) && inPlan(e) ? { start: s, end: e } : null;
}

// `plan()` -> the plan as shown; `lang()`; `onTask(code, {start, end}, {debounce})`; `onMilestone(code, patch,
// {debounce})`; `onOpen(kind, code)` (kind "task" | "milestone" | "phase"); `announce(text)`; `hideTip()`;
// `onDragEnd()` (the page draws again what it held back during the drag).
export function ganttEdit({ root, plan, lang, onTask, onMilestone, onOpen, announce, hideTip, onDragEnd = () => {} }) {
  let editing = false;
  let drag = null;
  let suppress = false;  // the click that ends a drag opens nothing
  const readout = el("div", "tl-readout");
  readout.setAttribute("aria-hidden", "true");
  readout.hidden = true;
  document.body.append(readout);
  const hintBar = el("span", "sr-only tl-edit-hint", "");
  hintBar.id = "tl-edit-hint-bar";
  const hintMs = el("span", "sr-only tl-edit-hint", "");
  hintMs.id = "tl-edit-hint-ms";
  root.append(hintBar, hintMs);

  const settings = () => plan().settings;
  const taskOf = (code) => (plan().tasks || []).find((t) => t.code === code);
  const msOf = (code) => (plan().milestones || []).find((m) => m.code === code);
  const barAt = (node) => (node && node.closest ? node.closest(".tl-bar") : null);
  const msAt = (node) => (node && node.closest ? node.closest(".tl-ms") : null);

  function place(target) {
    const r = target.getBoundingClientRect();
    readout.hidden = false;
    const vw = document.documentElement.clientWidth;
    const left = Math.max(GAP, Math.min(vw - readout.offsetWidth - GAP, r.left));
    const top = r.top - readout.offsetHeight - GAP >= 0 ? r.top - readout.offsetHeight - GAP : r.bottom + GAP;
    readout.style.left = left + "px";
    readout.style.top = top + "px";
  }

  const barText = (code, p) => ew("moved", lang(), { c: code, p: taskPeriod(settings(), p, lang()) });
  const msText = (code, date) => {
    const k = planWeek(settings(), date);
    return ew("moved", lang(), { c: code, p: dayDate(date, lang()) + (k === null ? "" : " (" + tlw("w", lang()) + k + ")") });
  };

  // ---- the decoration of a freshly drawn chart ----
  function decorate(chart) {
    const L = lang();
    hintBar.textContent = ew("barHint", L);
    hintMs.textContent = ew("msHint", L);
    root.classList.toggle("tl-editing", editing);
    if (!editing || !chart) return;
    for (const bar of chart.querySelectorAll(".tl-bar")) {
      const a = el("span", "tl-handle tl-handle-start");
      const b = el("span", "tl-handle tl-handle-end");
      a.setAttribute("aria-hidden", "true");
      b.setAttribute("aria-hidden", "true");
      bar.append(a, b);
      bar.setAttribute("aria-describedby", hintBar.id);
    }
    for (const ms of chart.querySelectorAll(".tl-ms")) {
      ms.setAttribute("aria-describedby", hintMs.id);
      const m = msOf(ms.dataset.code);
      const t = el("button", "tl-ms-done");
      t.type = "button";
      t.dataset.code = ms.dataset.code;
      t.dataset.fid = "done:" + ms.dataset.code;
      t.setAttribute("aria-pressed", String(Boolean(m && m.done)));
      t.setAttribute("aria-label", ew("reachedFor", L, { c: ms.dataset.code }));
      t.title = ew("reachedFor", L, { c: ms.dataset.code });
      t.append(icon("check"));
      const wrap = el("span", "tl-ms-wrap");
      ms.replaceWith(wrap);
      wrap.append(ms, t);
    }
    for (const row of chart.querySelectorAll(".tl-row-phase")) {
      const code = row.dataset.phase;
      const b = el("button", "panel-btn tl-phase-edit");
      b.type = "button";
      b.dataset.phase = code;
      b.dataset.fid = "phase:" + code;
      b.setAttribute("aria-label", ew("editPhase", L, { c: code }));
      b.title = ew("editPhase", L, { c: code });
      b.append(icon("edit"));
      row.querySelector(".tl-name").append(b);
    }
  }

  // ---- pointer drag ----
  function onDown(ev) {
    if (!editing || ev.button !== 0 || drag) return;
    const bar = barAt(ev.target);
    const ms = bar ? null : msAt(ev.target);
    if (!bar && !ms) return;
    const node = bar || ms;
    const track = node.closest(".tl-track");
    if (!track) return;
    const col = track.getBoundingClientRect().width / Math.max(1, settings().weeks);
    if (bar) {
      const t = taskOf(bar.dataset.code);
      if (!t) return;
      const edge = ev.target.classList.contains("tl-handle-start") ? "start"
        : ev.target.classList.contains("tl-handle-end") ? "end" : "move";
      drag = { kind: "task", node: bar, code: t.code, edge, x0: ev.clientX, col, from: { start: t.start, end: t.end || t.start },
        to: null, moved: false, column: bar.style.gridColumn, data: [bar.dataset.from, bar.dataset.to] };
    } else {
      const m = msOf(ms.dataset.code);
      if (!m) return;
      drag = { kind: "ms", node: ms, code: m.code, x0: ev.clientX, col, from: m.date, to: null, moved: false };
    }
    try { node.setPointerCapture(ev.pointerId); } catch (e) { /* a synthetic pointer cannot be captured */ }
    document.addEventListener("keydown", onDragKey, true);
  }

  function onMove(ev) {
    if (!drag) return;
    const dx = ev.clientX - drag.x0;
    if (!drag.moved && Math.abs(dx) < DRAG_PX) return;
    drag.moved = true;
    hideTip();
    root.classList.add("tl-dragging");
    const dw = Math.round(dx / drag.col);
    if (drag.kind === "task") {
      const p = draggedPeriod(settings(), drag.from, drag.edge, dw);
      drag.to = p;
      const [a, b] = taskWeeks(settings(), p);
      drag.node.style.gridColumn = a + " / " + (b + 1);
      drag.node.dataset.from = String(a);
      drag.node.dataset.to = String(b);
      readout.textContent = barText(drag.code, p);
    } else {
      const k0 = weekOf(settings().start, drag.from);
      const d = Math.min(Math.max(dw, 1 - k0), settings().weeks - k0);
      drag.to = addDays(drag.from, 7 * d);
      drag.node.style.transform = "translateX(" + d * drag.col + "px)";
      readout.textContent = msText(drag.code, drag.to);
    }
    place(drag.node);
  }

  function endDrag() {
    document.removeEventListener("keydown", onDragKey, true);
    root.classList.remove("tl-dragging");
    readout.hidden = true;
    const d = drag;
    drag = null;
    if (d && d.moved) {
      suppress = true;  // the click of this same release comes before any timer
      setTimeout(() => { suppress = false; }, 0);
    }
    if (d) onDragEnd();
    return d;
  }

  function cancel() {
    const d = endDrag();
    if (!d) return;
    if (d.kind === "task") {
      d.node.style.gridColumn = d.column;
      d.node.dataset.from = d.data[0];
      d.node.dataset.to = d.data[1];
    } else {
      d.node.style.transform = "";
    }
    if (d.moved) announce("");
  }

  function onUp() {
    const d = endDrag();
    if (!d || !d.moved || !d.to) return;
    if (d.kind === "task") {
      if (d.to.start === d.from.start && d.to.end === d.from.end) return;
      announce(barText(d.code, d.to));
      onTask(d.code, d.to, { debounce: false });
    } else {
      if (d.to === d.from) { d.node.style.transform = ""; return; }
      announce(msText(d.code, d.to));
      onMilestone(d.code, { date: d.to }, { debounce: false });
    }
  }

  function onDragKey(ev) {
    if (ev.key === "Escape" && drag) {
      ev.preventDefault();
      ev.stopPropagation();
      cancel();
    }
  }

  // ---- keyboard ----
  function onKey(ev) {
    if (!editing || drag || (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") || ev.altKey || ev.ctrlKey || ev.metaKey) return;
    const dir = ev.key === "ArrowRight" ? 1 : -1;
    const bar = barAt(ev.target);
    if (bar && ev.target === bar) {
      ev.preventDefault();
      const t = taskOf(bar.dataset.code);
      const p = t ? keyPeriod(settings(), { start: t.start, end: t.end || t.start }, dir, ev.shiftKey) : null;
      if (!p) return;
      announce(barText(t.code, p));
      onTask(t.code, p, { debounce: true });
      return;
    }
    const ms = msAt(ev.target);
    if (ms && ev.target === ms && !ev.shiftKey) {
      ev.preventDefault();
      const m = msOf(ms.dataset.code);
      if (!m) return;
      const date = addDays(m.date, 7 * dir);
      if (planWeek(settings(), date) === null) return;
      announce(msText(m.code, date));
      onMilestone(m.code, { date }, { debounce: true });
    }
  }

  // ---- clicks: the editor, the reached toggle ----
  function onClick(ev) {
    if (!editing) return;
    if (suppress) { suppress = false; ev.preventDefault(); ev.stopPropagation(); hideTip(); return; }
    const toggle = ev.target.closest ? ev.target.closest(".tl-ms-done") : null;
    if (toggle && root.contains(toggle)) {
      const m = msOf(toggle.dataset.code);
      if (m) onMilestone(m.code, { done: !m.done }, { debounce: false });
      return;
    }
    const phase = ev.target.closest ? ev.target.closest(".tl-phase-edit") : null;
    if (phase && root.contains(phase)) { onOpen("phase", phase.dataset.phase); return; }
    const bar = barAt(ev.target);
    if (bar && root.contains(bar)) { hideTip(); onOpen("task", bar.dataset.code); return; }
    const ms = msAt(ev.target);
    if (ms && root.contains(ms)) { hideTip(); onOpen("milestone", ms.dataset.code); }
  }

  root.addEventListener("pointerdown", onDown);
  root.addEventListener("pointermove", onMove);
  root.addEventListener("pointerup", onUp);
  root.addEventListener("pointercancel", cancel);
  const onLost = () => { if (drag) onUp(); };
  root.addEventListener("lostpointercapture", onLost);
  root.addEventListener("keydown", onKey);
  root.addEventListener("click", onClick);

  return {
    decorate,
    set(on) { if (!on && drag) cancel(); editing = on; },
    editing: () => editing,
    dragging: () => Boolean(drag),
    destroy() {
      if (drag) cancel();
      root.removeEventListener("pointerdown", onDown);
      root.removeEventListener("pointermove", onMove);
      root.removeEventListener("pointerup", onUp);
      root.removeEventListener("pointercancel", cancel);
      root.removeEventListener("lostpointercapture", onLost);
      root.removeEventListener("keydown", onKey);
      root.removeEventListener("click", onClick);
      readout.remove();
    },
  };
}
