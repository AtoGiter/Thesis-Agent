// Persistent job bar: follows one background job by polling GET /api/v1/jobs/{id} every 2 s.
// One request at a time (the next poll is scheduled only after the previous one ends); no polling
// while the page is hidden or after it is unloaded; a finished job is never polled again.
import { get, post } from "../api.js";
import { el } from "./el.js";
import { set, state } from "../store.js";

export const POLL_MS = 2000;
export const MAX_FAILED_POLLS = 5;
const LOST = "Lost contact with the server.";
const GONE = "This job no longer exists.";
const CANCELLING = "Cancelling… (it stops after the current step)";
const ACTIVE = ["queued", "running"];
let box = null;
let jobId = null;
let timer = null;
let inflight = false;
let failures = 0;  // consecutive failed polls; reset by any answer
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
  const text = cancelling ? CANCELLING : describe(job);
  if (line.text.textContent !== text) line.text.textContent = text;  // the bar is a live region: only announce a change
  line.cancel.disabled = cancelling;
}

function showText(text, finished) {
  line = null;
  const root = el("div", "job-line" + (finished ? " finished" : ""));
  root.append(el("span", "job-text", text));
  box.replaceChildren(root);
}

// Stop for good (until a job is attached again) and say why in plain words.
function giveUp(message) {
  jobId = null;
  cancelling = false;
  failures = 0;
  stop();
  showText(message, false);
}

async function tick() {
  timer = null;
  if (inflight || jobId === null || document.hidden) return;
  inflight = true;
  const id = jobId;
  let job = null;
  let failed = false;
  let gone = false;
  try { job = await get("/api/v1/jobs/" + id); } catch (e) { failed = true; gone = e.status === 404; } finally { inflight = false; }
  if (id !== jobId) { schedule(); return; }  // a newer job was attached while this request ran
  if (gone) { giveUp(GONE); return; }  // the job id is unknown to the server: polling cannot help
  if (failed) {
    failures += 1;
    if (failures >= MAX_FAILED_POLLS) { giveUp(LOST); return; }
    schedule();  // a hiccup: keep the last line and try again
    return;
  }
  failures = 0;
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
  failures = 0;
  line = null;
  stop();
  tick();
}

// After a confirmed spoken or typed action: follow the newest job if one is waiting or running.
export function followNewestJob() { attachToRunning(); }

async function attachToRunning() {
  try {
    const jobs = await get("/api/v1/jobs?limit=1");
    if (jobId === null && jobs.length && ACTIVE.includes(jobs[0].status)) trackJob(jobs[0].id);
  } catch { /* the bar stays empty */ }
}

// Returns an unmount function (stops polling and removes the page listeners).
export function mountJobBar(container) {
  box = container;
  const onVisibility = () => {
    if (document.hidden) stop();
    else if (jobId !== null && !inflight && timer === null) tick();
  };
  const onPageHide = () => { stop(); jobId = null; };
  const onPageShow = (ev) => { if (ev.persisted) attachToRunning(); };  // restored from the back/forward cache
  document.addEventListener("visibilitychange", onVisibility);
  window.addEventListener("pagehide", onPageHide);
  window.addEventListener("pageshow", onPageShow);
  attachToRunning();
  return () => {
    document.removeEventListener("visibilitychange", onVisibility);
    window.removeEventListener("pagehide", onPageHide);
    window.removeEventListener("pageshow", onPageShow);
    stop();
    jobId = null;
  };
}
