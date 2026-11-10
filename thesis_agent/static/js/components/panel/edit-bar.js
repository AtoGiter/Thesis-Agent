// Edit mode of a dashboard (spec section 11; task D3): the pencil symbol that toggles it (a symbol with its word in
// the tooltip, because it sits on the panel), the strip shown inside the dashboard while editing ("Add widget",
// "Reset dashboard" with an explicit confirmation step) and that confirmation step, shared by every destructive
// action of the dashboard (reset, delete a manual widget, delete a custom Project data field). Words are allowed
// here (inside the dashboard); everything is built with textContent / setAttribute only.
import { el } from "../el.js";
import { icon } from "./icons.js";
import { attachTip } from "./tooltip.js";
import { CONTROL_WORDS, pageLang } from "./words.js";
import { word } from "./widget.js";

// "{t}" / "{f}" in a word -> the given texts (data stays text: it is only ever put into textContent / attributes).
export function says(key, lang, parts = {}) {
  return word(key, lang).replace(/\{(\w)\}/g, (m, k) => (k in parts ? String(parts[k]) : m));
}

// A failed request in one plain sentence: no answer at all -> "Could not reach the server"; a server fault (5xx)
// -> "Something went wrong"; a refusal (4xx) -> the server's own plain message (validation rules live there).
export function plain(e, lang = pageLang()) {
  if (!e || e.status === undefined) return word("offline", lang);
  return e.status >= 500 ? word("serverError", lang) : e.message;
}

// A plain button with words; `act` names it for tests and for focus restore.
export function textButton(text, cls, label) {
  const b = el("button", cls, text);
  b.type = "button";
  if (label) b.setAttribute("aria-label", label);
  return b;
}

// The pencil: aria-pressed tells whether edit mode is on.
export function editToggle(onToggle) {
  const b = el("button", "panel-btn dash-edit-toggle");
  b.type = "button";
  b.append(icon("edit"));
  attachTip(b, CONTROL_WORDS.editDash);
  b.setAttribute("aria-pressed", "false");
  b.addEventListener("click", () => onToggle());
  return {
    root: b,
    set(on) { b.setAttribute("aria-pressed", String(on)); b.classList.toggle("on", on); },
  };
}

// The confirmation step: a question, "Yes, ..." and "Cancel". Cancel is focused first (a stray Enter cannot
// confirm); Escape, Cancel or Yes takes it away and gives the focus back to `back`. `onYes` runs once. `fid` names
// the two buttons so a redraw can give the focus back to the same one.
export function confirmStep({ question, yes, lang, onYes, onDone, back, fid }) {
  const box = el("div", "dash-confirm");
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", question);
  const q = el("span", "dash-confirm-q", question);
  const ok = textButton(yes, "dash-btn dash-confirm-yes");
  const no = textButton(word("cancel", lang), "dash-btn dash-confirm-no");
  if (fid) { ok.dataset.fid = fid + "-yes"; no.dataset.fid = fid + "-no"; }
  let done = false;
  function finish(refocus) {
    if (done) return;
    done = true;
    box.remove();
    if (onDone) onDone();
    if (refocus && back && back.isConnected) back.focus();
  }
  // after either answer the focus goes back to the control that asked (never to <body>)
  ok.addEventListener("click", () => { finish(true); onYes(); });
  no.addEventListener("click", () => finish(true));
  box.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); finish(true); }
  });
  box.append(q, ok, no);
  return { root: box, focus: () => no.focus(), cancel: () => finish(false) };
}

// The strip at the top of a dashboard in edit mode. `onAdd(button)` opens the catalog; `onReset()` resets.
export function editStrip({ lang = pageLang(), onAdd, onReset, message }) {
  const strip = el("div", "dash-edit-strip");
  const add = textButton("", "dash-btn dash-add");
  add.append(icon("plus"), el("span", null, word("addWidget", lang)));
  add.addEventListener("click", () => onAdd(add));
  const reset = textButton(word("resetDash", lang), "dash-btn dash-reset");
  let step = null;
  reset.addEventListener("click", () => {
    if (step) { step.focus(); return; }
    step = confirmStep({ question: word("resetAsk", lang), yes: word("resetYes", lang), lang, back: reset,
      onYes: () => onReset(), onDone: () => { step = null; reset.hidden = false; } });
    reset.hidden = true;
    reset.after(step.root);
    step.focus();
  });
  strip.append(add, reset);
  if (message) {
    const m = el("p", "dash-strip-msg", message);
    m.setAttribute("role", "alert");
    strip.append(m);
  }
  return strip;
}
