// Persistent job bar: follows one background job by polling GET /api/v1/jobs/{id} every 2 s.
// One request at a time (the next poll is scheduled only after the previous one ends); no polling
// while the page is hidden or after it is unloaded; a finished job is never polled again.
import { get, post } from "../api.js";
import { el } from "./el.js";
import { set, state } from "../store.js";

export const POLL_MS = 2000;
const CANCELLING = "Cancelling… (it stops after the current step)";
const ACTIVE = ["queued", "running"];
let box = null;
let jobId = null;
let timer = null;
let inflight = false;
let cancelling = false;  // a cancel request was accepted; the job may still be finishing its current step
let line = null;   // { root, text, cancel } of the running-job line, reused between polls

export function describe(job) {
  if (job.status === "queued") return "Waiting to start…";
  const p = job.progress || {};
  if (!p.paper) return "Starting…";
  let t = "Paper " + p.paper + " of " + p.papers;
  if (p.chunks > 0) t += ", chunk " + p.chunk + " of " + p.chunks;
  return p.current ? t + " — " + p.current : t;
}

export function summarize(job) {
  if (job.status === "cancelled") return "Cancelled.";
  if (job.status === "failed") return "Failed: " + (job.error || "unknown error");
  if (job.status === "interrupted") return "Stopped: the server restarted while this job was running.";
  const results = (job.progress && job.progress.results) || [];
  const n = (s) => results.filter((r) => r.status === s).length;
  const skipped = results.filter((r) => r.status.startsWith("skipped")).length;
  return "Done: " + n("done") + " extracted, " + n("failed") + " failed" + (skipped ? ", " + skipped + " skipped" : "")
    + " — see Jobs";
}

function stop() { clearTimeout(timer); timer = null; }

function schedule() {
  stop();
  if (jobId !== null && !document.hidden) timer = setTimeout(tick, POLL_MS);
}

function showActive(job) {
  if (!line) {
    const root = el("div", "job-line");
    const text = el("span", "job-text");
    const cancel = el("button", null, "Cancel");
    cancel.addEventListener("click", onCancel);
    root.append(text, cancel);
    box.replaceChildren(root);
    line = { root, text, cancel };
  }
  line.text.textContent = cancelling ? CANCELLING : describe(job);
  line.cancel.disabled = cancelling;
}

function showText(text, finished) {
  line = null;
  const root = el("div", "job-line" + (finished ? " finished" : ""));
  root.append(el("span", "job-text", text));
  box.replaceChildren(root);
}

async function tick() {
  timer = null;
  if (inflight || jobId === null || document.hidden) return;
  inflight = true;
  const id = jobId;
  let job = null;
  let failed = false;
  try { job = await get("/api/v1/jobs/" + id); } catch { failed = true; } finally { inflight = false; }
  if (id !== jobId) { schedule(); return; }  // a newer job was attached while this request ran
  if (failed) { schedule(); return; }  // a hiccup: keep the last line and try again
  if (ACTIVE.includes(job.status)) { showActive(job); schedule(); return; }
  jobId = null;
  cancelling = false;
  stop();
  showText(summarize(job), true);
  set({ jobsFinished: (state.jobsFinished || 0) + 1 });  // views refresh their data
}

async function onCancel() {
  if (jobId === null || !line) return;
  line.cancel.disabled = true;
  try { await post("/api/v1/jobs/" + jobId + "/cancel"); cancelling = true; if (line) line.text.textContent = CANCELLING; }
  catch { /* already finished: the next poll shows how it ended */ }
  stop();
  tick();
}

export function trackJob(id) {
  jobId = id;
  cancelling = false;
  line = null;
  stop();
  tick();
}

async function attachToRunning() {
  try {
    const jobs = await get("/api/v1/jobs?limit=1");
    if (jobId === null && jobs.length && ACTIVE.includes(jobs[0].status)) trackJob(jobs[0].id);
  } catch { /* the bar stays empty */ }
}

export function mountJobBar(container) {
  box = container;
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stop();
    else if (jobId !== null && !inflight && timer === null) tick();
  });
  window.addEventListener("pagehide", () => { stop(); jobId = null; });
  attachToRunning();
}
