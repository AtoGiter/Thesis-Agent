import { get, put } from "../api.js";
import { el } from "../components/el.js";
import { openDialog } from "../components/dialog.js";
import { fieldEditorRow } from "../components/field-editor-row.js";
import { setGuard } from "../router.js";

const $ = (id) => document.getElementById(id);
const KEYS = ["name", "label", "group", "question", "hint", "enabled"];
let seq = 0;

const plain = (r) => Object.fromEntries(KEYS.map((k) => [k, r[k]]));

export function fieldsView() {
  let rows = [];
  let saved = "[]";  // serialized state last loaded from or saved to the server
  let saving = false;
  let alive = true;

  const dirty = () => JSON.stringify(rows.map(plain)) !== saved;
  const say = (text) => { if (alive) $("fe-status").textContent = text; };
  const fail = (text) => { if (alive) $("fe-error").textContent = text; };

  function focusControl(key, control) {
    const target = document.querySelector(`[data-key="${key}"][data-control="${control}"]`);
    if (!target) return;
    if (target.disabled) {  // Up on the first row, Down on the last: keep focus on the row's other mover
      const other = document.querySelector(`[data-key="${key}"][data-control="${control === "up" ? "down" : "up"}"]`);
      if (other && !other.disabled) { other.focus(); return; }
    }
    target.focus();
  }

  function renderList() {
    const list = $("fe-list");
    list.replaceChildren(...rows.map((row, index) => fieldEditorRow(row, {
      index, count: rows.length, onEdit: () => {}, onMove: move, onRemove: remove,
    })));
  }

  function move(row, delta) {
    const i = rows.indexOf(row), j = i + delta;
    if (j < 0 || j >= rows.length) return;
    [rows[i], rows[j]] = [rows[j], rows[i]];
    const control = delta < 0 ? "up" : "down";
    renderList(); focusControl(row.key, control);
  }

  function remove(row) {
    const i = rows.indexOf(row);
    rows.splice(i, 1);
    renderList();
    const next = rows[Math.min(i, rows.length - 1)];
    if (next) focusControl(next.key, "name"); else $("fe-add").focus();
  }

  function add() {
    const row = { key: ++seq, name: "", label: "", group: "", question: "", hint: "", enabled: true, isNew: true };
    rows.push(row);
    renderList(); focusControl(row.key, "name");
  }

  function load(out) {
    rows = out.fields.map((f) => ({ ...f, key: ++seq, isNew: false }));
    saved = JSON.stringify(rows.map(plain));
    $("fe-hash").textContent = out.prompt_hash;
    $("fe-path").textContent = out.path;
    renderList();
    fail(out.warning || "");  // a file with every field switched off: shown here, the rows can be repaired
  }

  // After a Save: take the server's version of every row the owner did not touch while the request ran;
  // a row typed into meanwhile keeps its typed values (and so stays unsaved), rows added meanwhile stay.
  function merge(out, sent) {
    const sentKeys = sent.map((r) => r.key);
    const sentByKey = new Map(sent.map((r) => [r.key, r.json]));
    const keyOfName = new Map(sent.map((r) => [r.name, r.key]));
    const byKey = new Map(rows.map((r) => [r.key, r]));
    const added = rows.filter((r) => !sentByKey.has(r.key));
    const reordered = rows.filter((r) => sentByKey.has(r.key)).map((r) => r.key).join() !== sentKeys.join();
    const next = out.fields.map((f) => {
      const local = byKey.get(keyOfName.get(f.name));
      if (!local) return { ...f, key: ++seq, isNew: false };
      if (JSON.stringify(plain(local)) !== sentByKey.get(local.key)) {  // typed into while saving
        local.isNew = local.isNew && local.name !== f.name;
        return local;
      }
      Object.assign(local, f, { isNew: false });
      return local;
    });
    if (reordered) {
      const at = (r) => { const i = rows.indexOf(r); return i < 0 ? rows.length : i; };
      next.sort((a, b) => at(a) - at(b));
    }
    rows = [...next, ...added];
    saved = JSON.stringify(out.fields.map(plain));
    $("fe-hash").textContent = out.prompt_hash;
    $("fe-path").textContent = out.path;
    renderList();
    fail(out.warning || "");
  }

  async function reload() {
    fail("");
    try { load(await get("/api/v1/fields")); say(""); }
    catch (e) { fail(e.message + " Fix the file by hand, or press Revert after fixing it."); }
  }

  async function save() {
    if (saving) return;
    saving = true; $("fe-save").disabled = true; fail(""); say("Saving…");
    try {
      const sent = rows.map((r) => ({ key: r.key, name: r.name, json: JSON.stringify(plain(r)) }));
      const out = await put("/api/v1/fields", { fields: rows.map(plain) });
      if (!alive) return;
      const a = document.activeElement;  // the owner kept typing: put the cursor back where it was
      const typing = a && a.dataset && a.dataset.key && a.dataset.control ? { key: Number(a.dataset.key), control: a.dataset.control, at: a.selectionStart } : null;
      merge(out, sent);
      if (typing) { focusControl(typing.key, typing.control); const t = document.activeElement; if (typing.at !== null && t.setSelectionRange) try { t.setSelectionRange(typing.at, typing.at); } catch { /* not a text control */ } }
      const n = out.out_of_date_papers;
      say(n === 0 ? "Saved." : n === 1 ? "1 paper is now out of date — extract it again to update."
        : n + " papers are now out of date — extract them again to update.");
    } catch (e) { say(""); fail(e.message); }  // the owner's edits stay on screen
    finally {
      saving = false;
      if (alive) {
        $("fe-save").disabled = false;
        const a = document.activeElement;
        if (!a || a === document.body || a === $("fe-save")) $("fe-save").focus();  // not while the owner is typing elsewhere
      }
    }
  }

  async function revert() {
    if (dirty() && !(await openDialog({ title: "Discard your changes?", body: "Reload the fields from the file and lose your unsaved edits?", confirmText: "Discard", destructive: true }))) return;
    await reload(); $("fe-revert").focus();
  }

  const onBeforeUnload = (ev) => { if (dirty()) { ev.preventDefault(); ev.returnValue = ""; } };

  const head = el("div", "results-head");
  head.append(el("h2", null, "Fields"));
  const sub = el("p", "sub", "The questions asked of every paper. Changing a question, switching a field on or off, or changing the order makes papers read earlier out of date.");
  const info = el("p", "meta");
  const hash = el("code"); hash.id = "fe-hash";
  const path = el("code"); path.id = "fe-path";
  info.append(document.createTextNode("Prompt version: "), hash, document.createTextNode(" · File: "), path);
  const warn = el("p", "sub", "Saving rewrites this file, so comments written into it by hand are lost.");
  const status = el("div"); status.id = "fe-status"; status.setAttribute("role", "status");
  const error = el("div", "fe-error"); error.id = "fe-error"; error.setAttribute("role", "alert");
  const list = el("ol", "fe-list"); list.id = "fe-list";
  const bar = el("div", "bar");
  const mk = (id, text, cls, fn) => { const b = el("button", cls, text); b.id = id; b.type = "button"; b.addEventListener("click", fn); return b; };
  bar.append(mk("fe-add", "Add field", null, add), mk("fe-save", "Save", "primary", save), mk("fe-revert", "Revert", null, revert));

  $("app").replaceChildren(head, sub, info, warn, status, error, list, bar);
  setGuard(async () => !dirty() || openDialog({ title: "Leave without saving?", body: "You have unsaved changes to the fields. If you leave now they are lost.", confirmText: "Leave", cancelText: "Stay", destructive: true }));
  window.addEventListener("beforeunload", onBeforeUnload);
  reload();
  return () => { alive = false; setGuard(null); window.removeEventListener("beforeunload", onBeforeUnload); };
}
