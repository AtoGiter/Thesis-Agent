// The "Add widget" catalog (spec section 11; task D3): a native modal <dialog> listing every built-in KPI not shown on
// this dashboard (the API's `catalog`: this dashboard's KPIs first, then the other dashboard's), each with its title,
// its one-line hint and whether it is a gauge or a number, plus the "New manual KPI" form (name, unit, current value,
// target). The modal dialog keeps the focus inside; Escape and the close button close it and the focus goes back
// to the button that opened it. A refused add keeps the dialog open with the server's plain message.
import { el } from "../el.js";
import { icon } from "./icons.js";
import { attachTip } from "./tooltip.js";
import { WORDS } from "./words.js";
import { says, textButton } from "./edit-bar.js";
import { parseNumber } from "./widget-editor.js";
import { pick, word } from "./widget.js";

let counter = 0;

function input(name, words, lang, numeric = false) {
  const box = el("label", "dash-ctl-field");
  const i = el("input", "dash-input");
  i.type = "text";
  i.name = name;
  if (numeric) i.inputMode = "decimal";
  box.append(el("span", "dash-ctl-word", word(words, lang)), i);
  return box;
}

// opts: { dashboard, lang, opener, onAddKey(key) -> Promise<error text | null>, onAddManual(manual) -> same }
export function openCatalog({ dashboard, lang, opener, onAddKey, onAddManual }) {
  const dlg = el("dialog", "dash-dialog");
  const id = "dash-dialog-title-" + (++counter);
  dlg.setAttribute("aria-labelledby", id);
  const head = el("div", "dash-dialog-head");
  const h = el("h2", null, word("catalogTitle", lang));
  h.id = id;
  const close = el("button", "panel-btn dash-dialog-close");
  close.type = "button";
  close.append(icon("close"));
  attachTip(close, WORDS.close);
  close.setAttribute("aria-label", word("close", lang));
  close.addEventListener("click", () => dlg.close());
  head.append(h, close);

  const msg = el("p", "dash-form-msg");
  msg.setAttribute("aria-live", "polite");
  function fail(text) { msg.textContent = text || ""; if (text) msg.setAttribute("role", "alert"); else msg.removeAttribute("role"); }

  const list = el("div", "dash-cat-list");
  const items = (dashboard.catalog || []).slice();
  const mine = items.filter((c) => c.dashboard_kind === dashboard.kind);
  const other = items.filter((c) => c.dashboard_kind !== dashboard.kind);
  function row(c) {
    const r = el("div", "dash-cat-row");
    r.dataset.key = c.key;
    const t = pick({ en: c.title_en, de: c.title_de }, lang);
    const text = el("div", "dash-cat-text");
    text.append(el("span", "dash-cat-title", t),
      el("span", "dash-cat-kind", " (" + word(c.display === "gauge" ? "kindGauge" : "kindDigital", lang) + ")"),
      el("span", "dash-cat-hint", pick(c.hint, lang)));
    const add = textButton(word("add", lang), "dash-btn dash-cat-add", says("addFor", lang, { t }));
    add.addEventListener("click", async () => {
      add.disabled = true;
      const error = await onAddKey(c.key);
      add.disabled = false;
      if (error) fail(error); else dlg.close();
    });
    r.append(text, add);
    return r;
  }
  if (!items.length) list.append(el("p", "dash-cat-empty", word("catalogEmpty", lang)));
  mine.forEach((c) => list.append(row(c)));
  if (other.length) {
    list.append(el("h3", "dash-cat-other", word("otherDash", lang)));
    other.forEach((c) => list.append(row(c)));
  }

  const form = el("form", "dash-manual-form");
  form.noValidate = true;
  const mh = el("h2", null, word("manualTitle", lang));
  const grid = el("div", "dash-manual-grid");
  grid.append(input("label", "name", lang), input("unit", "unit", lang), input("value", "currentValue", lang, true),
    input("target", "targetField", lang, true));
  const submit = el("button", "dash-btn dash-manual-add", word("addManual", lang));
  submit.type = "submit";
  form.append(mh, grid, submit);
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const get = (n) => form.elements.namedItem(n).value.trim();
    const label = get("label");
    if (!label) { fail(word("nameNeeded", lang)); form.elements.namedItem("label").focus(); return; }
    const value = parseNumber(get("value")), target = parseNumber(get("target"));
    if (value === undefined || target === undefined) { fail(word("notANumber", lang)); return; }
    submit.disabled = true;
    const error = await onAddManual({ label, unit: get("unit") || null, value, target });
    submit.disabled = false;
    if (error) fail(error); else dlg.close();
  });

  dlg.append(head, list, form, msg);
  dlg.addEventListener("click", (ev) => {  // a click on the backdrop (outside the box) closes it
    if (ev.target !== dlg) return;
    const r = dlg.getBoundingClientRect();
    if (ev.clientX < r.left || ev.clientX > r.right || ev.clientY < r.top || ev.clientY > r.bottom) dlg.close();
  });
  // the focus stays inside: Tab from the last control goes to the first, Shift+Tab from the first to the last
  dlg.addEventListener("keydown", (ev) => {
    if (ev.key !== "Tab") return;
    const all = [...dlg.querySelectorAll("button, input, select, textarea, [tabindex]")]
      .filter((e) => !e.disabled && e.tabIndex >= 0 && e.getClientRects().length);
    if (!all.length) return;
    const first = all[0], end = all[all.length - 1];
    if (ev.shiftKey && (document.activeElement === first || !dlg.contains(document.activeElement))) {
      ev.preventDefault(); end.focus();
    } else if (!ev.shiftKey && (document.activeElement === end || !dlg.contains(document.activeElement))) {
      ev.preventDefault(); first.focus();
    }
  });
  dlg.addEventListener("close", () => {
    dlg.remove();
    if (opener && opener.isConnected) opener.focus();
  });
  document.body.append(dlg);
  dlg.showModal();
  close.focus();
  return dlg;
}
