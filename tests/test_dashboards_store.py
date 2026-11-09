"""Dashboards store (spec section 11): seeded defaults, widget CRUD, move, hide, reset, strict validation."""
import pytest

from thesis_agent.api.kpis import CATALOG, DEFAULT_LAYOUT, widget_defaults
from thesis_agent.store import panel as store
from thesis_agent.store.panel import DashboardError, DashboardNotFound

DEFAULTS = widget_defaults()


@pytest.fixture
def db(conn):
    store.ensure_dashboards(conn, DEFAULT_LAYOUT, DEFAULTS)
    return conn


def keys(conn, kind, visible_only=False):
    return [w["key"] for w in store.get_dashboard(conn, kind)["widgets"] if w["visible"] or not visible_only]


def wid(conn, kind, key):
    return next(w["id"] for w in store.get_dashboard(conn, kind)["widgets"] if w["key"] == key)


def test_defaults_are_seeded_once_per_dashboard(conn):
    assert [tuple(r) for r in conn.execute("SELECT kind, name FROM dashboards ORDER BY id")] == [
        ("research", "Research"), ("thesis", "Thesis")]
    assert store.ensure_dashboards(conn, DEFAULT_LAYOUT, DEFAULTS) is True
    assert store.ensure_dashboards(conn, DEFAULT_LAYOUT, DEFAULTS) is False  # idempotent
    assert keys(conn, "research") == ["reading_target", "fields_answered", "quotes_verified", "reviewed",
                                      "reading_pace", "papers_total", "papers_unread", "answers", "quotes",
                                      "last_extraction", "top_solver", "long_books_unread"]
    assert keys(conn, "thesis") == ["time_used", "schedule_performance", "progress", "milestones_met", "tasks_done",
                                    "days_left", "deadline", "start", "tasks_open", "supervisor_meetings"]
    research = store.get_dashboard(conn, "research")["widgets"]
    assert [w["position"] for w in research] == list(range(1, 13))
    assert [w["display"] for w in research[:5]] == ["gauge"] * 5
    assert [w["display"] for w in research[5:]] == ["digital"] * 7
    assert research[0]["unit"] == "%" and research[4]["unit"] == "/wk" and research[4]["scale_max"] == 5
    assert research[5]["unit"] == "papers" and research[9]["unit"] is None  # dates have no unit
    spi = next(w for w in store.get_dashboard(conn, "thesis")["widgets"] if w["key"] == "schedule_performance")
    assert (spi["scale_min"], spi["scale_max"], spi["target"]) == (0, 150, 100)
    assert conn.execute("SELECT COUNT(*) FROM dashboard_widgets").fetchone()[0] == 22
    for kind, layout in DEFAULT_LAYOUT.items():  # every default is a catalog KPI of that dashboard
        assert all(CATALOG[k].dashboard_kind == kind for k in layout)


def test_move_reorders_positions_without_gaps(db):
    first = wid(db, "research", "reading_target")
    store.move_widget(db, "research", first, 1)
    assert keys(db, "research")[:2] == ["fields_answered", "reading_target"]
    store.move_widget(db, "research", first, -1)
    store.move_widget(db, "research", first, -1)  # already first: nothing changes
    assert keys(db, "research")[:2] == ["reading_target", "fields_answered"]
    store.delete_widget(db, "research", wid(db, "research", "quotes_verified"))  # hidden, stays in place
    store.move_widget(db, "research", wid(db, "research", "fields_answered"), 1)  # jumps over the hidden one
    assert keys(db, "research", visible_only=True)[:4] == ["reading_target", "reviewed", "fields_answered",
                                                           "reading_pace"]
    assert [w["position"] for w in store.get_dashboard(db, "research")["widgets"]] == list(range(1, 13))
    with pytest.raises(DashboardError, match="-1 .earlier. or 1"):
        store.move_widget(db, "research", first, 2)


def test_hidden_widget_stays_in_the_catalog_for_adding_back(db):
    target = wid(db, "research", "reading_target")
    store.delete_widget(db, "research", target)  # a built-in widget is hidden, not deleted
    row = next(w for w in store.get_dashboard(db, "research")["widgets"] if w["key"] == "reading_target")
    assert row["visible"] is False and row["id"] == target
    store.add_widget(db, "research", {"key": "reading_target"}, DEFAULTS)
    widgets = store.get_dashboard(db, "research")["widgets"]
    assert widgets[-1]["key"] == "reading_target" and widgets[-1]["visible"] is True  # back, at the end
    assert [w["key"] for w in widgets].count("reading_target") == 1
    with pytest.raises(DashboardError, match="already shown"):
        store.add_widget(db, "research", {"key": "reading_target"}, DEFAULTS)
    store.add_widget(db, "research", {"key": "planned_progress"}, DEFAULTS)  # any catalog KPI can be added
    assert keys(db, "research")[-1] == "planned_progress"


def test_manual_widget_crud(db):
    out = store.add_widget(db, "thesis", {"manual": {"label": "Chapters written", "unit": "chapters", "value": 2,
                                                      "target": 6}}, DEFAULTS)
    w = out["widgets"][-1]
    assert w["key"] == f"manual:{w['id']}" and w["label"] == "Chapters written" and w["unit"] == "chapters"
    assert (w["manual_value"], w["target"], w["display"], w["scale_min"], w["scale_max"]) == (2, 6, "gauge", 0, 6)
    store.update_widget(db, "thesis", w["id"], {"manual_value": 3, "manual_note": "draft of chapter 3",
                                                "label": "Chapters"})
    w2 = next(x for x in store.get_dashboard(db, "thesis")["widgets"] if x["id"] == w["id"])
    assert (w2["manual_value"], w2["manual_note"], w2["label"]) == (3, "draft of chapter 3", "Chapters")
    with pytest.raises(DashboardError, match="200"):
        store.update_widget(db, "thesis", w["id"], {"manual_note": "n" * 201})
    with pytest.raises(DashboardError, match="1 to 40"):
        store.update_widget(db, "thesis", w["id"], {"label": None})  # a manual widget keeps a label
    store.delete_widget(db, "thesis", w["id"])  # a manual widget is deleted
    assert w["id"] not in [x["id"] for x in store.get_dashboard(db, "thesis")["widgets"]]
    with pytest.raises(DashboardNotFound):
        store.update_widget(db, "thesis", w["id"], {"label": "x"})
    with pytest.raises(DashboardError, match="manual"):
        store.update_widget(db, "thesis", wid(db, "thesis", "time_used"), {"manual_value": 5})


def test_reset_restores_defaults_and_keeps_manual_widgets_choice(db):
    """Reset restores the built-in defaults (layout, labels, targets, scales, visibility) and KEEPS manual widgets
    (owner-typed values): shown, after the defaults, values intact. Deleting a manual widget is its own action."""
    out = store.add_widget(db, "thesis", {"manual": {"label": "Words written", "value": 8000, "target": 12000}},
                           DEFAULTS)
    words = out["widgets"][-1]
    store.update_widget(db, "thesis", words["id"], {"manual_note": "chapter 2 done", "visible": False})
    store.update_widget(db, "thesis", wid(db, "thesis", "time_used"), {"label": "Zeit", "scale_max": 50})
    store.delete_widget(db, "thesis", wid(db, "thesis", "deadline"))
    store.move_widget(db, "thesis", wid(db, "thesis", "start"), -1)
    store.update_widget(db, "research", wid(db, "research", "answers"), {"label": "Mine"})
    store.reset_dashboard(db, "thesis", DEFAULT_LAYOUT, DEFAULTS)
    widgets = store.get_dashboard(db, "thesis")["widgets"]
    assert [w["key"] for w in widgets] == DEFAULT_LAYOUT["thesis"] + [words["key"]]
    assert all(w["visible"] for w in widgets)
    assert all(w["label"] is None for w in widgets[:-1])
    assert next(w for w in widgets if w["key"] == "time_used")["scale_max"] == 100
    kept = widgets[-1]
    assert (kept["id"], kept["label"], kept["manual_value"], kept["target"], kept["manual_note"]) == (
        words["id"], "Words written", 8000, 12000, "chapter 2 done")
    assert [w["position"] for w in widgets] == list(range(1, len(widgets) + 1))
    assert next(w for w in store.get_dashboard(db, "research")["widgets"] if w["key"] == "answers")["label"] == "Mine"


def test_a_dashboard_holds_at_most_40_widgets(db):
    n = len(store.get_dashboard(db, "thesis")["widgets"])
    for i in range(store.MAX_WIDGETS - n):
        store.add_widget(db, "thesis", {"manual": {"label": f"m{i}"}}, DEFAULTS)
    with pytest.raises(DashboardError, match="at most 40"):
        store.add_widget(db, "thesis", {"manual": {"label": "one too many"}}, DEFAULTS)
    store.delete_widget(db, "thesis", wid(db, "thesis", "time_used"))  # hidden, still a row
    with pytest.raises(DashboardError, match="at most 40"):
        store.add_widget(db, "thesis", {"key": "planned_progress"}, DEFAULTS)
    store.add_widget(db, "thesis", {"key": "time_used"}, DEFAULTS)  # showing a hidden one adds no row


def test_manual_scale_follows_the_target_unless_set_by_the_owner(db):
    w = store.add_widget(db, "thesis", {"manual": {"label": "Chapters", "value": 2, "target": 6}}, DEFAULTS)
    w = w["widgets"][-1]
    row = lambda: next(x for x in store.get_dashboard(db, "thesis")["widgets"] if x["id"] == w["id"])
    store.update_widget(db, "thesis", w["id"], {"target": 8})
    assert (row()["target"], row()["scale_max"]) == (8, 8)  # derived from the target: follows it
    store.update_widget(db, "thesis", w["id"], {"target": None})
    assert row()["scale_max"] == 100  # no target: 0..100
    store.update_widget(db, "thesis", w["id"], {"scale_max": 10})
    store.update_widget(db, "thesis", w["id"], {"target": 7})
    assert (row()["target"], row()["scale_max"]) == (7, 10)  # set by the owner: kept
    store.update_widget(db, "thesis", w["id"], {"target": 12, "scale_max": 20})
    assert row()["scale_max"] == 20
    with pytest.raises(DashboardError, match="above 0"):
        store.update_widget(db, "thesis", w["id"], {"target": 0})


@pytest.mark.parametrize("patch,word", [
    ({"nonsense": 1}, "not a widget setting"),
    ({"visible": "yes"}, "true or false"),
    ({"display": "dial"}, "gauge"),
    ({"label": ""}, "1 to 40"),
    ({"label": "x" * 41}, "1 to 40"),
    ({"label": 5}, "1 to 40"),
    ({"target": "ten"}, "number"),
    ({"target": True}, "number"),
    ({"target": float("nan")}, "number"),
    ({"scale_max": 1e13}, "number"),
    ({"scale_min": 10, "scale_max": 5}, "smaller"),
    ({"unit": "u" * 17}, "16"),
    ({"config": []}, "object"),
    ({"config": {"deadline": "2027-02-30"}}, "real date"),
    ({"config": {"start": "05.10.2026"}}, "real date"),
    ({"config": {"Bad Key": 1}}, "config key"),
    ({"config": {"x": [1]}}, "config value"),
    ({"manual_note": "n"}, "manual widget"),
])
def test_validation_rejects_unknown_keys_bad_numbers_bad_dates_long_labels(db, patch, word):
    w = wid(db, "research", "reading_target")
    before = store.get_dashboard(db, "research")
    with pytest.raises(DashboardError, match=word):
        store.update_widget(db, "research", w, patch)
    assert store.get_dashboard(db, "research") == before  # nothing changed


@pytest.mark.parametrize("body,word", [
    ({"key": "no_such_kpi"}, "not a KPI"),
    ({"key": "manual:3"}, "not a KPI"),
    ({}, "key"),
    ({"key": "papers_total", "manual": {"label": "x"}}, "key"),
    ({"manual": {"unit": "x"}}, "1 to 40"),
    ({"manual": {"label": "x", "value": "two"}}, "number"),
    ({"manual": {"label": "x", "colour": "red"}}, "not a manual widget field"),
    ({"manual": "Chapters"}, "object"),
])
def test_add_validation(db, body, word):
    with pytest.raises(DashboardError, match=word):
        store.add_widget(db, "research", body, DEFAULTS)


def test_unknown_dashboard_and_foreign_widget(db):
    with pytest.raises(DashboardNotFound):
        store.get_dashboard(db, "library")
    with pytest.raises(DashboardNotFound):  # a research widget is not found on the thesis dashboard
        store.update_widget(db, "thesis", wid(db, "research", "answers"), {"label": "x"})


def test_valid_config_and_partial_update_roundtrip(db):
    w = wid(db, "thesis", "days_left")
    store.update_widget(db, "thesis", w, {"config": {"deadline": "2027-02-26", "note": "hand-in"},
                                          "display": "gauge", "target": None, "unit": ""})
    row = next(x for x in store.get_dashboard(db, "thesis")["widgets"] if x["id"] == w)
    assert row["config"] == {"deadline": "2027-02-26", "note": "hand-in"} and row["display"] == "gauge"
    assert row["unit"] is None  # an emptied unit means no unit


def test_target_papers_helper(conn):
    assert store.target_papers(conn) is None
    conn.execute("INSERT INTO panel_settings (key, value, updated_at) VALUES ('target_papers', '40', 'x')")
    assert store.target_papers(conn) == 40
    for bad in ("0", "-3", '"forty"', "true", "2.5", "{"):
        conn.execute("UPDATE panel_settings SET value = ? WHERE key = 'target_papers'", (bad,))
        assert store.target_papers(conn) is None


def test_a_write_refuses_an_open_transaction(db):
    db.execute("INSERT INTO panel_settings (key, value, updated_at) VALUES ('x', '1', 'now')")  # left open
    with pytest.raises(RuntimeError, match="open transaction"):
        store.update_widget(db, "research", wid(db, "research", "answers"), {"label": "x"})
    db.rollback()
