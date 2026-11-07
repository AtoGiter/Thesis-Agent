"""Cut a paper's pages into page-tagged chunks that fit a model's context."""
import re
from dataclasses import dataclass


@dataclass
class Chunk:
    first_page: int
    last_page: int
    text: str  # every page's text is preceded by a "[[PAGE n]]" marker line


_BRACKET_REF = re.compile(r"^\s*\[\d{1,3}\]", re.MULTILINE)
_YEAR = re.compile(r"\b(?:19|20)\d\d\b")


def is_reference_page(text: str) -> bool:
    """True for a page that is mostly a bibliography; those pages are never shown to the model."""
    if len(_BRACKET_REF.findall(text)) >= 5:
        return True
    head = text.strip()[:80].lower()
    if head.startswith(("references", "literatur", "bibliography")):
        return sum(1 for line in text.splitlines() if _YEAR.search(line)) >= 5
    return False


def _marked(page_no: int, text: str) -> str:
    return f"[[PAGE {page_no}]]\n{text}\n"


def _split_long(text: str, limit: int) -> list[str]:
    """Split at whitespace where possible so no word is cut."""
    pieces, rest = [], text.strip()
    while len(rest) > limit:
        cut = rest.rfind(" ", 0, limit)
        cut = cut if cut > 0 else limit
        pieces.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    if rest:
        pieces.append(rest)
    return pieces


def make_chunks(pages: list[str], max_chars: int) -> list[Chunk]:
    chunks: list[Chunk] = []
    cur: list[tuple[int, str]] = []
    cur_len = 0

    def flush() -> None:
        nonlocal cur, cur_len
        if cur:
            chunks.append(Chunk(cur[0][0], cur[-1][0], "".join(_marked(n, t) for n, t in cur)))
        cur, cur_len = [], 0

    for page_no, raw in enumerate(pages, start=1):
        text = raw.strip()
        if not text or is_reference_page(text):
            continue
        if len(text) > max_chars:
            flush()
            for piece in _split_long(text, max_chars):
                chunks.append(Chunk(page_no, page_no, _marked(page_no, piece)))
            continue
        if cur and cur_len + len(text) > max_chars:
            flush()
        cur.append((page_no, text))
        cur_len += len(text)
    flush()
    return chunks
