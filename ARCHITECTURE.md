# Architecture

The code is split into layers. A layer may import only from layers below it.

```
api        thesis_agent/api        HTTP routes and the static page
  |
jobs       thesis_agent/jobs       background work (planned)
  |
stages     thesis_agent/stages     ingest, parse, chunking, prompts, extract
  |
providers  thesis_agent/providers  model backends (base, ollama)      store  thesis_agent/store  SQLite access
  \                                 /
core       thesis_agent/core       schema, quotes, guard, budget, policy
```

## Dependency rule

`api -> jobs -> stages -> providers/store -> core`

`core` imports nothing from the other layers; `tests/test_layout.py` enforces this.
`config.py`, `folder_picker.py` and `extract_cli.py` sit at the package top level.

## Recipes

- Change the database: add a numbered file in `store/migrations/` (`NNN_name.sql`, or `NNN_name.py` exposing `run(conn)`). Never edit an applied one. Each runs once in its own transaction and is recorded in `schema_version`; `connect()` applies pending ones.
- Add or reword a field: edit `config/fields.yaml` (loaded by `thesis_agent/fields.py`).
- Tables: `stages/parse.py` renders every table PyMuPDF finds as a `[[TABLE n]]` Markdown block appended to the page text (bump `PARSER_VERSION` when parsed text changes); `core/quotes.py` verifies a quote containing `|` as one table row.
- Change the prompt: edit `config/prompts/system.md` or `config/fields.yaml`; the version updates by itself.
