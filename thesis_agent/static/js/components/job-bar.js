// Persistent job bar: follows one background job by polling GET /api/v1/jobs/{id} every 2 s.
// One request at a time (the next poll is scheduled only after the previous one ends); no polling
// while the page is hidden or after it is unloaded; a finished job is never polled again.
import { get, post } from "../api.js";
import { el } from "./el.js";
import { set, state } from "../store.js";
import { data, errorLine, symButton, symOnly, wordOnly } from "./panel/sym.js";
import { CARD_WORDS } from "./panel/words.js";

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

// The panel form of a running job: the layers symbol, a progress bar and numbers (paper n/N, chunk c/C) and the
// paper's name; the words stay in `.job-text` (read by screen readers, visually hidden on the panel).
function progressForm(job) {
  const p = job.progress || {};
  const kids = [symOnly("layers", CARD_WORDS.job, { decorative: true })];
  if (cancelling) kids.push(symOnly("stop", CARD_WORDS.cancelling, { decorative: true }), symOnly("dots", CARD_WORDS.cancelling, { decorative: true }));
  else if (job.status === "queued" || !p.paper) kids.push(symOnly("dots", CARD_WORDS.waiting, { decorative: true }));
  else {
    const bar = el("span", "job-progress");
    const fill = el("i");
    const done = p.papers ? ((p.paper - 1) + (p.chunks > 0 ? p.chunk / p.chunks : 0)) / p.papers : 0;
    fill.style.width = Math.max(0, Math.min(100, Math.round(done * 100))) + "%";
    bar.append(fill);
    kids.push(bar, data("span", "job-num", p.paper + "/" + p.papers));
    if (p.chunks > 0) kids.push(data("span", "job-num", p.chunk + "/" + p.chunks));
    if (p.current) kids.push(data("span", "job-paper", p.current));
  }
  return kids;
}

function showActive(job) {
  if (!line) {
    const root = el("div", "job-line");
    const text = el("span", "job-text word-sr");
    const form = el("span", "job-sym sym-only");
    form.setAttribute("aria-hidden", "true");
    const cancel = symButton("Cancel", "stop", CARD_WORDS.cancel);
    cancel.addEventListener("click", onCancel);
    root.append(form, text, cancel);
    box.replaceChildren(root);
    line = { root, text, form, cancel };
  }
  const text = cancelling ? CANCELLING : describe(job);
  if (line.text.textContent !== text) {  // the bar is a live region: only change (and announce) a new text
    line.text.textContent = text;
    line.form.replaceChildren(...progressForm(job));
  }
  line.cancel.disabled = cancelling;
}

// A finished job: the words in `.job-text`; on the panel a check with numbers (done, failed, skipped), a stop
// symbol (cancelled) or a cross with the reason (failed, interrupted, lost).
function showText(text, finished, job = null, problem = null) {
  line = null;
  const root = el("div", "job-line" + (finished ? " finished" : ""));
  if (problem !== null) {
    const err = errorLine("", "job-text", "span");
    const words = err.querySelector(".error-text");
    words.append(wordOnly(problem.prefix), document.createTextNode(problem.reason));
    root.append(err);
  } else {
    const form = el("span", "job-sym sym-only");
    form.setAttribute("aria-hidden", "true");
    if (job && job.status === "cancelled") form.append(symOnly("stop", CARD_WORDS.cancelled, { decorative: true }));
    else if (job) {
      const results = (job.progress && job.progress.results) || [];
      const n = (f) => results.filter(f).length;
      form.append(symOnly("check", CARD_WORDS.extracted, { decorative: true }), data("span", "job-num", String(n((r) => r.status === "done"))),
        symOnly("cross", CARD_WORDS.failed, { decorative: true }), data("span", "job-num", String(n((r) => r.status === "failed"))));
      const skipped = n((r) => r.status.startsWith("skipped"));
      if (skipped) form.append(symOnly("skip", { en: "Skipped", de: "Übersprungen" }, { decorative: true }), data("span", "job-num", String(skipped)));
    }
    root.append(form, el("span", "job-text word-sr", text));
  }
  box.replaceChildren(root);
}

// Stop for good (until a job is attached again) and say why in plain words.
function giveUp(message) {
  jobId = null;
  cancelling = false;
  failures = 0;
  stop();
  showText(message, false, null, { prefix: "", reason: message });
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
  if (job.status === "failed") showText(summarize(job), true, job, { prefix: "Failed: ", reason: job.error || "unknown error" });
  else if (job.status === "interrupted") showText(summarize(job), true, job, { prefix: "", reason: summarize(job) });
  else showText(summarize(job), true, job);
  set({ jobsFinished: (state.jobsFinished || 0) + 1 });  // views refresh their data
}

async function onCancel() {
  if (jobId === null || !line) return;
  line.cancel.disabled = true;
  try { await post("/api/v1/jobs/" + jobId + "/cancel"); cancelling = true;
    if (line) { line.text.textContent = CANCELLING; line.form.replaceChildren(...progressForm({})); } }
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
