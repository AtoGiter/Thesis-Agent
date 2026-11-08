"""Which language, which paper and which field a question means. Rule-based only: no model calls."""
from __future__ import annotations

import re
import sqlite3
from pathlib import PurePath
from typing import Literal

from thesis_agent.fields import FieldSpec

_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def normalise(text: str) -> str:
    """Lower case, German umlauts spelled out (ä -> ae, ß -> ss), hyphens and underscores as spaces."""
    t = text.lower().translate(_UMLAUTS)
    return " ".join(re.sub(r"[-_]", " ", t).split())


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", normalise(text))


# ---- language ------------------------------------------------------------------------------------

_DE_WORDS = set(normalise(
    "der die das und ist nicht welche welcher welches welchen welchem was wie wer wo warum ein eine einen einem "
    "einer mit von zu zum zur für über auf dem den des im wird werden wurde hat haben sind ich du sie gibt neu "
    "neues nutzt nutzen verwendet verwenden benutzt dieses diese diesem dieser fasse zusammen zusammenfassung "
    "hast gelesen bitte nummer auch oder aber kannst kann nenne zeige noch schon hilfe gelesen erste zweite "
    "dritte morgen wetter ergebnisse löser welchen sagt steht").split())
_EN_WORDS = set(
    "the and is not which what how who where why a an with of to for about on does do did use uses used this "
    "that it are have has you read new please summarise summarize summary number can or but show tell me "
    "papers help first second third one two three tomorrow weather results solver say".split())


def detect_language(text: str) -> Literal["en", "de"]:
    """German when German stop words (and umlauts) outscore English ones; English otherwise and on a tie."""
    words = _words(text)
    de = sum(w in _DE_WORDS for w in words) + sum(c in "äöüßÄÖÜ" for c in text)
    en = sum(w in _EN_WORDS for w in words)
    return "de" if de > en else "en"


# ---- numbers -------------------------------------------------------------------------------------

_EN_UNITS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
_DE_UNITS = ["eins", "zwei", "drei", "vier", "fuenf", "sechs", "sieben", "acht", "neun"]
_NUMBER_WORDS: dict[str, int] = {w: i + 1 for i, w in enumerate(_EN_UNITS)}
_NUMBER_WORDS.update({w: i + 1 for i, w in enumerate(_DE_UNITS)})
_NUMBER_WORDS.update({
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
    "zehn": 10, "elf": 11, "zwoelf": 12, "dreizehn": 13, "vierzehn": 14, "fuenfzehn": 15, "sechzehn": 16,
    "siebzehn": 17, "achtzehn": 18, "neunzehn": 19, "zwanzig": 20, "dreissig": 30,
})
for _i, _w in enumerate(_EN_UNITS):
    _NUMBER_WORDS[f"twenty {_w}"] = 21 + _i
for _i, _w in enumerate(["ein"] + _DE_UNITS[1:]):
    _NUMBER_WORDS[f"{_w}undzwanzig"] = 21 + _i

_NUM = r"(?:\d{1,4}|" + "|".join(sorted((re.escape(w) for w in _NUMBER_WORDS), key=len, reverse=True)) + r")"
_KEYWORD = r"(?:papers?|nummer|number|nr|no|studie|study|artikel|article|dokument|document)"
_NUMBER_REF = re.compile(
    rf"(?:\b{_KEYWORD}\.?\s*#?\s*|#\s*)({_NUM})\b((?:\s*(?:,|and|und|or|oder|&)\s*{_NUM}\b)*)")


def _to_int(token: str) -> int:
    return int(token) if token.isdigit() else _NUMBER_WORDS[token]


def paper_numbers(text: str) -> list[int]:
    """Paper numbers named in the text ("paper 5", "paper five", "Paper fünf", "Nummer 5", "papers 3 and 4")."""
    found: list[int] = []
    for m in _NUMBER_REF.finditer(normalise(text)):
        for token in [m.group(1)] + re.findall(_NUM, m.group(2) or ""):
            n = _to_int(token)
            if n not in found:
                found.append(n)
    return found


# ---- papers --------------------------------------------------------------------------------------

_STOP = set(normalise(
    "paper papers pdf final draft version with from using based study article journal proceedings preprint "
    "accepted manuscript which what does about have this that these those there their they your into used uses "
    "please tell show give summarise summarize summary limitations outlook read welche welcher welches welchen "
    "nutzt nutzen verwendet verwenden benutzt dieses diese diesem dieser fasse zusammen bitte gibt haben "
    "werden wurde über nicht noch auch oder aber zeige nenne").split())
_THIS = re.compile(
    r"\b(?:it|its|this one|that one|this paper|that paper|this study|diese[smnr]? (?:paper|studie|artikel)|"
    r"das paper|dem paper|davon|darin)\b")


def _title_tokens(filename: str) -> set[str]:
    """Distinctive words of a file name: 4+ letters, or a 3-letter acronym written in capitals (MPC)."""
    stem = PurePath(filename).stem
    tokens = set()
    for raw in re.findall(r"[A-Za-zÄÖÜäöüß]+", stem):
        word = normalise(raw)
        if (len(word) >= 4 or (len(word) == 3 and raw.isupper())) and word not in _STOP:
            tokens.add(word)
    return tokens


def _question_tokens(text: str) -> set[str]:
    return {w for w in _words(text) if len(w) >= 3 and not w.isdigit() and w not in _STOP}


def _overlap(question: set[str], title: set[str]) -> int:
    return sum(1 for t in title if t in question or t + "s" in question or (t.endswith("s") and t[:-1] in question))


def refers_to_last(text: str) -> bool:
    return bool(_THIS.search(normalise(text)))


def resolve_papers(conn: sqlite3.Connection, text: str, last_paper_ids: list[int]) -> list[sqlite3.Row]:
    """Papers the text means, in this order of precedence: paper numbers (only ids that exist); "this paper"
    / "it" / "dieses Paper" (the last papers); distinctive title words of the file names (every paper with
    the highest overlap, so several rows mean the reference is ambiguous). Nothing named: []."""
    numbers = paper_numbers(text)
    if numbers:
        return _rows(conn, numbers)
    if last_paper_ids and refers_to_last(text):
        return _rows(conn, list(last_paper_ids))
    question = _question_tokens(text)
    if not question:
        return []
    scored = [(_overlap(question, _title_tokens(r["filename"])), r)
              for r in conn.execute("SELECT * FROM papers ORDER BY id")]
    best = max((s for s, _ in scored), default=0)
    return [r for s, r in scored if best and s == best]


def _rows(conn: sqlite3.Connection, ids: list[int]) -> list[sqlite3.Row]:
    out = []
    for i in ids:
        row = conn.execute("SELECT * FROM papers WHERE id = ?", (i,)).fetchone()
        if row is not None:
            out.append(row)
    return out


# ---- "the second one" -----------------------------------------------------------------------------

_ORDINALS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3,
             "erste": 1, "zweite": 2, "dritte": 3, "last": -1, "letzte": -1}
_ORDINAL = re.compile(r"\b(first|1st|second|2nd|third|3rd|last|(?:erst|zweit|dritt|letzt)e[nmrs]?)\b")
_PICK_NUMBER = re.compile(rf"^(?:(?:the|die|das|der)\s+)?(?:(?:number|nummer|nr|no|option)\.?\s*#?\s*)?({_NUM})"
                          r"(?:\s+(?:one|bitte|please))?$")


def pick_option(text: str, options: list[str]) -> int | None:
    """Index into `options` for "the first one", "number two", "das zweite", "2" or an option's exact name."""
    t = normalise(text).strip(" .!?")
    for i, name in enumerate(options):
        if t == normalise(name):
            return i
    m = _ORDINAL.search(t)
    if m and len(t.split()) <= 4:
        word = m.group(1)
        n = _ORDINALS.get(word) or _ORDINALS.get(re.sub(r"(e)[nmrs]$", r"\1", word))
        index = len(options) - 1 if n == -1 else (n or 0) - 1
        return index if 0 <= index < len(options) else None
    m = _PICK_NUMBER.match(t)
    if m:
        n = _to_int(m.group(1))
        return n - 1 if 1 <= n <= len(options) else None
    return None


# ---- fields --------------------------------------------------------------------------------------

_GENERIC_LABEL_WORDS = {"and", "main", "system", "process", "setting", "future", "work", "details", "of", "the"}
_SUFFIX = r"(?:s|es|n|en|e|er)?"


def _phrases(f: FieldSpec) -> list[str]:
    phrases = [f.label, f.name, *f.aliases]
    phrases += [w for w in _words(f.label) if len(w) >= 4 and w not in _GENERIC_LABEL_WORDS]
    return [p for p in dict.fromkeys(normalise(p) for p in phrases) if p]


def resolve_fields(text: str, fields: list[FieldSpec]) -> list[FieldSpec]:
    """Fields the text names by label, label word, name or alias (case-insensitive, whole words, umlauts
    normalised; a plural or inflected ending is allowed). A match lying inside a longer match of another field
    is dropped ("prediction horizon" is the horizon, not forecasting). Returned in file order."""
    t = normalise(text)
    spans: list[tuple[int, int, int]] = []  # (start, end, field index)
    for i, f in enumerate(fields):
        for phrase in _phrases(f):
            pattern = r"(?<![a-z0-9])" + r"[\s-]+".join(map(re.escape, phrase.split())) + _SUFFIX + r"(?![a-z0-9])"
            spans += [(m.start(), m.end(), i) for m in re.finditer(pattern, t)]
    kept = {i for s, e, i in spans
            if not any(j != i and s2 <= s and e <= e2 and (e2 - s2) > (e - s) for s2, e2, j in spans)}
    return [f for i, f in enumerate(fields) if i in kept]
