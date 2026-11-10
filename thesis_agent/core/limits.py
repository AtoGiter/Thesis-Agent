"""Limits shared by the layers. One place for the spoken-reply length: the setting, the assistant and the voice
session all read it from here."""

DEFAULT_VOICE_MAX_SPOKEN_CHARS = 0  # 0: no limit, the whole answer is spoken
MIN_VOICE_MAX_SPOKEN_CHARS = 120  # smallest optional cap
MAX_VOICE_MAX_SPOKEN_CHARS = 5000  # largest optional cap
