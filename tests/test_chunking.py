import re

from thesis_agent.stages.chunking import make_chunks


def _body(chunk):
    return re.sub(r"\[\[PAGE \d+\]\]", "", chunk.text)


def _squeeze(s):
    return re.sub(r"\s+", "", s)


def test_pages_packed_in_order_under_limit():
    pages = ["a" * 100, "b" * 100, "c" * 100]
    chunks = make_chunks(pages, max_chars=250)
    assert [(c.first_page, c.last_page) for c in chunks] == [(1, 2), (3, 3)]


def test_every_chunk_starts_with_page_marker():
    chunks = make_chunks(["a" * 100, "b" * 100], max_chars=120)
    assert chunks[0].text.startswith("[[PAGE 1]]") and chunks[1].text.startswith("[[PAGE 2]]")


def test_multi_page_chunk_has_a_marker_per_page():
    c = make_chunks(["a" * 50, "b" * 50], max_chars=500)[0]
    assert "[[PAGE 1]]" in c.text and "[[PAGE 2]]" in c.text


def test_oversize_page_is_split_and_keeps_page_number():
    chunks = make_chunks(["word " * 100, "tail"], max_chars=120)
    assert len(chunks) > 2
    assert all(c.first_page == c.last_page for c in chunks)
    assert all("[[PAGE 1]]" in c.text for c in chunks[:-1])
    assert chunks[-1].first_page == 2


def test_no_text_lost_or_duplicated():
    pages = ["alpha beta gamma " * 30, "", "delta epsilon " * 40, "zeta"]
    chunks = make_chunks(pages, max_chars=200)
    assert _squeeze("".join(_body(c) for c in chunks)) == _squeeze("".join(pages))


def test_empty_pages_skipped():
    chunks = make_chunks(["", "   ", "real text"], max_chars=100)
    assert len(chunks) == 1 and chunks[0].first_page == 3


def test_no_pages_gives_no_chunks():
    assert make_chunks([], max_chars=100) == []


def test_table_block_never_split_across_chunks():
    rows = "\n".join(f"| r{i} | {i} | {i * 3} |" for i in range(40))
    table = f"[[TABLE 1]]\n{rows}\n[[/TABLE]]"
    page = ("word " * 120).strip() + "\n" + table + "\n" + ("tail " * 120).strip()
    chunks = make_chunks([page], max_chars=len(table) + 100)
    assert len(chunks) > 1
    holders = [c for c in chunks if "[[TABLE 1]]" in c.text]
    assert len(holders) == 1 and table in holders[0].text
    assert sum(c.text.count("[[/TABLE]]") for c in chunks) == 1
