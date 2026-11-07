import { register, placeholder, start } from "./router.js";
import { papersView } from "./views/papers.js";

register("papers", papersView);
register("fields", placeholder("Fields"));
register("jobs", placeholder("Jobs"));
start();
