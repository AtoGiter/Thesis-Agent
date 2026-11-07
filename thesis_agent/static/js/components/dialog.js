import { el } from "./el.js";

// Accessible confirm/message dialog on the native <dialog>. Resolves true on confirm, false otherwise.
export function openDialog({ title, body, confirmText = "OK", cancelText = "Cancel" }) {
  return new Promise((resolve) => {
    const dlg = el("dialog");
    dlg.setAttribute("aria-labelledby", "dialog-title");
    const h = el("h2", null, title); h.id = "dialog-title";
    const actions = el("div", "dialog-actions");
    const cancel = el("button", null, cancelText);
    const ok = el("button", "primary", confirmText);
    actions.append(cancel, ok);
    dlg.append(h, el("p", null, body), actions);
    let result = false;
    ok.addEventListener("click", () => { result = true; dlg.close(); });
    cancel.addEventListener("click", () => dlg.close());
    dlg.addEventListener("close", () => { dlg.remove(); resolve(result); });
    document.body.append(dlg);
    dlg.showModal();
    ok.focus();
  });
}
