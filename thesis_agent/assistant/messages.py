"""Every sentence the assistant says, in English and German (the same keys and placeholders in both)."""
from __future__ import annotations

MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "paper": "Paper {id} ({name})",
        "paper_short": "Paper {id}",
        "value": "{paper}, {label}: {value}",
        "value_short": "{label}: {value}",
        "source": "  Page {page}: “{quote}”",
        "not_stated": "Paper {id} does not state {label}.",
        "not_read": "Paper {id} has not been read yet. Say or type 'extract paper {id}' to read it.",
        "no_such_paper": "There is no paper {id}. Ask 'what have you read' to hear which papers I know.",
        "which_one": "Which one: {options}?",
        "which_paper": "Which paper do you mean? Say for example 'paper 3'.",
        "what_about": "What would you like to know about paper {id}? For example its solver, a summary or its limitations.",
        "summary_head": "{paper} in short:",
        "limitations_head": "{paper} names these limitations:",
        "limitations_label": "limitations",
        "limitation_field": "Limitation",
        "item": "- {value}",
        "uses_head_one": "1 paper mentions “{term}”:",
        "uses_head_many": "{n} papers mention “{term}”:",
        "uses_spoken": "{n} papers mention “{term}”: {names}.",
        "uses_spoken_one": "1 paper mentions “{term}”: {names}.",
        "uses_none": "No read paper mentions “{term}”.",
        "read_some": "I have read {done} of {total} papers: {names}.",
        "read_none": "I have not read any of the {total} papers yet. Say or type 'extract paper 1' to start.",
        "no_papers": "There are no papers yet. Choose a folder with PDFs and scan it first.",
        "and_more": "and {n} more",
        "or": "or",
        "and": "and",
        "approved_mark": " (approved by you)",
        "edited_mark": " (your edit; the model said {model})",
        "edited_mark_spoken": " (your edit)",
        "own_note_mark": " (your own note; not checked against the paper)",
        "own_note_mark_spoken": " (your own note)",
        "model_sources": "  The model's sources:",
        "more_papers": "(and {n} more papers)",
        "uses_what": "Which word should I look for? For example 'which papers use MILP?'",
        "help_spoken": ("I answer questions about the extracted results: a field of a paper, a summary, the "
                        "limitations, which papers use something, and what I have read. For example: which solver "
                        "does paper 1 use?"),
        "help": ("I answer questions about the extracted results: a field of a paper (for example "
                 "'which solver does paper 1 use?'), a summary ('summarise paper 1'), its limitations or outlook, "
                 "which papers use something (for example 'which papers use MILP?') and which papers I have read."),
        "unknown": ("I can answer questions about the extracted results, for example 'which solver does paper 1 "
                    "use?' or 'which papers use MILP?'. Say 'help' to hear more."),
        "more_on_screen": "More on screen.",
        # actions: the description is spoken as "Shall I {description}?"
        "extract_one": "extract paper {id} ({name})",
        "extract_many": "extract {n} papers ({names})",
        "cancel_job": "cancel the running job",
        "no_unread": "Every paper has been read already.",
        "no_job": "There is no running job to cancel.",
        "which_paper_extract": "Which paper should I extract? Say for example 'extract paper 3'.",
        "choose_model": "Choose a model first in the Model box on the Papers page, then ask again.",
        "started_one": "Started: reading paper {id}. Watch the progress bar.",
        "started_many": "Started: reading {n} papers. Watch the progress bar.",
        "not_started": "The job could not be started: {reason}",
        "job_cancelled": "Cancelled the job.",
        "job_cancelling": "Cancelling: the job stops after the current step.",
        "job_finished": "That job has already finished.",
        # thinking layer ("think with me"): a model brainstorms over the stored results
        "thinking_start": "Let me think about that.",
        "thinking_busy": "Still thinking about the last question.",
        "thinking_stopped": "Stopped thinking.",
        "thinking_label": "Brainstorm, not verified",
        "thinking_off": "Thinking is switched off: set thinking_enabled to true in config/pipeline.yaml.",
        "thinking_down": "The thinking model is not running: start Ollama.",
        "thinking_failed": "The thinking model could not answer: {reason}",
        "thinking_no_model": "Choose a model in the Model box on the Papers page, then ask again, so I can think about it.",
        "thinking_refused": "Sending these papers to the thinking model is not allowed: {reason}",
        "thinking_none_read": "No paper has been read yet, so there is nothing to think about.",
        "thinking_truncated": "(Only part of the material fit: {n} values were left out, from {papers}.)",
        "thinking_finishing": "Still finishing the cancelled question; try again in a moment.",
        "thinking_nothing": "Nothing is being thought about right now.",
        "thinking_remote": ("Thinking with a paid or remote model is not available yet: its cost is not metered. "
                            "Use the local model."),
        "thinking_not_in_material": "not in the material",
        # panel switches: mode "rules" (no thinking layer) and "read quotes aloud" (spoken form only)
        "thinking_mode_off": "Thinking mode is off.",
        "quote_spoken": "Quote, page {page}: {quote}",
        "quote_spoken_model": "The model's source, page {page}: {quote}",
    },
    "de": {
        "paper": "Paper {id} ({name})",
        "paper_short": "Paper {id}",
        "value": "{paper}, {label}: {value}",
        "value_short": "{label}: {value}",
        "source": "  Seite {page}: „{quote}“",
        "not_stated": "Paper {id} macht keine Angabe zu {label}.",
        "not_read": ("Paper {id} wurde noch nicht gelesen. Sagen oder tippen Sie „extrahiere Paper {id}“, "
                     "um es zu lesen."),
        "no_such_paper": ("Es gibt kein Paper {id}. Fragen Sie „was hast du gelesen“, um die bekannten Paper "
                          "zu hören."),
        "which_one": "Welches meinen Sie: {options}?",
        "which_paper": "Welches Paper meinen Sie? Sagen Sie zum Beispiel „Paper 3“.",
        "what_about": ("Was möchten Sie über Paper {id} wissen? Zum Beispiel den Solver, eine Zusammenfassung "
                       "oder die Einschränkungen."),
        "summary_head": "{paper} in Kürze:",
        "limitations_head": "{paper} nennt diese Einschränkungen:",
        "limitations_label": "Einschränkungen",
        "limitation_field": "Einschränkung",
        "item": "- {value}",
        "uses_head_one": "1 Paper erwähnt „{term}“:",
        "uses_head_many": "{n} Paper erwähnen „{term}“:",
        "uses_spoken": "{n} Paper erwähnen „{term}“: {names}.",
        "uses_spoken_one": "1 Paper erwähnt „{term}“: {names}.",
        "uses_none": "Kein gelesenes Paper erwähnt „{term}“.",
        "read_some": "Ich habe {done} von {total} Papern gelesen: {names}.",
        "read_none": ("Ich habe noch keines der {total} Paper gelesen. Sagen oder tippen Sie „extrahiere Paper 1“, "
                      "um zu beginnen."),
        "no_papers": "Es gibt noch keine Paper. Wählen Sie zuerst einen Ordner mit PDFs und lesen Sie ihn ein.",
        "and_more": "und {n} weitere",
        "or": "oder",
        "and": "und",
        "approved_mark": " (von Ihnen bestätigt)",
        "edited_mark": " (Ihre Änderung; das Modell sagte {model})",
        "edited_mark_spoken": " (Ihre Änderung)",
        "own_note_mark": " (Ihre eigene Notiz; nicht am Paper geprüft)",
        "own_note_mark_spoken": " (Ihre eigene Notiz)",
        "model_sources": "  Quellen des Modells:",
        "more_papers": "(und {n} weitere Paper)",
        "uses_what": "Nach welchem Wort soll ich suchen? Zum Beispiel „Welche Paper verwenden MILP?“",
        "help_spoken": ("Ich beantworte Fragen zu den extrahierten Ergebnissen: ein Feld eines Papers, eine "
                        "Zusammenfassung, die Einschränkungen, welche Paper etwas verwenden und was ich gelesen "
                        "habe. Zum Beispiel: Welchen Solver nutzt Paper 1?"),
        "help": ("Ich beantworte Fragen zu den extrahierten Ergebnissen: ein Feld eines Papers (zum Beispiel "
                 "„Welchen Solver nutzt Paper 1?“ oder auf Englisch 'which solver does paper 1 use?'), eine "
                 "Zusammenfassung („Fasse Paper 1 zusammen“), Einschränkungen oder Ausblick, welche Paper etwas "
                 "verwenden (zum Beispiel „Welche Paper verwenden MILP?“, 'which papers use MILP?') und welche "
                 "Paper ich gelesen habe."),
        "unknown": ("Ich kann Fragen zu den extrahierten Ergebnissen beantworten, zum Beispiel „Welchen Solver "
                    "nutzt Paper 1?“ oder „Welche Paper verwenden MILP?“. Sagen Sie „Hilfe“ für mehr."),
        "more_on_screen": "Mehr auf dem Bildschirm.",
        "extract_one": "Paper {id} ({name}) extrahieren",
        "extract_many": "{n} Paper ({names}) extrahieren",
        "cancel_job": "den laufenden Auftrag abbrechen",
        "no_unread": "Alle Paper wurden bereits gelesen.",
        "no_job": "Es läuft kein Auftrag, den ich abbrechen könnte.",
        "which_paper_extract": "Welches Paper soll ich extrahieren? Sagen Sie zum Beispiel „extrahiere Paper 3“.",
        "choose_model": ("Wählen Sie zuerst ein Modell im Feld „Model“ auf der Seite Papers und fragen Sie dann "
                         "erneut."),
        "started_one": "Gestartet: Ich lese Paper {id}. Den Fortschritt sehen Sie im Fortschrittsbalken.",
        "started_many": "Gestartet: Ich lese {n} Paper. Den Fortschritt sehen Sie im Fortschrittsbalken.",
        "not_started": "Der Auftrag konnte nicht gestartet werden: {reason}",
        "job_cancelled": "Der Auftrag ist abgebrochen.",
        "job_cancelling": "Wird abgebrochen: Der Auftrag stoppt nach dem aktuellen Schritt.",
        "job_finished": "Dieser Auftrag ist bereits beendet.",
        "thinking_start": "Ich denke darüber nach.",
        "thinking_busy": "Ich denke noch über die letzte Frage nach.",
        "thinking_stopped": "Ich habe das Nachdenken abgebrochen.",
        "thinking_label": "Brainstorm, nicht geprüft",
        "thinking_off": ("Das Nachdenken ist ausgeschaltet: Setzen Sie thinking_enabled in config/pipeline.yaml "
                         "auf true."),
        "thinking_down": "Das Denkmodell läuft nicht: Starten Sie Ollama.",
        "thinking_failed": "Das Denkmodell konnte nicht antworten: {reason}",
        "thinking_no_model": ("Wählen Sie ein Modell im Feld „Model“ auf der Seite Papers und fragen Sie dann "
                              "erneut, damit ich darüber nachdenken kann."),
        "thinking_refused": "Diese Paper dürfen nicht an das Denkmodell gesendet werden: {reason}",
        "thinking_none_read": "Es wurde noch kein Paper gelesen, also gibt es nichts zum Nachdenken.",
        "thinking_truncated": "(Nur ein Teil des Materials passte: {n} Werte wurden weggelassen, aus {papers}.)",
        "thinking_finishing": "Die abgebrochene Frage läuft noch zu Ende; bitte gleich noch einmal versuchen.",
        "thinking_nothing": "Gerade denke ich über nichts nach.",
        "thinking_remote": ("Nachdenken mit einem bezahlten oder entfernten Modell ist noch nicht möglich: seine "
                            "Kosten werden nicht gemessen. Nutzen Sie das lokale Modell."),
        "thinking_not_in_material": "nicht im Material",
        "thinking_mode_off": "Der Denkmodus ist aus.",
        "quote_spoken": "Zitat, Seite {page}: {quote}",
        "quote_spoken_model": "Quelle des Modells, Seite {page}: {quote}",
    },
}


def msg(language: str, key: str, **values) -> str:
    table = MESSAGES.get(language, MESSAGES["en"])
    return table[key].format(**values)


def join_names(language: str, names: list[str], word: str = "and") -> str:
    """'a', 'a and b', 'a, b and c' (or 'oder' / 'or' with word="or")."""
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + f" {msg(language, word)} " + names[-1]
