import pytest

from tests.conftest import DE, EN, make_encrypted_pdf, make_pdf, make_scanned_pdf
from thesis_agent.inventory import file_sha256, probe_pdf, scan_folder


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
