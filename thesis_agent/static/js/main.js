import { register, placeholder, start } from "./router.js";
import { papersView } from "./views/papers.js";
import { resultsView } from "./views/results.js";
import { jobsView } from "./views/jobs.js";
import { mountJobBar } from "./components/job-bar.js";

register("papers", (params) => (params.id ? resultsView(params) : papersView(params)));
register("fields", placeholder("Fields"));
register("jobs", jobsView);
mountJobBar(document.getElementById("job-bar"));
start();
