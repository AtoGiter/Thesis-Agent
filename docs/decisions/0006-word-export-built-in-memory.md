# 0006: The Word export is built in memory

Status: accepted

## Context

The results go into the thesis draft as a Word file. The export must show exactly what the page shows, including the owner's edits and notes, and should leave nothing behind on disk.

## Decision

`thesis_agent/stages/export_docx.py` builds the file with python-docx from `build_extraction_view`, the same data as the results page, and `POST /api/v1/exports/docx` returns the bytes without writing a file. Every string passes through `clean()` to drop characters XML cannot hold.

## Consequences

- Edits, own notes and notes need no export-specific code.
- Changing the layout means editing one file.
- Nothing to clean up on disk; a failed export leaves no half-written file.
