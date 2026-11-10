CREATE TABLE dashboards (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL UNIQUE CHECK (kind IN ('research','thesis')),
    name TEXT NOT NULL
);
INSERT INTO dashboards (kind, name) VALUES ('research', 'Research'), ('thesis', 'Thesis');
CREATE TABLE dashboard_widgets (
    id INTEGER PRIMARY KEY,
    dashboard_id INTEGER NOT NULL REFERENCES dashboards(id) ON DELETE CASCADE,
    key TEXT NOT NULL,
    position INTEGER NOT NULL,
    visible INTEGER NOT NULL DEFAULT 1 CHECK (visible IN (0, 1)),
    display TEXT NOT NULL CHECK (display IN ('gauge','digital')),
    label TEXT,
    target REAL,
    scale_min REAL,
    scale_max REAL,
    unit TEXT,
    config TEXT NOT NULL DEFAULT '{}',
    manual_value REAL,
    manual_note TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE (dashboard_id, key)
);
CREATE INDEX idx_dashboard_widgets_position ON dashboard_widgets (dashboard_id, position);
