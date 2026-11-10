import { el } from "./el.js";

let counter = 0;

// Accessible confirm/message dialog on the native <dialog>. Resolves true only on the confirm button;
// Escape, the backdrop and Cancel all resolve false. A destructive confirm starts with Cancel focused,
// so a stray Enter cannot confirm it.
export function openDialog({ title, body, confirmText = "OK", cancelText = "Cancel", destructive = false }) {
  return new Promise((resolve) => {
    const dlg = el("dialog");
    const titleId = "dialog-title-" + (++counter);
    dlg.setAttribute("aria-labelledby", titleId);
    const h = el("h2", null, title); h.id = titleId;
    const actions = el("div", "dialog-actions");
    const cancel = el("button", null, cancelText);
    const ok = el("button", destructive ? null : "primary", confirmText);
    actions.append(cancel, ok);
    dlg.append(h, el("p", null, body), actions);
    let result = false;
    ok.addEventListener("click", () => { result = true; dlg.close(); });
    cancel.addEventListener("click", () => dlg.close());
    dlg.addEventListener("click", (ev) => {  // backdrop click: the pointer is outside the box (padding inside it does not count)
      if (ev.target !== dlg) return;
      const r = dlg.getBoundingClientRect();
      const inside = ev.clientX >= r.left && ev.clientX <= r.right && ev.clientY >= r.top && ev.clientY <= r.bottom;
      if (!inside) dlg.close();
    });
    dlg.addEventListener("close", () => { dlg.remove(); resolve(result); });
    document.body.append(dlg);
    dlg.showModal();
    (destructive ? cancel : ok).focus();
  });
}
