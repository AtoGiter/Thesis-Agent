// "Shall I ...?" with Yes and No buttons. Both buttons are disabled after one click so an answer is sent once.
import { el } from "./el.js";

export function confirmCard(pending, onAnswer) {
  const root = el("div", "confirm-card");
  root.setAttribute("role", "group");
  root.setAttribute("aria-label", "Confirm the action");
  const yes = el("button", "primary", "Yes");
  const no = el("button", null, "No");
  const send = (confirm) => {
    yes.disabled = true;
    no.disabled = true;
    onAnswer(confirm);
  };
  yes.addEventListener("click", () => send(true));
  no.addEventListener("click", () => send(false));
  root.append(el("span", "confirm-what", pending.description), yes, no);
  return root;
}
