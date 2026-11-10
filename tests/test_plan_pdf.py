"""PDF export of the thesis plan (spec section 15, task PL5): the print-HTML builder (api/plan_pdf.py), the real
PDF made by headless Chromium through Playwright, and POST /api/v1/plan/pdf.

Text is read back from the PDF with PyMuPDF (`pymupdf`, already a core dependency of the project for reading
papers), so no new dependency is needed. The real-PDF tests skip with a clear reason when Playwright's Chromium
is not installed. Every test writes into a temporary export folder (never ~/Documents) and a temporary database."""
import copy
import html
import json
import os
import re
import threading
import time
from datetime import date
from pathlib import Path

import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient

from thesis_agent.api import create_app, plan_pdf
from thesis_agent.config import Settings
from thesis_agent.store import plan as store
from thesis_agent.store.db import connect

ROOT = Path(__file__).parent.parent
SEED_PATH = ROOT / "config" / "plan_seed.json"
SEED = json.loads(SEED_PATH.read_text(encoding="utf-8"))
TODAY = date(2026, 11, 9)
URL = "/api/v1/plan/pdf"
ACCENT = plan_pdf.ACCENT.lower()
HOSTILE = '<script>alert("x")</script><img src=x onerror=alert(1)> & "quoted"'


def _chromium_missing() -> str | None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return "Playwright is not installed"
    try:
        with sync_playwright() as p:
            p.chromium.launch().close()
    except Exception as e:  # noqa: BLE001 - any launch failure means no browser here
        return f"Playwright's Chromium cannot start ({type(e).__name__})"
    return None


_MISSING = _chromium_missing()
needs_chromium = pytest.mark.skipif(_MISSING is not None,
                                    reason=f"{_MISSING}; run `playwright install chromium` to run the real-PDF tests")


@pytest.fixture
def plan(tmp_path):
    conn = connect(tmp_path / "plan.db")
    store.ensure_seeded(conn, SEED_PATH, TODAY)
    store.set_progress(conn, "A1", 100)
    store.set_progress(conn, "B2", 40)
    p = store.get_plan(conn)
    conn.close()
    return p


@pytest.fixture
def settings(tmp_path):
    return Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", plan_today=TODAY,
                    export_dir=tmp_path / "exports")


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings), base_url="http://127.0.0.1")


@pytest.fixture
def fake_render(monkeypatch):
    """Replace the browser with a recorder: returns a tiny PDF and keeps every HTML it was given."""
    calls = []

    def render(doc, header, footer, **kw):
        calls.append({"html": doc, "header": header, "footer": footer})
        return b"%PDF-1.4\n% fake\n%%EOF\n"
    monkeypatch.setattr(plan_pdf, "render_pdf", render)
    return calls


def build(plan, lang="de", include_progress=True, include_today=True, today=TODAY):
    return plan_pdf.build_plan_html(plan, lang, include_progress, include_today, today)


def plan_tasks(plan):
    return [t for t in plan["tasks"] if t["kind"] == "plan"]


def texts_of(plan, lang):
    """Every plan text in one language: title, subtitle, phase names, task names and results, milestones."""
    st = plan["settings"]
    out = [st[f"title_{lang}"], st[f"subtitle_{lang}"]]
    out += [p[f"name_{lang}"] for p in plan["phases"]]
    for t in plan_tasks(plan):
        out += [t[f"name_{lang}"], t[f"result_{lang}"]]
    for m in plan["milestones"]:
        out += [m[f"name_{lang}"], m[f"result_{lang}"]]
    return [x for x in out if x]


def norm(text):
    return re.sub(r"\s+", " ", text).strip()


def pdf_text(data: bytes) -> str:
    with fitz.open(stream=data, filetype="pdf") as doc:
        return norm(" ".join(page.get_text() for page in doc))


def body_text(doc: str) -> str:
    """The visible text of the print HTML (tags removed, entities decoded, white space folded)."""
    doc = re.sub(r"<style.*?</style>", " ", doc, flags=re.S)
    return norm(html.unescape(re.sub(r"<[^>]+>", " ", doc)))


def small_plan(weeks, start="2027-03-01"):
    """A plan of any length: one phase, one task per week (the last one runs to the end), one milestone."""
    s = date.fromisoformat(start)
    tasks = []
    for k in range(1, weeks + 1):
        mon = store.week_monday(s, k)
        tasks.append({"code": f"T{k}", "kind": "plan", "phase": "P", "name_de": f"Paket {k}", "name_en": f"Package {k}",
                      "result_de": f"Ergebnis {k}", "result_en": f"Result {k}", "start": mon.isoformat(),
                      "end": (mon.replace() if k < weeks else store.plan_last_day(s, weeks)).isoformat(),
                      "progress": 50, "status": "doing", "notes": "", "paper_id": None, "position": k,
                      "updated_at": "2027-03-01T10:00:00"})
    return {"settings": {"start": start, "weeks": weeks, "non_working_weeks": [min(2, weeks)], "stand": start,
                         "title_de": "Kurzplan", "title_en": "Short plan", "subtitle_de": "", "subtitle_en": ""},
            "phases": [{"code": "P", "name_de": "Phase eins", "name_en": "Stage one", "position": 1}],
            "tasks": tasks,
            "milestones": [{"code": "M1", "date": store.week_monday(s, weeks).isoformat(), "name_de": "Ende",
                            "name_en": "End", "result_de": "", "result_en": "", "done": False}],
            "undo_count": 0}


# ---- the HTML builder ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("lang", ["de", "en"])
def test_html_has_title_stand_all_27_work_packages_7_milestones_and_6_phases(plan, lang):
    doc = build(plan, lang)
    text = body_text(doc)
    assert len(plan_tasks(plan)) == 27 and len(plan["milestones"]) == 7 and len(plan["phases"]) == 6
    for t in texts_of(plan, lang):
        assert norm(t) in text, t
    for t in plan_tasks(plan):
        assert doc.count(f'data-code="{t["code"]}"') >= 2, t["code"]  # a Gantt row and a table row
    for m in plan["milestones"]:
        assert doc.count(f'data-code="{m["code"]}"') >= 2, m["code"]  # a diamond and a table row
    assert ("Stand 07.10.2026" if lang == "de" else "As of 07.10.2026") in text
    heads = (["Gantt-Diagramm", "Meilensteine", "Phasen im Überblick", "Arbeitspakete und Ergebnisse"] if lang == "de"
             else ["Gantt chart", "Milestones", "Phases at a glance", "Work packages and results"])
    for h in heads:
        assert h in text
    assert f'<html lang="{lang}">' in doc


def test_english_html_has_no_german_plan_texts_and_german_html_has_no_english_ones(plan):
    de, en = body_text(build(plan, "de")), body_text(build(plan, "en"))
    de_texts, en_texts = set(texts_of(plan, "de")), set(texts_of(plan, "en"))
    for t in de_texts - en_texts:
        assert norm(t) not in en, t
    for t in en_texts - de_texts:
        assert norm(t) not in de, t
    for word in ("Meilensteine", "Arbeitspaket", "Zeitraum", "Ergebnis", "Stand ", "KW", "bis", "Wochen"):
        assert not re.search(rf"(?<!\w){re.escape(word)}", en), word
    for word in ("Milestones", "Work package", "Period", "Result", "As of", "CW", "weeks"):
        assert not re.search(rf"(?<!\w){re.escape(word)}", de), word


def test_html_builder_escapes_hostile_text(plan):
    p = copy.deepcopy(plan)
    p["settings"]["title_en"] = HOSTILE
    p["settings"]["subtitle_en"] = HOSTILE
    p["phases"][0]["name_en"] = HOSTILE
    p["phases"][0]["code"] = p["phases"][0]["code"]
    task = plan_tasks(p)[0]
    task["name_en"] = task["result_en"] = HOSTILE
    p["milestones"][0]["name_en"] = p["milestones"][0]["result_en"] = HOSTILE
    doc = build(p, "en")
    assert "<script" not in doc and "<img" not in doc and "onerror=alert(1)>" not in doc
    assert doc.count(html.escape(HOSTILE)) >= 6
    assert HOSTILE in body_text(doc)
    header, footer = plan_pdf.header_footer(p, "en")
    assert "<script" not in header and html.escape(HOSTILE) in header


@pytest.mark.parametrize("weeks,blocks", [(1, 1), (9, 1), (21, 1), (26, 1), (27, 2), (40, 2), (60, 3), (104, 4)])
def test_gantt_geometry_follows_any_number_of_weeks(weeks, blocks):
    p = small_plan(weeks)
    doc = build(p, "en", today=date(2027, 3, 3))
    assert doc.count('class="gantt"') == blocks
    assert len(re.findall(r'<th class="wk[ "]', doc)) == weeks  # each week has its own header cell, once
    for k in range(1, weeks + 1):
        assert f">W{k}<" in doc
    # every task appears in the block(s) it touches; the last task reaches the end of the last block
    assert doc.count('data-code="T1"') >= 2 and f'data-code="T{weeks}"' in doc
    assert not re.search(r"\bnan\b|\binf\b", doc, re.I)
    # bars stay inside their track: every left/width is a share between 0 and 100
    for left, width in re.findall(r"left:([\d.]+)%;width:([\d.]+)%", doc):
        assert 0 <= float(left) <= 100 and 0 < float(width) <= 100.0001 and float(left) + float(width) <= 100.0001


def test_progress_of_a_bar_split_over_two_blocks_runs_along_the_whole_bar():
    p = small_plan(30)  # two blocks: W1-15 and W16-30
    task = p["tasks"][0]
    task.update(start=p["settings"]["start"], end=store.plan_last_day(date(2027, 3, 1), 30).isoformat(), progress=25)
    doc = build(p, "en")
    fills = re.findall(r'data-code="T1">(?:(?!</tr>).)*?<i class="pf" style="width:([\d.]+)%"', doc)
    assert [round(float(f)) for f in fills] == [50]  # 25 % of 30 weeks = half of the first block, none in the second
    task["progress"] = 75
    fills = re.findall(r'data-code="T1">(?:(?!</tr>).)*?<i class="pf" style="width:([\d.]+)%"', build(p, "en"))
    assert [round(float(f)) for f in fills] == [100, 50]


def test_week_header_shows_week_monday_date_and_iso_calendar_week(plan):
    doc = build(plan, "de")
    start = date.fromisoformat(plan["settings"]["start"])
    for k in range(1, plan["settings"]["weeks"] + 1):
        mon = store.week_monday(start, k)
        assert f"KW{store.iso_week(mon)}<" in doc
        assert f"<span>{mon.strftime('%d.%m')}</span>" in doc  # "05.10", as in the owner's original
    assert "CW41<" in build(plan, "en") and "KW53<" in doc  # 28.12.2026 is in ISO week 53


def test_periods_outside_the_plan_say_so_instead_of_a_clamped_week(plan):
    p = copy.deepcopy(plan)
    task = plan_tasks(p)[-1]
    task["end"] = "2027-04-30"  # after the last plan week
    p["milestones"][-1]["date"] = "2027-05-07"
    for lang, word in (("de", "außerhalb des Plans"), ("en", "outside the plan")):
        doc = build(p, lang)
        row = re.search(rf'<tr data-code="{task["code"]}"><td class="c">.*?</tr>', doc).group(0)
        assert word in row and "30.04." in row
        ms = re.search(rf'<tr data-code="{p["milestones"][-1]["code"]}"><td class="c">.*?</tr>', doc).group(0)
        assert word in ms


def test_options_include_progress_and_today_change_the_output(plan):
    full = build(plan, "de", include_progress=True, include_today=True)
    assert 'class="pf"' in full and 'class="today"' in full
    no_progress = build(plan, "de", include_progress=False)
    assert 'class="pf"' not in no_progress and "Fortschritt" not in body_text(no_progress)
    no_today = build(plan, "de", include_today=False)
    assert 'class="today"' not in no_today and 'class="pf"' in no_today
    outside = build(plan, "de", today=date(2030, 1, 1))
    assert 'class="today"' not in outside


def test_css_uses_only_black_white_grey_and_the_one_accent(plan):
    doc = build(plan, "de")
    header, footer = plan_pdf.header_footer(plan, "de")
    css = "\n".join(re.findall(r"<style>(.*?)</style>", doc + header + footer, re.S)) + "\n" + \
        "\n".join(re.findall(r'style="([^"]*)"', doc + header + footer))
    assert css
    assert not re.search(r"rgba?\(|hsla?\(|color-mix", css)
    assert not re.search(r"(?<![\w-])(red|green|blue|orange|yellow|purple|amber|navy|teal)(?![\w-])", css)
    css += "\n" + "\n".join(re.findall(r'(?:fill|stroke)="([^"]*)"', doc))  # the SVG fill patterns
    colours = {c.lower() for c in re.findall(r"#[0-9a-fA-F]{6}\b", doc + header + footer)}
    assert ACCENT in colours
    for c in colours - {ACCENT}:
        ch = [int(c[i:i + 2], 16) for i in (1, 3, 5)]
        assert max(ch) - min(ch) <= 12, f"{c} is neither black, white, grey nor the accent"
    assert not re.findall(r"#[0-9a-fA-F]{3}\b", css)
    r, g, b = (int(ACCENT[i:i + 2], 16) for i in (1, 3, 5))
    assert b > g > r  # ice-blue family, dark enough for paper
    assert ACCENT not in re.sub(r"\.(pf|today)[^{]*\{[^}]*\}", "", re.findall(r"<style>(.*?)</style>", doc, re.S)[0])


def test_phases_have_six_different_fill_patterns_and_a_letter_plate(plan):
    doc = build(plan, "en")
    used = re.findall(r'class="bar pat-(\w+)"', doc)
    assert set(used) == {"solid", "hatch", "dots", "cross", "double", "wide"}
    for p in plan["phases"]:
        assert f'<span class="plate">{p["code"]}</span>' in doc


def test_no_external_urls_scripts_or_fonts(plan):
    for lang in ("de", "en"):
        doc = build(plan, lang)
        header, footer = plan_pdf.header_footer(plan, lang)
        for part in (doc, header, footer):
            assert not re.search(r"https?:|//[a-z]|url\((?!#pat-)|@import|@font-face|<script|<link|<img|<iframe|src=", part, re.I)


def test_header_and_footer_name_the_title_and_page_numbers_in_the_language(plan):
    header, footer = plan_pdf.header_footer(plan, "de")
    assert html.escape(plan["settings"]["title_de"]) in header
    assert 'Seite <span class="pageNumber"></span> von <span class="totalPages"></span>' in footer
    header, footer = plan_pdf.header_footer(plan, "en")
    assert 'Page <span class="pageNumber"></span> of <span class="totalPages"></span>' in footer
    assert html.escape(plan["settings"]["title_en"]) in header


def test_every_word_has_both_languages():
    for key, pair in plan_pdf.WORDS.items():
        assert set(pair) == {"de", "en"} and all(pair.values()), key


def test_tables_repeat_their_header_rows_and_keep_rows_whole(plan):
    doc = build(plan, "de")
    css = re.findall(r"<style>(.*?)</style>", doc, re.S)[0]
    assert "table-header-group" in css and "break-inside: avoid" in css
    assert doc.count("<thead>") >= 4  # Gantt + three tables


def test_file_names_follow_the_language():
    assert plan_pdf.file_name("de", TODAY) == "Zeitplan-Bachelorarbeit-2026-11-09-de.pdf"
    assert plan_pdf.file_name("en", TODAY) == "Thesis-Schedule-2026-11-09-en.pdf"


def test_never_overwrites_an_existing_file(tmp_path):
    folder = tmp_path / "new" / "exports"
    first = plan_pdf.save_new(folder, "Zeitplan-Bachelorarbeit-2026-11-09-de.pdf", b"one")
    second = plan_pdf.save_new(folder, "Zeitplan-Bachelorarbeit-2026-11-09-de.pdf", b"two")
    third = plan_pdf.save_new(folder, "Zeitplan-Bachelorarbeit-2026-11-09-de.pdf", b"three")
    assert first.name == "Zeitplan-Bachelorarbeit-2026-11-09-de.pdf"
    assert second.name == "Zeitplan-Bachelorarbeit-2026-11-09-de-2.pdf"
    assert third.name == "Zeitplan-Bachelorarbeit-2026-11-09-de-3.pdf"
    assert [first.read_bytes(), second.read_bytes(), third.read_bytes()] == [b"one", b"two", b"three"]


# ---- settings ------------------------------------------------------------------------------------------------

def test_export_dir_setting_default_env_and_home_expansion(monkeypatch, tmp_path):
    monkeypatch.delenv("THESIS_EXPORT_DIR", raising=False)
    assert Settings().export_dir == Path.home() / "Documents" / "ThesisAgent" / "exports"
    monkeypatch.setenv("THESIS_EXPORT_DIR", str(tmp_path / "x"))
    assert Settings().export_dir == tmp_path / "x"
    monkeypatch.setenv("THESIS_EXPORT_DIR", "~/somewhere")
    assert Settings().export_dir == Path.home() / "somewhere"
    (tmp_path / "file").write_text("x")
    monkeypatch.setenv("THESIS_EXPORT_DIR", str(tmp_path / "file"))
    with pytest.raises(ValueError, match="not a folder"):
        Settings()


# ---- the endpoint (browser replaced by a recorder) -----------------------------------------------------------

def test_endpoint_saves_the_file_and_returns_it_as_a_download(client, settings, fake_render):
    r = client.post(URL, json={"lang": "en"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"] == 'attachment; filename="Thesis-Schedule-2026-11-09-en.pdf"'
    saved = Path(plan_pdf.unquote_path(r.headers["x-saved-to"]))
    assert saved == settings.export_dir / "Thesis-Schedule-2026-11-09-en.pdf"
    assert saved.read_bytes() == r.content and r.content.startswith(b"%PDF")
    assert '<html lang="en">' in fake_render[0]["html"] and "Page" in fake_render[0]["footer"]
    r2 = client.post(URL, json={"lang": "en"})
    assert Path(plan_pdf.unquote_path(r2.headers["x-saved-to"])).name == "Thesis-Schedule-2026-11-09-en-2.pdf"
    assert saved.read_bytes() == r.content


def test_endpoint_passes_language_and_options_to_the_builder(client, fake_render):
    assert client.post(URL, json={"lang": "de", "include_progress": False, "include_today": False}).status_code == 200
    doc = fake_render[0]["html"]
    assert '<html lang="de">' in doc and 'class="pf"' not in doc and 'class="today"' not in doc
    assert client.post(URL, json={"lang": "de"}).status_code == 200
    assert 'class="pf"' in fake_render[1]["html"] and 'class="today"' in fake_render[1]["html"]


def test_endpoint_uses_stored_plan_data(client, fake_render):
    client.put("/api/v1/plan/tasks/A1", json={"name_en": "Stored <b>name</b>"})
    client.post(URL, json={"lang": "en"})
    assert "Stored &lt;b&gt;name&lt;/b&gt;" in fake_render[0]["html"]


@pytest.mark.parametrize("body", [
    {}, {"lang": "fr"}, {"lang": "DE"}, {"lang": None}, {"lang": 1}, {"lang": "de", "include_progress": "yes"},
    {"lang": "de", "include_today": 1}, {"lang": "de", "extra": True}, {"lang": "de", "include_progress": None},
])
def test_endpoint_validates_strictly_with_plain_422(client, fake_render, body):
    r = client.post(URL, json=body)
    assert r.status_code == 422 and isinstance(r.json()["detail"], str), r.text
    assert fake_render == []


@pytest.mark.parametrize("raw", ["[]", '"de"', "null", "{", ""])
def test_endpoint_non_object_body_is_a_plain_422(client, fake_render, raw):
    r = client.post(URL, content=raw, headers={"Content-Type": "application/json"})
    assert r.status_code == 422 and r.json()["detail"] == "The request must be a JSON object."


def test_endpoint_refuses_a_foreign_origin(client, settings, fake_render):
    r = client.post(URL, json={"lang": "de"}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403 and fake_render == []
    assert not settings.export_dir.exists()


def test_missing_playwright_gives_a_plain_503(client, settings, monkeypatch):
    def no_module():
        raise ImportError("No module named 'playwright'")
    monkeypatch.setattr(plan_pdf, "_sync_playwright", no_module)
    r = client.post(URL, json={"lang": "de"})
    assert r.status_code == 503
    detail = r.json()["detail"]
    assert 'pip install ".[pdf]"' in detail and "playwright install chromium" in detail
    assert not settings.export_dir.exists() or not any(settings.export_dir.iterdir())


def test_chromium_that_cannot_start_gives_a_plain_503(client, monkeypatch):
    def broken(p):
        raise RuntimeError("Executable doesn't exist at /nowhere/chrome")
    monkeypatch.setattr(plan_pdf, "_launch", broken)
    r = client.post(URL, json={"lang": "en"})
    assert r.status_code == 503 and "playwright install chromium" in r.json()["detail"]


def test_a_second_export_while_one_runs_is_refused_plainly(client, fake_render):
    assert plan_pdf.EXPORT_LOCK.acquire(timeout=1)
    try:
        r = client.post(URL, json={"lang": "de"})
    finally:
        plan_pdf.EXPORT_LOCK.release()
    assert r.status_code == 409 and "already" in r.json()["detail"] and fake_render == []


def test_route_is_a_sync_route_so_it_runs_in_the_threadpool(client):
    import inspect
    routes = []
    for r in client.app.routes:  # included routers are wrapped; look inside them
        routes += list(r.original_router.routes) if hasattr(r, "original_router") else [r]
    route = next(r for r in routes if getattr(r, "path", "") == URL and "POST" in r.methods)
    assert not inspect.iscoroutinefunction(route.endpoint)


# ---- the real PDF (headless Chromium, local, no network) ---------------------------------------------------

@needs_chromium
def test_pdf_is_a_valid_a4_landscape_pdf_in_german(client, settings):
    r = client.post(URL, json={"lang": "de"})
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF")
    saved = settings.export_dir / "Zeitplan-Bachelorarbeit-2026-11-09-de.pdf"
    assert saved.read_bytes() == r.content
    with fitz.open(stream=r.content, filetype="pdf") as doc:
        assert doc.page_count >= 2
        for page in doc:
            w, h = page.rect.width, page.rect.height
            assert w > h and abs(w - 842) < 3 and abs(h - 595) < 3, (w, h)
    text = pdf_text(r.content)
    assert "Seite 1 von" in text and "Meilensteine" in text


@needs_chromium
def test_pdf_contains_title_stand_date_milestones_phases_and_all_27_work_packages(client, plan):
    text = pdf_text(client.post(URL, json={"lang": "de"}).content)
    assert norm(plan["settings"]["title_de"]) in text and "Stand 07.10.2026" in text
    for h in ("Gantt-Diagramm", "Meilensteine", "Phasen im Überblick", "Arbeitspakete und Ergebnisse"):
        assert h in text
    for t in plan_tasks(plan):
        assert norm(t["name_de"]) in text, t["code"]
        assert norm(t["result_de"]) in text, t["code"]
    for m in plan["milestones"]:
        assert norm(m["name_de"]) in text, m["code"]
    for p in plan["phases"]:
        assert norm(p["name_de"]) in text, p["code"]


@needs_chromium
def test_pdf_in_english_contains_english_texts_and_no_german_plan_texts(client, plan):
    en = pdf_text(client.post(URL, json={"lang": "en"}).content)
    assert "Page 1 of" in en and "As of 07.10.2026" in en and "Milestones" in en
    for t in plan_tasks(plan):
        assert norm(t["name_en"]) in en, t["code"]
    for t in set(texts_of(plan, "de")) - set(texts_of(plan, "en")):
        assert norm(t) not in en, t
    assert "Meilensteine" not in en and "Seite" not in en


@needs_chromium
def test_no_network_requests_during_export(plan):
    """The page loads nothing: no request leaves the browser, and a planted external image is blocked."""
    header, footer = plan_pdf.header_footer(plan, "en")
    seen = []
    plan_pdf.render_pdf(build(plan, "en"), header, footer, on_request=seen.append)
    assert seen == []
    planted = '<!doctype html><html><body><p>x</p><img src="http://example.invalid/x.png"></body></html>'
    seen = []
    data = plan_pdf.render_pdf(planted, header, footer, on_request=seen.append)
    assert data.startswith(b"%PDF") and seen == ["http://example.invalid/x.png"]  # asked for, and aborted


# ---- review fixes (PL5 review) ------------------------------------------------------------------------------

TOP_PT, BOTTOM_PT = 14 / 25.4 * 72, 13 / 25.4 * 72  # the PDF margins in points
HEADINGS = {"de": ["Gantt-Diagramm", "Meilensteine", "Phasen im Überblick", "Arbeitspakete und Ergebnisse"],
            "en": ["Gantt chart", "Milestones", "Phases at a glance", "Work packages and results"]}


def real_pdf(p, lang="en", today=TODAY):
    header, footer = plan_pdf.header_footer(p, lang)
    return plan_pdf.render_pdf(build(p, lang, today=today), header, footer)


def body_lines(page):
    """The page's text lines between header and footer, top to bottom: [(y0, y1, text)]."""
    h = page.rect.height
    out = []
    for b in page.get_text("dict")["blocks"]:
        for line in b.get("lines", []):
            text = norm("".join(s["text"] for s in line["spans"]))
            y0, y1 = line["bbox"][1], line["bbox"][3]
            if text and y0 >= TOP_PT - 1 and y1 <= h - BOTTOM_PT + 1:
                out.append((y0, y1, text))
    return sorted(out)


def test_split_gantt_blocks_only_list_touching_rows():
    p = small_plan(30)  # blocks W1-15 and W16-30; task Tk sits in week k only
    doc = build(p, "en", today=date(2027, 3, 3))
    first, second = re.findall(r'<table class="gantt">.*?</table>', doc)
    assert 'data-code="T1"' in first and 'data-code="T15"' in first and 'data-code="T16"' not in first
    assert 'data-code="T16"' in second and 'data-code="T30"' in second and 'data-code="T15"' not in second
    css = re.findall(r"<style>(.*?)</style>", doc, re.S)[0]
    assert "table.gantt + table.gantt { break-before: page; }" in css
    assert re.search(r"h2, h3 \{[^}]*break-after: avoid", css)


@needs_chromium
def test_each_split_gantt_block_starts_whole_on_its_own_page():
    p = small_plan(30)
    with fitz.open(stream=real_pdf(p, today=date(2027, 3, 3)), filetype="pdf") as doc:
        pages = [" ".join(t for _, _, t in body_lines(pg)) for pg in doc]
    one = next(i for i, t in enumerate(pages) if "part 1/2" in t)
    two = next(i for i, t in enumerate(pages) if "part 2/2" in t)
    assert two > one
    week = lambda k, text: re.search(rf"(?<![CK])W{k}\b", text)
    assert week(16, pages[two]) and "Milestones" in pages[two] and "Package 16" in pages[two]
    assert "part 2/2" not in pages[one] and not week(16, pages[one]) and "Package 16" not in pages[one]
    assert "Package 1 " in pages[one] + " " and week(1, pages[one]) and "Package 15" not in pages[two]


@needs_chromium
@pytest.mark.parametrize("lang", ["de", "en"])
def test_no_heading_or_group_header_is_left_alone_at_a_page_bottom(plan, lang):
    with fitz.open(stream=real_pdf(plan, lang), filetype="pdf") as doc:
        phase_names = {norm(p[f"name_{lang}"]) for p in plan["phases"]}
        for page in list(doc)[:-1]:
            lines = body_lines(page)
            last = lines[-1][2]
            assert last not in HEADINGS[lang], (page.number, last)
            assert not any(last.endswith(n) and len(last) <= len(n) + 2 for n in phase_names), (page.number, last)


@needs_chromium
@pytest.mark.parametrize("lang", ["de", "en"])
def test_pages_are_filled_except_the_last(plan, lang):
    """Groups of work packages may break across pages: no page but the last is more than a quarter empty."""
    with fitz.open(stream=real_pdf(plan, lang), filetype="pdf") as doc:
        for page in list(doc)[:-1]:
            lines = body_lines(page)
            area = page.rect.height - TOP_PT - BOTTOM_PT
            blank = (page.rect.height - BOTTOM_PT - lines[-1][1]) / area
            assert blank <= 0.25, (page.number, round(blank, 2))
            assert len(lines) > 8, (page.number, lines)  # never a page with only a stray line or two


def test_close_milestones_alternate_their_labels():
    doc = build(small_plan(21), "en")
    p = small_plan(21)
    p["milestones"] = [
        {"code": c, "date": d, "name_de": c, "name_en": c, "result_de": "", "result_en": "", "done": False}
        for c, d in (("M1", "2027-03-05"), ("M2", "2027-03-12"), ("M3", "2027-03-19"), ("M4", "2027-05-07"))]
    doc = build(p, "en")
    labels = re.findall(r'<b class="dmlab([^"]*)" style="left:([\d.]+)%">(M\d)</b>', doc)
    places = {code: cls for cls, _, code in labels}
    assert "below" in places["M1"] and "above" in places["M2"] and "below" in places["M3"]
    assert "below" in places["M4"]


@needs_chromium
@pytest.mark.parametrize("lang", ["de", "en"])
def test_milestone_labels_never_overlap_and_stay_on_the_page(plan, lang):
    with fitz.open(stream=real_pdf(plan, lang), filetype="pdf") as doc:
        page = doc[0]
        words = [w for w in page.get_text("words") if re.fullmatch(r"M\d", w[4])]
        boxes = {w[4]: fitz.Rect(w[:4]) for w in words}
        assert set(boxes) == {m["code"] for m in plan["milestones"]}
        codes = sorted(boxes)
        for i, a in enumerate(codes):
            for b in codes[i + 1:]:
                r = boxes[a] & boxes[b]
                assert r.is_empty or r.get_area() < 0.5, (a, b, boxes[a], boxes[b])
            assert boxes[a].x1 <= page.rect.width - 12 / 25.4 * 72 + 1


def test_today_label_in_the_header_row():
    p = small_plan(9)
    doc = build(p, "de", today=date(2027, 3, 10))
    assert re.search(r'<thead>.*<span class="today-lab" style="left:[\d.]+%">Heute 10\.03\.</span>.*</thead>', doc)
    assert "Today 10.03." in build(p, "en", today=date(2027, 3, 10))
    assert 'class="today-lab' not in build(p, "de", include_today=False, today=date(2027, 3, 10))
    assert 'class="today-lab' not in build(p, "de", today=date(2030, 1, 1))


@needs_chromium
def test_today_label_is_printed_and_does_not_cover_a_milestone(plan):
    with fitz.open(stream=real_pdf(plan, "en"), filetype="pdf") as doc:
        page = doc[0]
        hits = page.search_for("Today 09.11.")
        assert len(hits) == 1
        for w in page.get_text("words"):
            if re.fullmatch(r"M\d", w[4]):
                assert (hits[0] & fitz.Rect(w[:4])).is_empty


def _darkness(data: bytes, rects) -> list[float]:
    with fitz.open(stream=data, filetype="pdf") as doc:
        out = []
        for r in rects:
            pix = doc[0].get_pixmap(dpi=200, colorspace=fitz.csGRAY, clip=r)
            out.append(255 - sum(pix.samples) / len(pix.samples))
        return out


@needs_chromium
def test_fill_patterns_differ_in_grayscale_darkness():
    """Dots (phase C) and cross-hatch (phase D) must not look alike in black and white."""
    swatches = "".join(
        f'<div style="position:absolute;left:20mm;top:{20 + i * 15}mm;width:60mm;height:8mm">'
        f'<svg class="fill" style="position:absolute;left:0;top:0;width:100%;height:100%">'
        f'<rect width="100%" height="100%" fill="url(#pat-{pat})"/></svg></div>'
        for i, pat in enumerate(plan_pdf.PATTERNS))
    doc = f"<!doctype html><html><body>{plan_pdf._pattern_defs()}{swatches}</body></html>"
    data = plan_pdf.render_pdf(doc, "<span></span>", "<span></span>")
    mm = 72 / 25.4
    rects = [fitz.Rect((20 + 12 + 2) * mm, (20 + 14 + i * 15 + 1) * mm, (20 + 12 + 58) * mm, (20 + 14 + i * 15 + 7) * mm)
             for i in range(len(plan_pdf.PATTERNS))]
    dark = dict(zip(plan_pdf.PATTERNS, _darkness(data, rects)))
    assert all(d > 10 for d in dark.values()), dark
    assert abs(dark["dots"] - dark["cross"]) >= 25, dark


def test_watchdog_stops_a_hanging_render_and_frees_the_lock(client, monkeypatch):
    gate = threading.Event()
    killed = []

    class Pw:
        def stop(self):
            pass

    class Manager:
        def start(self):
            return Pw()

    def hang(pw):
        gate.wait(20)
        raise RuntimeError("released")
    monkeypatch.setattr(plan_pdf, "_sync_playwright", lambda: Manager())
    monkeypatch.setattr(plan_pdf, "_launch", hang)
    monkeypatch.setattr(plan_pdf, "_kill_driver", lambda pw: killed.append(pw))
    monkeypatch.setattr(plan_pdf, "TIMEOUT_S", 0.5)
    t0 = time.monotonic()
    try:
        r = client.post(URL, json={"lang": "de"})
    finally:
        gate.set()
    assert time.monotonic() - t0 < 5
    assert r.status_code == 504 and "longer than" in r.json()["detail"]
    assert len(killed) == 1
    assert plan_pdf.EXPORT_LOCK.acquire(blocking=False)
    plan_pdf.EXPORT_LOCK.release()


@needs_chromium
def test_watchdog_kills_the_real_browser_driver(monkeypatch):
    gate = threading.Event()
    pids = []
    real_kill = plan_pdf._kill_driver

    def record(pw):
        pids.append(plan_pdf._driver_pid(pw))
        real_kill(pw)

    def stuck(page, header, footer):
        gate.wait(20)
        raise RuntimeError("released")
    monkeypatch.setattr(plan_pdf, "_print", stuck)
    monkeypatch.setattr(plan_pdf, "_kill_driver", record)
    monkeypatch.setattr(plan_pdf, "TIMEOUT_S", 3)
    try:
        with pytest.raises(plan_pdf.PdfTimeout):
            plan_pdf.render_pdf("<!doctype html><p>x</p>", "<span></span>", "<span></span>")
        assert pids and pids[0]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                os.kill(pids[0], 0)
            except ProcessLookupError:
                break
            time.sleep(0.1)
        else:
            pytest.fail("the Playwright driver still runs after the watchdog")
    finally:
        gate.set()


def test_closing_errors_never_hide_the_original_error(monkeypatch):
    class Browser:
        def new_context(self, **kw):
            raise ValueError("boom while rendering")

        def close(self):
            raise RuntimeError("close failed")

    class Pw:
        def stop(self):
            raise RuntimeError("stop failed")

    class Manager:
        def start(self):
            return Pw()
    monkeypatch.setattr(plan_pdf, "_sync_playwright", lambda: Manager())
    monkeypatch.setattr(plan_pdf, "_launch", lambda pw: Browser())
    with pytest.raises(plan_pdf.PdfFailed, match="boom while rendering"):
        plan_pdf.render_pdf("<p>x</p>", "", "")
