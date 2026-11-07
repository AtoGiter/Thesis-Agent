CREATE TABLE runs (
    id INTEGER PRIMARY KEY,
    paper_id INTEGER NOT NULL REFERENCES papers(id),
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_hash TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('running','done','failed','interrupted','skipped_long','skipped_scanned')),
    error TEXT,
    sector TEXT,
    stats_json TEXT,
    field_order TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX idx_runs_paper_status ON runs (paper_id, status, id);
CREATE TABLE claims (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    field TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'author-stated',
    value TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    verified INTEGER NOT NULL DEFAULT 0,
    supporting_note TEXT
);
CREATE INDEX idx_claims_run ON claims (run_id);
CREATE TABLE evidence (
    id INTEGER PRIMARY KEY,
    claim_id INTEGER NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
    quote TEXT NOT NULL,
    page INTEGER NOT NULL,
    position INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX idx_evidence_claim ON evidence (claim_id);
CREATE TABLE chunk_results (
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    raw_json TEXT NOT NULL,
    chunk_sha TEXT NOT NULL,
    PRIMARY KEY (run_id, chunk_index)
);
CREATE TABLE reviews (
    id INTEGER PRIMARY KEY,
    claim_id INTEGER NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
    action TEXT NOT NULL CHECK (action IN ('approve','edit','note')),
    edited_value TEXT,
    note TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_reviews_claim ON reviews (claim_id)
