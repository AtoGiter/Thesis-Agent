// The three tables under the timeline (spec section 15), with the owner's own columns: Milestones (Nr., Termin,
// Woche, Was vorliegen muss), Phases at a glance (Phase, Wochen, Zeitraum, Dauer) and Work packages and results
// (Nr., Arbeitspaket, Zeitraum, Ergebnis; grouped by phase), in the plan's language. Plain DOM, textContent only;
// the PDF export (PL5) can build the same tables from the same helpers.
import { el } from "../el.js";
import { dayDate, ddmm, phaseSpan, planTasks, taskWeeks, textOf, tlw, weekOf, weekRange, weeksText } from "./plan-calc.js";

const ENDS = /[.!?…:]$/;
const sentence = (text) => (text && !ENDS.test(text) ? text + "." : text);

function table(cls, heads, lang) {
  const t = el("table", "tl-table " + cls);
  const tr = el("tr");
  for (const key of heads) {
    const th = el("th", null, tlw(key, lang));
    th.scope = "col";
    tr.append(th);
  }
  const thead = el("thead");
  thead.append(tr);
  const tbody = el("tbody");
  t.append(thead, tbody);
  return { t, tbody };
}

function section(titleKey, tableEl, lang, id) {
  const s = el("section", "tl-section");
  const h = el("h3", "tl-h", tlw(titleKey, lang));
  h.id = id;
  s.setAttribute("aria-labelledby", id);
  const box = el("div", "tl-tscroll");
  box.append(tableEl);
  s.append(h, box);
  return s;
}

const cell = (text, cls) => el("td", cls, text);

// "A · Abgrenzung und Ist-Analyse" with the letter plate
function phaseLabel(tag, p, lang) {
  const c = el(tag, "tl-t-phase");
  c.append(el("span", "tl-plate", p.code), document.createTextNode(" · " + textOf(p, "name", lang)));
  return c;
}

export function milestonesTable(plan, lang) {
  const st = plan.settings;
  const { t, tbody } = table("tl-t-ms", ["colNr", "colDate", "colWeek", "colWhat"], lang);
  for (const m of plan.milestones || []) {
    const tr = el("tr");
    tr.dataset.code = m.code;
    tr.dataset.done = m.done ? "1" : "0";
    const what = el("td", "tl-t-what");
    what.append(el("b", null, sentence(textOf(m, "name", lang))));
    const result = textOf(m, "result", lang);
    if (result) what.append(document.createTextNode(" " + sentence(result)));
    tr.append(cell(m.code, "tl-t-code"), cell(dayDate(m.date, lang), "tl-t-date"),
      cell(tlw("w", lang) + weekOf(st.start, m.date), "tl-t-code"), what);
    tbody.append(tr);
  }
  return t;
}

export function phasesTable(plan, lang) {
  const tasks = planTasks(plan);
  const { t, tbody } = table("tl-t-ph", ["colPhase", "colWeeks", "colPeriod", "colDuration"], lang);
  for (const p of plan.phases || []) {
    const ps = phaseSpan(plan, p.code, tasks);
    const tr = el("tr");
    tr.dataset.phase = p.code;
    tr.append(phaseLabel("td", p, lang));
    if (ps) {
      tr.append(cell(weekRange(ps.from, ps.to, tlw("w", lang)), "tl-t-code"),
        cell(ddmm(ps.first) + " " + tlw("to", lang) + " " + ddmm(ps.last), "tl-t-date"),
        cell(weeksText(ps.to - ps.from + 1, lang), "tl-t-date"));
    } else {
      tr.append(cell("–"), cell("–"), cell("–"));
    }
    tbody.append(tr);
  }
  return t;
}

export function packagesTable(plan, lang) {
  const st = plan.settings;
  const tasks = planTasks(plan);
  const { t, tbody } = table("tl-t-wp", ["colNr", "colPackage", "colPeriod", "colResult"], lang);
  for (const p of plan.phases || []) {
    const group = el("tr", "tl-t-group");
    group.dataset.phase = p.code;
    const th = phaseLabel("th", p, lang);
    th.colSpan = 4;
    th.scope = "colgroup";
    group.append(th);
    tbody.append(group);
    for (const task of tasks.filter((x) => x.phase === p.code)) {
      const [a, b] = taskWeeks(st, task);
      const tr = el("tr");
      tr.dataset.code = task.code;
      const when = el("td", "tl-t-when");
      when.append(el("span", "tl-t-weeks", weekRange(a, b, tlw("w", lang))), el("br"),
        el("span", "tl-t-dates", ddmm(task.start) + " " + tlw("to", lang) + " " + ddmm(task.end || task.start)));
      tr.append(cell(task.code, "tl-t-code"), cell(textOf(task, "name", lang), "tl-t-name"), when,
        cell(textOf(task, "result", lang), "tl-t-result"));
      tbody.append(tr);
    }
  }
  return t;
}

// The three sections, in the owner's order.
export function planTables(plan, lang) {
  return [
    section("milestones", milestonesTable(plan, lang), lang, "tl-h-ms"),
    section("phases", phasesTable(plan, lang), lang, "tl-h-ph"),
    section("packages", packagesTable(plan, lang), lang, "tl-h-wp"),
  ];
}
