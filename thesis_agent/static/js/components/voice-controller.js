// ONE voice controller for the page: every mic button (header and Ask panel) draws from it, so they never disagree.
// States: idle / listening / thinking / speaking. The server is polled only while not idle (and once on load).
import { get, post } from "../api.js";
import { getConversationId, setConversationId } from "../conversation.js";

const POLL_MS = 400;
const MAX_POLL_FAILURES = 3;
const BUSY = /busy answering/i;
const LOST = "Lost contact with the server.";
const OFFLINE = "Could not reach the server. Is the app still running?";
const SERVER_ERROR = "Something went wrong with voice. Please try again.";
const ANNOUNCE = {
  idle: "Voice is ready.",
  listening: "Listening. Press again to send.",
  thinking: "Working on your question.",
  speaking: "Speaking the answer. Press Escape to stop.",
};

export const view = { checking: true, retry: false, available: false, reason: "", state: "idle", error: null, lastError: null };
const subscribers = new Set();
const resultHandlers = new Set();
let inflight = 0;
let seq = 0;  // bumped on every action and state change; a status answer older than the latest is discarded
let pollFailures = 0;
let timer = null;
let live = null;

export const subscribe = (fn) => { subscribers.add(fn); fn(view); return () => subscribers.delete(fn); };
export const onResult = (fn) => { resultHandlers.add(fn); };
const emit = () => subscribers.forEach((fn) => fn(view));

function announce(text) {
  if (!live) {
    live = document.getElementById("voice-live");
    if (!live) {
      live = document.createElement("div");
      live.id = "voice-live";
      live.className = "sr-only";
      live.setAttribute("aria-live", "polite");
      document.body.append(live);
    }
  }
  live.textContent = text;
}

function plain(e) {
  if (e.status === undefined) return OFFLINE;
  return e.status >= 500 && e.status !== 503 ? SERVER_ERROR : e.message;
}

function setState(next) {
  if (next === view.state) return;
  view.state = next;
  seq++;
  announce(ANNOUNCE[next]);
  if (next !== "idle" && !timer) timer = setTimeout(poll, POLL_MS);
}

function fail(e) {
  view.error = plain(e);
  setState("idle");
  announce(view.error);  // after setState: the live region ends with the error
}

function applyStatus(s) {
  view.checking = false;
  view.retry = false;
  view.available = s.available;
  view.reason = s.reason || "";
  view.lastError = s.last_error || null;
  if (!inflight) setState(s.state);
}

async function poll() {
  timer = null;
  if (!inflight) {
    const asked = seq;
    try {
      const s = await get("/api/v1/voice/status");
      pollFailures = 0;
      if (asked === seq && !inflight) applyStatus(s);
    } catch {
      if (++pollFailures >= MAX_POLL_FAILURES) { pollFailures = 0; view.error = LOST; setState("idle"); announce(LOST); }
    }
    emit();
  }
  if (view.state !== "idle" && !timer) timer = setTimeout(poll, POLL_MS);
}

export async function refresh() {
  try { applyStatus(await get("/api/v1/voice/status")); }
  catch (e) { view.checking = false; view.available = false; view.retry = true; view.reason = plain(e); }
  emit();
}

// The server may start speaking on its own (a finished thinking reply): look at the status once, so polling
// resumes, the state shows "speaking", and Escape and the mic button can interrupt it.
export const noteSpeaking = refresh;

export async function interrupt() {
  try { await post("/api/v1/voice/interrupt"); } catch { /* nothing to interrupt */ }
}

async function begin() {
  view.error = null;
  inflight++;
  try {
    // The service refuses to listen while it is still speaking (409): cut that off first. From idle go straight
    // to start, so another tab's recording is never stolen (the server answers "Already listening.").
    seq++;
    if (view.state === "speaking" || view.state === "thinking") await interrupt();
    let res;
    try { res = await post("/api/v1/voice/start", { conversation_id: getConversationId() }); }
    catch (e) {
      if (e.status !== 409 || !BUSY.test(e.message)) throw e;
      await interrupt();  // speech the page did not know about: cut it off once and try again once
      res = await post("/api/v1/voice/start", { conversation_id: getConversationId() });
    }
    setConversationId(res.conversation_id);
    setState("listening");
  } catch (e) {
    fail(e);
    if (e.status === 503) { inflight--; await refresh(); inflight++; }
  } finally { inflight--; }
}

async function finish() {
  view.error = null;
  inflight++;
  seq++;
  setState("thinking");
  emit();
  try {
    const res = await post("/api/v1/voice/stop");
    setConversationId(res.conversation_id);
    resultHandlers.forEach((fn) => fn(res));
    setState("speaking");  // the next status poll says when it is done
  } catch (e) { fail(e); }
  finally { inflight--; }
}

// One press: idle or speaking starts listening (speech is cut off first); listening sends; thinking waits.
export async function toggle() {
  if (inflight) return;
  if (view.retry) { view.error = null; await refresh(); if (!view.available) return; }
  if (!view.available) return;
  if (view.state === "listening") await finish();
  else if (view.state !== "thinking") await begin();
  emit();
}

export async function stopSpeaking() {
  if (view.state !== "speaking" || inflight) return;
  seq++;
  await interrupt();
  setState("idle");
  emit();
}

export function startVoice() {
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") stopSpeaking(); });
  // A closed or reloaded tab must never leave the microphone listening.
  window.addEventListener("pagehide", () => {
    if (view.state === "idle") return;
    if (!(navigator.sendBeacon && navigator.sendBeacon("/api/v1/voice/interrupt"))) {
      fetch("/api/v1/voice/interrupt", { method: "POST", keepalive: true }).catch(() => {});
    }
  });
  return refresh();
}
