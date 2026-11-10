"""Project data store (spec section 12): seeded built-in fields, partial validated writes, custom fields."""
import re
from pathlib import Path

import pytest

from thesis_agent.store import panel as store
from thesis_agent.store.panel import ProjectDataError, ProjectFieldNotFound

ROOT = Path(__file__).resolve().parent.parent / "thesis_agent"
BUILTIN = ["title", "start", "end", "target_papers", "chapters_planned", "word_target", "supervisor",
           "meetings_planned", "format_notes"]


def values(conn) -> dict:
    return {f["key"]: f["value"] for f in store.get_project_data(conn)["fields"]}


def test_builtin_fields_are_seeded_empty_and_ordered(conn):
    fields = store.get_project_data(conn)["fields"]
    assert [f["key"] for f in fields] == BUILTIN
    assert [f["position"] for f in fields] == list(range(1, 10))
    assert all(f["value"] is None and f["builtin"] is True for f in fields)
    assert {f["key"]: f["type"] for f in fields} == {
        "title": "text", "start": "date", "end": "date", "target_papers": "number", "chapters_planned": "number",
        "word_target": "number", "supervisor": "text", "meetings_planned": "number", "format_notes": "text"}
    assert all(f["label"] for f in fields)
    assert store.get_project_data(conn) == store.get_project_data(conn)


def test_put_partial_updates_only_the_given_keys(conn):
    store.set_project_data(conn, {"title": "  My thesis ", "target_papers": 40})
    store.set_project_data(conn, {"supervisor": "Dr. X"})
    v = values(conn)
    assert (v["title"], v["target_papers"], v["supervisor"], v["start"]) == ("My thesis", 40, "Dr. X", None)
    store.set_project_data(conn, {"title": ""})  # an emptied box clears the value
    store.set_project_data(conn, {"supervisor": None})
    assert values(conn)["title"] is None and values(conn)["supervisor"] is None
    assert values(conn)["target_papers"] == 40


def test_date_validation_formats_and_calendar_and_end_after_start(conn):
    store.set_project_data(conn, {"start": "05.10.2026", "end": "2027-02-26"})
    assert (values(conn)["start"], values(conn)["end"]) == ("2026-10-05", "2027-02-26")
    for bad in ("31.02.2026", "2026-13-01", "5.10.26", "tomorrow", 20261005, "2026-02-30", True, " x"):
        with pytest.raises(ProjectDataError, match="date"):
            store.set_project_data(conn, {"start": bad})
    with pytest.raises(ProjectDataError, match="after the start"):
        store.set_project_data(conn, {"end": "05.10.2026"})  # equal is not after
    with pytest.raises(ProjectDataError, match="after the start"):
        store.set_project_data(conn, {"start": "2027-03-01"})  # the stored end now precedes the new start
    store.set_project_data(conn, {"start": "01.03.2027", "end": "01.04.2027"})  # both in one patch is judged together
    assert values(conn)["end"] == "2027-04-01"
    assert values(conn)["start"] == "2027-03-01"


def test_number_and_text_validation(conn):
    store.set_project_data(conn, {"word_target": 12000, "chapters_planned": "6", "meetings_planned": 2.5})
    v = values(conn)
    assert (v["word_target"], v["chapters_planned"], v["meetings_planned"]) == (12000, 6, 2.5)
    store.set_project_data(conn, {"word_target": 0})
    assert values(conn)["word_target"] == 0
    for bad in (-1, "-3", "abc", True, float("nan"), float("inf"), 1e13, [1], {"a": 1}):
        with pytest.raises(ProjectDataError, match="number"):
            store.set_project_data(conn, {"word_target": bad})
    store.set_project_data(conn, {"title": "x" * 200})
    for bad in ("x" * 201, 5, True, ["a"]):
        with pytest.raises(ProjectDataError, match="text"):
            store.set_project_data(conn, {"title": bad})
    with pytest.raises(ProjectDataError, match="not a project data field"):
        store.set_project_data(conn, {"nope": 1})
    with pytest.raises(ProjectDataError, match="object"):
        store.set_project_data(conn, [("title", "x")])


def test_failed_put_changes_nothing(conn):
    store.set_project_data(conn, {"title": "keep"})
    before = store.get_project_data(conn)
    with pytest.raises(ProjectDataError):
        store.set_project_data(conn, {"title": "changed", "word_target": -5})
    with pytest.raises(ProjectDataError):
        store.set_project_data(conn, {"title": "changed", "start": "2027-01-01", "end": "2026-01-01"})
    assert store.get_project_data(conn) == before
    assert not conn.in_transaction


def test_custom_field_create_unique_label_and_delete_only_custom(conn):
    f = store.add_project_field(conn, "  Defence date ", "date")
    assert f["key"] == "custom_defence_date" and f["label"] == "Defence date" and f["builtin"] is False
    assert f["position"] == 10 and f["value"] is None
    g = store.add_project_field(conn, "Figures planned!", "number")
    assert g["key"] == "custom_figures_planned" and g["position"] == 11
    for dup in ("defence date", "DEFENCE DATE", "Supervisor"):
        with pytest.raises(ProjectDataError, match="already"):
            store.add_project_field(conn, dup, "text")
    for bad in ("", "   ", "x" * 41):
        with pytest.raises(ProjectDataError, match="1 to 40"):
            store.add_project_field(conn, bad, "text")
    with pytest.raises(ProjectDataError, match="type"):
        store.add_project_field(conn, "Whatever", "colour")
    with pytest.raises(ProjectDataError, match="1 to 40"):
        store.add_project_field(conn, 5, "text")
    h = store.add_project_field(conn, "Defence-date", "text")  # same slug, different label: a distinct key
    assert h["key"] != f["key"] and re.fullmatch(r"custom_[a-z0-9_]+", h["key"])
    assert store.add_project_field(conn, "日本", "text")["key"].startswith("custom_")
    store.set_project_data(conn, {"custom_defence_date": "01.03.2027", "custom_figures_planned": 12})
    assert values(conn)["custom_defence_date"] == "2027-03-01"
    with pytest.raises(ProjectDataError, match="date"):
        store.set_project_data(conn, {"custom_defence_date": "soon"})
    store.delete_project_field(conn, "custom_figures_planned")
    assert "custom_figures_planned" not in values(conn)
    with pytest.raises(ProjectDataError, match="built-in"):
        store.delete_project_field(conn, "title")
    with pytest.raises(ProjectFieldNotFound):
        store.delete_project_field(conn, "custom_nope")
    positions = [x["position"] for x in store.get_project_data(conn)["fields"]]
    assert positions == sorted(positions) and len(set(positions)) == len(positions)


def test_a_write_refuses_an_open_transaction(conn):
    conn.execute("INSERT INTO panel_settings (key, value, updated_at) VALUES ('x', '1', 'now')")  # left open
    with pytest.raises(RuntimeError, match="open transaction"):
        store.set_project_data(conn, {"title": "x"})
    with pytest.raises(RuntimeError, match="open transaction"):
        store.add_project_field(conn, "Abc", "text")
    with pytest.raises(RuntimeError, match="open transaction"):
        store.delete_project_field(conn, "custom_abc")
    conn.rollback()


def test_project_data_is_not_in_the_assistant_or_thinking_context():
    """Project data is never read by the assistant, the thinking layer or any provider (spec section 12)."""
    names = re.compile(r"project_data|project_field|project_value|routes_project_data|ProjectData")
    files = (sorted((ROOT / "assistant").rglob("*.py")) + sorted((ROOT / "providers").rglob("*.py"))
             + [ROOT / "api" / "thinking.py"] + sorted((ROOT / "api").glob("kpi_*.py"))
             + sorted((ROOT / "stages").rglob("*.py")) + sorted((ROOT / "voice").rglob("*.py")))
    assert len(files) > 5
    offenders = [str(p.relative_to(ROOT)) for p in files if names.search(p.read_text())]
    assert offenders == []
