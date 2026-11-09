// Every word of the panel symbols, in English and German, in one place. Edit here; the tooltips, the legend
// and the icon sheet all read this table. Keys match the names in icons.js.
export const WORDS = {
  microphone: { en: "Microphone", de: "Mikrofon" },
  keyboard: { en: "Keyboard", de: "Tastatur" },
  speaker: { en: "Speaker", de: "Lautsprecher" },
  quote: { en: "Quotes", de: "Zitate" },
  globe: { en: "Language", de: "Sprache" },
  brain: { en: "Thinking", de: "Denken" },
  rules: { en: "Rules", de: "Regeln" },
  "shield-check": { en: "Confirm first", de: "Erst bestätigen" },
  source: { en: "Sources", de: "Quellen" },
  calendar: { en: "Planner", de: "Planer" },
  ear: { en: "Wake word", de: "Weckwort" },
  agenda: { en: "Agenda", de: "Aufgaben" },
  cross: { en: "Error", de: "Fehler" },
  check: { en: "Done", de: "Erledigt" },
  dots: { en: "Working", de: "Arbeitet" },
  waveform: { en: "Listening", de: "Hört zu" },
  gauge: { en: "Gauge", de: "Anzeige" },
  papers: { en: "Papers", de: "Paper" },
  solver: { en: "Solver", de: "Löser" },
  book: { en: "Read a book", de: "Buch lesen" },
  search: { en: "Search a topic", de: "Thema suchen" },
  layers: { en: "Layers", de: "Schichten" },
  sliders: { en: "Mode", de: "Modus" },
  auto: { en: "Automatic", de: "Automatisch" },
  "letter-a": { en: "English letter", de: "Buchstabe für Englisch" },
  "letter-ae": { en: "German letter", de: "Buchstabe für Deutsch" },
  help: { en: "Legend", de: "Legende" },
  theme: { en: "Light or dark", de: "Hell oder dunkel" },
  close: { en: "Close", de: "Schließen" },
  fields: { en: "Fields", de: "Felder" },
  stop: { en: "Stop", de: "Stopp" },
  skip: { en: "Skipped", de: "Übersprungen" },
  edit: { en: "Edited by you", de: "Von Ihnen bearbeitet" },
  info: { en: "Note", de: "Hinweis" },
  page: { en: "Page", de: "Seite" },
  "speaker-off": { en: "Not read aloud", de: "Nicht vorgelesen" },
  "ear-off": { en: "Nothing heard", de: "Nichts gehört" },
  expand: { en: "Open full page", de: "Ganze Seite öffnen" },
  home: { en: "Home", de: "Startseite" },
};

// Words of the answer, thinking, confirm and job symbols (the panel shows the symbol, the tooltip the word).
export const CARD_WORDS = {
  yes: { en: "Yes", de: "Ja" },
  no: { en: "No", de: "Nein" },
  cancel: { en: "Cancel", de: "Abbrechen" },
  thinking: { en: "Thinking", de: "Denkt nach" },
  stopped: { en: "Stopped", de: "Gestoppt" },
  notRead: { en: "Not read aloud: voice was busy", de: "Nicht vorgelesen: die Stimme war belegt" },
  material: { en: "Material the brainstorm used", de: "Material des Brainstormings" },
  sources: { en: "Sources", de: "Quellen" },
  modelSources: { en: "The model's sources", de: "Quellen des Modells" },
  editNote: { en: "You edited this value. These quotes do not back your edit; they back the model's answer.",
    de: "Sie haben diesen Wert bearbeitet. Diese Zitate belegen das Modell, nicht Ihre Änderung." },
  page: { en: "Page", de: "Seite" },
  heard: { en: "I heard", de: "Ich habe gehört" },
  notHeard: { en: "I did not hear anything. Please try again.", de: "Ich habe nichts gehört. Bitte noch einmal." },
  error: { en: "Error", de: "Fehler" },
  waiting: { en: "Waiting to start", de: "Wartet auf den Start" },
  job: { en: "Job", de: "Auftrag" },
  cancelling: { en: "Cancelling", de: "Wird abgebrochen" },
  cancelled: { en: "Cancelled", de: "Abgebrochen" },
  extracted: { en: "Extracted", de: "Extrahiert" },
  failed: { en: "Failed", de: "Fehlgeschlagen" },
};

// Words for knob positions, states and other labels that are not a drawing of their own.
export const POSITION_WORDS = {
  "lang-en": { en: "English", de: "Englisch" },
  "lang-de": { en: "German", de: "Deutsch" },
  "lang-auto": { en: "Automatic language", de: "Sprache automatisch" },
  "mode-rules": { en: "Rules only", de: "Nur Regeln" },
  "mode-think": { en: "Thinking mode", de: "Denkmodus" },
  "mode-plan": { en: "Planner (coming soon)", de: "Planer (bald verfügbar)" },
  "state-ready": { en: "Ready", de: "Bereit" },
  "state-listening": { en: "Listening now", de: "Hört gerade zu" },
  "state-thinking": { en: "Thinking now", de: "Denkt gerade nach" },
  "state-speaking": { en: "Speaking", de: "Spricht" },
  "coming-soon": { en: "Coming soon", de: "Bald verfügbar" },
};

// Words of the home page controls (tooltips and accessible names; the panel itself shows symbols only).
export const CONTROL_WORDS = {
  voice: { en: "Voice", de: "Stimme" },
  assistant: { en: "Assistant", de: "Assistent" },
  brain: { en: "Brain", de: "Gehirn" },
  language: { en: "Language", de: "Sprache" },
  mode: { en: "Mode", de: "Modus" },
  read_aloud: { en: "Read answers aloud", de: "Antworten vorlesen" },
  read_quotes: { en: "Read quotes aloud", de: "Zitate vorlesen" },
  wake_word: { en: "Wake word (coming soon)", de: "Weckwort (bald verfügbar)" },
  confirm_actions: { en: "Confirm before actions: locked on", de: "Vor Aktionen bestätigen: fest eingeschaltet" },
  show_sources: { en: "Show sources", de: "Quellen zeigen" },
  planner: { en: "Planner (coming soon)", de: "Planer (bald verfügbar)" },
  keyboard: { en: "Type a question", de: "Frage tippen" },
  agenda: { en: "Agenda (coming soon)", de: "Aufgaben (bald verfügbar)" },
  dashboard: { en: "Dashboard", de: "Übersicht" },
  research: { en: "Research", de: "Forschung" },
  thesis: { en: "Thesis", de: "Abschlussarbeit" },
  researchDash: { en: "Research dashboard", de: "Übersicht Forschung" },
  thesisDash: { en: "Thesis dashboard", de: "Übersicht Abschlussarbeit" },
  openFull: { en: "Open the full dashboard page", de: "Ganze Übersicht öffnen" },
  home: { en: "Home page", de: "Startseite" },
  papers: { en: "Papers page", de: "Seite Paper" },
  fields: { en: "Fields page", de: "Seite Felder" },
  jobs: { en: "Jobs page", de: "Seite Aufträge" },
  theme: { en: "Light or dark", de: "Hell oder dunkel" },
  "state-confirm": { en: "Waiting for your yes or no", de: "Wartet auf Ja oder Nein" },
  "state-error": { en: "Something went wrong", de: "Etwas ist schiefgegangen" },
};

// Words INSIDE the dashboard widgets (spec section 11: the one place on the panel where words are visible).
export const DASH_WORDS = {
  gauges: { en: "Gauges", de: "Anzeigen" },
  readouts: { en: "Readouts", de: "Werte" },
  of: { en: "of", de: "von" },
  target: { en: "target", de: "Ziel" },
  avg: { en: "avg", de: "Ø" },
  average: { en: "average", de: "Durchschnitt" },
  noValue: { en: "no value yet", de: "noch kein Wert" },
  empty: { en: "No widgets are shown on this dashboard.", de: "Auf dieser Übersicht ist nichts eingeblendet." },
  loadFailed: { en: "Could not load the dashboard", de: "Die Übersicht konnte nicht geladen werden" },
  refreshFailed: { en: "Could not refresh", de: "Aktualisierung fehlgeschlagen" },
};

// `value.missing` codes from the API: the input the owner must give first.
export const MISSING_WORDS = {
  no_plan: { en: "Set up the plan", de: "Plan einrichten" },
  no_dates: { en: "Set start and end date", de: "Start- und Enddatum eintragen" },
  no_target: { en: "Set the target papers", de: "Zielanzahl Paper eintragen" },
  no_value: { en: "Type a value", de: "Wert eintragen" },
  unknown: { en: "Unknown KPI", de: "Unbekannte Kennzahl" },
};
// A code this page does not know yet (a newer server): a plain word, never the raw code.
export const MISSING_FALLBACK = { en: "Input missing", de: "Eingabe fehlt" };

// Unit marks spelled out for screen readers.
export const UNIT_WORDS = {
  "%": { en: "percent", de: "Prozent" },
  "/wk": { en: "per week", de: "pro Woche" },
  "×": { en: "times", de: "mal" },
};

export const LEGEND_TITLE = { en: "Symbols", de: "Symbole" };

// "en" or "de" from the page language; anything else is English.
export function pageLang() {
  return (document.documentElement.lang || "en").toLowerCase().startsWith("de") ? "de" : "en";
}
