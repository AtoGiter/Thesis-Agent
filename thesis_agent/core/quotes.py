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
