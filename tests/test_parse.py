import json

import pytest

import thesis_agent.stages.parse as parse
from tests.conftest import DE, EN, make_pdf, make_scanned_pdf
from thesis_agent.stages.ingest import scan_folder
from thesis_agent.stages.parse import ScannedPaperError, load_cached, parse_paper


def _one(tmp_path, conn, maker):
    maker(tmp_path / "papers" / "a.pdf")
    scan_folder(tmp_path / "papers", conn)
    return conn.execute("SELECT id, sha256 FROM papers").fetchone()


def test_parse_returns_one_string_per_page(tmp_path, conn):
    row = _one(tmp_path, conn, lambda p: make_pdf(p, EN, pages=3))
    parsed = parse_paper(conn, row["id"], tmp_path / "cache")
    assert len(parsed.pages) == 3 and "PAGE2" in parsed.pages[1]
    assert parsed.paper_id == row["id"] and parsed.sha256 == row["sha256"]


def test_parse_writes_cache(tmp_path, conn):
    row = _one(tmp_path, conn, lambda p: make_pdf(p, EN))
    parse_paper(conn, row["id"], tmp_path / "cache")
    data = json.loads((tmp_path / "cache" / f"{row['sha256']}.json").read_text())
    assert data["pages"][0].count("PAGE1") == 1
    assert load_cached(tmp_path / "cache", row["sha256"]).pages == data["pages"]
    assert conn.execute("SELECT parsed_at FROM papers").fetchone()[0] is not None


def test_load_cached_missing_is_none(tmp_path):
    assert load_cached(tmp_path / "cache", "0" * 64) is None


def test_second_call_does_not_reparse(tmp_path, conn, monkeypatch):
    row = _one(tmp_path, conn, lambda p: make_pdf(p, EN))
    calls = []
    real = parse._extract_pages
    monkeypatch.setattr(parse, "_extract_pages", lambda path: calls.append(path) or real(path))
    parse_paper(conn, row["id"], tmp_path / "cache")
    parse_paper(conn, row["id"], tmp_path / "cache")
    assert len(calls) == 1


def test_scanned_paper_raises(tmp_path, conn):
    row = _one(tmp_path, conn, make_scanned_pdf)
    with pytest.raises(ScannedPaperError, match="OCR"):
        parse_paper(conn, row["id"], tmp_path / "cache")


def test_parse_german_umlauts_survive(tmp_path, conn):
    row = _one(tmp_path, conn, lambda p: make_pdf(p, DE + " Wärmespeicher"))
    assert "Wärmespeicher" in parse_paper(conn, row["id"], tmp_path / "cache").pages[0]


def test_unreadable_paper_raises(tmp_path, conn):
    (tmp_path / "papers").mkdir()
    (tmp_path / "papers" / "bad.pdf").write_bytes(b"junk")
    scan_folder(tmp_path / "papers", conn)
    pid = conn.execute("SELECT id FROM papers").fetchone()[0]
    with pytest.raises(ValueError, match="unreadable"):
        parse_paper(conn, pid, tmp_path / "cache")


@pytest.mark.parametrize("content", [
    '{"parser_version": 2, "paper_id": 1, "sha256": "x", "pages": ["trunc',  # truncated
    "[]",
    '{"parser_version": "x"}',
    '{"parser_version": 2.5, "paper_id": 1, "sha256": "x", "pages": []}',
    '{"parser_version": 2}',  # missing keys
    '{"parser_version": 2, "paper_id": 1, "sha256": "x", "pages": "not a list"}',
    "\xff not json",
])
def test_bad_cache_is_treated_as_missing_and_reparsed(tmp_path, conn, content):
    row = _one(tmp_path, conn, lambda p: make_pdf(p, EN))
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / f"{row['sha256']}.json").write_text(content, encoding="utf-8")
    assert load_cached(cache, row["sha256"]) is None
    parsed = parse_paper(conn, row["id"], cache)
    assert "PAGE1" in parsed.pages[0]
    assert load_cached(cache, row["sha256"]).pages == parsed.pages  # rewritten good


def test_cache_write_is_atomic_and_leaves_no_temp_file(tmp_path, conn):
    row = _one(tmp_path, conn, lambda p: make_pdf(p, EN))
    parse_paper(conn, row["id"], tmp_path / "cache")
    assert [f.name for f in (tmp_path / "cache").iterdir()] == [f"{row['sha256']}.json"]


def test_failed_replace_keeps_the_original_and_cleans_up(tmp_path, conn, monkeypatch):
    row = _one(tmp_path, conn, lambda p: make_pdf(p, EN))
    cache = tmp_path / "cache"
    cache.mkdir()
    target = cache / f"{row['sha256']}.json"
    target.write_text("OLD", encoding="utf-8")  # not valid, so a re-parse happens and a write is attempted

    def boom(src, dst):
        raise OSError("disk full")
    monkeypatch.setattr(parse.os, "replace", boom)
    with pytest.raises(OSError):
        parse_paper(conn, row["id"], cache)
    assert target.read_text(encoding="utf-8") == "OLD"
    assert [f.name for f in cache.iterdir()] == [target.name]
