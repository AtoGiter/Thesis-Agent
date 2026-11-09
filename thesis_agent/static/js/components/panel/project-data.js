// The Project data card of the Thesis dashboard (spec section 12; task D3): the owner types the thesis facts once
// (nine built-in fields plus custom date/number/text fields) and the KPIs read them. Each field saves on Enter or
// when it loses focus, with ONE PUT holding only that key, and only when the value changed; the server's plain
// message appears beside the field and the old value comes back when a save is refused or fails. Dates are text
// inputs in DD.MM.YYYY (the server also takes YYYY-MM-DD and stores ISO; the card shows DD.MM.YYYY). Custom fields
// can be added (name + type) and deleted (with a confirmation step); built-in ones cannot. After every successful
// write `onChange(fields)` lets the board re-fetch the dashboards, so the KPIs update at once.
// The data stays in the owner's database and is never sent to a model (the hint says so).
import { del, get, post, put } from "../../api.js";
import { el } from "../el.js";
import { PROJECT_FIELD_WORDS, pageLang } from "./words.js";
import { confirmStep, plain, says, textButton } from "./edit-bar.js";
import { pick, word } from "./widget.js";

const API = "/api/v1/project-data";
const TYPES = [["date", "typeDate"], ["number", "typeNumber"], ["text", "typeText"]];

// The name of a field in the page language: a built-in field's own words, a custom field's name as typed (data).
export function fieldLabel(f, lang = pageLang()) {
  return f.builtin && PROJECT_FIELD_WORDS[f.key] ? pick(PROJECT_FIELD_WORDS[f.key], lang) : String(f.label);
}

// What the input shows: an ISO date as DD.MM.YYYY, a number as typed, text as it is; nothing for an empty field.
export function shown(f) {
  if (f.value === null || f.value === undefined) return "";
  if (f.type === "date") {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(f.value));
    return m ? `${m[3]}.${m[2]}.${m[1]}` : String(f.value);
  }
  return String(f.value);
}

// opts: { open (start unfolded), onChange(fields) }. Returns { root, update(lang, planState), load(), fields() }.
export function projectCard({ open = true, onChange = () => {} } = {}) {
  const root = el("details", "dash-project");
  root.open = open;
  const summary = el("summary", "dash-project-title");
  const hint = el("p", "dash-pd-hint");
  const planNote = el("p", "dash-pd-plan");
  const grid = el("div", "dash-pd-grid");
  const adder = el("div", "dash-pd-new");
  const loadMsg = el("p", "dash-pd-load");
  root.append(summary, hint, grid, adder);
  let fields = null;
  let lang = pageLang();
  let planState = "unknown";
  let drawnFor = null;

  function setMsg(node, text, failed) {
    node.textContent = text || "";
    if (failed && text) node.setAttribute("role", "alert"); else node.removeAttribute("role");
    node.classList.toggle("failed", !!failed);
  }

  function fieldRow(f) {
    const row = el("div", "dash-pd-field");
    row.dataset.key = f.key;
    const label = el("label", "dash-pd-labelbox");
    const name = fieldLabel(f, lang);
    const input = el("input", "dash-input dash-pd-input");
    input.type = "text";
    input.value = shown(f);
    input.dataset.fid = "pd:" + f.key;
    if (f.type === "number") input.inputMode = "decimal";
    if (f.type === "date") input.placeholder = word("dateFormat", lang);
    label.append(el("span", "dash-pd-label", name), input);
    const msg = el("span", "dash-pd-msg");
    msg.setAttribute("aria-live", "polite");
    msg.id = "dash-pd-msg-" + f.key;
    input.setAttribute("aria-describedby", msg.id);
    let current = input.value;  // the stored value as shown; a refused save brings it back
    let busy = false;
    let again = false;  // an edit confirmed while a save was in flight: sent next, with the latest text
    async function commit() {
      if (!input.isConnected) return;
      if (busy) { again = true; return; }
      const text = input.value.trim();
      if (text === current.trim()) return;
      busy = true;
      try {
        const body = await put(API, { [f.key]: text === "" ? null : text });
        fields = body.fields || fields;
        const fresh = fields.find((x) => x.key === f.key);
        current = fresh ? shown(fresh) : text;
        if (input.value.trim() === text) {  // never overwrite text typed since this save was sent
          input.value = current;
          setMsg(msg, word("saved", lang), false);
        }
        onChange(fields);
      } catch (e) {
        if (input.value.trim() === text) input.value = current;
        setMsg(msg, plain(e, lang), true);
      } finally {
        busy = false;
        if (again) { again = false; commit(); }
      }
    }
    input.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); commit(); } });
    input.addEventListener("change", commit);
    input.addEventListener("input", () => { if (!msg.classList.contains("failed")) setMsg(msg, "", false); });
    row.append(label);
    if (!f.builtin) {
      const remove = textButton(word("del", lang), "dash-btn dash-pd-delete", says("deleteField", lang, { t: name }));
      remove.dataset.fid = "pd:" + f.key + ":delete";
      remove.addEventListener("click", () => {
        if (row.querySelector(".dash-confirm")) return;
        const step = confirmStep({ question: says("deleteAsk", lang, { t: name }), yes: word("deleteYes", lang), lang,
          back: remove, onYes: async () => {
            try {
              const body = await del(API + "/fields/" + encodeURIComponent(f.key));
              fields = body.fields || fields;
              draw(true);
              onChange(fields);
            } catch (e) {
              setMsg(msg, plain(e, lang), true);
            }
          } });
        remove.after(step.root);
        step.focus();
      });
      row.append(remove);
    }
    row.append(msg);
    return row;
  }

  function newFieldRow() {
    const name = el("input", "dash-input dash-pd-new-label");
    name.type = "text";
    name.placeholder = word("newField", lang);
    name.setAttribute("aria-label", word("newField", lang));
    name.dataset.fid = "pd-new:label";
    const type = el("select", "dash-input dash-pd-new-type");
    type.setAttribute("aria-label", word("fieldType", lang));
    type.dataset.fid = "pd-new:type";
    for (const [value, words] of TYPES) {
      const o = el("option", null, word(words, lang));
      o.value = value;
      type.append(o);
    }
    const add = textButton(word("addField", lang), "dash-btn dash-pd-add");
    add.dataset.fid = "pd-new:add";
    const msg = el("span", "dash-pd-msg dash-pd-new-msg");
    msg.setAttribute("aria-live", "polite");
    async function submit() {
      const label = name.value.trim();
      if (!label) { setMsg(msg, word("nameNeeded", lang), true); name.focus(); return; }
      add.disabled = true;
      try {
        const body = await post(API + "/fields", { label, type: type.value });
        fields = body.fields || fields;
        name.value = "";
        setMsg(msg, "", false);
        draw(true);
        onChange(fields);
      } catch (e) {
        setMsg(msg, plain(e, lang), true);
      } finally {
        add.disabled = false;
      }
    }
    add.addEventListener("click", submit);
    name.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); submit(); } });
    adder.replaceChildren(name, type, add, msg);
  }

  function draw(force = false) {
    const key = lang + "|" + planState + "|" + (fields ? JSON.stringify(fields.map((f) => [f.key, f.label])) : "");
    if (!force && key === drawnFor) return;
    drawnFor = key;
    const focused = root.contains(document.activeElement) ? document.activeElement.dataset.fid : null;
    summary.textContent = word("project", lang);
    hint.textContent = word("projectHint", lang);
    planNote.textContent = word("planDates", lang);
    if (planState === "yes") hint.after(planNote); else planNote.remove();
    if (fields) {
      loadMsg.remove();
      grid.replaceChildren(...fields.map(fieldRow));
      if (!adder.firstChild || force || adder.dataset.lang !== lang) { newFieldRow(); adder.dataset.lang = lang; }
    }
    if (focused) {
      const again = root.querySelector(`[data-fid="${CSS.escape(focused)}"]`);
      if (again) again.focus();
    }
  }

  async function load() {
    try {
      const body = await get(API);
      fields = body.fields || [];
      draw(true);
      root.dataset.ready = "1";
      return fields;
    } catch (e) {
      setMsg(loadMsg, word("projectLoadFailed", lang) + ": " + plain(e, lang), true);
      if (!loadMsg.isConnected) hint.after(loadMsg);
      return null;
    }
  }

  return {
    root,
    load,
    fields: () => fields,
    update(newLang, newPlan) { lang = newLang; planState = newPlan; draw(); },
  };
}
