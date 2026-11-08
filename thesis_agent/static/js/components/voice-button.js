// A microphone button drawn from the shared voice controller. `compact`: header version, icon only, no text.
import { el } from "./el.js";
import { subscribe, toggle } from "./voice-controller.js";

const LABELS = {
  idle: ["false", "Ask by voice. Press to start listening."],
  listening: ["true", "Listening. Press to stop and send."],
  thinking: ["false", "Working on your question."],
  speaking: ["false", "Speaking. Press to interrupt and ask again."],
};
const NOTES = { listening: "Listening… press again to send", thinking: "Thinking…", speaking: "Speaking… press Escape to stop" };
const ICON = { idle: "🎤", listening: "⏺", thinking: "…", speaking: "🔊" };

export function mountVoiceButton(container, { compact = false } = {}) {
  const btn = el("button", "mic-btn", "");
  btn.type = "button";
  const icon = el("span", "mic-icon");
  icon.setAttribute("aria-hidden", "true");
  const text = compact ? null : el("span", "mic-text");
  btn.append(icon);
  if (text) btn.append(text);
  const note = compact ? null : el("span", "voice-note");
  btn.addEventListener("click", () => toggle());
  container.replaceChildren(btn, ...(note ? [note] : []));

  subscribe((v) => {
    const off = !v.available;
    const stuck = off && !v.retry;  // a failed status read stays pressable: pressing re-reads it
    btn.dataset.state = v.state;
    if (v.checking) btn.dataset.checking = "1"; else delete btn.dataset.checking;
    btn.disabled = stuck;
    if (off) {
      btn.setAttribute("aria-pressed", "false");
      btn.setAttribute("aria-label", v.checking ? "Checking whether voice is available." : "Voice is not available. " + v.reason);
      btn.removeAttribute("aria-disabled");
      btn.title = v.reason;
    } else {
      const [pressed, label] = LABELS[v.state];
      btn.setAttribute("aria-pressed", pressed);
      btn.setAttribute("aria-label", label);
      btn.title = label;
      // Not `disabled` while thinking: a disabled button would drop keyboard focus.
      if (v.state === "thinking") btn.setAttribute("aria-disabled", "true"); else btn.removeAttribute("aria-disabled");
    }
    icon.textContent = ICON[v.state];
    if (text) text.textContent = v.state === "idle" ? "Ask by voice" : "";
    if (note) note.textContent = v.error || (off ? (v.checking ? "" : v.reason) : (NOTES[v.state] || v.lastError || ""));
  });
}
