"""The thesis timeline plan (spec section 15): settings, phases, tasks, milestones and an undo log.

The plan is the single source of truth for schedule data. Texts are stored in both languages (`*_de`/`*_en`).
Plan tasks (kind 'plan', the work packages) have a phase and dates; free tasks (read a paper, search a topic,
note) may lack both. A task's status follows its progress: 0 todo, 1-99 doing, 100 done.

Every write is one transaction (BEGIN IMMEDIATE ... COMMIT): every rule holds, or nothing changes. Each write
also stores the before-state of the rows it touches in `plan_changes` (JSON), so `undo` restores the previous
state in one transaction; the last KEEP_CHANGES changes are kept. Seeding is not a change (nothing to undo).

The routes own no rules; they map PlanError (plain English, safe to show) to a 422, PlanNotFound to a 404 and
NothingToUndo to a 409. Standard library only."""
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

KINDS = ("plan", "read_paper", "search_topic", "note")
CODE = re.compile(r"[A-Za-z0-9_.-]{1,8}", re.ASCII)
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)
NAME_MAX = 200
RESULT_MAX = 1000
NOTES_MAX = 2000
TITLE_MAX = 200
MAX_WEEKS = 104
KEEP_CHANGES = 20

SETTING_DEFAULTS = {"start": None, "weeks": 21, "non_working_weeks": [], "stand": None,
                    "title_de": "", "title_en": "", "subtitle_de": "", "subtitle_en": ""}
PHASE_FIELDS = ("code", "name_de", "name_en", "position")
TASK_FIELDS = ("code", "kind", "phase", "name_de", "name_en", "result_de", "result_en", "start", "end",
               "progress", "notes", "paper_id", "position")
MILESTONE_FIELDS = ("code", "date", "name_de", "name_en", "result_de", "result_en", "done")
_KEYS = {"plan_settings": "key", "plan_phases": "code", "plan_tasks": "code", "plan_milestones": "code"}


class PlanError(ValueError):
    """A plan change that is refused; the message is plain English and safe to show."""


class PlanNotFound(PlanError):
    """The phase, task or milestone code does not exist."""


class NothingToUndo(PlanError):
    """The undo log is empty."""


# ---- dates and weeks ---------------------------------------------------------------------------------------

def parse_date(value) -> date:
    """A real calendar date written YYYY-MM-DD, else PlanError."""
    if isinstance(value, str) and ISO_DATE.fullmatch(value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise PlanError(f'"{value}" is not a real date (use YYYY-MM-DD).')


def fmt(d: date) -> str:
    return d.strftime("%d.%m.%Y")


def week_of(start: date, d: date) -> int:
    """Project week of `d`: W1 is the week starting on the plan's start Monday."""
    return (d - start).days // 7 + 1


def week_monday(start: date, week: int) -> date:
    return start + timedelta(weeks=week - 1)


def plan_last_day(start: date, weeks: int) -> date:
    """The Sunday that ends the last plan week."""
    return start + timedelta(weeks=weeks, days=-1)


def iso_week(d: date) -> int:
    """Calendar week (ISO 8601), shown as KW / CW."""
    return d.isocalendar().week


def working_days(first: date, last: date, start: date, non_working_weeks) -> int:
    """Mon-Fri days from `first` to `last` (both included), not in a non-working project week."""
    off = set(non_working_weeks)
    n, d = 0, first
    while d <= last:
        if d.weekday() < 5 and week_of(start, d) not in off:
            n += 1
        d += timedelta(days=1)
    return n


# ---- rows, transactions and the undo log -------------------------------------------------------------------

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _dicts(cur: sqlite3.Cursor) -> list[dict]:
    names = [c[0] for c in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def _row(conn: sqlite3.Connection, table: str, key: str) -> dict | None:
    rows = _dicts(conn.execute(f'SELECT * FROM {table} WHERE "{_KEYS[table]}" = ?', (key,)))
    return rows[0] if rows else None


def _insert(conn: sqlite3.Connection, table: str, row: dict) -> None:
    cols = ", ".join(f'"{c}"' for c in row)
    conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))


def _put(conn: sqlite3.Connection, table: str, key: str, row: dict | None) -> None:
    """Make the row with this key equal to `row` (None: no such row). An existing row is updated in place
    (INSERT ... ON CONFLICT DO UPDATE), never deleted and re-inserted, so a phase that tasks point at can be
    edited and restored with the foreign keys on."""
    keycol = _KEYS[table]
    if row is None:
        conn.execute(f'DELETE FROM {table} WHERE "{keycol}" = ?', (key,))
        return
    cols = ", ".join(f'"{c}"' for c in row)
    sets = ", ".join(f'"{c}" = excluded."{c}"' for c in row if c != keycol)
    conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({', '.join('?' * len(row))}) "
                 f'ON CONFLICT("{keycol}") DO UPDATE SET {sets}', tuple(row.values()))


class _Change:
    """The before-state of every row one change touches (first touch wins)."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn, self.entries, self._seen = conn, [], set()

    def remember(self, table: str, key: str) -> None:
        if (table, key) not in self._seen:
            self._seen.add((table, key))
            self.entries.append({"table": table, "key": key, "row": _row(self.conn, table, key)})


@contextmanager
def _transaction(conn: sqlite3.Connection):
    if conn.in_transaction:
        raise RuntimeError("The plan store needs a connection without an open transaction; "
                           "commit or roll back first.")
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


@contextmanager
def _change(conn: sqlite3.Connection, summary: str):
    with _transaction(conn):
        ch = _Change(conn)
        yield ch
        _log(conn, summary, ch.entries)


def _log(conn: sqlite3.Connection, summary: str, entries: list[dict]) -> None:
    conn.execute("INSERT INTO plan_changes (created_at, summary, before_json) VALUES (?, ?, ?)",
                 (_now(), summary, json.dumps(entries, ensure_ascii=False)))
    conn.execute("DELETE FROM plan_changes WHERE id NOT IN "
                 "(SELECT id FROM plan_changes ORDER BY id DESC LIMIT ?)", (KEEP_CHANGES,))


def undo(conn: sqlite3.Connection) -> str:
    """Restore the state before the last change, in one transaction; return that change's summary."""
    with _transaction(conn):
        last = conn.execute("SELECT id, summary, before_json FROM plan_changes ORDER BY id DESC LIMIT 1").fetchone()
        if last is None:
            raise NothingToUndo("There is nothing to undo.")
        change_id, summary, before = last[0], last[1], json.loads(last[2])
        try:
            for entry in reversed(before):
                _put(conn, entry["table"], entry["key"], entry["row"])
        except sqlite3.IntegrityError as e:
            raise PlanError(f"The last change ({summary}) cannot be undone: {e}.") from e
        conn.execute("DELETE FROM plan_changes WHERE id = ?", (change_id,))
    return summary


# ---- reading ------------------------------------------------------------------------------------------------

def _settings(conn: sqlite3.Connection) -> dict:
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in SETTING_DEFAULTS.items()}
    for key, value in conn.execute("SELECT key, value FROM plan_settings"):
        if key in out:
            try:
                out[key] = json.loads(value)
            except ValueError:
                pass  # an unreadable stored value reads as the default
    return out


def _task_out(row: dict) -> dict:
    return {k: row[k] for k in ("code", "kind", "phase", "name_de", "name_en", "result_de", "result_en", "start",
                                "end", "status", "progress", "notes", "paper_id", "position", "updated_at")}


def _milestone_out(row: dict) -> dict:
    return {**row, "done": bool(row["done"])}


def get_plan(conn: sqlite3.Connection) -> dict:
    """Everything: settings, phases, tasks (plan and free), milestones and how many changes can be undone."""
    return {
        "settings": _settings(conn),
        "phases": _dicts(conn.execute("SELECT code, name_de, name_en, position FROM plan_phases "
                                      "ORDER BY position, code")),
        "tasks": [_task_out(r) for r in _dicts(conn.execute("SELECT * FROM plan_tasks ORDER BY position, code"))],
        "milestones": [_milestone_out(r) for r in _dicts(conn.execute(
            "SELECT code, date, name_de, name_en, result_de, result_en, done FROM plan_milestones "
            "ORDER BY date, code"))],
        "undo_count": conn.execute("SELECT COUNT(*) FROM plan_changes").fetchone()[0],
    }


def _get(conn: sqlite3.Connection, table: str, code, what: str) -> dict:
    row = _row(conn, table, code) if isinstance(code, str) else None
    if row is None:
        raise PlanNotFound(f'There is no {what} "{code}".')
    return row


# ---- validation ---------------------------------------------------------------------------------------------

def _object(data, what: str) -> dict:
    if not isinstance(data, dict):
        raise PlanError(f"The {what} must be sent as an object.")
    return data


def _only(data: dict, allowed, what: str) -> None:
    for key in data:
        if key == "status" and what == "task":
            raise PlanError("The status follows the progress (0 to do, 1-99 in progress, 100 done); "
                            "set the progress instead.")
        if key not in allowed:
            raise PlanError(f'"{key}" is not a {what} field.')


def _code(value, what: str) -> str:
    if not isinstance(value, str) or not CODE.fullmatch(value):
        raise PlanError(f"A {what} code is 1 to 8 letters, digits or . _ - (no spaces).")
    return value


def _text(value, limit: int, label: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise PlanError(f"{label} must be text.")
    value = value.strip()
    if len(value) > limit:
        raise PlanError(f"{label} has at most {limit} characters.")
    return value


def _names(row: dict, what: str) -> None:
    row["name_de"] = _text(row.get("name_de"), NAME_MAX, "A name")
    row["name_en"] = _text(row.get("name_en"), NAME_MAX, "A name")
    if not row["name_de"] and not row["name_en"]:
        raise PlanError(f"A {what} needs a name (German or English).")


def _int(value, label: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise PlanError(f"{label} must be a whole number from {low} to {high}.")
    return value


def _progress(value) -> int:
    return _int(value, "The progress", 0, 100)


def status_of(progress: int) -> str:
    return "todo" if progress == 0 else "done" if progress == 100 else "doing"


def _fit_span(conn: sqlite3.Connection, ch: _Change | None, settings: dict, day: date, label: str) -> None:
    """A plan date must lie inside the plan span; a date after the last week grows the plan (same change)."""
    start = parse_date(settings["start"])
    if day < start:
        raise PlanError(f"{label} is before the plan start ({fmt(start)}).")
    weeks = week_of(start, day)
    if weeks > settings["weeks"]:
        if weeks > MAX_WEEKS:
            raise PlanError(f"{label} is more than {MAX_WEEKS} weeks after the plan start.")
        if ch:
            ch.remember("plan_settings", "weeks")
        _put(conn, "plan_settings", "weeks", {"key": "weeks", "value": json.dumps(weeks)})
        settings["weeks"] = weeks


def _next_position(conn: sqlite3.Connection, table: str) -> int:
    return conn.execute(f"SELECT COALESCE(MAX(position), 0) + 1 FROM {table}").fetchone()[0]


# ---- settings -----------------------------------------------------------------------------------------------

def _check_settings(conn: sqlite3.Connection, s: dict) -> dict:
    start = parse_date(s["start"])
    if start.weekday() != 0:
        raise PlanError(f"The plan start must be a Monday ({fmt(start)} is not).")
    weeks = _int(s["weeks"], "The number of plan weeks", 1, MAX_WEEKS)
    last = plan_last_day(start, weeks)
    dated = [(r[0], r[1], r[2]) for r in conn.execute(
        "SELECT 'Task ' || code, start, \"end\" FROM plan_tasks WHERE kind = 'plan' "
        "UNION ALL SELECT 'Milestone ' || code, date, date FROM plan_milestones")]
    for label, first, end in dated:
        if parse_date(first) < start:
            raise PlanError(f"{label} starts on {fmt(parse_date(first))}, before the plan start {fmt(start)}.")
        if parse_date(end) > last:
            need = week_of(start, parse_date(end))
            raise PlanError(f"{label} ends on {fmt(parse_date(end))}, after the last plan week; "
                            f"the plan needs at least {need} weeks.")
    nw = s["non_working_weeks"]
    if not isinstance(nw, list) or any(isinstance(w, bool) or not isinstance(w, int) or not 1 <= w <= weeks
                                       for w in nw):
        raise PlanError(f"A non-working week must be a week number from 1 to {weeks}.")
    s["non_working_weeks"] = sorted(set(nw))
    if s["stand"] is not None:
        parse_date(s["stand"])
    for key in ("title_de", "title_en"):
        s[key] = _text(s[key], TITLE_MAX, "A title")
    for key in ("subtitle_de", "subtitle_en"):
        s[key] = _text(s[key], TITLE_MAX, "A subtitle")
    return s


def set_plan_settings(conn: sqlite3.Connection, patch: dict) -> dict:
    """Change some settings (start Monday, weeks, non-working weeks, stand date, titles DE/EN)."""
    _only(_object(patch, "settings"), SETTING_DEFAULTS, "plan setting")
    with _change(conn, "plan settings") as ch:
        merged = _check_settings(conn, {**_settings(conn), **patch})
        for key in patch:
            ch.remember("plan_settings", key)
            _put(conn, "plan_settings", key, {"key": key, "value": json.dumps(merged[key], ensure_ascii=False)})
    return _settings(conn)


# ---- phases -------------------------------------------------------------------------------------------------

def _phase_row(conn: sqlite3.Connection, row: dict) -> dict:
    row = {k: row.get(k) for k in PHASE_FIELDS}
    _code(row["code"], "phase")
    _names(row, "phase")
    if row["position"] is None:
        row["position"] = _next_position(conn, "plan_phases")
    row["position"] = _int(row["position"], "The position", 0, 10000)
    return row


def add_phase(conn: sqlite3.Connection, data: dict) -> dict:
    _only(_object(data, "phase"), PHASE_FIELDS, "phase")
    with _change(conn, f"add phase {data.get('code')}") as ch:
        row = _phase_row(conn, data)
        if _row(conn, "plan_phases", row["code"]):
            raise PlanError(f'A phase with code "{row["code"]}" already exists.')
        ch.remember("plan_phases", row["code"])
        _insert(conn, "plan_phases", row)
    return row


def update_phase(conn: sqlite3.Connection, code: str, patch: dict) -> dict:
    _only(_object(patch, "phase"), PHASE_FIELDS, "phase")
    with _change(conn, f"edit phase {code}") as ch:
        old = _get(conn, "plan_phases", code, "phase")
        if patch.get("code", code) != code:
            raise PlanError("The code of a phase cannot be changed; add a new phase instead.")
        row = _phase_row(conn, {**old, **patch})
        ch.remember("plan_phases", code)
        _put(conn, "plan_phases", code, row)
    return row


def delete_phase(conn: sqlite3.Connection, code: str) -> None:
    with _change(conn, f"delete phase {code}") as ch:
        _get(conn, "plan_phases", code, "phase")
        n = conn.execute("SELECT COUNT(*) FROM plan_tasks WHERE phase = ?", (code,)).fetchone()[0]
        if n:
            raise PlanError(f"Phase {code} still has {n} tasks; move or delete them first.")
        ch.remember("plan_phases", code)
        _put(conn, "plan_phases", code, None)


# ---- tasks --------------------------------------------------------------------------------------------------

def _task_row(conn: sqlite3.Connection, ch: _Change | None, settings: dict, row: dict) -> dict:
    row = {k: row.get(k) for k in TASK_FIELDS}
    _code(row["code"], "task")
    if row["kind"] is None:
        row["kind"] = "plan"
    if row["kind"] not in KINDS:
        raise PlanError("The kind must be one of " + ", ".join(KINDS) + ".")
    _names(row, "task")
    for key in ("result_de", "result_en"):
        row[key] = _text(row[key], RESULT_MAX, "A result")
    row["notes"] = _text(row["notes"], NOTES_MAX, "The notes")
    if row["phase"] is not None and (not isinstance(row["phase"], str) or not _row(conn, "plan_phases", row["phase"])):
        raise PlanError(f'There is no phase "{row["phase"]}".')
    start = parse_date(row["start"]) if row["start"] is not None else None
    end = parse_date(row["end"]) if row["end"] is not None else None
    if row["kind"] == "plan":
        if row["phase"] is None:
            raise PlanError("A plan task needs a phase.")
        if start is None or end is None:
            raise PlanError("A plan task needs a start and an end date.")
    if start and end and end < start:
        raise PlanError(f"The end ({fmt(end)}) is before the start ({fmt(start)}).")
    if row["kind"] == "plan":
        _fit_span(conn, ch, settings, start, "The task start")
        _fit_span(conn, ch, settings, end, "The task end")
    row["progress"] = _progress(0 if row["progress"] is None else row["progress"])
    if row["paper_id"] is not None:
        if row["kind"] != "read_paper":
            raise PlanError("Only a read-paper task can link to a paper.")
        if isinstance(row["paper_id"], bool) or not isinstance(row["paper_id"], int) or not conn.execute(
                "SELECT 1 FROM papers WHERE id = ?", (row["paper_id"],)).fetchone():
            raise PlanError(f"There is no paper {row['paper_id']}.")
    if row["position"] is None:
        row["position"] = _next_position(conn, "plan_tasks")
    row["position"] = _int(row["position"], "The position", 0, 100000)
    row["status"] = status_of(row["progress"])
    row["updated_at"] = _now()
    return row


def add_task(conn: sqlite3.Connection, data: dict) -> dict:
    """A plan task (kind 'plan': phase, start and end required) or a free task (dates optional)."""
    _only(_object(data, "task"), TASK_FIELDS, "task")
    with _change(conn, f"add task {data.get('code')}") as ch:
        row = _task_row(conn, ch, _settings(conn), data)
        if _row(conn, "plan_tasks", row["code"]):
            raise PlanError(f'A task with code "{row["code"]}" already exists.')
        ch.remember("plan_tasks", row["code"])
        _insert(conn, "plan_tasks", row)
    return _task_out(row)


def update_task(conn: sqlite3.Connection, code: str, patch: dict) -> dict:
    _only(_object(patch, "task"), TASK_FIELDS, "task")
    with _change(conn, f"edit task {code}") as ch:
        old = _get(conn, "plan_tasks", code, "task")
        if patch.get("code", code) != code:
            raise PlanError("The code of a task cannot be changed; add a new task instead.")
        row = _task_row(conn, ch, _settings(conn), {**old, **patch})
        ch.remember("plan_tasks", code)
        _put(conn, "plan_tasks", code, row)
    return _task_out(row)


def set_progress(conn: sqlite3.Connection, code: str, progress) -> dict:
    """Quick progress entry: 0 todo, 1-99 doing, 100 done."""
    progress = _progress(progress)
    with _change(conn, f"progress {code} {progress}%") as ch:
        _get(conn, "plan_tasks", code, "task")
        ch.remember("plan_tasks", code)
        conn.execute("UPDATE plan_tasks SET progress = ?, status = ?, updated_at = ? WHERE code = ?",
                     (progress, status_of(progress), _now(), code))
        return _task_out(_row(conn, "plan_tasks", code))


def delete_task(conn: sqlite3.Connection, code: str) -> None:
    with _change(conn, f"delete task {code}") as ch:
        _get(conn, "plan_tasks", code, "task")
        ch.remember("plan_tasks", code)
        _put(conn, "plan_tasks", code, None)


# ---- milestones ---------------------------------------------------------------------------------------------

def _milestone_row(conn: sqlite3.Connection, ch: _Change | None, settings: dict, row: dict) -> dict:
    row = {k: row.get(k) for k in MILESTONE_FIELDS}
    _code(row["code"], "milestone")
    _names(row, "milestone")
    for key in ("result_de", "result_en"):
        row[key] = _text(row[key], RESULT_MAX, "A result")
    if row["date"] is None:
        raise PlanError("A milestone needs a date.")
    _fit_span(conn, ch, settings, parse_date(row["date"]), "The milestone date")
    done = False if row["done"] is None else row["done"]
    if not isinstance(done, bool) and done not in (0, 1):
        raise PlanError("done must be true or false.")
    row["done"] = int(done)
    return row


def add_milestone(conn: sqlite3.Connection, data: dict) -> dict:
    _only(_object(data, "milestone"), MILESTONE_FIELDS, "milestone")
    with _change(conn, f"add milestone {data.get('code')}") as ch:
        row = _milestone_row(conn, ch, _settings(conn), data)
        if _row(conn, "plan_milestones", row["code"]):
            raise PlanError(f'A milestone with code "{row["code"]}" already exists.')
        ch.remember("plan_milestones", row["code"])
        _insert(conn, "plan_milestones", row)
    return _milestone_out(row)


def update_milestone(conn: sqlite3.Connection, code: str, patch: dict) -> dict:
    _only(_object(patch, "milestone"), MILESTONE_FIELDS, "milestone")
    if "done" in patch and not isinstance(patch["done"], bool):
        raise PlanError("done must be true or false.")
    with _change(conn, f"edit milestone {code}") as ch:
        old = _get(conn, "plan_milestones", code, "milestone")
        if patch.get("code", code) != code:
            raise PlanError("The code of a milestone cannot be changed; add a new milestone instead.")
        row = _milestone_row(conn, ch, _settings(conn), {**old, **patch})
        ch.remember("plan_milestones", code)
        _put(conn, "plan_milestones", code, row)
    return _milestone_out(row)


def delete_milestone(conn: sqlite3.Connection, code: str) -> None:
    with _change(conn, f"delete milestone {code}") as ch:
        _get(conn, "plan_milestones", code, "milestone")
        ch.remember("plan_milestones", code)
        _put(conn, "plan_milestones", code, None)


# ---- seed ---------------------------------------------------------------------------------------------------

def _seed_data(seed_path: Path, today: date) -> dict:
    try:
        return json.loads(Path(seed_path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        # no seed: an empty plan starting on this week's Monday
        return {"start": (today - timedelta(days=today.weekday())).isoformat(), "weeks": 21}
    except (OSError, ValueError) as e:
        raise PlanError(f"The plan seed file {seed_path} cannot be read: {e}.") from e


def ensure_seeded(conn: sqlite3.Connection, seed_path: Path, today: date) -> bool:
    """On the first read (no plan settings stored yet) load the plan from the seed file; True when it did.
    Idempotent and safe against two first requests at once (BEGIN IMMEDIATE). Deleting every task later does
    not bring the seed back: the settings stay."""
    if conn.execute("SELECT 1 FROM plan_settings LIMIT 1").fetchone():
        return False
    data = _seed_data(seed_path, today)
    with _transaction(conn):
        if conn.execute("SELECT 1 FROM plan_settings LIMIT 1").fetchone():
            return False
        try:
            s = {**SETTING_DEFAULTS, "start": data.get("start"), "weeks": data.get("weeks", 21),
                 "non_working_weeks": list(data.get("non_working_weeks") or []), "stand": data.get("stand")}
            for key in ("title", "subtitle"):
                texts = data.get(key) or {}
                s[f"{key}_de"], s[f"{key}_en"] = texts.get("de", ""), texts.get("en", "")
            s = _check_settings(conn, s)
            for key, value in s.items():
                _insert(conn, "plan_settings", {"key": key, "value": json.dumps(value, ensure_ascii=False)})

            def texts(item: dict, name: str) -> dict:
                return {f"{name}_de": (item.get(name) or {}).get("de", ""),
                        f"{name}_en": (item.get(name) or {}).get("en", "")}

            for ph in data.get("phases", []):
                _insert(conn, "plan_phases", _phase_row(conn, {"code": ph.get("code"), "position": ph.get("order"),
                                                               **texts(ph, "name")}))
            for i, t in enumerate(data.get("tasks", []), start=1):
                _insert(conn, "plan_tasks", _task_row(conn, None, s, {
                    "code": t.get("code"), "kind": "plan", "phase": t.get("phase"), "start": t.get("start"),
                    "end": t.get("end"), "progress": t.get("progress", 0), "notes": t.get("notes"), "position": i,
                    **texts(t, "name"), **texts(t, "result")}))
            for m in data.get("milestones", []):
                _insert(conn, "plan_milestones", _milestone_row(conn, None, s, {
                    "code": m.get("code"), "date": m.get("date"), "done": bool(m.get("done", False)),
                    **texts(m, "name"), **texts(m, "result")}))
        except (PlanError, sqlite3.IntegrityError, AttributeError, TypeError) as e:
            raise PlanError(f"The plan seed file {seed_path} is not valid: {e}") from e
    return True
