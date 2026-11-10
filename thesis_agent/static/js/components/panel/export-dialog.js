// "Export PDF" on the timeline page (spec section 15; task PL5): a symbol button (the page/document icon, its word in
// the tooltip and the accessible name) that opens a native modal <dialog>: the PDF's language (Deutsch / English,
// the plan's current language chosen), two checkboxes (progress fill, today marker), Export and Cancel.
//
// Export posts {lang, include_progress, include_today} to POST /api/v1/plan/pdf; the server makes the PDF from the
// stored plan with its own headless browser, saves it in the export folder (never overwriting) and answers the file:
// the page offers it as a download (a blob URL) and shows the saved path (header X-Saved-To, percent-encoded) as
// plain text. A 503 (the PDF browser is not installed) shows the server's plain message and a "Print from the
// browser" button that closes the dialog and calls window.print() (the page's print stylesheet). Every other
// failure shows the plain message and keeps the dialog open.
//
// The dialog keeps the focus inside (Tab and Shift+Tab wrap), Escape, Cancel and the close symbol close it, and
// the focus returns to the button. textContent only; no colours here (panel.css, tokens only).
import { el } from "../el.js";
import { formatDetail } from "../../api.js";
import { icon } from "./icons.js";
import { attachTip } from "./tooltip.js";
import { pageLang } from "./words.js";

const URL_PDF = "/api/v1/plan/pdf";

export const EXPORT_WORDS = {
  button: { en: "Export PDF", de: "PDF exportieren" },
  title: { en: "Export the plan as a PDF", de: "Plan als PDF exportieren" },
  language: { en: "Language of the PDF", de: "Sprache des PDFs" },
  options: { en: "Show in the chart", de: "Im Diagramm zeigen" },
  progress: { en: "Progress fill in the bars", de: "Fortschritt in den Balken" },
  today: { en: "Today marker", de: "Heute-Markierung" },
  go: { en: "Export", de: "Exportieren" },
  cancel: { en: "Cancel", de: "Abbrechen" },
  close: { en: "Close", de: "Schließen" },
  working: { en: "Making the PDF…", de: "Das PDF wird erstellt…" },
  saved: { en: "Saved as", de: "Gespeichert unter" },
  print: { en: "Print from the browser", de: "Aus dem Browser drucken" },
  failed: { en: "The PDF could not be made", de: "Das PDF konnte nicht erstellt werden" },
};
const LANGS = [["de", "Deutsch"], ["en", "English"]];

let counter = 0;

const say = (key, ui) => EXPORT_WORDS[key][ui] || EXPORT_WORDS[key].en;

// The symbol button for the page's tool row; getLang() is the plan's current language.
export function exportButton(getLang) {
  const btn = el("button", "panel-btn tl-export");
  btn.type = "button";
  btn.append(icon("page"));
  attachTip(btn, EXPORT_WORDS.button);
  btn.setAttribute("aria-haspopup", "dialog");
  btn.addEventListener("click", () => openExportDialog({ lang: getLang(), opener: btn }));
  return btn;
}

function decodePath(value) {
  try { return decodeURIComponent(value || ""); } catch { return value || ""; }
}

function choice(type, name, value, text, checked) {
  const label = el("label", "tl-export-choice");
  const input = el("input");
  input.type = type;
  input.name = name;
  input.value = value;
  input.checked = checked;
  label.append(input, el("span", null, text));
  return { label, input };
}

function group(legendText, ...labels) {
  const fs = el("fieldset", "tl-export-group");
  fs.append(el("legend", null, legendText), ...labels);
  return fs;
}

export function openExportDialog({ lang, opener }) {
  const ui = pageLang();
  const dlg = el("dialog", "dash-dialog tl-export-dialog");
  dlg.lang = ui;
  const id = "tl-export-title-" + (++counter);
  dlg.setAttribute("aria-labelledby", id);

  const head = el("div", "dash-dialog-head");
  const h = el("h2", null, say("title", ui));
  h.id = id;
  const close = el("button", "panel-btn dash-dialog-close");
  close.type = "button";
  close.append(icon("close"));
  attachTip(close, EXPORT_WORDS.close);
  close.addEventListener("click", () => dlg.close());
  head.append(h, close);

  const form = el("form", "tl-export-form");
  form.method = "dialog";
  form.noValidate = true;
  const radios = LANGS.map(([code, word]) => {
    const c = choice("radio", "tl-pdf-lang", code, word, code === lang);
    c.label.lang = code;
    return c;
  });
  if (!radios.some((r) => r.input.checked)) radios[0].input.checked = true;
  const progress = choice("checkbox", "include_progress", "1", say("progress", ui), true);
  const today = choice("checkbox", "include_today", "1", say("today", ui), true);

  const msg = el("p", "dash-form-msg tl-export-msg");
  msg.setAttribute("aria-live", "polite");
  const printBtn = el("button", "dash-btn tl-export-print", say("print", ui));
  printBtn.type = "button";
  printBtn.hidden = true;
  printBtn.addEventListener("click", () => {
    dlg.close();
    window.print();
  });

  const go = el("button", "dash-btn tl-export-go", say("go", ui));
  go.type = "submit";
  const cancel = el("button", "dash-btn tl-export-cancel", say("cancel", ui));
  cancel.type = "button";
  cancel.addEventListener("click", () => dlg.close());
  const acts = el("div", "tl-export-acts");
  acts.append(printBtn, cancel, go);

  form.append(group(say("language", ui), ...radios.map((r) => r.label)),
    group(say("options", ui), progress.label, today.label), msg, acts);

  function tell(text, failed = false) {
    msg.textContent = text || "";
    if (failed) msg.setAttribute("role", "alert"); else msg.removeAttribute("role");
    msg.classList.toggle("failed", failed);
  }

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (go.disabled) return;
    const chosen = radios.find((r) => r.input.checked);
    const body = { lang: chosen ? chosen.input.value : "en", include_progress: progress.input.checked,
      include_today: today.input.checked };
    go.disabled = true;
    printBtn.hidden = true;
    tell(say("working", ui));
    try {
      const res = await fetch(URL_PDF, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body) });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        const text = formatDetail(data && data.detail);
        tell(text === "Request failed" ? say("failed", ui) + " (" + res.status + ")." : text, true);
        if (res.status === 503) printBtn.hidden = false;
        return;
      }
      const named = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "");
      const filename = named ? named[1] : "plan.pdf";
      const saved = decodePath(res.headers.get("X-Saved-To"));
      const blob = await res.blob();
      const href = URL.createObjectURL(blob);
      const a = el("a");
      a.href = href;
      a.download = filename;
      a.hidden = true;
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(href), 1000);
      tell(say("saved", ui) + ": " + (saved || filename));
    } catch (e) {
      tell(say("failed", ui) + ": " + (e && e.message ? e.message : String(e)) + ".", true);
    } finally {
      go.disabled = false;
    }
  });

  dlg.append(head, form);
  // a click on the backdrop (outside the box) closes it
  dlg.addEventListener("click", (ev) => {
    if (ev.target !== dlg) return;
    const r = dlg.getBoundingClientRect();
    if (ev.clientX < r.left || ev.clientX > r.right || ev.clientY < r.top || ev.clientY > r.bottom) dlg.close();
  });
  // the focus stays inside: Tab from the last control goes to the first, Shift+Tab from the first to the last
  dlg.addEventListener("keydown", (ev) => {
    if (ev.key !== "Tab") return;
    const all = [...dlg.querySelectorAll("button, input, select, textarea, [tabindex]")]
      .filter((e) => !e.disabled && e.tabIndex >= 0 && e.getClientRects().length
        && !(e.type === "radio" && !e.checked));
    if (!all.length) return;
    const first = all[0], end = all[all.length - 1];
    if (ev.shiftKey && (document.activeElement === first || !dlg.contains(document.activeElement))) {
      ev.preventDefault(); end.focus();
    } else if (!ev.shiftKey && (document.activeElement === end || !dlg.contains(document.activeElement))) {
      ev.preventDefault(); first.focus();
    }
  });
  dlg.addEventListener("close", () => {
    dlg.remove();
    if (opener && opener.isConnected) opener.focus();
  });
  document.body.append(dlg);
  dlg.showModal();
  const start = radios.find((r) => r.input.checked);
  if (start) start.input.focus();
  return dlg;
}
