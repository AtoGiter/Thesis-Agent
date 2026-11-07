// Jobs view at #/jobs: the latest background jobs with a per-paper result list.
import { get } from "../api.js";
import { subscribe } from "../store.js";
import { el } from "../components/el.js";
import { chip } from "../components/chip.js";
import { describe, summarize } from "../components/job-bar.js";

const $ = (id) => document.getElementById(id);
const KIND = { done: "unclassified", queued: "unreviewed", running: "unreviewed" };

function when(iso) { return (iso || "").replace("T", " ").slice(0, 16); }

function resultsList(job, names) {
  const results = (job.progress && job.progress.results) || [];
  if (!results.length) return null;
  const d = el("details", "job-results");
  d.append(el("summary", null, results.length + (results.length === 1 ? " paper" : " papers")));
  const ul = el("ul");
  results.forEach((r) => {
    const name = names[r.paper_id] || "Paper " + r.paper_id;
    ul.append(el("li", r.status === "failed" ? "failed" : "", name + ": " + r.status + (r.error ? " — " + r.error : "")));
  });
  d.append(ul);
  return d;
}

function row(job, names) {
  const tr = el("tr");
  const status = el("td"); status.append(chip(KIND[job.status] || "confidential", job.status));
  const detail = el("td");
  const active = job.status === "queued" || job.status === "running";
  detail.append(el("div", null, active ? describe(job) : summarize(job).replace(/ — see Jobs$/, "")));
  const list = resultsList(job, names);
  if (list) detail.append(list);
  tr.append(el("td", null, "#" + job.id), status, el("td", null, when(job.created_at)), detail);
  return tr;
}

export function jobsView() {
  let alive = true;
  const msg = el("div"); msg.id = "msg"; msg.setAttribute("role", "status");
  const body = el("tbody"); body.id = "job-rows";
  const head = el("tr");
  ["Job", "Status", "Started", "Progress"].forEach((t) => head.append(el("th", null, t)));
  const thead = el("thead"); thead.append(head);
  const table = el("table"); table.append(thead, body);
  const wrap = el("div", "tablewrap"); wrap.append(table);
  $("app").replaceChildren(el("h2", null, "Jobs"), msg, wrap);

  async function load() {
    try {
      const [jobs, papers] = await Promise.all([get("/api/v1/jobs?limit=50"), get("/api/v1/papers")]);
      if (!alive || !$("job-rows")) return;
      const names = Object.fromEntries(papers.map((p) => [p.id, p.filename]));
      if (!jobs.length) {
        const td = el("td", "empty", "No jobs yet. Press Extract on the Papers page."); td.colSpan = 4;
        const tr = el("tr"); tr.append(td); body.replaceChildren(tr);
      } else body.replaceChildren(...jobs.map((j) => row(j, names)));
      $("msg").textContent = "";
    } catch (e) { if (alive && $("msg")) { $("msg").textContent = e.message; $("msg").className = "error"; } }
  }

  const stopWatching = subscribe(load);
  load();
  return () => { alive = false; stopWatching(); };
}
