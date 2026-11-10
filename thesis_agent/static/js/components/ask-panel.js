// Typed Ask panel: one text box, the newest answer below it. The conversation id lives in memory only.
import { post } from "../api.js";
import { el } from "./el.js";
import { answerCard } from "./answer-card.js";
import { getConversationId, setConversationId } from "../conversation.js";
import { mountVoiceButton } from "./voice-button.js";
import { onResult } from "./voice-controller.js";
import { chosenModel } from "./model-control.js";
import { followNewestJob } from "./job-bar.js";
import { thinkingCard } from "./thinking-card.js";
import { both, data, errorLine } from "./panel/sym.js";
import { CARD_WORDS } from "./panel/words.js";

const LANGUAGES = { en: "English", de: "German" };
const SERVER_ERROR = "Something went wrong. Please try again.";
const OFFLINE = "Could not reach the server. Is the app still running?";

export function mountAskPanel(container) {
  let busy = false;
  let asked = false;  // the last answer asked "Shall I ...?"
  let thinking = null;  // the one live thinking card (its timer is stopped when a newer answer replaces it)
  const form = el("form", "ask-form");
  const label = el("label", null, "Ask about your papers");
  label.htmlFor = "ask-input";
  const input = el("input");
  input.type = "text";
  input.id = "ask-input";
  input.maxLength = 500;
  input.autocomplete = "off";
  const send = el("button", "primary", "Send");
  send.type = "submit";
  const hint = el("p", "hint", "Ask in English or German. Answers come only from your stored results.");
  const out = el("div", "ask-out");
  out.setAttribute("aria-live", "polite");
  const mic = el("div", "voice-host");
  mountVoiceButton(mic);
  form.append(label, input, send);
  // errors go next to (not inside) the polite answer region: role="alert" announces them once
  const errors = el("div", "ask-errors");
  container.replaceChildren(form, mic, hint, errors, out);

  function fail(e) {
    if (thinking) { thinking.destroy(); thinking = null; }
    if (e.status === 404) setConversationId(null);  // expired: the next question starts a new conversation
    const plain = e.status === undefined ? OFFLINE : (e.status >= 500 ? SERVER_ERROR : e.message);
    out.replaceChildren();
    errors.replaceChildren(errorLine(plain));
  }

  function show(res, heard = null) {
    errors.replaceChildren();
    if (thinking) { thinking.destroy(); thinking = null; }
    setConversationId(res.conversation_id);
    if (asked && !res.pending_action) followNewestJob();  // answered by Yes, a typed or a spoken yes: show the job
    asked = !!res.pending_action;
    hint.textContent = "Answer language: " + (LANGUAGES[res.language] || res.language) + ".";
    const lead = [];
    if (heard !== null) {  // "I heard: " on the old pages, an ear symbol on the panel; the heard words are data
      const p = el("p", "heard");
      p.append(...both("I heard: ", "ear", CARD_WORDS.heard), data("span", "heard-text", heard));
      lead.push(p);
    }
    if (res.thinking) {
      thinking = thinkingCard(res.thinking.id, res.text);
      out.replaceChildren(...lead, thinking.root);
      return thinking.root;
    }
    const card = answerCard(res, { pick: (text) => run("/api/v1/ask", { text, model: chosenModel() }), confirm: (yes) => run("/api/v1/ask/confirm", { confirm: yes }) });
    out.replaceChildren(...lead, card);
    return card;
  }

  // Focus afterwards: a typed question or an error goes back to the box; a clicked button vanished with the old
  // card, so the new card takes focus (never the page body).
  async function run(path, body, typed = false) {
    if (busy) return;
    busy = true;
    send.disabled = true;
    input.disabled = true;
    let card = null;
    try { card = show(await post(path, { ...body, conversation_id: getConversationId() })); }
    catch (e) { fail(e); }
    finally { busy = false; send.disabled = false; input.disabled = false; }
    if (card && !typed) { card.tabIndex = -1; card.focus(); } else input.focus();
  }

  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const text = input.value.trim();
    if (!text || busy) return;
    input.value = "";
    run("/api/v1/ask", { text, model: chosenModel() }, true);
  });

  // A spoken turn: "I heard: ..." above the same answer card a typed question gets. Focus stays on the mic button.
  onResult((res) => {
    if (!res.heard) {
      const p = el("p", "heard");
      p.append(...both(CARD_WORDS.notHeard.en, "ear-off", CARD_WORDS.notHeard, { focusable: true }));
      errors.replaceChildren();
      out.replaceChildren(p);
      return;
    }
    show(res.answer, res.heard);
  });
}
