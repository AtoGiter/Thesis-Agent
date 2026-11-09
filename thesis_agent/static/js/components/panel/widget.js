// Shared pieces of a dashboard widget (spec sections 11 and 13): the words in the page language, numbers without
// leading zeros (and never NaN or Infinity), units, the "missing input" reason and the card around a widget.
// Words are allowed inside the widgets; everything is set with textContent / setAttribute, never parsed as markup.
import { el } from "../el.js";
import { DASH_WORDS, MISSING_FALLBACK, MISSING_WORDS, UNIT_WORDS, pageLang } from "./words.js";

export const DASH = "–";  // shown when there is no number

// One word pair -> the page language (a plain string stays as it is; null/undefined -> "").
export function pick(pair, lang = pageLang()) {
  if (pair === null || pair === undefined) return "";
  if (typeof pair === "string") return pair;
  return String(pair[lang] ?? pair.en ?? "");
}

export const word = (key, lang = pageLang()) => pick(DASH_WORDS[key], lang);

export function isNum(v) { return typeof v === "number" && Number.isFinite(v); }

// 7 -> "7", 25.0 -> "25", 104.5 -> "104.5" ("104,5" in German), 1.25 -> "1.25"; anything not a finite number -> "–".
export function fmt(v, lang = pageLang()) {
  if (!isNum(v)) return DASH;
  return new Intl.NumberFormat(lang === "de" ? "de-DE" : "en-US", { maximumFractionDigits: 2 }).format(v);
}

// The widget title: the owner's label, else the catalog title in the page language.
export function title(w, lang = pageLang()) {
  return w.label || (lang === "de" ? w.title_de : w.title_en) || w.title_en || w.key || "";
}

// The visible unit mark: "%", "/wk" or a word in the page language ("papers" / "Paper").
export function unitMark(w, lang = pageLang()) { return pick(w.unit, lang).trim(); }

// The unit spelled out for screen readers ("percent", "per week", "papers").
export function unitSpoken(w, lang = pageLang()) {
  const mark = unitMark(w, lang);
  return UNIT_WORDS[mark] ? pick(UNIT_WORDS[mark], lang) : mark;
}

// The missing-input reason (a code from the API) in words; an unknown code gets a plain generic word.
export function reason(w, lang = pageLang()) {
  const code = w.value && w.value.missing;
  if (!code) return "";
  return pick(Object.hasOwn(MISSING_WORDS, code) ? MISSING_WORDS[code] : MISSING_FALLBACK, lang);
}

// The one-line hint: the missing-input reason, else the catalog hint, else a manual widget's note (the owner's data).
export function hint(w, lang = pageLang()) {
  return reason(w, lang) || pick(w.hint, lang) || (w.manual_note ? String(w.manual_note) : "");
}

// The card: title and one-line hint (the reason, italic, when an input is missing); dimmed by opacity only.
export function card(w, display, lang = pageLang()) {
  const root = el("div", "dash-widget dash-w-" + display + (reason(w, lang) ? " dim" : ""));
  root.dataset.key = w.key;
  root.dataset.display = display;
  const head = el("div", "dash-text");
  head.append(el("div", "dash-title", title(w, lang)), el("div", "dash-hint", hint(w, lang)));
  return { root, head };
}
