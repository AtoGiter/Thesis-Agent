"""Verify that a quoted passage really occurs in a paper's text. Done by code, never by the model."""
import re
import unicodedata

MIN_QUOTE_CHARS = 20

_QUOTE_MAP = str.maketrans({"“": '"', "”": '"', "„": '"', "‟": '"', "‘": "'", "’": "'", "‚": "'", "‛": "'",
                            "–": "-", "—": "-", "‐": "-", "‑": "-", "−": "-"})
_LINEBREAK_HYPHEN = re.compile(r"(?<=\w)-[ \t]*\n[ \t]*(?=\w)")


def normalize_text(text: str) -> str:
    """Readable normal form: NFKC (ligatures), straight quotes, no line-break hyphens, one-space, lowercase."""
    text = unicodedata.normalize("NFKC", text).translate(_QUOTE_MAP)
    text = _LINEBREAK_HYPHEN.sub("", text)
    return re.sub(r"\s+", " ", text).strip().casefold()


def _squash(text: str) -> str:
    """Comparison form: normalized, with all spaces and hyphens removed (hyphenation is ambiguous in PDFs)."""
    return re.sub(r"[\s\-]+", "", normalize_text(text))


def verify_quote(quote: str, pages: list[str], claimed_page: int | None = None) -> int | None:
    """Return the 1-based page where the quote occurs (claimed page first), else None."""
    if len(normalize_text(quote)) < MIN_QUOTE_CHARS:
        return None
    needle = _squash(quote)
    order = list(range(1, len(pages) + 1))
    if claimed_page is not None and 1 <= claimed_page <= len(pages):
        order.remove(claimed_page)
        order.insert(0, claimed_page)
    for n in order:
        if needle in _squash(pages[n - 1]):
            return n
    return None
