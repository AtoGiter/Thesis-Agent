"""Control-panel settings: a small key/value table, read live per request, validated strictly.

Values are stored as JSON text. A key never written reads as its default. `set_settings` is one
`with conn:` block: every key valid, or nothing changes. The routes own no rules; they map
`PanelSettingsError` (plain English, safe to show) to a 422.
"""
import json
import re
import sqlite3
from datetime import datetime, timezone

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
