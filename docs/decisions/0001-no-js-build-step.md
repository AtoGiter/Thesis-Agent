# 0001: No JavaScript build step

Status: accepted

## Context

The web page is a single static HTML file served by the Python app. The project is a one-person thesis tool run on a Mac.

## Decision

No bundler, transpiler or npm toolchain. Front-end code is plain HTML, CSS and JavaScript under `thesis_agent/static`.

## Consequences

- Nothing to install or build besides Python; `scripts/check` is the only check needed.
- No front-end dependencies to keep updated.
- Front-end code must stay small and written without framework tooling.
