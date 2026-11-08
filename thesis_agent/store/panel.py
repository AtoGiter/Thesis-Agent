"""Control-panel settings: a small key/value table, read live per request, validated strictly.

Values are stored as JSON text. A key never written reads as its default. `set_settings` is one
`with conn:` block: every key valid, or nothing changes. The routes own no rules; they map
`PanelSettingsError` (plain English, safe to show) to a 422.
"""
import json
import sqlite3
from datetime import datetime, timezone

PANEL_DEFAULTS = {"language": "auto", "read_aloud": True, "read_quotes": False, "mode": "think", "show_sources": False}
LANGUAGES = ("en", "de", "auto")
MODES = ("rules", "think")
LOCKED = ("confirm_actions",)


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


def set_settings(conn: sqlite3.Connection, patch: dict) -> dict:
    for key, value in patch.items():
        _check(key, value)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with conn:
        for key, value in patch.items():
            conn.execute(
                "INSERT INTO panel_settings (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (key, json.dumps(value), now))
    return get_settings(conn)
