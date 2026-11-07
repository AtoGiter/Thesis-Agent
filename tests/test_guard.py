import pytest

from thesis_agent.core.guard import (
    ConfidentialPaperError,
    assert_sendable,
    sendable_ids,
    set_confidentiality,
)


def _paper(conn, n):
    cur = conn.execute(
        "INSERT INTO papers (sha256, path, filename) VALUES (?, ?, ?)", (f"{n:064d}", "/x", f"{n}.pdf")
    )
    conn.commit()
    return cur.lastrowid


def test_unreviewed_blocked(conn):
    pid = _paper(conn, 1)
    with pytest.raises(ConfidentialPaperError, match=str(pid)):
        assert_sendable(conn, pid)


def test_confidential_blocked(conn):
    pid = _paper(conn, 1)
    set_confidentiality(conn, pid, "confidential")
    with pytest.raises(ConfidentialPaperError, match="confidential"):
        assert_sendable(conn, pid)


def test_unclassified_allowed(conn):
    pid = _paper(conn, 1)
    set_confidentiality(conn, pid, "unclassified")
    assert assert_sendable(conn, pid) is None


def test_unknown_id_raises_keyerror(conn):
    with pytest.raises(KeyError):
        assert_sendable(conn, 999)
    with pytest.raises(KeyError):
        set_confidentiality(conn, 999, "confidential")


def test_bad_label_raises_valueerror(conn):
    pid = _paper(conn, 1)
    with pytest.raises(ValueError):
        set_confidentiality(conn, pid, "public")


def test_sendable_ids_only_unclassified(conn):
    a, b, c = _paper(conn, 1), _paper(conn, 2), _paper(conn, 3)
    set_confidentiality(conn, a, "unclassified")
    set_confidentiality(conn, b, "confidential")
    assert sendable_ids(conn) == [a]
    assert c not in sendable_ids(conn)


def test_label_can_be_tightened_back_to_confidential(conn):
    pid = _paper(conn, 1)
    set_confidentiality(conn, pid, "unclassified")
    set_confidentiality(conn, pid, "confidential")
    with pytest.raises(ConfidentialPaperError):
        assert_sendable(conn, pid)


def test_bulk_sets_all(conn):
    from thesis_agent.core.guard import set_confidentiality_many
    a, b, c = _paper(conn, 1), _paper(conn, 2), _paper(conn, 3)
    assert set_confidentiality_many(conn, [a, b], "confidential") == 2
    states = {r["id"]: r["confidentiality"] for r in conn.execute("SELECT id, confidentiality FROM papers")}
    assert states == {a: "confidential", b: "confidential", c: "unreviewed"}


def test_bulk_unknown_id_changes_nothing(conn):
    from thesis_agent.core.guard import set_confidentiality_many
    a = _paper(conn, 1)
    with pytest.raises(KeyError):
        set_confidentiality_many(conn, [a, 999], "unclassified")
    assert conn.execute("SELECT confidentiality FROM papers WHERE id=?", (a,)).fetchone()[0] == "unreviewed"


def test_bulk_bad_label_and_empty_list(conn):
    from thesis_agent.core.guard import set_confidentiality_many
    a = _paper(conn, 1)
    with pytest.raises(ValueError):
        set_confidentiality_many(conn, [a], "public")
    with pytest.raises(ValueError):
        set_confidentiality_many(conn, [], "confidential")
