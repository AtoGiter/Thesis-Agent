// Quick progress entry (spec section 15): a slider and a number field showing the same whole number 0..100.
// Moving one moves the other; nothing is saved while the owner is still choosing. A value is CONFIRMED by Enter
// (either control), by leaving the number field with a changed value, by leaving the slider, or by letting go of
// the slider after a pointer drag: then `onCommit(n)` runs once. Arrow keys (slider steps, number spin steps)
// only change the draft.
// Both controls keep `data-sent` (the value last stored or sent): a control whose value differs from it holds an
// unconfirmed draft, which the page keeps across a redraw WITHOUT saving it. A removed control never saves
// (Chrome fires `change` / `blur` on a focused input when the page removes it); `quietly` (widget-editor.js)
// silences every control while a redraw replaces them.
import { el } from "../el.js";
import { isQuiet } from "./widget-editor.js";

const WHOLE = /^\d{1,3}$/;

export function progressInput({ value, fid, label, sliderLabel, onCommit, onInvalid }) {
  const box = el("div", "tasks-progress");
  const range = el("input", "tasks-range");
  range.type = "range";
  const num = el("input", "tasks-num");
  num.type = "number";
  num.inputMode = "numeric";
  for (const i of [range, num]) {
    i.min = "0";
    i.max = "100";
    i.step = "1";
    i.value = String(value);
    i.dataset.sent = String(value);
  }
  range.dataset.fid = fid + ":range";
  num.dataset.fid = fid + ":num";
  range.setAttribute("aria-label", sliderLabel || label);
  num.setAttribute("aria-label", label);

  range.addEventListener("input", () => { num.value = range.value; });
  num.addEventListener("input", () => { if (WHOLE.test(num.value) && Number(num.value) <= 100) range.value = num.value; });

  function back() {
    range.value = range.dataset.sent;
    num.value = num.dataset.sent;
  }

  function commit(src) {
    if (isQuiet() || !src.isConnected) return;
    const text = src.value.trim();
    if (text === src.dataset.sent) {
      if (src === range) num.value = range.value;  // keep the pair in step
      return;
    }
    const n = WHOLE.test(text) ? Number(text) : NaN;
    if (!(n >= 0 && n <= 100)) {
      back();
      if (onInvalid) onInvalid();
      return;
    }
    range.dataset.sent = num.dataset.sent = String(n);
    range.value = num.value = String(n);
    onCommit(n);
  }

  const onEnter = (src) => (ev) => { if (ev.key === "Enter") { ev.preventDefault(); commit(src); } };
  num.addEventListener("keydown", onEnter(num));
  range.addEventListener("keydown", onEnter(range));
  // leaving the field confirms; `change` is NOT a confirmation (Chrome fires it on every spin step: ArrowUp/Down)
  // a blur because the whole window lost focus (another app, another tab) is not leaving the field
  const onLeave = (src) => () => { if (document.hasFocus()) commit(src); };
  num.addEventListener("blur", onLeave(num));
  range.addEventListener("blur", onLeave(range));
  // a pointer drag ends with `change`: that is a confirmation; a keyboard `change` (each arrow press) is not
  let dragging = false;
  range.addEventListener("pointerdown", () => { dragging = true; });
  range.addEventListener("pointerup", () => { setTimeout(() => { dragging = false; }, 0); });
  range.addEventListener("change", () => { if (dragging) { dragging = false; commit(range); } });

  box.append(range, num);
  return box;
}
