// One per page (fixed ids). "Model" text input with a datalist of installed Ollama models. The choice is remembered
// in localStorage and stored as the panel's `model` setting (PUT of that key only), so spoken questions use it too.
import { get, post, put } from "../api.js";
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
  let touched = false;  // typed into before the stored choice arrived: the owner's typing wins
  input.addEventListener("input", () => { touched = true; });
  input.addEventListener("change", async () => {
    const value = input.value.trim();
    writePref(MODEL_KEY, value);
    const failed = "The model was not saved: ";
    try {
      await put("/api/v1/panel/settings", { model: value || null });
      if (hint.textContent.startsWith(failed)) hint.textContent = "";
    } catch (e) { hint.textContent = failed + e.message; }
  });
  const ctl = {
    root, input,
    value: () => input.value.trim(),
    async load() {
      get("/api/v1/panel/settings").then((st) => {
        if (st.model && !touched) { input.value = st.model; writePref(MODEL_KEY, st.model); }
      }).catch(() => { /* the remembered choice stays */ });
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
