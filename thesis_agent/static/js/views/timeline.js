// The timeline page #/timeline (spec section 15). Words are allowed here (a data-heavy page, like the tasks page
// and the dashboards); the rest follows the panel: black base, white faces, ONE accent (progress, today, reached
// milestones, focus), phases told apart by letter plates and fill patterns, tokens only, textContent only.
//
// Read-only view (edit mode is PL4, PDF export PL5): header (subtitle, stand date, title), the plan's own DE/EN
// switch (independent of the interface language; remembered in memory while the app runs, never stored), legend,
// Gantt chart, the three tables. The plan is loaded on mount and again whenever the window gets the focus; a
// redraw happens only when the plan, the language or today changed, and a focused bar keeps its focus.
import { get } from "../api.js";
import { el } from "../components/el.js";
import { errorLine } from "../components/panel/sym.js";
import { icon } from "../components/panel/icons.js";
import { attachTip, hideTip, retitleTips } from "../components/panel/tooltip.js";
import { CONTROL_WORDS, pageLang } from "../components/panel/words.js";
import { legendButton } from "../components/panel/legend.js";
import { panelNav } from "../components/panel/nav.js";
import { plain } from "../components/panel/edit-bar.js";
import { ganttChart, ganttLegend } from "../components/panel/gantt.js";
import { ganttTip } from "../components/panel/gantt-tip.js";
import { planTables } from "../components/panel/plan-tables.js";
import { ddmmyyyy, localToday, planTasks, textOf, tlw } from "../components/panel/plan-calc.js";
import { toggleTheme } from "../theme.js";
import { exportButton } from "../components/panel/export-dialog.js";

const PLAN = "/api/v1/plan";
const LANGS = [["de", "Deutsch", "langDe"], ["en", "English", "langEn"]];

let remembered = null;  // the plan language chosen on this page (memory only)

export function timelineView() {
  const app = document.getElementById("app");
  document.body.classList.add("on-panel");
  let lang = remembered || pageLang();
  let plan = null;
  let failed = null;
  let drawn = null;
  let seq = 0;
  let alive = true;

  // ---- tools: page symbols (home first), theme, legend ----
  const theme = el("button", "panel-btn panel-theme");
  theme.type = "button";
  theme.append(icon("theme"));
  attachTip(theme, CONTROL_WORDS.theme);
  theme.addEventListener("click", () => toggleTheme());
  const end = el("div", "panel-tools-end");
  end.append(exportButton(() => lang), theme, legendButton());
  const tools = el("div", "panel-tools");
  tools.append(panelNav({ home: true }), end);

  // ---- the plan's language switch ----
  const langGroup = el("div", "tl-lang");
  langGroup.setAttribute("role", "group");
  const globe = icon("globe");
  globe.classList.add("panel-icon-sm");
  langGroup.append(globe);
  const langBtns = LANGS.map(([code, word]) => {
    const b = el("button", "tl-lang-btn", word);
    b.type = "button";
    b.lang = code;
    b.dataset.lang = code;
    b.addEventListener("click", () => {
      if (lang === code) return;
      lang = code;
      remembered = code;
      draw();
    });
    langGroup.append(b);
    return b;
  });
  const top = el("div", "tl-top");
  top.append(langGroup);

  // ---- the cabinet ----
  const eyebrow = el("p", "tl-eyebrow");
  const title = el("h2", "tl-title");
  title.id = "tl-title";
  const header = el("header", "tl-header");
  header.append(eyebrow, title);
  const msgHost = el("div", "tl-msg");
  const content = el("div", "tl-content");
  const cab = el("div", "panel-cab tl-cab");
  cab.append(top, header, msgHost, content);
  const page = el("section", "tl-page");
  page.setAttribute("aria-labelledby", title.id);
  page.append(tools, cab);
  app.replaceChildren(page);
  const tip = ganttTip(cab);

  function labelSwitch() {
    const ui = pageLang();
    langGroup.setAttribute("aria-label", tlw("planLang", ui));
    for (const b of langBtns) {
      b.setAttribute("aria-pressed", String(b.dataset.lang === lang));
      b.title = tlw(LANGS.find((x) => x[0] === b.dataset.lang)[2], ui);
    }
  }

  function draw(force = false) {
    const today = localToday();
    const key = JSON.stringify([lang, today, plan, failed ? String(failed.message) : null]);
    if (!force && key === drawn) return;
    drawn = key;
    cab.lang = lang;
    labelSwitch();
    // keep the focus on the same bar or milestone across the redraw
    const active = document.activeElement;
    const keep = active && cab.contains(active) && active.dataset && active.dataset.code
      ? (active.classList.contains("tl-ms") ? ".tl-ms" : ".tl-bar") + `[data-code="${CSS.escape(active.dataset.code)}"]` : null;
    msgHost.replaceChildren(...(failed ? [errorLine(tlw("loadFailed", lang) + ": " + plain(failed, lang), "tasks-msg-line tl-msg-line")] : []));
    if (!plan) {
      title.textContent = tlw("page", lang);
      eyebrow.textContent = "";
      content.replaceChildren();
      return;
    }
    const st = plan.settings;
    title.textContent = textOf(st, "title", lang) || tlw("page", lang);
    const sub = textOf(st, "subtitle", lang);
    const stand = st.stand ? tlw("stand", lang) + " " + ddmmyyyy(st.stand) : "";
    eyebrow.textContent = [sub, stand].filter(Boolean).join(" · ");
    const gh = el("h3", "tl-h", tlw("gantt", lang));
    gh.id = "tl-h-gantt";
    const gantt = el("section", "tl-section tl-gantt");
    gantt.setAttribute("aria-labelledby", gh.id);
    gantt.append(gh, ganttLegend(plan, lang), ganttChart(plan, { lang, today }), el("p", "tl-note", tlw("note", lang)));
    if (!planTasks(plan).length) gantt.append(el("p", "tl-empty", tlw("empty", lang)));
    content.replaceChildren(gantt, ...planTables(plan, lang));
    tip.rebind();
    if (keep) {
      const again = cab.querySelector(keep);
      if (again) again.focus({ preventScroll: true });
    }
  }

  async function load() {
    const mine = ++seq;
    try {
      const p = await get(PLAN);
      if (mine !== seq || !alive) return;
      plan = p;
      failed = null;
    } catch (e) {
      if (mine !== seq || !alive) return;
      failed = e;
    }
    draw();
    page.dataset.ready = "1";
  }

  const onFocus = () => load();
  window.addEventListener("focus", onFocus);
  // the interface language changes the tooltips of the symbols and the switch's names, not the plan
  const langWatch = new MutationObserver(() => { retitleTips(); labelSwitch(); });
  langWatch.observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });

  draw(true);
  load();

  return () => {
    alive = false;
    seq += 1;
    window.removeEventListener("focus", onFocus);
    langWatch.disconnect();
    tip.destroy();
    hideTip();
    document.body.classList.remove("on-panel");
  };
}
