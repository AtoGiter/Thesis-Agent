import pytest

from thesis_agent.voice.confirm import parse_confirmation, shorten


@pytest.mark.parametrize("text,expected", [
    ("Yes", "yes"), ("yeah!", "yes"), ("Okay.", "yes"), ("do it", "yes"),
    ("Ja, bitte", "yes"), ("Jawohl", "yes"), ("mach das", "yes"), ("bestätigt", "yes"),
    ("bestaetigt", "yes"), ("No", "no"), ("never mind", "no"), ("Nein danke", "no"),
    ("abbrechen", "no"), ("lass das", "no"), ("maybe", "unclear"), ("", "unclear"),
])
def test_yes_and_no_in_english_and_german(text, expected):
    assert parse_confirmation(text) == expected


def test_long_or_mixed_sentence_is_unclear():
    assert parse_confirmation("yes but no") == "unclear"
    assert parse_confirmation("well I think that yes it is fine") == "unclear"


def test_shorten_cuts_at_sentence_end_and_keeps_short_text():
    assert shorten("Short.") == "Short."
    assert shorten("First one. Second one is longer.", max_chars=20) == "First one."


def test_shorten_without_sentence_end_adds_ellipsis():
    out = shorten("alpha beta gamma delta", max_chars=12)
    assert out == "alpha beta…"
