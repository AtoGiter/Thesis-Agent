// One assistant answer: the text, the stored quotes (collapsed), "Which one?" buttons, and Yes/No for an action.
// Everything comes from the server as data and is set with textContent only.
import { el } from "./el.js";
import { confirmCard } from "./confirm-card.js";
import { both, data } from "./panel/sym.js";
import { CARD_WORDS } from "./panel/words.js";

// The panel's "Show sources" switch: whether a new answer's sources start open (the owner can still fold them).
let sourcesOpen = false;
export function setSourcesOpen(open) { sourcesOpen = !!open; }

// One stored quote and its page ("Page 3" on the old pages, a page symbol and "3" on the panel).
export function quoteBlock(e) {
  const quote = el("div", "quote");
  const page = el("span", "page");
  page.append(...both("Page ", "page", CARD_WORDS.page), data("span", "page-no", String(e.page)));
  quote.append(data("blockquote", null, e.quote), page);
  return quote;
}

function sourceBlock(source) {
  const edited = source.backs === "model_value";
  const box = el("details", "source");
  box.open = sourcesOpen;
  const summary = el("summary");
  summary.append(...both(edited ? "The model's sources: " : "Sources: ", edited ? "edit" : "source",
    edited ? CARD_WORDS.modelSources : CARD_WORDS.sources), data("span", "source-name", source.paper + " — " + source.label));
  box.append(summary);
  if (edited) {
    const note = el("p", "source-note");
    note.append(...both(CARD_WORDS.editNote.en, "info", CARD_WORDS.editNote, { focusable: true }));
    box.append(note);
  }
  for (const e of source.evidence) box.append(quoteBlock(e));
  return box;
}

// handlers: { pick(optionText), confirm(boolean) }
export function answerCard(out, handlers) {
  const root = el("article", "answer-card");
  root.append(data("p", "answer-text", out.text));
  for (const s of out.sources) root.append(sourceBlock(s));
  if (out.options.length) {
    const opts = el("div", "options");
    for (const o of out.options) {
      const b = data("button", null, o);
      b.addEventListener("click", () => handlers.pick(o));
      opts.append(b);
    }
    root.append(opts);
  }
  if (out.pending_action) root.append(confirmCard(out.pending_action, handlers.confirm));
  return root;
}
