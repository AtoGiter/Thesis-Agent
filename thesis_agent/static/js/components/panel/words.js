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
  dashboard: { en: "Dashboard (coming soon)", de: "Übersicht (bald verfügbar)" },
  papers: { en: "Papers page", de: "Seite Paper" },
  fields: { en: "Fields page", de: "Seite Felder" },
  jobs: { en: "Jobs page", de: "Seite Aufträge" },
  theme: { en: "Light or dark", de: "Hell oder dunkel" },
  "state-confirm": { en: "Waiting for your yes or no", de: "Wartet auf Ja oder Nein" },
  "state-error": { en: "Something went wrong", de: "Etwas ist schiefgegangen" },
};

export const LEGEND_TITLE = { en: "Symbols", de: "Symbole" };

// "en" or "de" from the page language; anything else is English.
export function pageLang() {
  return (document.documentElement.lang || "en").toLowerCase().startsWith("de") ? "de" : "en";
}
