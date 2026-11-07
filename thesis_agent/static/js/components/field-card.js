import { el } from "./el.js";
import { evidenceWindow } from "./evidence-window.js";
import { ownNoteBar, reviewBar, reviewState } from "./review-bar.js";

export const NOT_STATED = "Not stated in this paper.";

// ctx = {runId, reload}: where a review is saved and how to refresh the page afterwards.
export function fieldCard(f, ctx) {
  const box = el("div", "field");
  const key = "f:" + f.name;
  box.dataset.card = key;
  box.append(el("div", "fname", f.label || f.name.replace(/_/g, " ")), el("p", "fq", f.question));
  if (!f.value) {
    if (!f.own_note) box.append(el("p", "fval none", NOT_STATED));
    if (ctx) box.append(ownNoteBar(f, key, ctx.runId, ctx.reload));
    return box;
  }
  box.append(el("p", "fval", f.value));
  if (ctx) box.append(reviewState(f));
  if (f.evidence.length) box.append(evidenceWindow(f.evidence));
  if (ctx && f.claim_id) box.append(reviewBar({ claim_id: f.claim_id, value: f.value, label: f.label || f.name, key }, ctx.reload));
  return box;
}

export function limitationsCard(items, ctx) {
  const box = el("div", "field");
  box.append(el("div", "fname", "Limitations"),
    el("p", "fq", "What the authors name (or the passage implies) as weaknesses or assumptions."));
  items.forEach((c, i) => {
    const item = el("div", "lim-item");
    item.dataset.card = "l:" + i;
    item.append(el("p", "fval", c.value + "  [" + c.kind + "]"));
    if (ctx) item.append(reviewState(c));
    item.append(evidenceWindow(c.evidence && c.evidence.length ? c.evidence : [{ quote: c.quote, page: c.page }]));
    if (ctx) item.append(reviewBar({ claim_id: c.claim_id, value: c.value, label: "limitation", key: "l:" + i }, ctx.reload));
    box.append(item);
  });
  return box;
}
