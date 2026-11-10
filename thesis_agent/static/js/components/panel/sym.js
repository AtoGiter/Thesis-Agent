// Words on the old pages, symbols on the control panel. A shared card renders BOTH forms and panel.css shows one:
// `.word-only` (hidden on the panel; its symbol carries the word as aria-label and tooltip), `.word-sr` (only
// visually hidden on the panel, so live regions keep reading it; its symbol is decoration) and `.sym-only` (hidden
// everywhere except on the panel). Owner data is marked `data-data` so the panel's "no words" check can tell it apart.
import { el } from "../el.js";
import { icon } from "./icons.js";
import { attachTip } from "./tooltip.js";
import { CARD_WORDS } from "./words.js";

export function wordOnly(text, sr = false) { return el("span", sr ? "word-sr" : "word-only", text); }

// A symbol shown only on the panel. `decorative`: its word is read elsewhere (aria-hidden); otherwise role="img"
// with the word as its name. `focusable`: a keyboard user can reach it to see the tooltip.
export function symOnly(name, words, { decorative = false, focusable = false } = {}) {
  const s = el("span", "sym-only");
  s.dataset.symbol = name;
  s.append(icon(name));
  attachTip(s, words);
  if (decorative) s.setAttribute("aria-hidden", "true");
  else s.setAttribute("role", "img");
  if (focusable && !decorative) s.tabIndex = 0;
  return s;
}

// A word on the old pages / its symbol on the panel.
export function both(text, name, words, opts = {}) {
  return [wordOnly(text, !!opts.sr), symOnly(name, words || { en: text, de: text }, { ...opts, decorative: !!opts.sr })];
}

// The owner's data (answers, titles, quotes, numbers): visible words everywhere.
export function data(tag, cls, text) {
  const e = el(tag, cls, text);
  e.dataset.data = "";
  return e;
}

// An error is a reason, not a label: a plain sentence, with a cross symbol (panel) and role="alert".
export function errorLine(text, cls = "ask-error", tag = "p") {
  const e = el(tag, cls);
  e.setAttribute("role", "alert");
  e.append(symOnly("cross", CARD_WORDS.error, { decorative: true }), el("span", "error-text", text));
  return e;
}

// A button whose face is a word on the old pages and a symbol on the panel; its name is always the word. The word
// stays a direct text node (so `button:text-is('Yes')` keeps matching); on the panel `.sym-button` shrinks it to
// nothing (font-size 0) and shows the symbol.
export function symButton(text, name, words, cls = null) {
  const b = el("button", cls ? cls + " sym-button" : "sym-button");
  b.type = "button";
  b.append(document.createTextNode(text), symOnly(name, words, { decorative: true }));
  attachTip(b, words);
  return b;
}
