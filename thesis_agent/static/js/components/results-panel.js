// Temporary inline results panel (Task 11 replaces it with a real Results view).
import { get } from "../api.js";
import { el } from "./el.js";

function renderQuote(e) {
  const q = el("blockquote", "quote", "“" + e.quote + "”");
  q.append(el("span", "page", "Page " + e.page));
  return q;
}

function renderField(f) {
  const box = el("div", "field");
  box.append(el("div", "fname", f.name.replace(/_/g, " ")), el("p", "fq", f.question));
  if (!f.value) { box.append(el("p", "fval none", "Not stated in this paper.")); return box; }
  box.append(el("p", "fval", f.value));
  const d = el("details", "evidence");
  d.append(el("summary", null, "Based on " + f.evidence.length + (f.evidence.length === 1 ? " passage" : " passages")));
  f.evidence.forEach((e) => d.append(renderQuote(e)));
  box.append(d);
  return box;
}

export async function showExtraction(id, setMsg) {
  try {
    const r = await get("/api/v1/papers/" + id + "/extraction");
    const box = document.getElementById("detail");
    const head = el("div");
    head.append(el("h2", null, r.paper.filename),
      el("p", "meta", "Read by " + r.meta.model + " · prompt " + r.meta.prompt_version + " · " + r.meta.created_at.slice(0, 10)
        + " · " + r.stats.verified + " answers verified, " + r.stats.rejected + " rejected"
        + (r.sector ? " · sector: " + r.sector : "")));
    box.replaceChildren(head, ...r.fields.map(renderField));
    if (r.limitations.length) {
      const lim = el("div", "field");
      lim.append(el("div", "fname", "limitations"), el("p", "fq", "What the authors name (or the passage implies) as weaknesses or assumptions."));
      r.limitations.forEach((c) => {
        const item = el("div", "lim-item");
        item.append(el("p", "fval", c.value + "  [" + c.kind + "]"));
        const d = el("details", "evidence"); d.append(el("summary", null, "Based on 1 passage"), renderQuote(c));
        item.append(d); lim.append(item);
      });
      box.append(lim);
    }
    box.className = "on"; box.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) { setMsg(e.message, true); }
}
