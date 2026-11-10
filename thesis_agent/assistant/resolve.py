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
    "dritte morgen wetter ergebnisse löser welchen sagt steht eins zwei drei vier fünf sechs sieben acht neun "
    "zehn alle allen ungelesenen ungelesene lies lesen extrahiere extrahieren auftrag abbrechen brich stoppe "
    "beende").split()) - {"was"}  # "was" is English too
# Words German shares with English ("solver", "results" in German speech, "Paper", "an") are not English
# evidence, so they are left out here and "Solver Paper fünf" reads as German.
_EN_WORDS = set(
    "the and is not which what how who where why a with of to for about on does do did use uses used this "
    "that it are have has you read new please summarise summarize summary number can or but show tell me "
    "help first second third one two three four five six seven eight nine ten tomorrow weather say extract "
    "cancel unread all every job".split())


def detect_language(text: str) -> Literal["en", "de"]:
    """German when German stop words (and umlauts) outscore English ones; English otherwise and on a tie."""
    words = _words(text)
    de = sum(w in _DE_WORDS for w in words) + sum(c in "äöüßÄÖÜ" for c in text)
    en = sum(w in _EN_WORDS for w in words)
    return "de" if de > en else "en"


def forced_language(setting: str | None) -> Literal["en", "de"] | None:
    """The panel's language knob: "en" or "de" force the language of every turn (typed and spoken), "auto" or
    anything else returns None, so the caller keeps detecting it. Confirmation words stay bilingual either way."""
    return setting if setting in ("en", "de") else None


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
_KEYWORD = r"(?:papers?|nummer|number|studie|study|artikel|article|dokument|document)"
# "no" and "nr" only with a dot or a digit after them, so "no one knows" is not paper 1.
_NUMBER_REF = re.compile(
    rf"(?:\b{_KEYWORD}\.?\s*#?\s*|\b(?:nr|no)(?:\.\s*|\s*#?\s*(?=\d))|#\s*)({_NUM})\b")
_UNIT = (r"(?:hours?|h|min|minutes?|seconds?|s|days?|years?|stunden?|minuten?|sekunden?|tagen?|tage|jahren?|"
         r"%|percent|prozent|kwh|mwh|gwh|kw|mw|eur|euro|euros|degrees?|grad|c)")
_CONTINUATION = re.compile(rf"\s*(?:,|and|und|or|oder|&)\s*({_NUM})\b(?!\s*{_UNIT}\b)")


def _to_int(token: str) -> int:
    return int(token) if token.isdigit() else _NUMBER_WORDS[token]


def _number_refs(text: str) -> dict[int, bool]:
    """{number: strong}. Strong: right after a paper keyword ("paper 5", "Nr. 5"). Weak: a continuation
    ("papers 3 and 4"), which counts only when that paper exists and is never followed by a unit ("24 hours")."""
    t = normalise(text)
    found: dict[int, bool] = {}
    for m in _NUMBER_REF.finditer(t):
        found[_to_int(m.group(1))] = True
        pos = m.end()
        while (c := _CONTINUATION.match(t, pos)) is not None:
            found.setdefault(_to_int(c.group(1)), False)
            pos = c.end()
    return found


def paper_numbers(text: str, strong_only: bool = False) -> list[int]:
    """Paper numbers named in the text ("paper 5", "paper five", "Paper fünf", "Nummer 5", "papers 3 and 4").
    `strong_only` leaves out continuation numbers (the caller reports only strong ones as missing papers)."""
    return [n for n, strong in _number_refs(text).items() if strong or not strong_only]


# ---- papers --------------------------------------------------------------------------------------

_STOP = set(normalise(
    "paper papers pdf final draft version with from using based study article journal proceedings preprint "
    "accepted manuscript which what does about have this that these those there their they your into used uses "
    "please tell show give summarise summarize summary limitations outlook read welche welcher welches welchen "
    "nutzt nutzen verwendet verwenden benutzt dieses diese diesem dieser fasse zusammen bitte gibt haben "
    "werden wurde über nicht noch auch oder aber zeige nenne "
    # domain words found in many titles: they name no particular paper
    "energy energie control regelung optimal optimisation optimization optimierung model models modell predictive "
    "heat waerme storage speicher system systems plant plants management building buildings power thermal "
    "demand operation operations approach method methods analysis case review integrated smart data process "
    "processes industrial industry efficiency efficient strategy strategies simulation").split())
_PAPER_NOUN = re.compile(r"\b(?:paper|papers|study|studie|article|artikel|publication)\b")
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
    return resolve_papers_how(conn, text, last_paper_ids)[0]


def resolve_papers_how(conn: sqlite3.Connection, text: str,
                       last_paper_ids: list[int]) -> tuple[list[sqlite3.Row], str]:
    """resolve_papers plus how they were found: "number", "last", "title" or "none". Only "title" with several
    rows is ambiguous. A single weak title word (one overlapping token, no "paper"/"Studie" in the text) does
    not beat the last papers: "the solver for the kiln" after talking about paper 2 stays with paper 2."""
    refs = _number_refs(text)
    if refs:
        rows = [r for r in _rows(conn, list(refs))]
        if rows or any(refs.values()):
            return rows, "number"
    if last_paper_ids and refers_to_last(text):
        return _rows(conn, list(last_paper_ids)), "last"
    question = _question_tokens(text)
    if not question:
        return [], "none"
    scored = [(_overlap(question, _title_tokens(r["filename"])), r)
              for r in conn.execute("SELECT * FROM papers ORDER BY id")]
    best = max((s for s, _ in scored), default=0)
    if not best:
        return [], "none"
    if best == 1 and last_paper_ids and not _PAPER_NOUN.search(normalise(text)):
        return _rows(conn, list(last_paper_ids)), "last"
    return [r for s, r in scored if s == best], "title"


def _rows(conn: sqlite3.Connection, ids: list[int]) -> list[sqlite3.Row]:
    out = []
    for i in ids:
        row = conn.execute("SELECT * FROM papers WHERE id = ?", (i,)).fetchone()
        if row is not None:
            out.append(row)
    return out


# ---- "the second one" -----------------------------------------------------------------------------

_ORDINALS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4,
             "fifth": 5, "5th": 5, "erste": 1, "zweite": 2, "dritte": 3, "vierte": 4, "fuenfte": 5,
             "last": -1, "letzte": -1}
_ORDINAL = re.compile(r"\b(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|last|"
                      r"(?:erst|zweit|dritt|viert|fuenft|letzt)e[nmrs]?)\b")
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


def looks_like_pick(text: str) -> bool:
    """True for a short "the fourth one" / "number 7" / "das fünfte", even when no such option exists."""
    t = normalise(text).strip(" .!?")
    return bool((_ORDINAL.search(t) and len(t.split()) <= 4) or _PICK_NUMBER.match(t))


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
    spans: list[tuple[int, int, int, bool]] = []  # (start, end, field index, matched without an ending)
    for i, f in enumerate(fields):
        for phrase in _phrases(f):
            pattern = (r"(?<![a-z0-9])" + r"[\s-]+".join(map(re.escape, phrase.split())) + f"(?P<suffix>{_SUFFIX})"
                       + r"(?![a-z0-9])")
            spans += [(m.start(), m.end(), i, not m.group("suffix")) for m in re.finditer(pattern, t)]

    def beaten(s, e, i, exact) -> bool:  # inside a longer match, or the same words matched exactly elsewhere
        return any(j != i and s2 <= s and e <= e2 and ((e2 - s2) > (e - s) or (ex2 and not exact))
                   for s2, e2, j, ex2 in spans)

    kept = {i for s, e, i, exact in spans if not beaten(s, e, i, exact)}
    return [f for i, f in enumerate(fields) if i in kept]
