"""Panel settings store: defaults, strict validation, one-transaction writes, the migration."""
import sqlite3

import pytest

from thesis_agent.store.db import connect
from thesis_agent.store.migrations import apply_migrations
from thesis_agent.store.panel import PANEL_DEFAULTS, PanelSettingsError, get_settings, set_settings


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.db")
    yield c
    c.close()


def test_defaults_when_nothing_stored(conn):
    assert get_settings(conn) == PANEL_DEFAULTS == {
        "language": "auto", "read_aloud": True, "read_quotes": False, "mode": "think", "show_sources": False,
        "model": None}


def test_set_then_get_roundtrip_and_survives_reconnect(tmp_path):
    c = connect(tmp_path / "t.db")
    out = set_settings(c, {"language": "de", "read_aloud": False, "read_quotes": True, "mode": "rules", "show_sources": True})
    assert out == {"language": "de", "read_aloud": False, "read_quotes": True, "mode": "rules", "show_sources": True,
                   "model": None}
    first = c.execute("SELECT updated_at FROM panel_settings WHERE key = 'language'").fetchone()[0]
    assert first
    c.close()
    again = connect(tmp_path / "t.db")
    assert get_settings(again)["language"] == "de" and get_settings(again)["read_aloud"] is False
    assert set_settings(again, {"mode": "think"})["language"] == "de"  # partial keeps the rest
    again.close()


@pytest.mark.parametrize("patch,word", [
    ({"language": "fr"}, "language"), ({"mode": "fast"}, "mode"), ({"nonsense": 1}, "nonsense"),
    ({"read_aloud": "yes"}, "read_aloud"), ({"read_quotes": 1}, "read_quotes"), ({"show_sources": None}, "show_sources")])
def test_invalid_language_mode_and_unknown_key_rejected_plainly(conn, patch, word):
    with pytest.raises(PanelSettingsError, match=word):
        set_settings(conn, patch)
    assert get_settings(conn) == PANEL_DEFAULTS


def test_all_or_nothing(conn):
    with pytest.raises(PanelSettingsError):
        set_settings(conn, {"language": "en", "mode": "fast"})
    assert conn.execute("SELECT COUNT(*) FROM panel_settings").fetchone()[0] == 0


def test_plan_mode_is_not_available(conn):
    with pytest.raises(PanelSettingsError, match="not available yet"):
        set_settings(conn, {"mode": "plan"})


def test_confirm_actions_cannot_be_changed(conn):
    with pytest.raises(PanelSettingsError, match="locked"):
        set_settings(conn, {"confirm_actions": False})


def test_migration_is_idempotent_and_leaves_other_tables_alone(tmp_path):
    c = sqlite3.connect(tmp_path / "m.db")
    applied = apply_migrations(c)
    assert "005_panel_settings" in applied
    before = {r[0]: r[1] for r in c.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'")}
    assert apply_migrations(c) == []
    after = {r[0]: r[1] for r in c.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'")}
    assert before == after and "panel_settings" in after
    assert [r[1] for r in c.execute("PRAGMA table_info(panel_settings)")] == ["key", "value", "updated_at"]
