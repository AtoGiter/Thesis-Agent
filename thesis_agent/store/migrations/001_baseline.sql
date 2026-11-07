CREATE TABLE IF NOT EXISTS papers (
    id INTEGER PRIMARY KEY,
    sha256 TEXT UNIQUE NOT NULL,
    path TEXT NOT NULL,
    filename TEXT NOT NULL,
    pages INTEGER,
    text_chars INTEGER,
    language TEXT,
    is_scanned INTEGER NOT NULL DEFAULT 0,
    readable INTEGER NOT NULL DEFAULT 1,
    confidentiality TEXT NOT NULL DEFAULT 'unreviewed'
        CHECK (confidentiality IN ('unreviewed','confidential','unclassified')),
    parsed_at TEXT
);
CREATE TABLE IF NOT EXISTS extractions (
    paper_id INTEGER PRIMARY KEY REFERENCES papers(id),
    status TEXT NOT NULL CHECK (status IN ('done','skipped_long','skipped_scanned','failed')),
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    record_json TEXT,
    error TEXT
);
CREATE TABLE IF NOT EXISTS spend (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    eur REAL NOT NULL,
    note TEXT NOT NULL
);
