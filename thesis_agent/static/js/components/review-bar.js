// Approve / Edit / Add note under an answer. A review never replaces the model's answer: the page shows the
// effective value and keeps "model said: …" one click away. All text goes in with textContent (see el.js).
import { patch, post } from "../api.js";
import { chip } from "./chip.js";
import { el } from "./el.js";

let counter = 0;
const SAVED_BUT = "Saved, but refreshing failed. Reload the page.";

// The save is done; only the redraw may fail. That never re-enables Save or Approve, so a retry cannot write twice.
async function refreshed(reload, key, message, origin, err) {
  try { await reload(key, message, origin); } catch { err.textContent = SAVED_BUT; }
}

// A labelled textarea with Save / Cancel. Escape cancels. onSave(text) may throw; the message is shown.
function textForm(label, initial, onSave, onClose) {
  const form = el("div", "review-form");
  const id = "review-text-" + ++counter;
  const lab = el("label", null, label); lab.htmlFor = id;
  const area = el("textarea"); area.id = id; area.rows = 3; area.value = initial;
  const err = el("span", "review-error"); err.setAttribute("role", "alert");
  const save = el("button", "primary", "Save");
  const cancel = el("button", null, "Cancel");
  save.addEventListener("click", async () => {
    save.disabled = true; err.textContent = "";
    try { await onSave(area.value); }
    catch (e) { err.textContent = e.message; save.disabled = false; }
  });
  cancel.addEventListener("click", onClose);
  form.addEventListener("keydown", (ev) => { if (ev.key === "Escape") { ev.stopPropagation(); onClose(); } });
  form.append(lab, area, el("div", "review-actions"), err);
  form.children[2].append(save, cancel);
  queueMicrotask(() => area.focus());
  return form;
}

// Shows the chips, the model's original and the note for an answered claim.
export function reviewState(c) {
  const wrap = el("div", "review-state");
  if (c.review === "edited") wrap.append(chip("edited", "(edited by you)"));
  if (c.review === "approved") wrap.append(chip("approved", "approved"));
  if (c.value !== c.model_value) {
    const d = el("details", "model-said");
    d.append(el("summary", null, "model said: " + c.model_value));
    wrap.append(d);
  }
  if (c.note) {
    const n = el("p", "review-note");
    n.append(el("strong", null, "Your note:"), " ", c.note);
    wrap.append(n);
  }
  return wrap;
}

// c: {claim_id, value, label}; reload(): called after a save so counts and labels stay right.
export function reviewBar(c, reload) {
  const bar = el("div", "review-bar");
  const row = el("div", "review-actions");
  const err = el("span", "review-error"); err.setAttribute("role", "alert");
  const mk = (text) => {
    const b = el("button", null, text);
    b.setAttribute("aria-label", text + ": " + c.label);
    b.dataset.focusKey = c.key + ":" + text.toLowerCase().replace(" ", "-");
    return b;
  };
  const approve = mk("Approve"), edit = mk("Edit"), note = mk("Add note");
  const url = "/api/v1/claims/" + c.claim_id + "/review";
  let form = null;
  const close = (btn) => { if (form) form.remove(); form = null; btn.focus(); };
  const open = (btn, label, initial, send) => {
    if (form) form.remove();
    err.textContent = "";
    form = textForm(label, initial, async (text) => {
      await send(text); await refreshed(reload, btn.dataset.focusKey, "Saved.", bar, err);
    }, () => close(btn));
    bar.append(form);
  };
  approve.addEventListener("click", async () => {
    if (approve.disabled) return;
    err.textContent = ""; approve.disabled = true;  // one request at a time
    try { await patch(url, { action: "approve" }); }
    catch (e) { err.textContent = e.message; approve.disabled = false; return; }
    await refreshed(reload, approve.dataset.focusKey, "Approved.", bar, err);
  });
  edit.addEventListener("click", () => open(edit, "Your edited answer", c.value,
    (t) => patch(url, { action: "edit", edited_value: t })));
  note.addEventListener("click", () => open(note, "Your note", "",
    (t) => patch(url, { action: "note", note: t })));
  row.append(approve, edit, note, err);
  bar.append(row);
  return bar;
}

// For a field the model left empty: "Add my own note"; once saved, the note labelled "(my own note)" with Edit only.
export function ownNoteBar(f, key, runId, reload) {
  const wrap = el("div", "review-bar");
  const err = el("span", "review-error"); err.setAttribute("role", "alert");
  const row = el("div", "review-actions");
  let form = null;
  const b = el("button", null, f.own_note ? "Edit" : "Add my own note");
  b.setAttribute("aria-label", b.textContent + ": " + f.label);
  b.dataset.focusKey = key + (f.own_note ? ":own-edit" : ":own-note");
  const open = (initial, send) => {
    if (form) form.remove();
    form = textForm("Your own note", initial, async (text) => {
      await send(text); await refreshed(reload, b.dataset.focusKey, "Saved.", wrap, err);
    }, () => { form.remove(); form = null; b.focus(); });
    wrap.append(form);
  };
  if (f.own_note) {
    const p = el("p", "own-note");
    p.append(f.own_note, " ", el("span", "own-note-label", "(my own note)"));
    wrap.append(p);
    b.addEventListener("click", () => open(f.own_note,
      (t) => patch("/api/v1/claims/" + f.own_note_id + "/review", { action: "edit", edited_value: t })));
  } else {
    b.addEventListener("click", () => open("",
      (text) => post("/api/v1/runs/" + runId + "/fields/" + encodeURIComponent(f.name) + "/note", { text })));
  }
  row.append(b, err);
  wrap.append(row);
  return wrap;
}
