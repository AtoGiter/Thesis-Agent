# 0004: One background job at a time, and resume

Status: accepted

## Context

Extracting a paper takes minutes on a local model, and a Mac runs one model well at a time. Calls can time out, Ollama can be down and the server can be stopped mid-way.

## Decision

Jobs are rows in `jobs` and run one after the other on a single worker thread (`thesis_agent/jobs/runner.py`) with its own SQLite connection. Every parsed model reply is saved in `chunk_results` before it is merged. A run that ended `interrupted` is resumed by the next extraction with the same paper, model and prompt hash; at startup, leftover running jobs are marked interrupted.

## Consequences

- Progress survives a crash and no model work is paid for twice.
- Start the server only when no command-line extraction is running, so two processes never extract at once.
- A run that failed through a bug is never resumed, and `force` ignores saved chunks.
