// Icon sheet at #/icons: every panel symbol large, with its word in English and German (the owner's approval page).
import { el } from "../components/el.js";
import { icon, ICON_NAMES } from "../components/panel/icons.js";
import { WORDS, POSITION_WORDS } from "../components/panel/words.js";
import { attachTip } from "../components/panel/tooltip.js";
import { legendButton } from "../components/panel/legend.js";

function card(name, first) {
  const w = WORDS[name];
  const c = el("figure", "panel-card");
  c.dataset.icon = name;
  const sym = el("div", "panel-card-sym");
  sym.tabIndex = 0;
  sym.setAttribute("role", "img");
  if (first) sym.dataset.testid = "tip-target";
  sym.append(icon(name));
  attachTip(sym, w);
  const small = el("div", "panel-card-small");
  small.append(icon(name), icon(name));
  small.children[0].classList.add("panel-icon-sm");
  const cap = el("figcaption", "panel-card-cap");
  cap.append(el("span", "panel-card-name", name), el("span", "panel-card-en", w.en), el("span", "panel-card-de", w.de));
  c.append(sym, small, cap);
  return c;
}

export function iconSheetView() {
  const root = document.getElementById("app");
  root.replaceChildren();
  const page = el("section", "panel-sheet");
  const head = el("div", "panel-sheet-head");
  head.append(el("h2", null, "Panel symbols"), legendButton());
  const grid = el("div", "panel-grid");
  ICON_NAMES.forEach((n, i) => grid.append(card(n, i === 0)));
  const pos = el("ul", "panel-pos");
  for (const [key, w] of Object.entries(POSITION_WORDS)) {
    const li = el("li", "panel-pos-row");
    li.append(el("span", "panel-card-name", key), el("span", "panel-card-en", w.en), el("span", "panel-card-de", w.de));
    pos.append(li);
  }
  page.append(head, el("p", "panel-note", "Hover a symbol for half a second, or focus it with Tab, to see its word."), grid,
    el("h3", null, "Knob positions and states"), pos);
  root.append(page);
}
