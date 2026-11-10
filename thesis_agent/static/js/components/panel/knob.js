// A rotary knob: a white cap on a black base, an accent mark pointing at the chosen position, and one symbol per
// position OUTSIDE the ring (the label radius token is larger than the ring radius token). role="slider":
// arrow keys and Home/End move it (no wrap), a click turns it one step on (with wrap), a click on a position
// symbol picks that position. A dimmed position ("coming soon") can never be chosen.
import { el } from "../el.js";
import { icon } from "./icons.js";
import { attachTip } from "./tooltip.js";
import { pageLang } from "./words.js";

// positions: [{ value, symbol, words: {en, de}, dim? }]; onChange(value) is called after a user move.
export function knob({ id, words, positions, value, onChange }) {
  const root = el("div", "panel-knob");
  root.dataset.knob = id;
  root.tabIndex = 0;
  root.setAttribute("role", "slider");
  root.setAttribute("aria-valuemin", "0");
  root.setAttribute("aria-valuemax", String(positions.length - 1));
  attachTip(root, words);
  const ring = el("i", "panel-knob-ring");
  const base = el("i", "panel-knob-base");
  const cap = el("i", "panel-knob-cap");
  root.append(ring, base, cap);
  const step = 360 / positions.length;
  const labels = positions.map((p, k) => {
    const detent = el("i", "panel-knob-detent");
    detent.style.setProperty("--panel-angle", k * step + "deg");
    const l = el("span", "panel-knob-pos");
    l.dataset.value = p.value;
    l.dataset.symbol = p.symbol;
    l.style.setProperty("--panel-angle", k * step + "deg");
    l.append(icon(p.symbol));
    attachTip(l, p.words);
    if (p.dim) { l.classList.add("dim"); l.setAttribute("aria-disabled", "true"); }
    l.addEventListener("click", (ev) => {
      ev.stopPropagation();
      if (!p.dim) move(k);
    });
    root.append(detent, l);
    return l;
  });
  let index = Math.max(0, positions.findIndex((p) => p.value === value));

  function paint() {
    const p = positions[index];
    cap.style.setProperty("--panel-angle", index * step + "deg");
    root.setAttribute("aria-valuenow", String(index));
    root.setAttribute("aria-valuetext", p.words[pageLang()]);
    labels.forEach((l, k) => l.classList.toggle("on", k === index));
  }

  function move(k) {
    if (k === index || k < 0 || k >= positions.length || positions[k].dim) return;
    index = k;
    paint();
    onChange(positions[k].value);
  }

  // The nearest usable position in direction `dir` (+1/-1); stays put at the end.
  function next(dir) {
    for (let k = index + dir; k >= 0 && k < positions.length; k += dir) if (!positions[k].dim) return k;
    return index;
  }
  const usable = positions.map((p, k) => (p.dim ? -1 : k)).filter((k) => k >= 0);

  root.addEventListener("click", () => {
    const after = usable.find((k) => k > index);
    move(after === undefined ? usable[0] : after);
  });
  root.addEventListener("keydown", (ev) => {
    const keys = { ArrowRight: () => next(1), ArrowUp: () => next(1), ArrowLeft: () => next(-1), ArrowDown: () => next(-1),
      Home: () => usable[0], End: () => usable[usable.length - 1] };
    if (!keys[ev.key]) return;
    ev.preventDefault();
    move(keys[ev.key]());
  });
  paint();
  return {
    root,
    get: () => positions[index].value,
    // Set from outside (stored value, rollback): no onChange.
    set(v) {
      const k = positions.findIndex((p) => p.value === v);
      if (k >= 0 && !positions[k].dim) { index = k; paint(); }
    },
  };
}
