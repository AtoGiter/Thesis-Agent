// The timeline's Gantt chart and its legend (spec section 15). Geometry comes from the plan only: one column per
// plan week (any number), the month row from the weeks' Mondays, the non-working weeks as a darker band, the
// milestone row with diamonds (reached ones in the accent), one row per phase (letter plate and a thin phase
// bar) followed by its work packages (bars filled with the phase's PATTERN, never a colour, and an accent
// progress fill), and the dashed today marker. Bars and milestones are buttons (keyboard), each with a tooltip
// and the same text as its accessible name. Words are allowed on this page; all text is set with textContent.
//
// Seams for later tasks: every bar and milestone carries data-code / data-from / data-to (edit mode, PL4 moves
// them); the arithmetic lives in plan-calc.js (the PDF export, PL5, reuses it).
import { el } from "../el.js";
import { setTip } from "./gantt-tip.js";
import { ddmm, dayMonth, milestoneTip, monthSpans, patternOf, phaseSpan, planTasks, taskTip, taskWeeks, textOf, tipLabel,
  tlw, todayShare, weekMonday, weekOf, isoWeek, monthText } from "./plan-calc.js";

const span = (node, a, b) => { node.style.gridColumn = a + " / " + (b + 1); return node; };

function row(cls, nameParts, trackParts, data = {}) {
  const r = el("div", "tl-row " + cls);
  Object.assign(r.dataset, data);
  const name = el("div", "tl-name");
  name.append(...nameParts);
  const track = el("div", "tl-track");
  track.append(...trackParts);
  r.append(name, track);
  return r;
}

const plate = (code) => el("span", "tl-plate", code);

// The phase code -> its pattern (by phase order: the 7th phase starts the list again).
export function phasePatterns(plan) {
  return new Map((plan.phases || []).map((p, i) => [p.code, patternOf(i)]));
}

// A small bar drawn with a pattern (legend, tables).
export function patternSwatch(pattern) {
  const s = el("span", "tl-sw tl-sw-bar tl-pat-" + pattern);
  s.setAttribute("aria-hidden", "true");
  s.append(el("span", "tl-pat"));
  return s;
}

// The chart inside its horizontal scroll box. `today`: "YYYY-MM-DD" (the browser clock).
export function ganttChart(plan, { lang, today }) {
  const st = plan.settings;
  const weeks = Math.max(1, Number(st.weeks) || 1);
  const tasks = planTasks(plan);
  const patterns = phasePatterns(plan);
  const w = tlw("w", lang);

  const chart = el("div", "tl-chart");
  // the non-working weeks: one band each, over the full height of the chart
  const bands = el("div", "tl-bands");
  bands.setAttribute("aria-hidden", "true");
  for (const k of [...new Set(st.non_working_weeks || [])].filter((n) => n >= 1 && n <= weeks).sort((a, b) => a - b)) {
    const b = el("span", "tl-band");
    b.dataset.week = String(k);
    b.style.setProperty("--panel-tl-at", String(k));
    bands.append(b);
  }

  // month row
  const months = monthSpans(st.start, weeks).map((m) => {
    const s = span(el("span", "tl-month", monthText(m.year, m.month, lang)), m.from, m.to);
    s.dataset.from = String(m.from);
    s.dataset.to = String(m.to);
    return s;
  });
  const monthRow = row("tl-row-month", [], months);
  monthRow.setAttribute("aria-hidden", "true");

  // week row: W-number, Monday, calendar week
  const weekCells = [];
  for (let k = 1; k <= weeks; k += 1) {
    const mon = weekMonday(st.start, k);
    const c = span(el("span", "tl-week"), k, k);
    c.dataset.week = String(k);
    c.append(el("b", "tl-wn", w + k), el("span", "tl-wd", dayMonth(mon)), el("span", "tl-kw", tlw("cw", lang) + isoWeek(mon)));
    weekCells.push(c);
  }
  const weekRow = row("tl-row-week", [el("span", "tl-colhead", tlw("colPackage", lang))], weekCells);
  weekRow.setAttribute("aria-hidden", "true");

  const body = el("div", "tl-body");

  // milestone row: the milestones of one week share a cell
  const byWeek = new Map();
  for (const m of plan.milestones || []) {
    const k = Math.min(Math.max(weekOf(st.start, m.date), 1), weeks);
    if (!byWeek.has(k)) byWeek.set(k, []);
    byWeek.get(k).push(m);
  }
  const msCells = [...byWeek.entries()].sort((a, b) => a[0] - b[0]).map(([k, list]) => {
    const cell = span(el("div", "tl-ms-cell"), k, k);
    cell.dataset.week = String(k);
    for (const m of list) {
      const b = el("button", "tl-ms");
      b.type = "button";
      b.dataset.code = m.code;
      b.dataset.done = m.done ? "1" : "0";
      b.dataset.week = String(k);
      b.append(el("span", "tl-ms-mark"), el("span", "tl-ms-code", m.code));
      const tip = milestoneTip(st, m, lang);
      setTip(b, tip, tipLabel(tip));
      cell.append(b);
    }
    return cell;
  });
  body.append(row("tl-row-ms", [el("span", "tl-pname", tlw("milestones", lang))], msCells));

  // phases and their work packages
  for (const p of plan.phases || []) {
    const pattern = patterns.get(p.code);
    const ps = phaseSpan(plan, p.code, tasks);
    const parts = [];
    if (ps) {
      const pbar = span(el("span", "tl-pbar"), ps.from, ps.to);
      pbar.dataset.from = String(ps.from);
      pbar.dataset.to = String(ps.to);
      pbar.setAttribute("aria-hidden", "true");
      parts.push(pbar);
    }
    const name = el("span", "tl-pl");
    name.append(plate(p.code), el("span", "tl-pname", textOf(p, "name", lang)));
    body.append(row("tl-row-phase", [name], parts, { phase: p.code }));
    for (const t of tasks.filter((x) => x.phase === p.code)) {
      const [a, b] = taskWeeks(st, t);
      const bar = span(el("button", "tl-bar tl-pat-" + pattern), a, b);
      bar.type = "button";
      Object.assign(bar.dataset, { code: t.code, phase: p.code, pattern, from: String(a), to: String(b) });
      const fill = el("span", "tl-fill");
      fill.style.setProperty("--panel-tl-progress", String(Math.min(100, Math.max(0, Number(t.progress) || 0))));
      bar.append(el("span", "tl-pat"), fill);
      const tip = taskTip(st, t, lang);
      setTip(bar, tip, tipLabel(tip));
      body.append(row("tl-row-task", [el("span", "tl-tid", t.code), el("span", "tl-tname", textOf(t, "name", lang))],
        [bar], { code: t.code, phase: p.code }));
    }
  }

  // today: a dashed accent line from the milestone row down, placed from the browser clock; hidden outside
  const share = todayShare(st.start, weeks, today);
  const mark = el("div", "tl-today");
  mark.dataset.day = today;
  mark.setAttribute("aria-hidden", "true");
  mark.append(el("span", "tl-today-label", tlw("today", lang) + " " + ddmm(today)));
  if (share === null) mark.hidden = true;
  else mark.style.setProperty("--panel-tl-today", String(share));
  body.append(mark);

  chart.append(bands, monthRow, weekRow, body);
  const wrap = el("div", "tl-wrap");
  wrap.style.setProperty("--panel-tl-weeks", String(weeks));
  wrap.append(chart);
  const scroll = el("div", "tl-scroll");
  scroll.setAttribute("role", "group");
  scroll.setAttribute("aria-label", tlw("scroll", lang));
  scroll.append(wrap);
  return scroll;
}

// The legend: bar, milestone (open / reached), non-working band, today, progress, and each phase's pattern.
export function ganttLegend(plan, lang) {
  const key = (sw, word) => {
    const k = el("span", "tl-key");
    k.append(sw, el("span", null, word));
    return k;
  };
  const sw = (cls) => {
    const s = el("span", "tl-sw " + cls);
    s.setAttribute("aria-hidden", "true");
    return s;
  };
  const reached = sw("tl-sw-ms tl-sw-done");
  const legend = el("div", "tl-legend");
  legend.append(
    key(patternSwatch("solid"), tlw("keyBar", lang)),
    key(sw("tl-sw-ms"), tlw("keyMilestone", lang)),
    key(reached, tlw("keyReached", lang)),
    key(sw("tl-sw-band"), tlw("keyBand", lang)),
    key(sw("tl-sw-today"), tlw("keyToday", lang)),
    key(sw("tl-sw-progress"), tlw("keyProgress", lang)));
  const phases = el("div", "tl-legend tl-legend-phases");
  phases.setAttribute("aria-label", tlw("keyPhases", lang));
  phases.setAttribute("role", "group");
  const patterns = phasePatterns(plan);
  for (const p of plan.phases || []) {
    const k = el("span", "tl-key tl-key-phase");
    k.dataset.phase = p.code;
    k.append(plate(p.code), patternSwatch(patterns.get(p.code)), el("span", "tl-key-name", textOf(p, "name", lang)));
    phases.append(k);
  }
  const box = el("div", "tl-legends");
  box.append(legend, phases);
  return box;
}
