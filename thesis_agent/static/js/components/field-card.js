import { el } from "./el.js";
import { evidenceWindow } from "./evidence-window.js";

export const NOT_STATED = "Not stated in this paper.";

export function fieldCard(f) {
  const box = el("div", "field");
  box.append(el("div", "fname", f.label || f.name.replace(/_/g, " ")), el("p", "fq", f.question));
  if (!f.value) { box.append(el("p", "fval none", NOT_STATED)); return box; }
  box.append(el("p", "fval", f.value));
  if (f.evidence.length) box.append(evidenceWindow(f.evidence));
  return box;
}

export function limitationsCard(items) {
  const box = el("div", "field");
  box.append(el("div", "fname", "Limitations"),
    el("p", "fq", "What the authors name (or the passage implies) as weaknesses or assumptions."));
  items.forEach((c) => {
    const item = el("div", "lim-item");
    item.append(el("p", "fval", c.value + "  [" + c.kind + "]"));
    item.append(evidenceWindow(c.evidence && c.evidence.length ? c.evidence : [{ quote: c.quote, page: c.page }]));
    box.append(item);
  });
  return box;
}
