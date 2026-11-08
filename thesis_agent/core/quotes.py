"""Verify that a quoted passage really occurs in a paper's text. Done by code, never by the model."""
import re
import unicodedata

MIN_QUOTE_CHARS = 20

_QUOTE_MAP = str.maketrans({"“": '"', "”": '"', "„": '"', "‟": '"', "‘": "'", "’": "'", "‚": "'", "‛": "'",
                            "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-",
                            "\u2015": "-", "\u2212": "-"})
# soft hyphen, zero-width space/joiners, byte-order mark: invisible in print, present in PDF text
_INVISIBLE = dict.fromkeys(map(ord, "\u00ad\u200b\u200c\u200d\ufeff"), None)
# a hyphen between two letters is ambiguous in PDFs ("model-predictive" vs a split word); a hyphen next
# to a digit or space is a sign or a range and must be kept
_LETTER_HYPHEN_LETTER = re.compile(r"(?<=[^\W\d_])-(?=[^\W\d_])")
_LINEBREAK_HYPHEN = re.compile(r"(?<=\w)-[ \t]*\n[ \t]*(?=\w)")


def normalize_text(text: str) -> str:
    """Readable normal form: NFKC (ligatures), straight quotes, no line-break hyphens, one-space, lowercase."""
    text = unicodedata.normalize("NFKC", text).translate(_QUOTE_MAP).translate(_INVISIBLE)
    text = _LINEBREAK_HYPHEN.sub("", text)
    return re.sub(r"\s+", " ", text).strip().casefold()


def _squash(text: str) -> str:
    """Comparison form: normalized, letter-hyphen-letter hyphens and all spaces removed.
    Signs and ranges next to digits ("-15", "10-20") are kept, so they cannot be dropped or merged."""
    return re.sub(r"\s+", "", _LETTER_HYPHEN_LETTER.sub("", normalize_text(text)))


_TABLE_BLOCK = re.compile(r"\[\[TABLE \d+\]\](.*?)\[\[/TABLE\]\]", re.DOTALL)
_CELL_SPLIT = re.compile(r"(?<!\\)\|")


def _row_cells(line: str) -> list[str]:
    return [_squash(c.replace("\\|", "|")) for c in _CELL_SPLIT.split(line)]


def _table_row_on_page(quote: str, page: str) -> bool:
    cells = [c for c in _row_cells(quote) if c]
    if not cells:
        return False
    for block in _TABLE_BLOCK.findall(page):
        for line in block.splitlines():
            have = [c for c in _row_cells(line) if c]
            i = 0
            for c in cells:
                while i < len(have) and have[i] != c:
                    i += 1
                if i == len(have):
                    break
                i += 1
            else:
                return True
    return False


def verify_quote(quote: str, pages: list[str], claimed_page: int | None = None) -> int | None:
    """Return the 1-based page where the quote occurs (claimed page first), else None."""
    if len(normalize_text(quote)) < MIN_QUOTE_CHARS:
        return None
    needle = _squash(quote)
    is_row = "|" in quote
    order = list(range(1, len(pages) + 1))
    if claimed_page is not None and 1 <= claimed_page <= len(pages):
        order.remove(claimed_page)
        order.insert(0, claimed_page)
    for n in order:
        if needle in _squash(pages[n - 1]):  # the strict plain-text match decides for every quote
            return n
        if is_row and _table_row_on_page(quote, pages[n - 1]):  # a "|" quote may also be cells of one table row
            return n
    return None
