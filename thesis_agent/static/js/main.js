import { register, start } from "./router.js";
import { papersView } from "./views/papers.js";
import { resultsView } from "./views/results.js";
import { jobsView } from "./views/jobs.js";
import { fieldsView } from "./views/fields.js";
import { iconSheetView } from "./views/icon-sheet.js";
import { panelView } from "./views/panel.js";
import { dashboardView } from "./views/dashboard.js";
import { tasksView } from "./views/tasks.js";
import { timelineView } from "./views/timeline.js";
import { initTheme } from "./theme.js";
import { get } from "./api.js";
import { setSourcesOpen } from "./components/answer-card.js";
import { mountJobBar } from "./components/job-bar.js";
import { mountAskPanel } from "./components/ask-panel.js";
import { mountVoiceButton } from "./components/voice-button.js";
import { startVoice } from "./components/voice-controller.js";

initTheme();
register("panel", panelView);  // the home page: #/ (and any unknown route)
register("papers", (params) => (params.id ? resultsView(params) : papersView(params)));
register("fields", fieldsView);
register("jobs", jobsView);
register("icons", iconSheetView);
register("dashboard", dashboardView);  // #/dashboard/research, #/dashboard/thesis
register("tasks", tasksView);  // the task management page (spec section 15)
register("timeline", timelineView);  // the thesis timeline plan (spec section 15)
mountJobBar(document.getElementById("job-bar"));
mountAskPanel(document.getElementById("ask"));
mountVoiceButton(document.getElementById("voice-header"), { compact: true });
startVoice();
// "Show sources" applies to answers on every page, also when the session starts on #/papers
get("/api/v1/panel/settings").then((st) => setSourcesOpen(st.show_sources)).catch(() => { /* sources start closed */ });
start();
