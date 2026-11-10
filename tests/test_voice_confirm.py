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
    assert parse_confirmation("yes but no") == "no"  # negator wins (safe direction)
    assert parse_confirmation("well I think that yes it is fine") == "unclear"


def test_shorten_cuts_at_sentence_end_and_keeps_short_text():
    assert shorten("Short.") == "Short."
    assert shorten("First one. Second one is longer.", max_chars=20) == "First one."


def test_shorten_without_sentence_end_adds_ellipsis():
    out = shorten("alpha beta gamma delta", max_chars=12)
    assert out == "alpha beta…"


@pytest.mark.parametrize("text", [
    "don't do it", "do not do it", "mach das nicht", "ok but not now", "ja nicht",
    "wait", "later", "ja später", "nie", "niemals", "warte", "ja keine", "ok kein", "never",
    "doesn't", "won't", "can't", "ok never", "yes later", "don’t do it",
])
def test_negated_phrases_are_no(text):
    assert parse_confirmation(text) == "no"


@pytest.mark.parametrize("text", ["ja bitte", "ok", "yes please"])
def test_plain_yes_still_yes(text):
    assert parse_confirmation(text) == "yes"


def test_shorten_with_more_phrase_keeps_whole_sentences_and_stays_within_limit():
    text = "One two three. Four five six. Seven eight nine ten eleven."
    out = shorten(text, max_chars=45, more="More on screen.")
    assert out == "One two three. Four five six. More on screen." and len(out) <= 45
    cut = shorten("alpha " * 40, max_chars=40, more="More on screen.")
    assert cut.endswith(" More on screen.") and len(cut) <= 40
    assert shorten("Short.", max_chars=40, more="More on screen.") == "Short."
