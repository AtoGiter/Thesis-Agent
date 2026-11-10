"""The thesis plan as an A4 landscape PDF in German or English (spec section 15, task PL5).

Two parts:
- `build_plan_html(plan, lang, include_progress, include_today, today)`: pure. A self-contained print page built
  from the stored plan only (GET /api/v1/plan's shape): title block, Gantt chart with legend, and the three tables
  (Milestones, Phases at a glance, Work packages and results). Inline CSS, system fonts, no script, no URL. Every
  plan text goes through html.escape. Paper-friendly: white paper, black and grey, ONE accent (ACCENT, a dark ice
  blue) used only for the progress fill and the today marker; phases are told apart by letter plates and fill
  patterns (solid, hatch, dots, cross-hatch, double line, wide hatch), so the page survives black-and-white
  printing. Any number of weeks: the week columns share the page width; more than MAX_BLOCK_WEEKS weeks are split
  into several Gantt blocks. Tables repeat their header row on every page and never split a row.
- `render_pdf(html, header, footer)`: headless Chromium through Playwright (optional extra `pdf`), offline: every
  request the page would make is aborted. Missing Playwright or Chromium raises PdfUnavailable (plain message with
  the install commands); the route turns it into a 503.

All words of the page live in WORDS (German and English). Week numbers use the plan store's helpers
(store/plan.py), the same rules as the timeline page (static/js/components/panel/plan-calc.js)."""
import html
import math
import os
import signal
import threading
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote, unquote

from thesis_agent.store.plan import iso_week, week_monday, week_of

ACCENT = "#00568a"     # the one accent: progress fill and today marker only
INK = "#111111"        # text, outlines, pattern lines
INK_2 = "#555555"      # secondary text
LINE = "#bdbdbd"       # table rules
GRID = "#e2e2e2"       # week grid lines
BAND = "#e8e8e8"       # non-working weeks
SOLID = "#c6c6c6"      # the "solid" phase fill
PAPER = "#ffffff"
FONT = "-apple-system, BlinkMacSystemFont, 'Helvetica Neue', Helvetica, Arial, 'Liberation Sans', sans-serif"

MAX_BLOCK_WEEKS = 26
PATTERNS = ("solid", "hatch", "dots", "cross", "double", "wide")
TIMEOUT_MS = 60_000
TIMEOUT_S = 60  # hard watchdog around the whole render
INSTALL = ('The PDF export needs Playwright with its Chromium browser, which is not installed. Install it with '
           'pip install ".[pdf]" and then playwright install chromium, or print the page from the browser.')
EXPORT_LOCK = threading.Lock()  # one export at a time

WORDS = {
    "stand": {"de": "Stand", "en": "As of"},
    "gantt": {"de": "Gantt-Diagramm", "en": "Gantt chart"},
    "keyBar": {"de": "Arbeitspaket, Füllmuster nach Phase", "en": "Work package, fill pattern by phase"},
    "keyMilestone": {"de": "Meilenstein, fällig am Freitag der Woche", "en": "Milestone, due on the Friday of the week"},
    "keyReached": {"de": "Meilenstein erreicht", "en": "Milestone reached"},
    "keyBand": {"de": "Nicht-Arbeitswochen", "en": "Non-working weeks"},
    "keyToday": {"de": "Heute", "en": "Today"},
    "keyProgress": {"de": "Fortschritt", "en": "Progress"},
    "note": {"de": "W = Projektwoche, Datum = Montag der Woche, KW = Kalenderwoche.",
             "en": "W = project week, date = Monday of the week, CW = calendar week."},
    "milestoneRow": {"de": "Meilensteine", "en": "Milestones"},
    "milestones": {"de": "Meilensteine", "en": "Milestones"},
    "phases": {"de": "Phasen im Überblick", "en": "Phases at a glance"},
    "packages": {"de": "Arbeitspakete und Ergebnisse", "en": "Work packages and results"},
    "colNr": {"de": "Nr.", "en": "No."},
    "colDate": {"de": "Termin", "en": "Date"},
    "colWeek": {"de": "Woche", "en": "Week"},
    "colWhat": {"de": "Was vorliegen muss", "en": "What must exist"},
    "colPhase": {"de": "Phase", "en": "Phase"},
    "colWeeks": {"de": "Wochen", "en": "Weeks"},
    "colPeriod": {"de": "Zeitraum", "en": "Period"},
    "colDuration": {"de": "Dauer", "en": "Duration"},
    "colPackage": {"de": "Arbeitspaket", "en": "Work package"},
    "colResult": {"de": "Ergebnis", "en": "Result"},
    "w": {"de": "W", "en": "W"},
    "cw": {"de": "KW", "en": "CW"},
    "to": {"de": "bis", "en": "to"},
    "reached": {"de": "erreicht", "en": "reached"},
    "outside": {"de": "außerhalb des Plans", "en": "outside the plan"},
    "week": {"de": "Woche", "en": "week"},
    "weeks": {"de": "Wochen", "en": "weeks"},
    "part": {"de": "Teil", "en": "part"},
    "empty": {"de": "Der Plan hat noch keine Arbeitspakete.", "en": "The plan has no work packages yet."},
    "page": {"de": "Seite", "en": "Page"},
    "of": {"de": "von", "en": "of"},
    "untitled": {"de": "Zeitplan", "en": "Schedule"},
}
MONTHS = {"de": ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"],
          "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]}
WEEKDAYS = {"de": ["Mo.", "Di.", "Mi.", "Do.", "Fr.", "Sa.", "So."], "en": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]}
FILE_STEMS = {"de": "Zeitplan-Bachelorarbeit", "en": "Thesis-Schedule"}


class PdfUnavailable(RuntimeError):
    """Playwright or its Chromium is missing; the message names the install commands."""


class PdfFailed(RuntimeError):
    """The browser started but could not make the PDF; the message is plain English."""


class PdfTimeout(PdfFailed):
    """The render took longer than TIMEOUT_S and was stopped."""


# ---- small helpers ------------------------------------------------------------------------------------------

def w(key: str, lang: str) -> str:
    return WORDS[key][lang]


def esc(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def text_of(obj: dict, field: str, lang: str) -> str:
    """The plan's own text in a language, else the other language (as on the timeline page)."""
    other = "en" if lang == "de" else "de"
    return str(obj.get(f"{field}_{lang}") or obj.get(f"{field}_{other}") or "")


def _day(value) -> date | None:
    try:
        return date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def ddmm(d: date) -> str:
    return d.strftime("%d.%m.")


def day_month(d: date) -> str:
    """"05.10" (the week row, as in the owner's original: no trailing dot)"""
    return d.strftime("%d.%m")


def ddmmyyyy(d: date) -> str:
    return d.strftime("%d.%m.%Y")


def day_date(d: date, lang: str) -> str:
    return f"{WEEKDAYS[lang][d.weekday()]}, {ddmmyyyy(d)}"


def week_range(a: int, b: int, lang: str) -> str:
    return f"{w('w', lang)}{a}" if a == b else f"{w('w', lang)}{a}–{b}"


def weeks_text(n: int, lang: str) -> str:
    return f"{n} {w('week' if n == 1 else 'weeks', lang)}"


def sentence(text: str) -> str:
    return text if not text or text[-1] in ".!?…:" else text + "."


def _pct(x: float) -> str:
    return f"{max(0.0, min(100.0, x)):.3f}".rstrip("0").rstrip(".") or "0"


# ---- the plan's shape ---------------------------------------------------------------------------------------

def plan_tasks(plan: dict) -> list[dict]:
    """The work packages (kind "plan") with a known phase and a start date, in phase order, then their own order."""
    order = {p["code"]: i for i, p in enumerate(plan.get("phases") or [])}
    tasks = [t for t in plan.get("tasks") or []
             if t.get("kind") == "plan" and t.get("phase") in order and _day(t.get("start"))]
    return [t for _, t in sorted(enumerate(tasks), key=lambda x: (order[x[1]["phase"]], x[0]))]


def task_weeks(start: date, weeks: int, t: dict) -> tuple[int, int]:
    """The weeks [from, to] a task covers, kept inside the plan (1..weeks)."""
    def clamp(k: int) -> int:
        return min(max(k, 1), weeks)
    first = _day(t.get("start"))
    last = _day(t.get("end")) or first
    a = clamp(week_of(start, first))
    return a, max(a, clamp(week_of(start, last)))


def plan_week(start: date, weeks: int, d: date) -> int | None:
    """The project week of a day when it lies inside the plan (1..weeks), else None."""
    k = week_of(start, d)
    return k if 1 <= k <= weeks else None


def task_in_plan(start: date, weeks: int, t: dict) -> bool:
    first = _day(t.get("start"))
    last = _day(t.get("end")) or first
    return plan_week(start, weeks, first) is not None and plan_week(start, weeks, last) is not None


def phase_span(plan: dict, code: str, tasks: list[dict], start: date, weeks: int):
    own = [t for t in tasks if t["phase"] == code]
    if not own:
        return None
    first = min(_day(t["start"]) for t in own)
    last = max(_day(t.get("end")) or _day(t["start"]) for t in own)
    a = task_weeks(start, weeks, {"start": first.isoformat()})[0]
    b = task_weeks(start, weeks, {"start": last.isoformat()})[0]
    return {"first": first, "last": last, "from": a, "to": max(a, b)}


def blocks_of(weeks: int) -> list[tuple[int, int]]:
    """Week ranges of the Gantt blocks: at most MAX_BLOCK_WEEKS weeks each, as even as possible."""
    n = max(1, math.ceil(weeks / MAX_BLOCK_WEEKS))
    base, extra = divmod(weeks, n)
    out, k = [], 1
    for i in range(n):
        size = base + (1 if i < extra else 0)
        out.append((k, k + size - 1))
        k += size
    return out


# ---- CSS ----------------------------------------------------------------------------------------------------

CSS = f"""
@page {{ size: A4 landscape; }}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; background: {PAPER}; color: {INK}; }}
body {{ font-family: {FONT}; font-size: 8.5pt; line-height: 1.3; -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
.head {{ margin: 0 0 3mm; border-bottom: 0.6pt solid {INK}; padding-bottom: 2mm; }}
.eyebrow {{ margin: 0; color: {INK_2}; font-size: 8pt; letter-spacing: 0.02em; }}
h1 {{ margin: 0.8mm 0 0; font-size: 17pt; font-weight: 700; }}
h2 {{ margin: 0 0 1.5mm; font-size: 11pt; font-weight: 700; }}
h3 {{ margin: 1mm 0; font-size: 8.5pt; font-weight: 600; color: {INK_2}; }}
h2, h3 {{ break-after: avoid; page-break-after: avoid; }}
section {{ margin: 0 0 4mm; }}
.tables {{ break-before: page; }}
.tables section + section {{ margin-top: 5mm; }}
.legend {{ display: flex; flex-wrap: wrap; gap: 1mm 4mm; margin: 0 0 2mm; font-size: 7pt; color: {INK}; }}
.legend > span {{ display: inline-flex; align-items: center; gap: 1.2mm; }}
.sw {{ position: relative; display: inline-block; width: 7mm; height: 2.6mm; border: 0.5pt solid {INK}; background: {PAPER}; overflow: hidden; }}
.sw .fill, .sw .pf {{ border: 0; }}
.sw-band {{ display: inline-block; width: 5mm; height: 3mm; background: {BAND}; }}
.sw-today {{ position: relative; display: inline-block; width: 2mm; height: 3.4mm; }}
.note {{ margin: -1mm 0 1.5mm; font-size: 6.8pt; color: {INK_2}; }}
.empty {{ font-size: 8pt; color: {INK_2}; }}
table {{ width: 100%; border-collapse: collapse; }}
thead {{ display: table-header-group; }}
tr {{ break-inside: avoid; page-break-inside: avoid; }}
.gantt {{ table-layout: fixed; margin: 0 0 3mm; font-size: 6.8pt; break-inside: avoid; }}
table.gantt + table.gantt {{ break-before: page; }}
.gantt col.name {{ width: 80mm; }}
.gantt th {{ font-weight: 600; padding: 0.4mm 0.3mm; border-bottom: 0.5pt solid {INK}; text-align: center; overflow: hidden; }}
.gantt th.corner {{ text-align: left; vertical-align: bottom; padding-left: 0.8mm; }}
.gantt th.mo {{ border-left: 0.5pt solid {LINE}; font-weight: 700; }}
.gantt th.wk {{ border-left: 0.5pt solid {GRID}; font-size: 5.6pt; line-height: 1.15; white-space: nowrap; }}
.gantt th.wk b {{ display: block; font-size: 6.4pt; }}
.gantt th.wk span {{ display: block; font-weight: 400; color: {INK_2}; }}
.gantt th.wk.off {{ background: {BAND}; }}
.gantt td {{ padding: 0; border-bottom: 0.4pt solid {GRID}; vertical-align: middle; }}
.gantt td.nm {{ padding: 0 1mm 0 0.8mm; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }}
.gantt tr.ph td {{ border-top: 0.5pt solid {LINE}; }}
.gantt tr.ph td.nm {{ font-weight: 700; }}
.gantt tr.ms td.nm {{ font-weight: 700; }}
.gantt .code {{ display: inline-block; min-width: 5.5mm; font-weight: 700; }}
.track {{ position: relative; height: 3.45mm; }}
tr.ms .track {{ height: 7.4mm; }}
tr.tl .track {{ height: 3.2mm; }}
.gantt tr.tl th, .gantt tr.tl td {{ border-bottom: 0; padding: 0; }}
.gl {{ position: absolute; top: 0; bottom: 0; width: 0; border-left: 0.4pt solid {GRID}; }}
.band {{ position: absolute; top: 0; bottom: 0; background: {BAND}; }}
.bar {{ position: absolute; top: 0.5mm; bottom: 0.5mm; border: 0.6pt solid {INK}; background: {PAPER}; overflow: hidden; }}
.pbar {{ position: absolute; top: 1.25mm; bottom: 1.25mm; background: {INK}; }}
.defs {{ position: absolute; width: 0; height: 0; overflow: hidden; }}
.fill {{ position: absolute; left: 0; top: 0; width: 100%; height: 100%; }}
.dm {{ position: absolute; top: 50%; width: 2.2mm; height: 2.2mm; margin: -1.1mm 0 0 -1.1mm; border: 0.8pt solid {INK}; background: {PAPER}; transform: rotate(45deg); }}
.dm.done {{ background: {INK}; }}
.dm.key, .dm.cell {{ position: relative; top: auto; display: inline-block; margin: 0 0.6mm; }}
.dm.cell {{ margin-left: 1.8mm; }}
.dmlab {{ position: absolute; font-size: 5.4pt; line-height: 1; font-weight: 700; transform: translateX(-50%); white-space: nowrap; }}
.dmlab.below {{ bottom: 0.1mm; }}
.dmlab.above {{ top: 0.1mm; }}
.dmlab.start {{ transform: none; }}
.dmlab.end {{ transform: translateX(-100%); }}
.pf {{ position: absolute; left: 0; bottom: 0; height: 45%; background: {ACCENT}; border-top: 0.4pt solid {PAPER}; border-right: 0.4pt solid {PAPER}; }}
.today {{ position: absolute; top: 0; bottom: 0; width: 0; border-left: 1pt dashed {ACCENT}; }}
.today-lab {{ position: absolute; bottom: 0.2mm; transform: translateX(-50%); padding: 0 0.8mm; border: 0.6pt solid {ACCENT}; border-radius: 0.6mm; color: {ACCENT}; background: {PAPER}; font-size: 5.6pt; line-height: 1.2; font-weight: 700; white-space: nowrap; }}
.plate {{ display: inline-block; min-width: 3.6mm; padding: 0 0.6mm; margin-right: 1mm; border: 0.6pt solid {INK}; border-radius: 0.8mm; text-align: center; font-weight: 700; font-size: 0.95em; line-height: 1.25; }}
.list th {{ text-align: left; font-weight: 700; padding: 1.2mm 1.6mm; border-bottom: 0.8pt solid {INK}; background: {PAPER}; }}
.list td {{ padding: 1.1mm 1.6mm; border-bottom: 0.4pt solid {LINE}; vertical-align: top; }}
.list .c {{ white-space: nowrap; font-weight: 700; width: 12mm; }}
.list .d {{ white-space: nowrap; }}
.list tr.grp {{ break-after: avoid; page-break-after: avoid; }}
.list tr.grp th {{ border-bottom: 0.5pt solid {LINE}; padding-top: 2mm; font-size: 8.5pt; }}
.list .sub {{ color: {INK_2}; }}
"""


# ---- the fill patterns (inline SVG: Chromium prints SVG patterns as crisp vector tiles) ----------------------

def _pattern_defs() -> str:
    line = f'stroke="{INK}"'
    paper = f'<rect width="8" height="8" fill="{PAPER}"/>'
    defs = {
        "solid": f'<pattern id="pat-solid" patternUnits="userSpaceOnUse" width="4" height="4">'
                 f'<rect width="4" height="4" fill="{SOLID}"/></pattern>',
        "hatch": f'<pattern id="pat-hatch" patternUnits="userSpaceOnUse" width="4" height="4" '
                 f'patternTransform="rotate(45)">{paper}<line x1="0.5" y1="0" x2="0.5" y2="4" {line} '
                 f'stroke-width="0.8"/></pattern>',
        "dots": f'<pattern id="pat-dots" patternUnits="userSpaceOnUse" width="4.4" height="4.4">{paper}'
                f'<circle cx="2.2" cy="2.2" r="0.85" fill="{INK}"/></pattern>',
        "cross": f'<pattern id="pat-cross" patternUnits="userSpaceOnUse" width="4" height="4" '
                 f'patternTransform="rotate(45)">{paper}<line x1="0.5" y1="0" x2="0.5" y2="4" {line} '
                 f'stroke-width="0.6"/><line x1="0" y1="0.5" x2="4" y2="0.5" {line} stroke-width="0.6"/></pattern>',
        "double": f'<pattern id="pat-double" patternUnits="userSpaceOnUse" width="8" height="8">{paper}'
                  f'<line x1="0.5" y1="0" x2="0.5" y2="8" {line} stroke-width="0.7"/>'
                  f'<line x1="2.4" y1="0" x2="2.4" y2="8" {line} stroke-width="0.7"/></pattern>',
        "wide": f'<pattern id="pat-wide" patternUnits="userSpaceOnUse" width="7" height="7" '
                f'patternTransform="rotate(-45)">{paper}<line x1="1" y1="0" x2="1" y2="7" {line} '
                f'stroke-width="2"/></pattern>',
    }
    return f'<svg class="defs" aria-hidden="true" focusable="false"><defs>{"".join(defs[p] for p in PATTERNS)}</defs></svg>'


def _fill(pattern: str) -> str:
    return (f'<svg class="fill" aria-hidden="true" focusable="false"><rect width="100%" height="100%" '
            f'fill="url(#pat-{pattern})"/></svg>')


# ---- the Gantt chart ----------------------------------------------------------------------------------------

def _legend(plan: dict, lang: str, show_progress: bool, show_today: bool) -> str:
    items = []
    for i, p in enumerate(plan.get("phases") or []):
        pat = PATTERNS[i % len(PATTERNS)]
        items.append(f'<span><span class="sw">{_fill(pat)}</span><span class="plate">{esc(p["code"])}</span>'
                     f'{esc(text_of(p, "name", lang))}</span>')
    items.append(f'<span><span class="sw">{_fill("solid")}</span>{esc(w("keyBar", lang))}</span>')
    if show_progress:
        items.append(f'<span><span class="sw"><i class="pf" style="width:60%"></i></span>'
                     f'{esc(w("keyProgress", lang))}</span>')
    items.append(f'<span><i class="dm key"></i>{esc(w("keyMilestone", lang))}</span>')
    items.append(f'<span><i class="dm key done"></i>{esc(w("keyReached", lang))}</span>')
    if plan["settings"].get("non_working_weeks"):
        items.append(f'<span><span class="sw-band"></span>{esc(w("keyBand", lang))}</span>')
    if show_today:
        items.append(f'<span><span class="sw-today"><i class="today" style="left:50%"></i></span>'
                     f'{esc(w("keyToday", lang))}</span>')
    return f'<div class="legend">{"".join(items)}</div>'


LABEL_GAP = 6.0  # % of the chart width (one week of a 21-week plan is 4.8 %): closer milestones put their labels on alternate sides


def _label_places(plan: dict, start: date, lo: int, hi: int) -> list[tuple[dict, str]]:
    """The milestones in this block, in date order, each with "below" or "above" for its label: below by default;
    one that follows a neighbour within LABEL_GAP takes the other side, so close labels never collide."""
    shown = []
    for m in plan.get("milestones") or []:
        d = _day(m.get("date"))
        if d is not None and lo <= (d - start).days + 0.5 < hi:
            shown.append(((d - start).days + 0.5, m))
    shown.sort(key=lambda x: x[0])
    out, prev_at, prev_place = [], None, None
    for at, m in shown:
        close = prev_at is not None and (at - prev_at) / (hi - lo) * 100 < LABEL_GAP
        place = ("above" if prev_place == "below" else "below") if close else "below"
        out.append((m, place))
        prev_at, prev_place = at, place
    return out


def _gantt_block(plan: dict, lang: str, k0: int, k1: int, tasks: list[dict], start: date, weeks: int,
                 include_progress: bool, today_day: int | None, label: str) -> str:
    st = plan["settings"]
    n = k1 - k0 + 1
    lo, hi = (k0 - 1) * 7, k1 * 7  # the block's span in days from the start Monday
    off = set(st.get("non_working_weeks") or [])

    def share(day: float) -> float:
        return (day - lo) / (hi - lo) * 100

    def span(d0: float, d1: float) -> tuple[str, str] | None:
        a, b = max(d0, lo), min(d1, hi)
        if b <= a:
            return None
        return _pct(share(a)), _pct(share(b) - share(a))

    under = "".join(f'<i class="band" style="left:{x[0]}%;width:{x[1]}%"></i>'
                    for k in sorted(off) if (x := span((k - 1) * 7, k * 7)))
    under += "".join(f'<i class="gl" style="left:{_pct(i / n * 100)}%"></i>' for i in range(1, n))
    over = ""
    if today_day is not None and lo <= today_day < hi:
        over = f'<i class="today" style="left:{_pct(share(today_day + 0.5))}%"></i>'

    def track(inner: str) -> str:
        return f'<td class="trk" colspan="{n}"><div class="track">{under}{inner}{over}</div></td>'

    # header: month row and week row
    months, k = [], k0
    while k <= k1:
        mon = week_monday(start, k)
        j = k
        while j + 1 <= k1 and week_monday(start, j + 1).month == mon.month and week_monday(start, j + 1).year == mon.year:
            j += 1
        months.append(f'<th class="mo" colspan="{j - k + 1}">{esc(MONTHS[lang][mon.month - 1])} {mon.year}</th>')
        k = j + 1
    week_cells = []
    for k in range(k0, k1 + 1):
        mon = week_monday(start, k)
        cls = "wk off" if k in off else "wk"
        week_cells.append(f'<th class="{cls}"><b>{esc(w("w", lang))}{k}</b><span>{day_month(mon)}</span>'
                          f'<span>{esc(w("cw", lang))}{iso_week(mon)}</span></th>')
    today_row = ""
    if today_day is not None and lo <= today_day < hi:
        # "Heute 09.11." above the dashed line, in its own header row, so it never covers a milestone
        at = share(today_day + 0.5)
        edge = " start" if at < 4 else " end" if at > 96 else ""
        day = start + timedelta(days=today_day)
        today_row = (f'<tr class="tl"><th></th><td colspan="{n}"><div class="track">'
                     f'<span class="today-lab{edge}" style="left:{_pct(at)}%">{esc(w("keyToday", lang))} '
                     f'{ddmm(day)}</span></div></td></tr>')
    head = (f'<thead><tr><th class="corner" rowspan="2">{esc(label)}</th>{"".join(months)}</tr>'
            f'<tr>{"".join(week_cells)}</tr>{today_row}</thead>')

    rows = []
    # milestones row
    diamonds = []
    for m, place in _label_places(plan, start, lo, hi):
        at = share((_day(m["date"]) - start).days + 0.5)
        done = " done" if m.get("done") else ""
        edge = " start" if at < 3 else " end" if at > 97 else ""
        diamonds.append(f'<i class="dm{done}" data-code="{esc(m["code"])}" style="left:{_pct(at)}%"></i>'
                        f'<b class="dmlab {place}{edge}" style="left:{_pct(at)}%">{esc(m["code"])}</b>')
    rows.append(f'<tr class="ms"><td class="nm">{esc(w("milestoneRow", lang))}</td>{track("".join(diamonds))}</tr>')
    # phases and their work packages
    for i, p in enumerate(plan.get("phases") or []):
        pat = PATTERNS[i % len(PATTERNS)]
        ps = phase_span(plan, p["code"], tasks, start, weeks)
        inner = ""
        if ps and (x := span((ps["from"] - 1) * 7, ps["to"] * 7)):
            inner = f'<i class="pbar" style="left:{x[0]}%;width:{x[1]}%"></i>'
        elif ps or k0 > 1:
            continue  # a split chart lists only the phases that touch this block (one without tasks: the first)
        rows.append(f'<tr class="ph" data-phase="{esc(p["code"])}"><td class="nm"><span class="plate">'
                    f'{esc(p["code"])}</span>{esc(text_of(p, "name", lang))}</td>{track(inner)}</tr>')
        for t in (t for t in tasks if t["phase"] == p["code"]):
            a, b = task_weeks(start, weeks, t)
            d0, d1 = (a - 1) * 7, b * 7
            x = span(d0, d1)
            if not x:
                continue  # not in this block
            inner = ""
            if x:
                fill = ""
                if include_progress:
                    # the progress runs along the whole bar; a bar split over two blocks shows its share in each
                    pr = max(0, min(100, int(round(float(t.get("progress") or 0)))))
                    seg0, seg1 = max(d0, lo), min(d1, hi)
                    done = d0 + (d1 - d0) * pr / 100
                    part = (min(done, seg1) - seg0) / (seg1 - seg0) * 100
                    if part > 0:
                        fill = f'<i class="pf" style="width:{_pct(part)}%"></i>'
                inner = f'<i class="bar pat-{pat}" style="left:{x[0]}%;width:{x[1]}%">{_fill(pat)}{fill}</i>'
            rows.append(f'<tr data-code="{esc(t["code"])}"><td class="nm"><span class="code">{esc(t["code"])}</span>'
                        f'{esc(text_of(t, "name", lang))}</td>{track(inner)}</tr>')
    cols = '<colgroup><col class="name">' + '<col>' * n + "</colgroup>"
    return f'<table class="gantt">{cols}{head}<tbody>{"".join(rows)}</tbody></table>'


# ---- the tables ---------------------------------------------------------------------------------------------

def _list_table(cls: str, heads: list[str], body: str, lang: str, own_body: bool = False) -> str:
    ths = "".join(f'<th scope="col">{esc(w(h, lang))}</th>' for h in heads)
    body = body if own_body else f"<tbody>{body}</tbody>"
    return f'<table class="list {cls}"><thead><tr>{ths}</tr></thead>{body}</table>'


def _milestones(plan: dict, lang: str, start: date, weeks: int) -> str:
    rows = []
    for m in plan.get("milestones") or []:
        d = _day(m.get("date"))
        if d is None:
            continue
        done = " done" if m.get("done") else ""
        what = f"<b>{esc(sentence(text_of(m, 'name', lang)))}</b>"
        result = text_of(m, "result", lang)
        if result:
            what += " " + esc(sentence(result))
        k = plan_week(start, weeks, d)
        week = esc(w("outside", lang)) if k is None else f"{esc(w('w', lang))}{k}"
        if m.get("done"):
            week += f' <span class="sub">· {esc(w("reached", lang))}</span>'
        rows.append(f'<tr data-code="{esc(m["code"])}"><td class="c">{esc(m["code"])}<i class="dm cell{done}"></i>'
                    f'</td><td class="d">{esc(day_date(d, lang))}</td><td class="d">{week}</td><td>{what}</td></tr>')
    return _list_table("t-ms", ["colNr", "colDate", "colWeek", "colWhat"], "".join(rows), lang)


def _phases(plan: dict, lang: str, tasks: list[dict], start: date, weeks: int) -> str:
    rows = []
    for p in plan.get("phases") or []:
        ps = phase_span(plan, p["code"], tasks, start, weeks)
        name = f'<span class="plate">{esc(p["code"])}</span>{esc(text_of(p, "name", lang))}'
        if ps:
            cells = (f'<td class="d">{esc(week_range(ps["from"], ps["to"], lang))}</td>'
                     f'<td class="d">{ddmm(ps["first"])} {esc(w("to", lang))} {ddmm(ps["last"])}</td>'
                     f'<td class="d">{esc(weeks_text(ps["to"] - ps["from"] + 1, lang))}</td>')
        else:
            cells = "<td>–</td><td>–</td><td>–</td>"
        rows.append(f'<tr data-phase="{esc(p["code"])}"><td>{name}</td>{cells}</tr>')
    return _list_table("t-ph", ["colPhase", "colWeeks", "colPeriod", "colDuration"], "".join(rows), lang)


def _packages(plan: dict, lang: str, tasks: list[dict], start: date, weeks: int) -> str:
    groups = []
    for p in plan.get("phases") or []:
        rows = [f'<tr class="grp" data-phase="{esc(p["code"])}"><th colspan="4" scope="colgroup">'
                f'<span class="plate">{esc(p["code"])}</span>{esc(text_of(p, "name", lang))}</th></tr>']
        for t in (t for t in tasks if t["phase"] == p["code"]):
            a, b = task_weeks(start, weeks, t)
            first = _day(t["start"])
            last = _day(t.get("end")) or first
            when = week_range(a, b, lang) if task_in_plan(start, weeks, t) else w("outside", lang)
            rows.append(f'<tr data-code="{esc(t["code"])}"><td class="c">{esc(t["code"])}</td>'
                        f'<td>{esc(text_of(t, "name", lang))}</td>'
                        f'<td class="d"><b>{esc(when)}</b><br><span class="sub">{ddmm(first)} '
                        f'{esc(w("to", lang))} {ddmm(last)}</span></td>'
                        f'<td>{esc(text_of(t, "result", lang))}</td></tr>')
        groups.extend(rows)
    return _list_table("t-wp", ["colNr", "colPackage", "colPeriod", "colResult"], "".join(groups), lang)


# ---- the page -----------------------------------------------------------------------------------------------

def _check_lang(lang: str) -> None:
    if lang not in ("de", "en"):
        raise ValueError(f'unknown language "{lang}" (use "de" or "en")')


def build_plan_html(plan: dict, lang: str, include_progress: bool, include_today: bool, today: date) -> str:
    """The whole print page as one HTML string (pure: no clock, no file, no network)."""
    _check_lang(lang)
    st = plan["settings"]
    start = _day(st.get("start")) or today - timedelta(days=today.weekday())
    weeks = max(1, int(st.get("weeks") or 1))
    tasks = plan_tasks(plan)
    title = text_of(st, "title", lang) or w("untitled", lang)
    stand = _day(st.get("stand")) or today
    eyebrow = " · ".join(x for x in (esc(text_of(st, "subtitle", lang)),
                                     f'{esc(w("stand", lang))} {ddmmyyyy(stand)}') if x)
    days = (today - start).days
    today_day = days if include_today and 0 <= days < weeks * 7 else None

    blocks = blocks_of(weeks)
    charts = []
    for i, (k0, k1) in enumerate(blocks):
        label = w("colPackage", lang)
        if len(blocks) > 1:
            label += f" · {w('part', lang)} {i + 1}/{len(blocks)}"
        charts.append(_gantt_block(plan, lang, k0, k1, tasks, start, weeks, include_progress, today_day, label))
    empty = f'<p class="empty">{esc(w("empty", lang))}</p>' if not tasks else ""

    return (
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><title>{esc(title)}</title>'
        f"<style>{CSS}</style></head><body>{_pattern_defs()}"
        f'<header class="head"><p class="eyebrow">{eyebrow}</p><h1>{esc(title)}</h1></header>'
        f'<section class="gantt-sec"><h2>{esc(w("gantt", lang))}</h2>'
        f"{_legend(plan, lang, include_progress, today_day is not None)}"
        f'<p class="note">{esc(w("note", lang))}</p>{"".join(charts)}{empty}</section>'
        f'<div class="tables">'
        f'<section><h2>{esc(w("milestones", lang))}</h2>{_milestones(plan, lang, start, weeks)}</section>'
        f'<section><h2>{esc(w("phases", lang))}</h2>{_phases(plan, lang, tasks, start, weeks)}</section>'
        f'<section><h2>{esc(w("packages", lang))}</h2>{_packages(plan, lang, tasks, start, weeks)}</section>'
        f"</div></body></html>"
    )


def header_footer(plan: dict, lang: str) -> tuple[str, str]:
    """Chromium's page header (the plan title) and footer ("Seite x von y" / "Page x of y")."""
    _check_lang(lang)
    title = text_of(plan["settings"], "title", lang) or w("untitled", lang)
    box = (f"width:100%;margin:0 12mm;font-family:{FONT};font-size:7.5pt;color:{INK_2};"
           "display:flex;justify-content:space-between")
    header = f'<div style="{box}"><span>{esc(title)}</span></div>'
    footer = (f'<div style="{box}"><span></span><span>{esc(w("page", lang))} <span class="pageNumber"></span> '
              f'{esc(w("of", lang))} <span class="totalPages"></span></span></div>')
    return header, footer


# ---- files --------------------------------------------------------------------------------------------------

def file_name(lang: str, day: date) -> str:
    _check_lang(lang)
    return f"{FILE_STEMS[lang]}-{day.isoformat()}-{lang}.pdf"


def save_new(folder: Path, name: str, data: bytes) -> Path:
    """Write `data` as folder/name, never over an existing file: name-2.pdf, name-3.pdf, ... instead.
    The folder is created when missing. Exclusive create ("x"), so two writers never share a name."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem, suffix = Path(name).stem, Path(name).suffix
    for i in range(1, 10_000):
        path = folder / (name if i == 1 else f"{stem}-{i}{suffix}")
        try:
            with open(path, "xb") as f:
                f.write(data)
            return path
        except FileExistsError:
            continue
    raise OSError(f"too many files named {name} in {folder}")


def quote_path(path: Path) -> str:
    """The saved path for an HTTP header (latin-1 only): percent-encoded; the page decodes it."""
    return quote(str(path), safe="/ :._-~()+,@")


def unquote_path(value: str) -> str:
    return unquote(value)


# ---- the browser --------------------------------------------------------------------------------------------

def _sync_playwright():
    from playwright.sync_api import sync_playwright
    return sync_playwright()


def _launch(p):
    return p.chromium.launch(timeout=TIMEOUT_MS)


def _print(page, header: str, footer: str) -> bytes:
    return page.pdf(format="A4", landscape=True, print_background=True, display_header_footer=True,
                    header_template=header, footer_template=footer,
                    margin={"top": "14mm", "bottom": "13mm", "left": "12mm", "right": "12mm"})


def _driver_pid(pw) -> int | None:
    """The process id of Playwright's driver (a private attribute; None when it cannot be found)."""
    try:
        return pw._impl_obj._connection._transport._proc.pid
    except AttributeError:
        return None


def _kill_driver(pw) -> None:
    """Stop a hung render from outside its thread: kill Playwright's driver. Chromium runs on a pipe from the driver
    and exits when the pipe closes; the hung call in the worker then fails and its cleanup runs."""
    pid = _driver_pid(pw)
    if pid:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def _quietly(fn) -> None:
    """Closing must never hide the error that matters."""
    try:
        fn()
    except Exception:  # noqa: BLE001
        pass


def _render(doc: str, header: str, footer: str, on_request, started: dict) -> bytes:
    try:
        manager = _sync_playwright()
        pw = manager.start()
    except Exception as e:  # ImportError, or the Playwright driver cannot start
        raise PdfUnavailable(INSTALL) from e
    started["pw"] = pw
    try:
        try:
            browser = _launch(pw)
        except Exception as e:  # Chromium not downloaded, or it cannot start
            raise PdfUnavailable(INSTALL) from e
        try:
            ctx = browser.new_context(java_script_enabled=False)
            page = ctx.new_page()
            page.set_default_timeout(TIMEOUT_MS)

            def refuse(route):
                if on_request is not None:
                    on_request(route.request.url)
                route.abort()
            page.route("**/*", refuse)
            page.set_content(doc, wait_until="load")
            return _print(page, header, footer)
        except Exception as e:
            first = str(e).splitlines()[0] if str(e) else type(e).__name__
            raise PdfFailed(f"The PDF could not be made: {first}") from e
        finally:
            _quietly(browser.close)
    finally:
        _quietly(pw.stop)


def render_pdf(doc: str, header: str, footer: str, *, on_request=None) -> bytes:
    """Print `doc` to an A4 landscape PDF with headless Chromium. Offline: scripts are off and every request the
    page tries is aborted (`on_request(url)` is told about each one; tests use it). The browser is always closed.

    The work runs in its own thread under a hard watchdog (page.pdf has no timeout of its own): after TIMEOUT_S
    seconds the driver is killed (which ends Chromium) and PdfTimeout is raised, so the caller's lock is freed."""
    started: dict = {}
    result: dict = {}

    def work():
        try:
            result["data"] = _render(doc, header, footer, on_request, started)
        except BaseException as e:  # noqa: BLE001 - handed to the caller
            result["error"] = e
    worker = threading.Thread(target=work, name="plan-pdf", daemon=True)
    worker.start()
    worker.join(TIMEOUT_S)
    if worker.is_alive():
        if "pw" in started:
            _kill_driver(started["pw"])
        raise PdfTimeout(f"Making the PDF took longer than {TIMEOUT_S:g} seconds and was stopped. Try again; "
                         "if it keeps happening, print the page from the browser.")
    if "error" in result:
        raise result["error"]
    return result["data"]
