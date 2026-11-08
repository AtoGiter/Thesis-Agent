// The legend: a native <dialog> listing every symbol with its word in English and German.
import { el } from "../el.js";
import { icon } from "./icons.js";
import { WORDS, LEGEND_TITLE, pageLang } from "./words.js";
import { attachTip } from "./tooltip.js";

let open = null;

export function openLegend() {
  if (open) return;
  const opener = document.activeElement;
  const dlg = el("dialog", "panel-legend");
  dlg.setAttribute("aria-labelledby", "panel-legend-title");
  const head = el("div", "panel-legend-head");
  const title = el("h2", null, LEGEND_TITLE.en + " / " + LEGEND_TITLE.de);
  title.id = "panel-legend-title";
  const close = el("button", "panel-btn");
  close.type = "button";
  close.append(icon("close"));
  attachTip(close, WORDS.close);
  close.addEventListener("click", () => dlg.close());
  head.append(title, close);
  const list = el("ul", "panel-legend-list");
  for (const [name, w] of Object.entries(WORDS)) {
    const row = el("li", "panel-legend-row");
    const sym = el("span", "panel-legend-sym");
    sym.append(icon(name));
    row.append(sym, el("span", "panel-legend-en", w.en), el("span", "panel-legend-de", w.de));
    list.append(row);
  }
  dlg.append(head, list);
  dlg.addEventListener("click", (ev) => { if (ev.target === dlg) dlg.close(); });  // the backdrop
  dlg.addEventListener("close", () => {
    dlg.remove();
    open = null;
    if (opener && opener.isConnected && typeof opener.focus === "function") opener.focus();
  });
  open = dlg;
  document.body.append(dlg);
  dlg.showModal();
  close.focus();
}

// The "?" icon button that opens the legend.
export function legendButton() {
  const b = el("button", "panel-btn");
  b.type = "button";
  b.dataset.testid = "legend-button";
  b.append(icon("help"));
  attachTip(b, WORDS.help);
  b.addEventListener("click", openLegend);
  return b;
}
