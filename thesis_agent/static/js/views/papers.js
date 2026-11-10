import { get, post, postFile } from "../api.js";
import { readPref, writePref } from "../prefs.js";
import { el } from "../components/el.js";
import { chip, LABEL } from "../components/chip.js";
import { go } from "../router.js";
import { subscribe } from "../store.js";
import { modelControl, startExtract as start } from "../components/model-control.js";

let model = null;  // the model control of the mounted view

const QUOTES_PREF = "exportQuotes";
const selected = new Set();
let currentPapers = [];
let anchorIndex = null;  // last plain-clicked row, start of a shift+click range
const $ = (id) => document.getElementById(id);

function setMsg(text, isError) {
  if (!$("msg")) return;  // the view was left while a request was running
  $("msg").textContent = text;
  $("msg").className = isError ? "error" : "";
}

function button(id, text, cls) {
  const b = el("button", cls, text); b.id = id; return b;
}

function shell() {
  const frag = document.createDocumentFragment();
  const sub = el("p", "sub", "Your papers. Nothing leaves this computer unless you mark a paper ");
  sub.append(el("b", null, "OK to send"), document.createTextNode(". Tip: tick one paper, then hold "),
    el("b", null, "Shift"), document.createTextNode(" and tick another to select everything in between."));
  const cards = el("div", "cards"); cards.id = "cards";
  const bar = el("div", "bar");
  const folder = el("input"); folder.type = "text"; folder.id = "folder";
  folder.placeholder = "Folder with your PDFs, e.g. /Users/you/papers"; folder.setAttribute("aria-label", "Papers folder");
  bar.append(folder, button("browse", "Browse…"), button("scan", "Scan folder", "primary"));
  const exportBar = el("div", "bar"); exportBar.id = "exportbar";
  const quotes = el("input"); quotes.type = "checkbox"; quotes.id = "export-quotes";
  quotes.checked = readPref(QUOTES_PREF) !== "0";
  const quotesLabel = el("label", "check", "Include quotes and page numbers"); quotesLabel.htmlFor = "export-quotes";
  exportBar.append(button("export-all", "Export all to Word"), quotes, quotesLabel);
  model = modelControl();
  const msg = el("div"); msg.id = "msg"; msg.setAttribute("role", "status");
  const selbar = el("div"); selbar.id = "selbar"; selbar.setAttribute("role", "region"); selbar.setAttribute("aria-label", "Selected papers");
  const count = el("span", "count"); count.id = "selcount";
  selbar.append(count, button("bulk-extract", "Extract selected", "primary"), button("bulk-export", "Export to Word"), button("bulk-conf", "Confidential"),
    button("bulk-ok", "OK to send"), button("bulk-clear", "Clear"));
  const wrap = el("div", "tablewrap");
  const table = el("table");
  const head = el("tr");
  const th = el("th", "pick");
  const all = el("input"); all.type = "checkbox"; all.id = "selall"; all.setAttribute("aria-label", "Select all papers");
  th.append(all); head.append(th);
  const num = el("th", "num", "No."); num.setAttribute("aria-label", "Paper number"); head.append(num);
  ["Paper", "Pages", "Language", "Status", "Mark as"].forEach((t) => head.append(el("th", null, t)));
  const thead = el("thead"); thead.append(head);
  const tbody = el("tbody"); tbody.id = "rows";
  table.append(thead, tbody); wrap.append(table);
  frag.append(sub, cards, bar, exportBar, model.root, msg, selbar, wrap);
  return frag;
}

function renderCards(papers) {
  const langs = {};
  papers.forEach((p) => { if (p.language) langs[p.language] = (langs[p.language] || 0) + 1; });
  const items = [
    [papers.length, "papers"],
    [papers.filter((p) => p.confidentiality === "unreviewed").length, "not reviewed yet"],
    [papers.filter((p) => p.confidentiality === "confidential").length, "confidential"],
    [papers.filter((p) => p.is_scanned).length, "scanned (no text)"],
    [papers.filter((p) => !p.readable).length, "unreadable"],
    [Object.entries(langs).map(([k, v]) => k.toUpperCase() + " " + v).join(" · ") || "–", "languages"],
  ];
  $("cards").replaceChildren(...items.map(([n, label]) => {
    const c = el("div", "card");
    c.append(el("b", null, String(n)), el("span", null, label));
    return c;
  }));
}

function renderRows(papers) {
  const body = $("rows");
  if (!papers.length) {
    const tr = el("tr"); const td = el("td", "empty", "No papers yet. Enter a folder above and press Scan folder.");
    td.colSpan = 7; tr.append(td); body.replaceChildren(tr); return;
  }
  body.replaceChildren(...papers.map((p) => {
    const tr = el("tr", selected.has(p.id) ? "selected" : "");
    const pick = el("td", "pick");
    const box = el("input"); box.type = "checkbox"; box.checked = selected.has(p.id);
    box.setAttribute("aria-label", "Select " + p.filename);
    box.addEventListener("click", (ev) => pickRow(papers.indexOf(p), box.checked, ev.shiftKey));
    pick.append(box);
    const no = el("td", "num", String(p.id));
    const name = el("td", "name", p.filename);
    if (!p.readable) name.append(el("div", "flag", "Unreadable (damaged or password-protected)"));
    else if (p.is_scanned) name.append(el("div", "flag", "Scanned: no text layer, needs OCR"));
    const status = el("td"); status.append(chip(p.confidentiality, LABEL[p.confidentiality]));
    if (p.out_of_date) {
      const old = chip("warn", "out of date");
      old.title = "Read with an older prompt version"; old.setAttribute("aria-label", "Read with an older prompt version");
      status.append(old);
    }
    const actions = el("td"); const wrap = el("div", "actions");
    [["confidential", "Confidential"], ["unclassified", "OK to send"]].forEach(([label, text]) => {
      const b = el("button", null, text);
      b.disabled = p.confidentiality === label;
      b.addEventListener("click", () => classify(p.id, label));
      wrap.append(b);
    });
    const ex = el("button", null, "Extract");
    ex.setAttribute("aria-label", "Extract " + p.filename);
    ex.disabled = !canExtract(p);
    ex.addEventListener("click", () => startExtract([p.id]));
    wrap.append(ex);
    if (p.extracted) {
      const v = el("button", null, "View results");
      v.setAttribute("aria-label", "View results for " + p.filename);
      v.addEventListener("click", () => go("papers/" + p.id));
      wrap.append(v);
    }
    actions.append(wrap);
    tr.append(pick, no, name, el("td", null, p.pages ?? "–"), el("td", null, p.language ? p.language.toUpperCase() : "–"), status, actions);
    return tr;
  }));
}

function pickRow(index, on, shift) {
  const from = shift && anchorIndex !== null ? Math.min(anchorIndex, index) : index;
  const to = shift && anchorIndex !== null ? Math.max(anchorIndex, index) : index;
  for (let i = from; i <= to; i++) {
    const id = currentPapers[i].id;
    on ? selected.add(id) : selected.delete(id);
  }
  anchorIndex = index;
  updateSelection();
}

function updateSelection() {
  const n = selected.size;
  $("selbar").className = n ? "on" : "";
  $("selcount").textContent = n + (n === 1 ? " paper selected" : " papers selected");
  const all = $("selall");
  all.checked = n > 0 && n === currentPapers.length;
  all.indeterminate = n > 0 && n < currentPapers.length;
  document.querySelectorAll("#rows tr").forEach((tr, i) => {
    const p = currentPapers[i];
    if (!p) return;
    tr.className = selected.has(p.id) ? "selected" : "";
    const box = tr.querySelector("input[type=checkbox]");
    if (box) box.checked = selected.has(p.id);
  });
}

const canExtract = (p) => p.readable && !p.is_scanned;

const startExtract = (ids) => start(ids, model, setMsg);

function extractSelected() {
  const ids = currentPapers.filter((p) => selected.has(p.id) && canExtract(p)).map((p) => p.id);
  if (!ids.length) { setMsg("None of the selected papers can be read (scanned or unreadable).", true); return; }
  startExtract(ids);
}

async function refresh() {
  const papers = (await get("/api/v1/papers")).sort((a, b) => a.id - b.id);  // shown in number order; selection follows this order
  if (!$("rows")) return;  // the view was left while the request ran
  currentPapers = papers;
  const ids = new Set(papers.map((p) => p.id));
  [...selected].forEach((id) => { if (!ids.has(id)) selected.delete(id); });
  renderCards(papers); renderRows(papers); updateSelection();
}

async function bulk(label) {
  const ids = [...selected];
  if (!ids.length) return;
  try {
    const r = await post("/api/v1/papers/confidentiality", { ids, label });
    selected.clear(); anchorIndex = null; await refresh();
    setMsg("Saved: " + r.updated + " papers marked " + LABEL[label] + ".");
  } catch (e) { setMsg(e.message, true); }
}

let exporting = false;

async function exportDocx(ids, pressed) {
  if (exporting) return;
  exporting = true;
  const buttons = ["export-all", "bulk-export"].map($).filter(Boolean);
  buttons.forEach((b) => { b.disabled = true; });
  setMsg("Preparing the Word document…");
  try {
    const r = await postFile("/api/v1/exports/docx", { paper_ids: ids, include_evidence: $("export-quotes").checked });
    const url = URL.createObjectURL(r.blob);
    const a = document.createElement("a");
    a.href = url; a.download = r.filename; a.style.display = "none";
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    setMsg("Saved " + r.filename + ". " + r.exported + (r.exported === 1 ? " paper" : " papers") + " exported, "
      + r.skipped.length + " skipped (no results yet).");
  } catch (e) { setMsg(e.message, true); }
  finally {
    exporting = false;
    buttons.forEach((b) => { b.disabled = false; });
    if (pressed && $("rows")) pressed.focus();  // a disabled button loses focus; give it back to the one that was pressed
  }
}

async function classify(id, label) {
  try { await post("/api/v1/papers/" + id + "/confidentiality", { label }); await refresh(); setMsg("Saved."); }
  catch (e) { setMsg(e.message, true); }
}

function wire() {
  $("rows").addEventListener("mousedown", (ev) => { if (ev.shiftKey) ev.preventDefault(); });  // no text highlight on shift+click
  $("selall").addEventListener("change", (ev) => {
    selected.clear(); anchorIndex = null;
    if (ev.target.checked) currentPapers.forEach((p) => selected.add(p.id));
    renderRows(currentPapers); updateSelection();
  });
  $("bulk-extract").addEventListener("click", extractSelected);
  $("bulk-export").addEventListener("click", (ev) => exportDocx([...selected], ev.currentTarget));
  $("export-all").addEventListener("click", (ev) => exportDocx(null, ev.currentTarget));
  $("export-quotes").addEventListener("change", (ev) => writePref(QUOTES_PREF, ev.target.checked ? "1" : "0"));
  $("bulk-conf").addEventListener("click", () => bulk("confidential"));
  $("bulk-ok").addEventListener("click", () => bulk("unclassified"));
  $("bulk-clear").addEventListener("click", () => { selected.clear(); anchorIndex = null; renderRows(currentPapers); updateSelection(); });

  $("browse").addEventListener("click", async () => {
    const btn = $("browse"); btn.disabled = true; setMsg("Choose a folder in the window that just opened…");
    try {
      const r = await post("/api/v1/pick-folder", {});
      if (r.folder) { $("folder").value = r.folder; setMsg("Folder chosen. Press Scan folder to read it."); }
      else setMsg("");
    } catch (e) { setMsg(e.message, true); }
    finally { btn.disabled = false; }
  });

  $("scan").addEventListener("click", async () => {
    const btn = $("scan"); btn.disabled = true; setMsg("Scanning…");
    try {
      const r = await post("/api/v1/scan", { folder: $("folder").value.trim() || null });
      await refresh();
      setMsg("Scan finished: " + r.new + " new, " + r.duplicates + " duplicate copies skipped.");
    } catch (e) { setMsg(e.message, true); }
    finally { btn.disabled = false; }
  });
}

export function papersView() {
  anchorIndex = null;
  $("app").replaceChildren(shell());
  wire();
  model.load();
  const stopWatching = subscribe(() => { refresh().catch((e) => setMsg(e.message, true)); });  // a job finished
  refresh().catch((e) => setMsg(e.message, true));
  return stopWatching;
}
