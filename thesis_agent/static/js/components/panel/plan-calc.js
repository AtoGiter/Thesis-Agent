// The plan's date and week arithmetic (spec section 15), shared by the timeline page, its later edit mode (PL4)
// and the PDF export (PL5). Pure functions: no DOM, no clock (except localToday, which reads the one it is given).
// Dates are "YYYY-MM-DD" strings counted as whole UTC days, so no time zone or summer time can move a week.
// The rules mirror thesis_agent/store/plan.py (week_of, week_monday, iso_week); tests check both agree.
import { TIMELINE_WORDS } from "./words.js";

const DAY_MS = 86400000;
const ISO = /^(\d{4})-(\d{2})-(\d{2})$/;
const pad = (n) => String(n).padStart(2, "0");

// The six bar fills that tell the phases apart (no colours); a 7th phase starts the list again.
export const PATTERNS = ["solid", "hatch", "dots", "cross", "double", "wide"];
export const patternOf = (index) => PATTERNS[((index % PATTERNS.length) + PATTERNS.length) % PATTERNS.length];

// "YYYY-MM-DD" -> whole days since 1970-01-01 (NaN for anything else).
export function dayNumber(iso) {
  const m = ISO.exec(iso || "");
  return m ? Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])) / DAY_MS : NaN;
}

export function isoOfDay(n) {
  const d = new Date(n * DAY_MS);
  return d.getUTCFullYear() + "-" + pad(d.getUTCMonth() + 1) + "-" + pad(d.getUTCDate());
}

export const addDays = (iso, n) => isoOfDay(dayNumber(iso) + n);

// Today in the browser's own calendar (tests fix the browser clock).
export function localToday(now = new Date()) {
  return now.getFullYear() + "-" + pad(now.getMonth() + 1) + "-" + pad(now.getDate());
}

// Project week of a day: W1 is the week that starts on the plan's start Monday.
export const weekOf = (start, iso) => Math.floor((dayNumber(iso) - dayNumber(start)) / 7) + 1;
export const weekMonday = (start, k) => addDays(start, (k - 1) * 7);

// Calendar week (ISO 8601), shown as KW / CW.
export function isoWeek(iso) {
  const n = dayNumber(iso);
  const weekday = (new Date(n * DAY_MS).getUTCDay() + 6) % 7;  // Monday 0
  const thursday = n - weekday + 3;
  const year = new Date(thursday * DAY_MS).getUTCFullYear();
  return Math.floor((thursday - Date.UTC(year, 0, 1) / DAY_MS) / 7) + 1;
}

// 0 = Sunday ... 6 = Saturday
export const weekday = (iso) => new Date(dayNumber(iso) * DAY_MS).getUTCDay();

// "05.10." and "05.10.2026"
export function ddmm(iso) {
  const m = ISO.exec(iso || "");
  return m ? m[3] + "." + m[2] + "." : "–";
}
// "05.10" (the week row, as in the owner's original: no trailing dot)
export function dayMonth(iso) {
  const m = ISO.exec(iso || "");
  return m ? m[3] + "." + m[2] : "–";
}
export function ddmmyyyy(iso) {
  const m = ISO.exec(iso || "");
  return m ? m[3] + "." + m[2] + "." + m[1] : "–";
}

// "W1–2", or "W19" for a single week.
export const weekRange = (a, b, w = "W") => (a === b ? w + a : w + a + "–" + b);

// The weeks [from, to] a task covers, kept inside the plan (1..weeks).
export function taskWeeks(settings, t) {
  const clamp = (k) => Math.min(Math.max(k, 1), settings.weeks);
  const a = clamp(weekOf(settings.start, t.start));
  return [a, Math.max(a, clamp(weekOf(settings.start, t.end || t.start)))];
}

// The project week of a day when it lies inside the plan (1..weeks), else null.
export function planWeek(settings, iso) {
  const k = weekOf(settings.start, iso);
  return k >= 1 && k <= settings.weeks ? k : null;
}

// Whether a task's whole period lies inside the plan (bars are clamped to the plan; the texts say so instead).
export const taskInPlan = (settings, t) => planWeek(settings, t.start) !== null && planWeek(settings, t.end || t.start) !== null;

// The plan's work packages (kind "plan") in phase order, then in their own order. Free tasks stay out.
export function planTasks(plan) {
  const order = new Map((plan.phases || []).map((p, i) => [p.code, i]));
  return (plan.tasks || [])
    .filter((t) => t.kind === "plan" && order.has(t.phase) && !Number.isNaN(dayNumber(t.start)))
    .map((t, i) => ({ t, i }))
    .sort((x, y) => order.get(x.t.phase) - order.get(y.t.phase) || x.i - y.i)
    .map((x) => x.t);
}

// A phase's span from its work packages: first start, last end and their weeks; null without any.
export function phaseSpan(plan, code, tasks = planTasks(plan)) {
  const own = tasks.filter((t) => t.phase === code);
  if (!own.length) return null;
  const first = own.map((t) => t.start).sort()[0];
  const last = own.map((t) => t.end || t.start).sort().pop();
  const [a] = taskWeeks(plan.settings, { start: first, end: first });
  const [, b] = taskWeeks(plan.settings, { start: last, end: last });
  return { first, last, from: a, to: Math.max(a, b) };
}

// The month row: runs of weeks whose Monday falls in the same month. [{year, month (1-12), from, to}]
export function monthSpans(start, weeks) {
  const out = [];
  for (let k = 1; k <= weeks; k += 1) {
    const m = ISO.exec(weekMonday(start, k));
    const year = Number(m[1]), month = Number(m[2]);
    const last = out[out.length - 1];
    if (last && last.year === year && last.month === month) last.to = k;
    else out.push({ year, month, from: k, to: k });
  }
  return out;
}

// Where today sits in the plan span, 0 (the start Monday) up to just under 1 (the last Sunday); null outside.
export function todayShare(start, weeks, today) {
  const days = dayNumber(today) - dayNumber(start);
  const span = weeks * 7;
  if (!(days >= 0 && days < span)) return null;
  return days / span;
}

// ---- words of the plan (the page's own language switch, not the interface language) ----

export const tlw = (key, lang) => {
  const pair = TIMELINE_WORDS[key];
  return pair ? pair[lang] ?? pair.en : "";
};

// The plan's own text in a language, else the other language: field("name", obj, "de") -> obj.name_de.
export function textOf(obj, field, lang) {
  if (!obj) return "";
  const other = lang === "de" ? "en" : "de";
  return String(obj[field + "_" + lang] || obj[field + "_" + other] || "");
}

const percent = (n, lang) => (lang === "de" ? n + " %" : n + "%");

// "W1–2 · 05.10. bis 16.10." (the period of a work package, as in the owner's plan); a period that reaches
// outside the plan shows its real dates and says so, never a clamped week number.
export function taskPeriod(settings, t, lang) {
  const dates = ddmm(t.start) + " " + tlw("to", lang) + " " + ddmm(t.end || t.start);
  if (!taskInPlan(settings, t)) return dates + " · " + tlw("outside", lang);
  const [a, b] = taskWeeks(settings, t);
  return weekRange(a, b, tlw("w", lang)) + " · " + dates;
}

// The week of a task in the tables: "W1–2", or "outside the plan".
export function taskWeekText(settings, t, lang) {
  if (!taskInPlan(settings, t)) return tlw("outside", lang);
  const [a, b] = taskWeeks(settings, t);
  return weekRange(a, b, tlw("w", lang));
}

// The week of a milestone in the tables: "W2", or "outside the plan".
export function milestoneWeekText(settings, m, lang) {
  const k = planWeek(settings, m.date);
  return k === null ? tlw("outside", lang) : tlw("w", lang) + k;
}

// "Fr., 16.10.2026"
export function dayDate(iso, lang) {
  const days = TIMELINE_WORDS.weekdays[lang] || TIMELINE_WORDS.weekdays.en;
  return days[weekday(iso)] + ", " + ddmmyyyy(iso);
}

// The three parts of a tooltip (and of the accessible name): title, period, result.
export function taskTip(settings, t, lang) {
  return {
    title: t.code + " · " + textOf(t, "name", lang),
    period: taskPeriod(settings, t, lang) + " · " + percent(Math.round(Number(t.progress) || 0), lang),
    result: textOf(t, "result", lang),
  };
}

// "Fr., 16.10.2026 (Ende W2)" on a Friday, else "Mi., 14.10.2026 (W2)"; outside the plan: "... · outside the plan".
export function milestoneTip(settings, m, lang) {
  const k = planWeek(settings, m.date);
  let period = dayDate(m.date, lang);
  if (k === null) period += " · " + tlw("outside", lang);
  else period += " (" + (weekday(m.date) === 5 ? tlw("endOf", lang) + " " : "") + tlw("w", lang) + k + ")";
  if (m.done) period += " · " + tlw("reached", lang);
  return { title: m.code + " · " + textOf(m, "name", lang), period, result: textOf(m, "result", lang) };
}

// "title. period. result" (the aria-label carries exactly what the tooltip shows)
export const tipLabel = (tip) => [tip.title, tip.period, tip.result].filter(Boolean).join(". ");

// "5 Wochen" / "1 week"
export const weeksText = (n, lang) => n + " " + tlw(n === 1 ? "week" : "weeks", lang);

// "Okt 2026"
export const monthText = (year, month, lang) => (TIMELINE_WORDS.months[lang] || TIMELINE_WORDS.months.en)[month - 1] + " " + year;
