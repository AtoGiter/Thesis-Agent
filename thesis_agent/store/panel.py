"""Control-panel settings: a small key/value table, read live per request, validated strictly.

Values are stored as JSON text. A key never written reads as its default. `set_settings` is one
`with conn:` block: every key valid, or nothing changes. The routes own no rules; they map
`PanelSettingsError` (plain English, safe to show) to a 422.
"""
import json
import math
import re
import sqlite3
from datetime import date, datetime, timezone

PANEL_DEFAULTS = {"language": "auto", "read_aloud": True, "read_quotes": False, "mode": "think", "show_sources": False,
                  "model": None}
LANGUAGES = ("en", "de", "auto")
MODES = ("rules", "think")
LOCKED = ("confirm_actions",)
MODEL_MAX = 100
# An Ollama-style model name: letters, digits and . _ : / @ + - (no spaces, no control characters).
MODEL_NAME = re.compile(r"[\w.:/@+-]{1,%d}" % MODEL_MAX, re.ASCII)


class PanelSettingsError(ValueError):
    """A settings change that is refused; the message is plain English and safe to show."""


def _check(key: str, value) -> None:
    if key in LOCKED:
        raise PanelSettingsError("Confirm before actions is locked on; it cannot be changed.")
    if key not in PANEL_DEFAULTS:
        raise PanelSettingsError(f'"{key}" is not a panel setting.')
    if key == "language" and value not in LANGUAGES:
        raise PanelSettingsError('The language must be "en", "de" or "auto".')
    if key == "mode":
        if value == "plan":
            raise PanelSettingsError('The "plan" mode is not available yet.')
        if value not in MODES:
            raise PanelSettingsError('The mode must be "rules" or "think".')
    if key == "model" and value is not None:
        if not isinstance(value, str) or not MODEL_NAME.fullmatch(value.strip() or "x"):
            raise PanelSettingsError(f"The model must be a model name of at most {MODEL_MAX} characters "
                                     "(letters, digits and . _ : / @ + -), or empty.")
    if isinstance(PANEL_DEFAULTS[key], bool) and not isinstance(value, bool):
        raise PanelSettingsError(f"{key} must be true or false.")


def get_settings(conn: sqlite3.Connection, defaults: dict | None = None) -> dict:
    """Every setting: the stored value, else `defaults` (the caller's config defaults, e.g. read_aloud from
    THESIS_VOICE_SPEAK_REPLIES), else PANEL_DEFAULTS."""
    out = {**PANEL_DEFAULTS, **{k: v for k, v in (defaults or {}).items() if k in PANEL_DEFAULTS}}
    for key, value in conn.execute("SELECT key, value FROM panel_settings"):
        if key in out:
            try:
                out[key] = json.loads(value)
            except ValueError:
                pass  # an unreadable stored value reads as the default
    return out


def _normalise(key: str, value):
    """The model box may hold surrounding spaces; an emptied box means "none chosen" (stored as null)."""
    if key == "model" and isinstance(value, str):
        return value.strip() or None
    return value


def set_settings(conn: sqlite3.Connection, patch: dict) -> dict:
    for key, value in patch.items():
        _check(key, value)
    patch = {key: _normalise(key, value) for key, value in patch.items()}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with conn:
        for key, value in patch.items():
            conn.execute(
                "INSERT INTO panel_settings (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (key, json.dumps(value), now))
    return get_settings(conn)


# ---- dashboards (spec section 11) ----------------------------------------------------------------------------
# Two dashboards (research, thesis), each an ordered list of widgets. A widget shows a built-in KPI (key = the
# catalog key, computed read-only by api/kpis.py) or a manual KPI (key "manual:<id>", the owner types the value).
# The store knows no KPI: the caller passes the default layout and each key's default widget row (from the
# catalog), so the catalog stays the only place that knows the KPIs. Positions run 1..n without gaps. A built-in
# widget is never deleted, only hidden (so it can be added back); a manual widget is deleted (only by its own
# delete). A reset restores the built-in defaults (layout, labels, targets, scales, visibility) and KEEPS manual
# widgets (owner-typed values), shown, after the defaults. At most MAX_WIDGETS rows per dashboard (hidden ones
# count). Every write is one transaction: valid, or nothing changes.

DASHBOARD_KINDS = ("research", "thesis")
DISPLAYS = ("gauge", "digital")
WIDGET_FIELDS = ("visible", "display", "label", "target", "scale_min", "scale_max", "unit", "config",
                 "manual_value", "manual_note")
MANUAL_FIELDS = ("label", "unit", "value", "target")
LABEL_MAX = 40
MAX_WIDGETS = 40
UNIT_MAX = 16
NOTE_MAX = 200
NUMBER_MAX = 1e12
CONFIG_MAX_KEYS = 20
CONFIG_TEXT_MAX = 200
CONFIG_KEY = re.compile(r"[a-z][a-z0-9_]{0,39}", re.ASCII)
CONFIG_DATE_KEYS = ("start", "end", "deadline")
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)


class DashboardError(ValueError):
    """A dashboard change that is refused; the message is plain English and safe to show."""


class DashboardNotFound(DashboardError):
    """The dashboard kind or the widget does not exist (on that dashboard)."""


def target_papers(conn: sqlite3.Connection) -> int | None:
    """The owner's reading target (`target_papers` in panel_settings): a whole number above 0, else None.
    A small reader so the Project data task (D1b) can move the value without touching the KPI catalog."""
    row = conn.execute("SELECT value FROM panel_settings WHERE key = 'target_papers'").fetchone()
    try:
        value = json.loads(row[0]) if row else None
    except ValueError:
        return None
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _begin(conn: sqlite3.Connection) -> None:
    if conn.in_transaction:  # as store/plan.py: never commit a caller's half-done work silently
        raise RuntimeError("The dashboards store needs a connection without an open transaction; "
                           "commit or roll back first.")
    conn.execute("BEGIN IMMEDIATE")


class _Write:
    """BEGIN IMMEDIATE ... COMMIT, ROLLBACK on any error."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def __enter__(self):
        _begin(self.conn)
        return self.conn

    def __exit__(self, exc_type, exc, tb):
        self.conn.execute("ROLLBACK" if exc_type else "COMMIT")
        return False


def _dashboard_id(conn: sqlite3.Connection, kind) -> int:
    row = conn.execute("SELECT id FROM dashboards WHERE kind = ?", (kind,)).fetchone() \
        if isinstance(kind, str) else None
    if row is None:
        raise DashboardNotFound(f'There is no dashboard "{kind}"; use research or thesis.')
    return row[0]


def _number(value) -> int | float | None:
    """A stored REAL as the owner typed it: 2.0 reads as 2."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _widget_out(row) -> dict:
    try:
        config = json.loads(row["config"] or "{}")
    except ValueError:
        config = {}
    return {"id": row["id"], "key": row["key"], "position": row["position"], "visible": bool(row["visible"]),
            "display": row["display"], "label": row["label"], "target": _number(row["target"]),
            "scale_min": _number(row["scale_min"]), "scale_max": _number(row["scale_max"]), "unit": row["unit"],
            "config": config if isinstance(config, dict) else {}, "manual_value": _number(row["manual_value"]),
            "manual_note": row["manual_note"], "updated_at": row["updated_at"]}


_COLUMNS = ("id", "key", "position", "visible", "display", "label", "target", "scale_min", "scale_max", "unit",
            "config", "manual_value", "manual_note", "updated_at")


def _rows(conn: sqlite3.Connection, dashboard_id: int) -> list[dict]:
    cur = conn.execute(f"SELECT {', '.join(_COLUMNS)} FROM dashboard_widgets WHERE dashboard_id = ? "
                       "ORDER BY position, id", (dashboard_id,))
    return [dict(zip(_COLUMNS, r)) for r in cur.fetchall()]


def get_dashboard(conn: sqlite3.Connection, kind: str) -> dict:
    """{kind, name, widgets}: every widget (hidden ones too, `visible` false) in position order."""
    did = _dashboard_id(conn, kind)
    name = conn.execute("SELECT name FROM dashboards WHERE id = ?", (did,)).fetchone()[0]
    return {"kind": kind, "name": name, "widgets": [_widget_out(r) for r in _rows(conn, did)]}


def _renumber(conn: sqlite3.Connection, dashboard_id: int, ids: list[int]) -> None:
    for pos, wid in enumerate(ids, start=1):
        conn.execute("UPDATE dashboard_widgets SET position = ? WHERE id = ?", (pos, wid))


def _insert_default(conn: sqlite3.Connection, dashboard_id: int, key: str, row: dict, position: int) -> None:
    conn.execute(
        "INSERT INTO dashboard_widgets (dashboard_id, key, position, visible, display, target, scale_min, "
        "scale_max, unit, config, updated_at) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, '{}', ?)",
        (dashboard_id, key, position, row["display"], row.get("target"), row.get("scale_min"),
         row.get("scale_max"), row.get("unit"), _now()))


def _seed(conn: sqlite3.Connection, dashboard_id: int, keys, defaults: dict) -> None:
    for pos, key in enumerate(keys, start=1):
        _insert_default(conn, dashboard_id, key, defaults[key], pos)


def ensure_dashboards(conn: sqlite3.Connection, layout: dict, defaults: dict) -> bool:
    """Give every dashboard without widgets its default layout (a fresh database, on the first read); True when
    it seeded. Idempotent and safe against two first requests at once. A dashboard is never left without widgets
    afterwards (built-in widgets are only hidden; a reset seeds again), so this never re-seeds later."""
    empty = "SELECT d.id, d.kind FROM dashboards d WHERE NOT EXISTS " \
            "(SELECT 1 FROM dashboard_widgets w WHERE w.dashboard_id = d.id)"
    if not conn.execute(empty).fetchone():
        return False
    with _Write(conn):
        todo = conn.execute(empty).fetchall()
        for did, kind in todo:
            _seed(conn, did, layout.get(kind, ()), defaults)
    return bool(todo)


def _widget(conn: sqlite3.Connection, dashboard_id: int, widget_id) -> dict:
    row = None
    if isinstance(widget_id, int) and not isinstance(widget_id, bool):
        row = next((r for r in _rows(conn, dashboard_id) if r["id"] == widget_id), None)
    if row is None:
        raise DashboardNotFound(f"There is no widget {widget_id} on this dashboard.")
    return row


def _label(value, required: bool = False) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= LABEL_MAX:
        raise DashboardError(f"A label has 1 to {LABEL_MAX} characters.")
    return value.strip()


def _num(value, label: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value \
            or not -NUMBER_MAX <= value <= NUMBER_MAX:
        raise DashboardError(f"{label} must be a number (at most {NUMBER_MAX:.0e} in size), or empty.")
    return value


def _unit(value) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value.strip()) > UNIT_MAX:
        raise DashboardError(f"A unit is text of at most {UNIT_MAX} characters.")
    return value.strip() or None


def _note(value) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value.strip()) > NOTE_MAX:
        raise DashboardError(f"A note is text of at most {NOTE_MAX} characters.")
    return value.strip() or None


def _real_date(value) -> bool:
    if not isinstance(value, str) or not ISO_DATE.fullmatch(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def _config(value) -> str:
    if not isinstance(value, dict):
        raise DashboardError("The widget config must be an object.")
    if len(value) > CONFIG_MAX_KEYS:
        raise DashboardError(f"The widget config has at most {CONFIG_MAX_KEYS} settings.")
    for key, item in value.items():
        if not isinstance(key, str) or not CONFIG_KEY.fullmatch(key):
            raise DashboardError(f'"{key}" is not a config key (lower-case letters, digits and _, at most 40).')
        if item is not None and (isinstance(item, (list, dict)) or not isinstance(item, (str, int, float, bool))
                                 or (isinstance(item, str) and len(item) > CONFIG_TEXT_MAX)):
            raise DashboardError(f'The config value of "{key}" must be a number, true/false or text of at most '
                                 f"{CONFIG_TEXT_MAX} characters.")
        if isinstance(item, float) and (item != item or abs(item) > NUMBER_MAX):
            raise DashboardError(f'The config value of "{key}" must be a number, true/false or text.')
        if (key in CONFIG_DATE_KEYS or key.endswith("_date")) and item is not None and not _real_date(item):
            raise DashboardError(f'The config value of "{key}" must be a real date written YYYY-MM-DD.')
    return json.dumps(value, ensure_ascii=False)


def _check_patch(row: dict, patch) -> dict:
    """The widget row with `patch` applied and every rule checked (raises DashboardError)."""
    if not isinstance(patch, dict):
        raise DashboardError("The widget change must be sent as an object.")
    manual = row["key"].startswith("manual:")
    out = dict(row)
    for key, value in patch.items():
        if key not in WIDGET_FIELDS:
            raise DashboardError(f'"{key}" is not a widget setting.')
        if key == "visible":
            if not isinstance(value, bool):
                raise DashboardError("visible must be true or false.")
            out[key] = int(value)
        elif key == "display":
            if value not in DISPLAYS:
                raise DashboardError('The display must be "gauge" or "digital".')
            out[key] = value
        elif key == "label":
            out[key] = _label(value, required=manual)
        elif key in ("target", "scale_min", "scale_max"):
            out[key] = _num(value, {"target": "The target", "scale_min": "The scale minimum",
                                    "scale_max": "The scale maximum"}[key])
            if key == "target" and manual and out[key] is not None and out[key] <= 0:
                raise DashboardError("The target of a manual widget must be above 0, or empty.")
        elif key == "unit":
            out[key] = _unit(value)
        elif key == "config":
            out[key] = _config(value)
        elif key in ("manual_value", "manual_note"):
            if not manual:
                raise DashboardError("Only a manual widget has a value and a note you type.")
            out[key] = _num(value, "The value") if key == "manual_value" else _note(value)
    if manual and "target" in patch and "scale_max" not in patch \
            and row["scale_max"] == _manual_scale_max(row["target"]):
        out["scale_max"] = _manual_scale_max(out["target"])  # the scale followed the old target: follow the new one
    if out["scale_min"] is not None and out["scale_max"] is not None and not out["scale_min"] < out["scale_max"]:
        raise DashboardError("The scale minimum must be smaller than the scale maximum.")
    return out


def update_widget(conn: sqlite3.Connection, kind: str, widget_id, patch) -> dict:
    """Change some settings of one widget (partial). Returns the dashboard."""
    with _Write(conn):
        row = _check_patch(_widget(conn, _dashboard_id(conn, kind), widget_id), patch)
        conn.execute(
            "UPDATE dashboard_widgets SET visible = ?, display = ?, label = ?, target = ?, scale_min = ?, "
            "scale_max = ?, unit = ?, config = ?, manual_value = ?, manual_note = ?, updated_at = ? WHERE id = ?",
            (row["visible"], row["display"], row["label"], row["target"], row["scale_min"], row["scale_max"],
             row["unit"], row["config"], row["manual_value"], row["manual_note"], _now(), row["id"]))
    return get_dashboard(conn, kind)


def _manual_scale_max(target) -> float:
    """A manual widget's scale runs 0..target (0..100 without a target) until the owner sets it."""
    return target or 100


def _too_many(rows: list) -> None:
    if len(rows) >= MAX_WIDGETS:
        raise DashboardError(f"A dashboard holds at most {MAX_WIDGETS} widgets; delete a manual widget first.")


def _manual(data) -> dict:
    if not isinstance(data, dict):
        raise DashboardError("A manual widget must be sent as an object with label, unit, value and target.")
    for key in data:
        if key not in MANUAL_FIELDS:
            raise DashboardError(f'"{key}" is not a manual widget field (label, unit, value, target).')
    target = _num(data.get("target"), "The target")
    if target is not None and target <= 0:
        raise DashboardError("The target of a manual widget must be above 0, or empty.")
    return {"label": _label(data.get("label"), required=True), "unit": _unit(data.get("unit")),
            "value": _num(data.get("value"), "The value"), "target": target}


def add_widget(conn: sqlite3.Connection, kind: str, body, defaults: dict) -> dict:
    """{"key": <catalog key>} adds that KPI at the end (a hidden one is shown again and moved to the end);
    {"manual": {label, unit, value, target}} adds a manual KPI. Returns the dashboard."""
    if not isinstance(body, dict) or len(body) != 1 or not ({"key", "manual"} & set(body)):
        raise DashboardError('Send {"key": a KPI key} or {"manual": {"label", "unit", "value", "target"}}.')
    key = body.get("key")
    if "key" in body and (not isinstance(key, str) or key not in defaults):
        raise DashboardError(f'"{key}" is not a KPI of the catalog.')
    manual = _manual(body["manual"]) if "manual" in body else None
    with _Write(conn):
        did = _dashboard_id(conn, kind)
        rows = _rows(conn, did)
        end = len(rows) + 1
        if manual is None:
            existing = next((r for r in rows if r["key"] == key), None)
            if existing and existing["visible"]:
                raise DashboardError(f'"{key}" is already shown on this dashboard.')
            if existing:
                conn.execute("UPDATE dashboard_widgets SET visible = 1, updated_at = ? WHERE id = ?",
                             (_now(), existing["id"]))
                _renumber(conn, did, [r["id"] for r in rows if r["id"] != existing["id"]] + [existing["id"]])
            else:
                _too_many(rows)
                _insert_default(conn, did, key, defaults[key], end)
        else:
            _too_many(rows)
            cur = conn.execute(
                "INSERT INTO dashboard_widgets (dashboard_id, key, position, visible, display, label, target, "
                "scale_min, scale_max, unit, config, manual_value, updated_at) "
                "VALUES (?, 'manual:new', ?, 1, 'gauge', ?, ?, 0, ?, ?, '{}', ?, ?)",
                (did, end, manual["label"], manual["target"], _manual_scale_max(manual["target"]), manual["unit"],
                 manual["value"], _now()))
            conn.execute("UPDATE dashboard_widgets SET key = ? WHERE id = ?", (f"manual:{cur.lastrowid}",
                                                                              cur.lastrowid))
    return get_dashboard(conn, kind)


def move_widget(conn: sqlite3.Connection, kind: str, widget_id, delta) -> dict:
    """Move a widget one place earlier (-1) or later (1). A shown widget swaps with the nearest SHOWN neighbour
    (hidden ones keep their places), so every move is visible; at either end nothing changes."""
    if isinstance(delta, bool) or delta not in (-1, 1):
        raise DashboardError("A move is -1 (earlier) or 1 (later).")
    with _Write(conn):
        did = _dashboard_id(conn, kind)
        row = _widget(conn, did, widget_id)
        rows = _rows(conn, did)
        peers = [r for r in rows if r["visible"] == row["visible"]]
        i = next(n for n, r in enumerate(peers) if r["id"] == row["id"])
        if 0 <= i + delta < len(peers):
            other = peers[i + delta]
            ids = [r["id"] for r in rows]
            a, b = ids.index(row["id"]), ids.index(other["id"])
            ids[a], ids[b] = ids[b], ids[a]
            _renumber(conn, did, ids)
    return get_dashboard(conn, kind)


def delete_widget(conn: sqlite3.Connection, kind: str, widget_id) -> dict:
    """A manual widget is deleted; a built-in widget is hidden (it stays in the catalog for adding back)."""
    with _Write(conn):
        did = _dashboard_id(conn, kind)
        row = _widget(conn, did, widget_id)
        if row["key"].startswith("manual:"):
            conn.execute("DELETE FROM dashboard_widgets WHERE id = ?", (row["id"],))
            _renumber(conn, did, [r["id"] for r in _rows(conn, did)])
        else:
            conn.execute("UPDATE dashboard_widgets SET visible = 0, updated_at = ? WHERE id = ?",
                         (_now(), row["id"]))
    return get_dashboard(conn, kind)


def reset_widget(conn: sqlite3.Connection, kind: str, widget_id, defaults: dict) -> dict:
    """One built-in widget back to its catalog defaults (display, label, target, scale, unit, config); its place
    and visibility stay. A manual widget has no defaults."""
    with _Write(conn):
        row = _widget(conn, _dashboard_id(conn, kind), widget_id)
        if row["key"] not in defaults:
            raise DashboardError("Manual widgets have no defaults")
        d = defaults[row["key"]]
        conn.execute("UPDATE dashboard_widgets SET display = ?, label = NULL, target = ?, scale_min = ?, "
                     "scale_max = ?, unit = ?, config = '{}', updated_at = ? WHERE id = ?",
                     (d["display"], d.get("target"), d.get("scale_min"), d.get("scale_max"), d.get("unit"),
                      _now(), row["id"]))
    return get_dashboard(conn, kind)


def reset_dashboard(conn: sqlite3.Connection, kind: str, layout: dict, defaults: dict) -> dict:
    """The built-in defaults again (layout, labels, targets, scales, visibility). Manual widgets are KEPT with
    their values, shown, after the defaults in their current order: deleting one is its own explicit action."""
    with _Write(conn):
        did = _dashboard_id(conn, kind)
        manual = [r["id"] for r in _rows(conn, did) if r["key"].startswith("manual:")]
        conn.execute("DELETE FROM dashboard_widgets WHERE dashboard_id = ? AND key NOT LIKE 'manual:%'", (did,))
        keys = list(layout.get(kind, ()))
        _seed(conn, did, keys, defaults)
        for pos, wid in enumerate(manual, start=len(keys) + 1):
            conn.execute("UPDATE dashboard_widgets SET position = ?, visible = 1, updated_at = ? WHERE id = ?",
                         (pos, _now(), wid))
    return get_dashboard(conn, kind)


# ---- project data (spec section 12) --------------------------------------------------------------------------
# The owner's own project facts (title, dates, targets, supervisor, ...), typed once. Built-in fields are seeded by
# the migration with empty values; the owner may add custom fields (date, number or text) and delete only those.
# Values are stored as text and read back typed: dates ISO (entered DD.MM.YYYY or ISO), numbers int or float >= 0,
# text <= 200 characters. An emptied value is None. Every write is one transaction: valid, or nothing changes.
# NEVER read by the assistant, the thinking layer or any provider: only the dashboard KPI catalog (api/kpis.py)
# and the project-data routes use these functions (a test greps for it).

PROJECT_TYPES = ("date", "number", "text")
PROJECT_TEXT_MAX = 200
PROJECT_LABEL_MAX = 40
PROJECT_MAX_FIELDS = 60
PROJECT_NUMBER_MAX = 1e12
DMY_DATE = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", re.ASCII)


class ProjectDataError(ValueError):
    """A project data change that is refused; the message is plain English and safe to show."""


class ProjectFieldNotFound(ProjectDataError):
    """The project data field does not exist."""


def _project_date(label: str, value) -> str:
    if isinstance(value, str):
        text = value.strip()
        try:
            if ISO_DATE.fullmatch(text):
                return date.fromisoformat(text).isoformat()
            m = DMY_DATE.fullmatch(text)
            if m:
                return date(int(m[3]), int(m[2]), int(m[1])).isoformat()
        except ValueError:
            pass
    raise ProjectDataError(f'{label} must be a real date written DD.MM.YYYY (or YYYY-MM-DD).')


def _project_number(label: str, value) -> str:
    err = ProjectDataError(f"{label} must be a number of 0 or more (for example 12 or 2.5).")
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise err
    try:
        number = float(value.strip().replace(",", ".")) if isinstance(value, str) else float(value)
    except ValueError:
        raise err
    if not math.isfinite(number) or number < 0 or number > PROJECT_NUMBER_MAX:
        raise err
    return repr(int(number)) if number.is_integer() else repr(number)


def _project_text(label: str, value) -> str:
    if not isinstance(value, str) or len(value.strip()) > PROJECT_TEXT_MAX:
        raise ProjectDataError(f"{label} must be text of at most {PROJECT_TEXT_MAX} characters.")
    return value.strip()


def _project_clean(row, value) -> str | None:
    """The value to store for this field: None for an emptied one, else validated per type."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    check = {"date": _project_date, "number": _project_number, "text": _project_text}[row["type"]]
    return check(f'"{row["label"]}"', value)


def _project_typed(type_: str, value: str | None):
    if value is None:
        return None
    if type_ == "number":
        try:
            number = float(value)
        except ValueError:
            return None
        return int(number) if number.is_integer() else number
    return value


def get_project_data(conn: sqlite3.Connection) -> dict:
    """{fields: [{key, label, type, value, builtin, position}]} in position order."""
    rows = conn.execute("SELECT key, label, type, value, builtin, position FROM project_data "
                        "ORDER BY position, key").fetchall()
    return {"fields": [{"key": k, "label": label, "type": t, "value": _project_typed(t, v),
                        "builtin": bool(b), "position": p} for k, label, t, v, b, p in rows]}


def project_values(conn: sqlite3.Connection) -> dict:
    """{key: typed value} for the KPI catalog (None for an empty field)."""
    return {f["key"]: f["value"] for f in get_project_data(conn)["fields"]}


def _project_rows(conn: sqlite3.Connection) -> dict:
    return {r[0]: {"key": r[0], "label": r[1], "type": r[2], "value": r[3], "builtin": bool(r[4])}
            for r in conn.execute("SELECT key, label, type, value, builtin FROM project_data")}


def set_project_data(conn: sqlite3.Connection, patch) -> dict:
    """Change only the given keys. Dates take DD.MM.YYYY or ISO and are stored ISO; the end must be after the
    start (judged on the values as they will be stored); numbers are 0 or more; text is at most 200 characters.
    A value of None or "" clears the field. One bad value refuses the whole patch."""
    if not isinstance(patch, dict):
        raise ProjectDataError("The project data must be an object of field values.")
    with _Write(conn):
        rows = _project_rows(conn)
        new = {}
        for key, value in patch.items():
            if key not in rows:
                raise ProjectDataError(f'"{key}" is not a project data field.')
            new[key] = _project_clean(rows[key], value)
        merged = {k: new.get(k, r["value"]) for k, r in rows.items()}
        if merged.get("start") and merged.get("end") and merged["end"] <= merged["start"]:
            raise ProjectDataError("The end date must be after the start date.")
        now = _now()
        for key, value in new.items():
            conn.execute("UPDATE project_data SET value = ?, updated_at = ? WHERE key = ?", (value, now, key))
    return get_project_data(conn)


def _project_slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", label.lower().encode("ascii", "ignore").decode()).strip("_")[:30] or "field"


def add_project_field(conn: sqlite3.Connection, label, type_) -> dict:
    """A custom field: label 1 to 40 characters (unique, ignoring case), type date, number or text. The key is
    generated as custom_<slug>. Returns the new field."""
    if not isinstance(label, str) or not 1 <= len(label.strip()) <= PROJECT_LABEL_MAX:
        raise ProjectDataError(f"The field name must be 1 to {PROJECT_LABEL_MAX} characters.")
    if type_ not in PROJECT_TYPES:
        raise ProjectDataError('The field type must be "date", "number" or "text".')
    label = label.strip()
    with _Write(conn):
        rows = _project_rows(conn)
        if any(r["label"].casefold() == label.casefold() for r in rows.values()):
            raise ProjectDataError(f'A field named "{label}" already exists.')
        if len(rows) >= PROJECT_MAX_FIELDS:
            raise ProjectDataError(f"There can be at most {PROJECT_MAX_FIELDS} fields.")
        base = "custom_" + _project_slug(label)
        key, n = base, 2
        while key in rows:
            key, n = f"{base}_{n}", n + 1
        position = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM project_data").fetchone()[0]
        conn.execute("INSERT INTO project_data (key, label, type, value, builtin, position, updated_at) "
                     "VALUES (?, ?, ?, NULL, 0, ?, ?)", (key, label, type_, position, _now()))
    return next(f for f in get_project_data(conn)["fields"] if f["key"] == key)


def delete_project_field(conn: sqlite3.Connection, key: str) -> dict:
    """Delete a custom field (never a built-in one); positions stay 1..n without gaps."""
    with _Write(conn):
        row = conn.execute("SELECT builtin FROM project_data WHERE key = ?", (key,)).fetchone()
        if row is None:
            raise ProjectFieldNotFound(f'There is no project data field "{key}".')
        if row[0]:
            raise ProjectDataError("A built-in field cannot be deleted; clear its value instead.")
        conn.execute("DELETE FROM project_data WHERE key = ?", (key,))
        for pos, (k,) in enumerate(conn.execute("SELECT key FROM project_data ORDER BY position, key").fetchall(),
                                   start=1):
            conn.execute("UPDATE project_data SET position = ? WHERE key = ?", (pos, k))
    return get_project_data(conn)


def project_reading_target(conn: sqlite3.Connection) -> int | float | None:
    """The reading target: project data `target_papers` above 0, else the older panel setting, else None."""
    value = project_values(conn).get("target_papers")
    return value if isinstance(value, (int, float)) and value > 0 else target_papers(conn)
