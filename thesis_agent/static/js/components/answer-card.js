// One assistant answer: the text, the stored quotes (collapsed), "Which one?" buttons, and Yes/No for an action.
// Everything comes from the server as data and is set with textContent only.
import { el } from "./el.js";
import { confirmCard } from "./confirm-card.js";

// The panel's "Show sources" switch: whether a new answer's sources start open (the owner can still fold them).
let sourcesOpen = false;
export function setSourcesOpen(open) { sourcesOpen = !!open; }

function sourceBlock(source) {
  const edited = source.backs === "model_value";
  const box = el("details", "source");
  box.open = sourcesOpen;
  box.append(el("summary", null, (edited ? "The model's sources: " : "Sources: ") + source.paper + " — " + source.label));
  if (edited) box.append(el("p", "source-note", "You edited this value. These quotes do not back your edit; they back the model's answer."));
  for (const e of source.evidence) {
    const quote = el("div", "quote");
    quote.append(el("blockquote", null, e.quote), el("span", "page", "Page " + e.page));
    box.append(quote);
  }
  return box;
}

// handlers: { pick(optionText), confirm(boolean) }
export function answerCard(out, handlers) {
  const root = el("article", "answer-card");
  root.append(el("p", "answer-text", out.text));
  for (const s of out.sources) root.append(sourceBlock(s));
  if (out.options.length) {
    const opts = el("div", "options");
    for (const o of out.options) {
      const b = el("button", null, o);
      b.addEventListener("click", () => handlers.pick(o));
      opts.append(b);
    }
    root.append(opts);
  }
  if (out.pending_action) root.append(confirmCard(out.pending_action, handlers.confirm));
  return root;
}
