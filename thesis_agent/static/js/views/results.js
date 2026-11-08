// Results view at #/papers/{id}: one card per field, an evidence window under each answer, a run picker.
import { get } from "../api.js";
import { go } from "../router.js";
import { subscribe } from "../store.js";
import { el } from "../components/el.js";
import { fieldCard, limitationsCard } from "../components/field-card.js";
import { modelControl, startExtract } from "../components/model-control.js";

const $ = (id) => document.getElementById(id);
const day = (iso) => (iso || "").slice(0, 10);

export function runLabel(r) {
  return "Run " + r.id + " · " + r.model + " · " + day(r.finished_at || r.started_at) + " · " + r.status
    + (r.is_current ? " · current" : "");
}

function header(ex) {
  const head = el("div", "results-head");
  const plate = el("span", "paper-no", String(ex.paper.id));
  plate.setAttribute("aria-label", "Paper " + ex.paper.id);
  const title = el("div", "title-row");
  title.append(plate, el("h2", null, ex.paper.filename));
  head.append(title,
    el("p", "meta", "Read by " + ex.meta.model + " · prompt " + ex.prompt_hash + " · " + day(ex.meta.created_at)
      + " · " + ex.stats.verified + " answers verified, " + ex.stats.rejected + " rejected"
      + (ex.sector ? " · sector: " + ex.sector : "")));
  return head;
}

function picker(runs, shownId, onPick) {
  const wrap = el("div", "run-picker");
  const label = el("label", null, "Run"); label.htmlFor = "run-picker";
  const sel = el("select"); sel.id = "run-picker";
  const option = (r) => {
    const o = el("option", null, runLabel(r)); o.value = String(r.id);
    o.selected = r.id === shownId;
    return o;
  };
  runs.filter((r) => r.status === "done").forEach((r) => sel.append(option(r)));
  const rest = runs.filter((r) => r.status !== "done");
  if (rest.length) {  // runs without results cannot be shown: listed, but not choosable
    const group = el("optgroup"); group.label = "No results (failed, interrupted or skipped)"; group.disabled = true;
    rest.forEach((r) => group.append(option(r)));
    sel.append(group);
  }
  sel.addEventListener("change", () => onPick(sel.value, shownId));
  wrap.append(label, sel);
  return wrap;
}

export function resultsView({ id }) {
  let alive = true;
  const app = $("app");
  const back = el("button", "back", "← All papers");
  back.addEventListener("click", () => go("papers"));
  const msg = el("div"); msg.id = "msg"; msg.setAttribute("role", "status"); msg.setAttribute("aria-live", "polite");
  const body = el("section"); body.id = "results";
  app.replaceChildren(back, msg, body);
  const model = modelControl();

  const setMsg = (text, isError) => {
    if (!alive || !$("msg")) return;
    $("msg").textContent = text; $("msg").className = isError ? "error" : "";
  };

  let latest = 0;  // request counter: only the newest load may draw, so a slow older answer cannot overwrite it
  let shown = null;  // the run on screen, so a saved review reloads that run, not the newest one
  // Re-render after a saved review, then put keyboard focus back where the user was (see restoreFocus).
  const reload = async (key, message, origin) => {
    await load(shown, () => {
      const a = document.activeElement;  // read just before the page is replaced
      return !a || a === document.body || (origin && origin.contains(a));
    }, key);
    if (key) setMsg(message || "Saved.");
  };

  function restoreFocus(key) {
    const sel = (k) => '[data-focus-key="' + k + '"]';
    let target = body.querySelector(sel(key));
    if (!target) {  // that button is gone (e.g. "Add my own note" after saving): use the card itself
      const card = body.querySelector('[data-card="' + key.split(":").slice(0, 2).join(":") + '"]');
      target = card && (card.querySelector(".fname") || card);
      if (target) target.tabIndex = -1;
    }
    if (target) target.focus();
  }

  async function load(runId, mayRestore, key) {
    const mine = ++latest;
    const stale = () => !alive || mine !== latest;
    let runs, ex;
    try {
      runs = await get("/api/v1/papers/" + id + "/runs");
      if (stale()) return;
      if (!runs.some((r) => r.status === "done")) return showUnread(stale);
      ex = await get("/api/v1/papers/" + id + "/extraction" + (runId ? "?run_id=" + encodeURIComponent(runId) : ""));
    } catch (e) { if (stale()) return; throw e; }  // an older request failing must not show an error either
    if (stale()) return;
    shown = ex.run_id;
    const ctx = { runId: ex.run_id, reload };
    const again = el("button", ex.out_of_date ? "primary" : null, "Extract again"); again.id = "extract-again";
    again.addEventListener("click", () => startExtract([Number(id)], model, setMsg));
    const actions = el("div", "results-actions");
    actions.append(again, model.root);
    const parts = [header(ex), actions, picker(runs, ex.run_id, pick)];
    if (ex.out_of_date) {
      const n = el("p", "notice", "Read with an older prompt version — extract again to update.");
      n.setAttribute("role", "status");
      parts.push(n);
    }
    ex.fields.forEach((f) => parts.push(fieldCard(f, ctx)));
    if (ex.limitations.length) parts.push(limitationsCard(ex.limitations, ctx));
    const restore = !!key && mayRestore();
    body.replaceChildren(...parts);
    if (restore) restoreFocus(key);
    model.load();
    if (!key) setMsg("");
  }

  async function showUnread(stale) {
    const papers = await get("/api/v1/papers");
    if (stale()) return;
    const paper = papers.find((p) => String(p.id) === String(id));
    const box = el("div", "unread");
    if (paper) box.append(el("h2", null, paper.filename));
    box.append(el("p", "sub", "This paper has not been read yet."), model.root);
    const b = el("button", "primary", "Extract this paper"); b.id = "extract-paper";
    b.disabled = !!paper && (!paper.readable || paper.is_scanned);
    b.addEventListener("click", () => startExtract([Number(id)], model, setMsg));
    box.append(b);
    body.replaceChildren(box);
    model.load();
  }

  async function pick(runId, shownId) {
    try { await load(runId); }
    catch (e) {
      setMsg(e.message, true);
      const sel = $("run-picker");
      if (sel) sel.value = String(shownId);  // keep the picker honest: the old run is still on screen
    }
  }

  const refresh = () => load().catch((e) => setMsg(e.message, true));
  const stopWatching = subscribe(refresh);  // a job finished: show the new results
  refresh();
  return () => { alive = false; stopWatching(); };
}
