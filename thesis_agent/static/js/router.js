import { el } from "./components/el.js";

const routes = new Map();
const DEFAULT = "papers";

export function register(route, view) { routes.set(route, view); }

export function go(route) { location.hash = "#/" + route.replace(/^#?\/?/, ""); }

function parse() {
  const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  const name = routes.has(parts[0]) ? parts[0] : DEFAULT;
  const params = routes.has(parts[0]) && parts[1] ? { id: decodeURIComponent(parts[1]) } : {};
  return { name, params };
}

export function render() {
  const { name, params } = parse();
  routes.get(name)?.(params);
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
