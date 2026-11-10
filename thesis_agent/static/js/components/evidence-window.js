import { el } from "./el.js";

export function quote(e) {
  const q = el("blockquote", "quote", "“" + e.quote + "”");
  q.append(el("span", "page", "Page " + e.page));
  return q;
}

// Native <details>: closed by default, keyboard and screen-reader friendly.
export function evidenceWindow(evidence) {
  const d = el("details", "evidence");
  d.append(el("summary", null, "Based on " + evidence.length + (evidence.length === 1 ? " passage" : " passages")));
  evidence.forEach((e) => d.append(quote(e)));
  return d;
}
