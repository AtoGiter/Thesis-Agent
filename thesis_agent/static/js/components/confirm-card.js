// "Shall I ...?" with Yes and No buttons. Both buttons are disabled after one click so an answer is sent once.
import { el } from "./el.js";
import { data, symButton } from "./panel/sym.js";
import { CARD_WORDS } from "./panel/words.js";

export function confirmCard(pending, onAnswer) {
  const root = el("div", "confirm-card");
  root.setAttribute("role", "group");
  root.setAttribute("aria-label", "Confirm the action");
  const yes = symButton("Yes", "check", CARD_WORDS.yes, "primary");  // a check symbol on the panel
  const no = symButton("No", "cross", CARD_WORDS.no);
  const send = (confirm) => {
    yes.disabled = true;
    no.disabled = true;
    onAnswer(confirm);
  };
  yes.addEventListener("click", () => send(true));
  no.addEventListener("click", () => send(false));
  root.append(data("span", "confirm-what", pending.description), yes, no);
  return root;
}
