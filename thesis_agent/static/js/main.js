import { register, start } from "./router.js";
import { papersView } from "./views/papers.js";
import { resultsView } from "./views/results.js";
import { jobsView } from "./views/jobs.js";
import { fieldsView } from "./views/fields.js";
import { mountJobBar } from "./components/job-bar.js";
import { mountAskPanel } from "./components/ask-panel.js";
import { mountVoiceButton } from "./components/voice-button.js";
import { startVoice } from "./components/voice-controller.js";

register("papers", (params) => (params.id ? resultsView(params) : papersView(params)));
register("fields", fieldsView);
register("jobs", jobsView);
mountJobBar(document.getElementById("job-bar"));
mountAskPanel(document.getElementById("ask"));
mountVoiceButton(document.getElementById("voice-header"), { compact: true });
startVoice();
start();
