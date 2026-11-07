import pytest

from tests.conftest import DE, EN, make_encrypted_pdf, make_pdf, make_scanned_pdf
from thesis_agent.stages.ingest import file_sha256, probe_pdf, scan_folder


def test_probe_english_text(tmp_path):
    p = probe_pdf(make_pdf(tmp_path / "a.pdf", EN))
    assert p.readable and p.language == "en" and p.pages == 1 and p.text_chars > 100


def test_probe_german_text(tmp_path):
    assert probe_pdf(make_pdf(tmp_path / "a.pdf", DE)).language == "de"


def test_probe_scanned_has_low_text(tmp_path):
    p = probe_pdf(make_scanned_pdf(tmp_path / "s.pdf"))
    assert p.readable and p.text_chars < 100 and p.language is None


def test_probe_corrupt_file_unreadable(tmp_path):
    f = tmp_path / "x.pdf"
    f.write_bytes(b"not a pdf at all")
    assert probe_pdf(f).readable is False


def test_probe_zero_byte_unreadable(tmp_path):
    f = tmp_path / "x.pdf"
    f.write_bytes(b"")
    assert probe_pdf(f).readable is False


def test_probe_encrypted_pdf(tmp_path):
    p = probe_pdf(make_encrypted_pdf(tmp_path / "e.pdf"))
    assert p.encrypted is True and p.readable is False


def test_scan_counts(tmp_path, conn):
    make_pdf(tmp_path / "en.pdf", EN)
    make_pdf(tmp_path / "de.pdf", DE)
    make_scanned_pdf(tmp_path / "scan.pdf")
    r = scan_folder(tmp_path, conn)
    assert (r.total, r.new, r.scanned, r.unreadable) == (3, 3, 1, 0)
    assert r.by_language == {"en": 1, "de": 1}


def test_scan_duplicate_file_stored_once(tmp_path, conn):
    a = make_pdf(tmp_path / "a.pdf", EN)
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "copy.PDF").write_bytes(a.read_bytes())
    r = scan_folder(tmp_path, conn)
    assert (r.total, r.duplicates) == (1, 1)


def test_scan_is_idempotent_and_keeps_classification(tmp_path, conn):
    make_pdf(tmp_path / "a.pdf", EN)
    scan_folder(tmp_path, conn)
    conn.execute("UPDATE papers SET confidentiality='unclassified'")
    conn.commit()
    r = scan_folder(tmp_path, conn)
    assert r.new == 0 and r.duplicates == 0
    assert conn.execute("SELECT confidentiality FROM papers").fetchone()[0] == "unclassified"


def test_scan_path_with_spaces_and_umlauts(tmp_path, conn):
    make_pdf(tmp_path / "Drive L1" / "Cell 2" / "Prüfung" / "Größe.pdf", EN)
    assert scan_folder(tmp_path / "Drive L1", conn).total == 1


def test_scan_missing_folder_message(tmp_path, conn):
    with pytest.raises(FileNotFoundError, match="not found"):
        scan_folder(tmp_path / "nope", conn)


def test_scan_unreadable_counted(tmp_path, conn):
    (tmp_path / "bad.pdf").write_bytes(b"junk")
    assert scan_folder(tmp_path, conn).unreadable == 1


def test_sha256_is_stable(tmp_path):
    f = make_pdf(tmp_path / "a.pdf", EN)
    assert file_sha256(f) == file_sha256(f) and len(file_sha256(f)) == 64


def test_rescan_after_rename_updates_path_and_keeps_label(tmp_path, conn):
    from tests.conftest import make_pdf as mk
    a = mk(tmp_path / "a.pdf", EN)
    scan_folder(tmp_path, conn)
    conn.execute("UPDATE papers SET confidentiality='confidential'")
    conn.commit()
    a.rename(tmp_path / "b.pdf")
    r = scan_folder(tmp_path, conn)
    row = conn.execute("SELECT path, filename, confidentiality FROM papers").fetchone()
    assert r.new == 0 and r.total == 1
    assert row["filename"] == "b.pdf" and row["path"].endswith("/b.pdf")
    assert row["confidentiality"] == "confidential"


def test_partly_scanned_pdf_is_flagged(tmp_path, conn):
    from tests.conftest import make_mixed_pdf
    p = probe_pdf(make_mixed_pdf(tmp_path / "m.pdf", text_pages=1, image_pages=3))
    assert p.low_text_pages == 3
    scan_folder(tmp_path, conn)
    assert conn.execute("SELECT is_scanned FROM papers").fetchone()[0] == 1


def test_mostly_text_pdf_with_one_blank_page_not_flagged(tmp_path, conn):
    from tests.conftest import make_mixed_pdf
    make_mixed_pdf(tmp_path / "m.pdf", text_pages=7, image_pages=1)
    scan_folder(tmp_path, conn)
    assert conn.execute("SELECT is_scanned FROM papers").fetchone()[0] == 0


def test_language_is_dominant_not_first_pages(tmp_path):
    from tests.conftest import make_lang_pdf
    p = probe_pdf(make_lang_pdf(tmp_path / "l.pdf", [EN, EN, DE, DE, DE, DE, DE]))
    assert p.language == "de"
