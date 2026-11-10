// The "Thinking…" card: shown when an answer carries `thinking: {id}`. Polls the job every 500 ms until it is
// done, failed or cancelled, then shows the reply (label only when done) and the material it used.
// Everything comes from the server as data and is set with textContent only. One card at a time (the caller
// destroys the old one); no timer outlives the card.
import { get, post } from "../api.js";
import { el } from "./el.js";
import { noteSpeaking } from "./voice-controller.js";
import { quoteBlock } from "./answer-card.js";
import { both, data, errorLine, symButton } from "./panel/sym.js";
import { CARD_WORDS } from "./panel/words.js";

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
  const summary = el("summary");
  summary.append(...both("Material the brainstorm used", "source", CARD_WORDS.material));
  box.append(summary);
  for (const s of sources) {
    box.append(data("p", "material-head", s.paper + " — " + s.label));
    for (const e of s.evidence) box.append(quoteBlock(e));
  }
  return box;
}

// Returns { root, destroy }. `initial` is the text the turn said ("Let me think about that.").
export function thinkingCard(id, initial) {
  const root = el("article", "answer-card thinking-card");
  root.setAttribute("aria-live", "off");  // the one announcement is made once, on completion (announce above)
  root.setAttribute("aria-busy", "true");
  const status = el("p", "answer-text");
  status.append(...both("Thinking…", "dots", CARD_WORDS.thinking, { sr: true }));
  const cancel = symButton("Cancel", "stop", CARD_WORDS.cancel);
  root.append(status, data("p", "hint", initial || ""), cancel);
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
    if (badge) {  // the label (e.g. "Brainstorm, not verified"): a brain symbol on the panel, the label as its word
      const b = el("span", "chip warn brainstorm-badge");
      b.append(...both(badge, "brain", { en: badge, de: badge }, { focusable: true }));
      kids.push(b);
    }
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
    const notRead = [];
    if (res.read_aloud === false) {
      const p = el("p", "hint");
      p.append(...both(NOT_READ, "speaker-off", CARD_WORDS.notRead, { focusable: true }));
      notRead.push(p);
    }
    if (res.read_aloud === true) noteSpeaking();  // the server began reading the reply: follow its speech
    if (res.state === "done") settle([data("p", "answer-text", res.text), ...notRead], res.label, res.sources);
    else if (res.state === "cancelled") {
      const p = el("p", "answer-text");
      p.append(...both(STOPPED, "stop", CARD_WORDS.stopped));
      settle([p], null, null, false);
    } else settle([errorLine(res.error || res.text || "Thinking failed. Please ask again."), ...notRead]);
    return true;
  }

  function problem(text) {
    settle([errorLine(text)], null, null, false);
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
      status.replaceChildren(errorLine(e.status === undefined ? OFFLINE : e.message, "cancel-error", "span"));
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
