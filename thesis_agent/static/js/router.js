import { el } from "./components/el.js";

const routes = new Map();
const DEFAULT = "papers";
let unmount = null;
let guard = null;  // a view with unsaved edits sets this: an async function resolving true when leaving is fine
let current = location.hash;

export function setGuard(fn) { guard = fn; }

export function register(route, view) { routes.set(route, view); }

export function go(route) { location.hash = "#/" + route.replace(/^#?\/?/, ""); }

// Accept only a plain numeric id (1-9 digits); anything else is ignored, never requested.
function paramsFor(raw) {
  if (!raw) return {};
  let id;
  try { id = decodeURIComponent(raw); } catch { return {}; }
  return /^\d{1,9}$/.test(id) ? { id } : {};
}

function parse() {
  const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  const name = routes.has(parts[0]) ? parts[0] : DEFAULT;
  return { name, params: routes.has(parts[0]) ? paramsFor(parts[1]) : {} };
}

// A view may return an unmount function; it runs before the next view renders (stops timers, subscriptions).
export function render() {
  const { name, params } = parse();
  if (unmount) { try { unmount(); } catch { /* a failing cleanup must not block navigation */ } unmount = null; }
  document.querySelectorAll(".app-header nav a").forEach((a) => {
    if (a.dataset.route === name) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  const result = routes.get(name)?.(params);
  unmount = typeof result === "function" ? result : null;
}

export function placeholder(title) {
  return () => {
    const app = document.getElementById("app");
    const box = el("section", "coming-soon");
    box.append(el("h2", null, title), el("p", "sub", "Coming soon"));
    app.replaceChildren(box);
  };
}

async function onHashChange() {
  const target = location.hash;
  if (guard && target !== current) {
    history.replaceState(null, "", current || "#/");  // stay put while the owner decides (no hashchange event)
    if (!(await guard())) return;
    guard = null;
    history.replaceState(null, "", target);
  }
  current = location.hash;
  render();
}

export function start() {
  window.addEventListener("hashchange", onHashChange);
  render();
}
