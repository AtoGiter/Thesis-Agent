// One per page (fixed ids). "Model" text input with a datalist of installed Ollama models; the choice is remembered in localStorage.
import { get, post } from "../api.js";
import { el } from "./el.js";
import { trackJob } from "./job-bar.js";
import { readPref, writePref } from "../prefs.js";

const MODEL_KEY = "thesis-agent.model";

export function modelControl() {
  const root = el("div", "model-control");
  const label = el("label", null, "Model"); label.htmlFor = "model";
  const input = el("input"); input.type = "text"; input.id = "model";
  input.setAttribute("list", "model-list"); input.placeholder = "e.g. qwen3:8b"; input.autocomplete = "off";
  const list = el("datalist"); list.id = "model-list";
  const hint = el("span", "hint"); hint.id = "model-hint";
  root.append(label, input, list, hint);
  input.value = readPref(MODEL_KEY) || "";
  input.addEventListener("change", () => writePref(MODEL_KEY, input.value.trim()));
  const ctl = {
    root, input,
    value: () => input.value.trim(),
    async load() {
      try {
        const r = await get("/api/v1/models");
        list.replaceChildren(...r.models.map((m) => { const o = el("option"); o.value = m.name; return o; }));
        hint.textContent = r.error || "";
      } catch (e) { hint.textContent = e.message; }
    },
  };
  return ctl;
}

// The model chosen in the page (the Model box if shown, else the remembered choice); null when none.
export function chosenModel() {
  const box = document.getElementById("model");
  return (box && box.value.trim()) || readPref(MODEL_KEY) || null;
}

// Start an extraction job for the given paper ids; progress then shows in the job bar.
export async function startExtract(ids, ctl, setMsg) {
  const model = ctl.value();
  writePref(MODEL_KEY, model);
  try {
    const r = await post("/api/v1/jobs", { type: "extract", paper_ids: ids, model: model || null, force: false });
    setMsg("Extraction started for " + ids.length + (ids.length === 1 ? " paper." : " papers."));
    trackJob(r.id);
  } catch (e) { setMsg(e.message, true); }
}
