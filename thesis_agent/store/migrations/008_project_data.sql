CREATE TABLE project_data (
    key TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('date','number','text')),
    value TEXT,
    builtin INTEGER NOT NULL DEFAULT 0 CHECK (builtin IN (0, 1)),
    position INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
INSERT INTO project_data (key, label, type, value, builtin, position, updated_at) VALUES
    ('title', 'Thesis title', 'text', NULL, 1, 1, ''),
    ('start', 'Start date', 'date', NULL, 1, 2, ''),
    ('end', 'End date (deadline)', 'date', NULL, 1, 3, ''),
    ('target_papers', 'Target papers', 'number', NULL, 1, 4, ''),
    ('chapters_planned', 'Chapters planned', 'number', NULL, 1, 5, ''),
    ('word_target', 'Word target', 'number', NULL, 1, 6, ''),
    ('supervisor', 'Supervisor', 'text', NULL, 1, 7, ''),
    ('meetings_planned', 'Supervisor meetings planned', 'number', NULL, 1, 8, ''),
    ('format_notes', 'Submission format notes', 'text', NULL, 1, 9, '');
