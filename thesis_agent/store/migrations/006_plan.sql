-- The thesis timeline plan (spec section 15): the single source of truth for schedule data.
-- Texts are stored in both languages (*_de / *_en). Rules live in store/plan.py.
CREATE TABLE plan_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE plan_phases (
    code TEXT PRIMARY KEY,
    name_de TEXT NOT NULL DEFAULT '',
    name_en TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL
);

CREATE TABLE plan_tasks (
    code TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('plan','read_paper','search_topic','note')),
    phase TEXT REFERENCES plan_phases(code),
    name_de TEXT NOT NULL DEFAULT '',
    name_en TEXT NOT NULL DEFAULT '',
    result_de TEXT NOT NULL DEFAULT '',
    result_en TEXT NOT NULL DEFAULT '',
    start TEXT,
    "end" TEXT,
    status TEXT NOT NULL CHECK (status IN ('todo','doing','done')),
    progress INTEGER NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
    notes TEXT NOT NULL DEFAULT '',
    paper_id INTEGER REFERENCES papers(id) ON DELETE SET NULL,
    position INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (kind <> 'plan' OR (phase IS NOT NULL AND start IS NOT NULL AND "end" IS NOT NULL)),
    CHECK (start IS NULL OR "end" IS NULL OR "end" >= start)
);

CREATE TABLE plan_milestones (
    code TEXT PRIMARY KEY,
    date TEXT NOT NULL,
    name_de TEXT NOT NULL DEFAULT '',
    name_en TEXT NOT NULL DEFAULT '',
    result_de TEXT NOT NULL DEFAULT '',
    result_en TEXT NOT NULL DEFAULT '',
    done INTEGER NOT NULL DEFAULT 0 CHECK (done IN (0, 1))
);

-- The undo log: the before-state of the rows each change touched, as JSON; the last 20 are kept.
CREATE TABLE plan_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    summary TEXT NOT NULL,
    before_json TEXT NOT NULL
);
