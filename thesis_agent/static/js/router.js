const routes = new Map();
const DEFAULT = "panel";  // #/ is the control panel; the Papers list is #/papers
let unmount = null;
let guard = null;  // a view with unsaved edits sets this: an async function resolving true when leaving is fine
let current = location.hash;

export function setGuard(fn) { guard = fn; }

export function register(route, view) { routes.set(route, view); }

export function go(route) { location.hash = "#/" + route.replace(/^#?\/?/, ""); }

// Accept only a plain numeric id (1-9 digits) or a short lower-case name (#/dashboard/thesis); anything else is
// ignored, never requested.
function paramsFor(raw) {
  if (!raw) return {};
  let id;
  try { id = decodeURIComponent(raw); } catch { return {}; }
  if (/^\d{1,9}$/.test(id)) return { id };
  return /^[a-z]{1,20}$/.test(id) ? { name: id } : {};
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

// Ask the owner once; a navigation that arrives while the dialog is open is ignored (the first dialog stays).
let deciding = false;
async function mayLeave() {
  deciding = true;
  try { return await guard(); } finally { deciding = false; }
}

// Chrome and Safari: a hash navigation can be cancelled before it enters the history, so staying leaves
// no extra entry. Back/forward (not cancellable) and other browsers use the hashchange path below.
function onNavigate(ev) {
  if (!ev.hashChange || !ev.cancelable || ev.navigationType === "traverse") return;
  const target = new URL(ev.destination.url).hash;
  if (deciding && target === current) { ev.preventDefault(); return; }  // back to where we are: keep the dialog
  if (!guard || target === current) return;
  ev.preventDefault();
  if (deciding) return;
  mayLeave().then((left) => { if (left) { guard = null; location.hash = target; } });
}

// Fallback (no Navigation API; also Back/Forward in every browser): the new entry already exists when
// hashchange fires. Every entry carries its position in history.state.i, so staying walks to the exact
// entry we came from with history.go(lastIdx - newIdx): right after a link click, Back or Forward alike
// (never replaceState, which would leave a duplicate). After a link-click cancel a forward entry remains
// until the next navigation; only the Navigation API path above adds no entry at all.
let restoring = false;  // the hashchange our own history.go causes: ignore it
let lastIdx = 0;        // index of the last settled (accepted or restored) entry
let restoreTimer = null;
let pos = 0;            // index of the entry the browser is on while the dialog is open

// The index of the current entry; a fresh push has none yet: it gets `base + 1` (the first entry gets 0).
function indexed(base) {
  const i = history.state && history.state.i;
  if (Number.isInteger(i)) return i;
  const n = base + 1;
  history.replaceState({ ...(history.state || {}), i: n }, "", location.href);
  return n;
}

function stopRestoring() { restoring = false; clearTimeout(restoreTimer); restoreTimer = null; }

// Walk back to the entry we came from. If the hash will not change (same-hash entry) or the browser never
// fires hashchange for go(), the flag must not outlive the walk and swallow the next real navigation.
function restore(delta) {
  stopRestoring();
  const sameHash = location.hash === current;
  if (!sameHash) {
    restoring = true;
    restoreTimer = setTimeout(stopRestoring, 500);
  }
  history.go(delta);
}

async function onHashChange() {
  if (restoring) { stopRestoring(); current = location.hash; return; }
  const target = location.hash;
  const idx = indexed(deciding ? pos : lastIdx);
  if (deciding && target === current) { pos = idx; return; }  // back/forward to the page under the dialog: keep it open, keep the edits
  let settled = idx;
  if (guard && target !== current) {
    pos = idx;
    if (deciding) return;  // a second navigation while the dialog is open: ignored, the position is tracked
    if (!(await mayLeave())) {
      const delta = pos - lastIdx;
      if (delta !== 0) restore(-delta);
      return;
    }
    guard = null;
    settled = pos;
  }
  lastIdx = settled;
  current = location.hash;
  render();
}

export function start() {
  lastIdx = indexed(-1);  // a reload keeps the index stored in history.state
  if (window.navigation) window.navigation.addEventListener("navigate", onNavigate);
  window.addEventListener("hashchange", onHashChange);
  render();
}
