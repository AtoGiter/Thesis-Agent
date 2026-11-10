// The icon menu of the panel pages: page symbols, words only in the tooltips and accessible names.
import { el } from "../el.js";
import { icon } from "./icons.js";
import { attachTip } from "./tooltip.js";
import { CONTROL_WORDS } from "./words.js";

function navLink(href, symbol, words) {
  const a = el("a", "panel-btn");
  a.href = href;
  a.append(icon(symbol));
  attachTip(a, words);
  return a;
}

// `home`: also a link back to the control panel (the full dashboard pages need one; the home page does not).
export function panelNav({ home = false } = {}) {
  const nav = el("nav", "panel-nav");
  nav.setAttribute("aria-label", "Pages");
  if (home) nav.append(navLink("#/", "home", CONTROL_WORDS.home));
  nav.append(navLink("#/papers", "papers", CONTROL_WORDS.papers), navLink("#/fields", "fields", CONTROL_WORDS.fields),
    navLink("#/jobs", "layers", CONTROL_WORDS.jobs), navLink("#/tasks", "agenda", CONTROL_WORDS.tasks),
    navLink("#/timeline", "timeline", CONTROL_WORDS.timeline),
    navLink("#/dashboard/research", "search", CONTROL_WORDS.researchDash),
    navLink("#/dashboard/thesis", "book", CONTROL_WORDS.thesisDash));
  return nav;
}
