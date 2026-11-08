// A lever switch: a white thumb on a black track, a lamp above it and its symbol below. role="switch" with
// aria-checked; Space, Enter and a click toggle it. `locked` (shown on, dashed track) and `dim` ("coming soon")
// are aria-disabled: they stay focusable so the tooltip can say why, and never change.
import { el } from "../el.js";
import { icon } from "./icons.js";
import { attachTip } from "./tooltip.js";

export function lever({ id, symbol, words, checked = false, locked = false, dim = false, onChange }) {
  const root = el("div", "panel-lever");
  root.dataset.lever = id;
  root.tabIndex = 0;
  root.setAttribute("role", "switch");
  attachTip(root, words);
  if (locked) root.classList.add("lock");
  if (dim) root.classList.add("dim");
  if (locked || dim) root.setAttribute("aria-disabled", "true");
  const sym = el("span", "panel-lever-sym");
  sym.append(icon(symbol));
  root.append(el("i", "panel-led"), el("i", "panel-pill"), sym);
  let on = checked;

  function paint() {
    root.setAttribute("aria-checked", on ? "true" : "false");
    root.classList.toggle("on", on);
  }

  function flip() {
    if (locked || dim) return;
    on = !on;
    paint();
    onChange(on);
  }
  root.addEventListener("click", flip);
  root.addEventListener("keydown", (ev) => {
    if (ev.key !== " " && ev.key !== "Enter") return;
    ev.preventDefault();
    flip();
  });
  paint();
  return {
    root,
    get: () => on,
    set(v) { if (!locked && !dim) { on = !!v; paint(); } },
  };
}
