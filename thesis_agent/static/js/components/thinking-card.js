// The "Thinking…" card: shown when an answer carries `thinking: {id}`. Polls the job every 500 ms until it is
// done, failed or cancelled, then shows the reply (label only when done) and the material it used.
// Everything comes from the server as data and is set with textContent only. One card at a time (the caller
// destroys the old one); no timer outlives the card.
import { get, post } from "../api.js";
import { el } from "./el.js";
import { noteSpeaking } from "./voice-controller.js";

const POLL_MS = 500;
const MAX_FAILURES = 3;
const OFFLINE = "Could not reach the server. Is the app still running?";
const LOST = "Lost contact with the server while thinking. Please ask again.";
const FORGOTTEN = "This question is no longer being thought about. Please ask again.";
const STOPPED = "Stopped.";
const NOT_READ = "Not read aloud: voice was busy.";
let live = null;

function announce(text) {
  if (!live) {
    live = document.getElementById("thinking-live");
    if (!live) {
      live = el("div", "sr-only");
      live.id = "thinking-live";
      live.setAttribute("aria-live", "polite");
      document.body.append(live);
    }
  }
  live.textContent = text;
}

function material(sources) {
  const box = el("details", "material");
  box.append(el("summary", null, "Material the brainstorm used"));
  for (const s of sources) {
    box.append(el("p", "material-head", s.paper + " — " + s.label));
    for (const e of s.evidence) {
      const quote = el("div", "quote");
      quote.append(el("blockquote", null, e.quote), el("span", "page", "Page " + e.page));
      box.append(quote);
    }
  }
  return box;
}

// Returns { root, destroy }. `initial` is the text the turn said ("Let me think about that.").
export function thinkingCard(id, initial) {
  const root = el("article", "answer-card thinking-card");
  root.setAttribute("aria-live", "off");  // the one announcement is made once, on completion (announce above)
  root.setAttribute("aria-busy", "true");
  const status = el("p", "answer-text", "Thinking…");
  const cancel = el("button", null, "Cancel");
  cancel.type = "button";
  root.append(status, el("p", "hint", initial || ""), cancel);
  const base = "/api/v1/ask/thinking/" + encodeURIComponent(id);
  let seq = 0;  // bumped on cancel and on destroy: an answer older than the latest is ignored
  let timer = null;
  let finished = false;
  let failures = 0;
  let cancelling = false;

  function stop() { if (timer) { clearTimeout(timer); timer = null; } }

  function settle(lines, badge, sources, say = true) {
    finished = true;
    stop();
    const hadFocus = root.contains(document.activeElement);
    root.removeAttribute("aria-busy");
    const kids = [];
    if (badge) kids.push(el("span", "chip warn brainstorm-badge", badge));
    for (const l of lines) kids.push(l);
    if (sources && sources.length) kids.push(material(sources));
    root.replaceChildren(...kids);
    root.tabIndex = -1;
    if (hadFocus) root.focus();  // the Cancel button vanished: the card takes focus, never the page body
    if (say) announce(lines.map((l) => l.textContent).join(" "));  // completion and failure only
  }

  function apply(res) {
    if (res.state === "running") return false;
    // a spoken question whose reply could not be read aloud (the voice was busy): say so, as plain text
    const notRead = res.read_aloud === false ? [el("p", "hint", NOT_READ)] : [];
    if (res.read_aloud === true) noteSpeaking();  // the server began reading the reply: follow its speech
    if (res.state === "done") settle([el("p", "answer-text", res.text), ...notRead], res.label, res.sources);
    else if (res.state === "cancelled") settle([el("p", "answer-text", STOPPED)], null, null, false);
    else settle([el("p", "ask-error", res.error || res.text || "Thinking failed. Please ask again."), ...notRead]);
    return true;
  }

  function problem(text) {
    settle([el("p", "ask-error", text)], null, null, false);
  }

  async function poll() {
    timer = null;
    if (finished) return;
    const asked = seq;
    try {
      const res = await get(base);
      if (asked !== seq || finished) return;
      failures = 0;
      if (!apply(res)) schedule();
    } catch (e) {
      if (asked !== seq || finished) return;
      if (e.status === 404) return problem(FORGOTTEN);
      if (++failures >= MAX_FAILURES) return problem(e.status === undefined ? LOST : e.message);
      schedule();
    }
  }

  function schedule() {
    if (!finished && !timer && document.visibilityState !== "hidden") timer = setTimeout(poll, POLL_MS);
  }

  function reopen() { cancelling = false; cancel.removeAttribute("aria-disabled"); }

  cancel.addEventListener("click", async () => {
    if (finished || cancelling) return;
    cancelling = true;  // not `disabled`: a disabled button would drop the keyboard focus
    cancel.setAttribute("aria-disabled", "true");
    seq++;  // any poll in flight is stale now
    stop();
    const asked = seq;
    try {
      const res = await post(base + "/cancel");
      if (asked !== seq || finished) return;
      if (!apply(res)) { reopen(); schedule(); }
    } catch (e) {
      if (asked !== seq || finished) return;
      if (e.status === 404) return problem(FORGOTTEN);
      reopen();
      status.textContent = e.status === undefined ? OFFLINE : e.message;
      schedule();
    }
  });

  function onVisibility() {
    if (document.visibilityState === "hidden") stop(); else if (!finished) { stop(); schedule(); }
  }
  function destroy() {
    seq++;
    finished = true;
    stop();
    document.removeEventListener("visibilitychange", onVisibility);
    window.removeEventListener("pagehide", destroy);
  }
  document.addEventListener("visibilitychange", onVisibility);
  window.addEventListener("pagehide", destroy);
  schedule();
  return { root, destroy };
}
