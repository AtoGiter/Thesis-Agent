# 0002: Fields are data, not code

Status: accepted

## Context

The thesis needs different questions over time (a new metric, a reworded question). Hard-coded fields would mean a code change and a release for every wording change.

## Decision

The fields live in `config/fields.yaml`, loaded and validated by `thesis_agent/fields.py` and editable on the Fields page. The prompt template `config/prompts/system.md` has placeholders for them. The prompt version is a hash of the template and every enabled field's name and question.

## Consequences

- Adding or rewording a field is a file edit; the prompt, API, page and Word export follow.
- Papers read with older questions show as "out of date" because their stored hash differs.
- A bad file is refused with a plain message that names the file (also checked by `python -m thesis_agent.check_config`).
- Saving from the page rewrites the file, so hand-written comments in it are lost.
