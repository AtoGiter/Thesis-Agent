import { el } from "./components/el.js";

const routes = new Map();
const DEFAULT = "papers";
let unmount = null;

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

export function start() {
  window.addEventListener("hashchange", render);
  render();
}
