"""The fields the agent extracts, read from and written to config/fields.yaml."""
import json
import os
import re
import tempfile
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr, ValidationError

from thesis_agent.core.errors import ConfigError  # noqa: F401  (re-exported: fields.ConfigError still works)

ALLOWED = ("name", "label", "group", "question", "hint", "enabled", "aliases")
NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
MAX_FIELDS = 60
LIMITS = {"label": 80, "group": 40, "question": 1000, "hint": 400}
MAX_ALIASES = 30
ALIAS_LIMIT = 80
HEADER = (
    "# Edited from the Fields page or by hand. Saving from the page rewrites this file, "
    "so hand-written comments are lost.\n"
)


class FieldSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    label: str
    group: str
    question: str
    hint: str = ""
    enabled: StrictBool = True  # only true/false; a quoted "no" is refused, never silently read as False
    # Words the assistant understands for this field (English and German). Not part of the prompt or its
    # version hash (stages/prompts.py uses only name and question), so editing them never marks papers out of date.
    aliases: list[StrictStr] = []


def _one(item: object, index: int, shown: str) -> FieldSpec:
    if not isinstance(item, dict):
        raise ConfigError(f"{shown}: entry {index} is not a field. Each entry needs name, label, group and question.")
    name = item.get("name", f"#{index}")
    unknown = [k for k in item if k not in ALLOWED]
    if unknown:
        raise ConfigError(
            f'{shown}: field "{name}" has an unknown setting "{unknown[0]}". Allowed: {", ".join(ALLOWED)}.'
        )
    if "enabled" in item and not isinstance(item["enabled"], bool):
        raise ConfigError(f'{shown}: field "{name}" has enabled: {json.dumps(item["enabled"], ensure_ascii=False)}. '
                          "Use true or false without quotes.")
    try:
        spec = FieldSpec(**item)
    except ValidationError as e:
        err = e.errors()[0]
        key = ".".join(str(p) for p in err["loc"]) or "value"
        raise ConfigError(f'{shown}: field "{name}" has a problem with "{key}": {err["msg"]}.') from None
    if not spec.name.strip():
        raise ConfigError(f"{shown}: entry {index} has an empty name.")
    if not NAME_PATTERN.match(spec.name):
        raise ConfigError(
            f'{shown}: field name "{spec.name}" is not allowed. Use lower-case letters, digits and underscores, '
            "starting with a letter, at most 40 characters."
        )
    if not spec.label.strip():
        raise ConfigError(f'{shown}: field "{spec.name}" has an empty label.')
    if not spec.question.strip():
        raise ConfigError(f'{shown}: field "{spec.name}" has an empty question.')
    for key, limit in LIMITS.items():
        if len(getattr(spec, key)) > limit:
            raise ConfigError(f'{shown}: field "{spec.name}" has a {key} longer than {limit} characters.')
    if len(spec.aliases) > MAX_ALIASES:
        raise ConfigError(f'{shown}: field "{spec.name}" has {len(spec.aliases)} aliases; at most {MAX_ALIASES} are allowed.')
    for alias in spec.aliases:
        if not alias.strip():
            raise ConfigError(f'{shown}: field "{spec.name}" has an empty entry in aliases.')
        if len(alias) > ALIAS_LIMIT:
            raise ConfigError(f'{shown}: field "{spec.name}" has an entry in aliases longer than {ALIAS_LIMIT} characters.')
    return spec


NO_ENABLED = "At least one field must be enabled."


def _check_list(items: object, shown: str) -> list[FieldSpec]:
    """Every rule except "one field must be enabled" (a hand-edited file may break that one; the page can repair it)."""
    if not isinstance(items, list) or not items:
        raise ConfigError(f'{shown}: expected a list called "fields" with at least one field.')
    if len(items) > MAX_FIELDS:
        raise ConfigError(f"{shown}: there are {len(items)} fields; at most {MAX_FIELDS} are allowed.")
    specs = [_one(item, i + 1, shown) for i, item in enumerate(items)]
    names: dict[str, FieldSpec] = {}
    questions: dict[str, FieldSpec] = {}
    for s in specs:
        if s.name in names:
            raise ConfigError(f'{shown}: two fields are called "{s.name}". Field names must be unique.')
        names[s.name] = s
        key = " ".join(s.question.lower().split())
        if key in questions:
            raise ConfigError(f'{shown}: fields "{questions[key].name}" and "{s.name}" ask the same question.')
        questions[key] = s
    return specs


def check_fields(items: object, shown: str) -> list[FieldSpec]:
    specs = _check_list(items, shown)
    if not any(s.enabled for s in specs):
        raise ConfigError(f"{shown}: {NO_ENABLED}")
    return specs


def _read(path: Path, strict: bool) -> list[FieldSpec]:
    path = Path(path)
    shown = str(path)
    if not path.is_file():
        raise ConfigError(f"Fields file not found: {path}.")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError) as e:
        reason = " ".join(str(e).split())
        raise ConfigError(f"{shown} could not be read: {reason}.") from None
    items = data.get("fields") if isinstance(data, dict) else None
    return (check_fields if strict else _check_list)(items, shown)


def load_all_fields(path: Path) -> list[FieldSpec]:
    """Return every field, disabled ones included, in file order. Raise ConfigError with a plain message.
    A file whose fields are all disabled is returned as it is, so the Fields page can show and repair it;
    load_fields, check_fields and write_fields refuse it."""
    return _read(path, strict=False)


def load_fields(path: Path) -> list[FieldSpec]:
    """Return the enabled fields in file order. Raise ConfigError with a plain message on any problem."""
    return [s for s in _read(path, strict=True) if s.enabled]


class _Dumper(yaml.SafeDumper):
    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow, False)  # list items indented under "fields:"


def _row(f: FieldSpec) -> dict:
    row = {"name": f.name, "label": f.label, "group": f.group, "question": f.question}
    if f.hint:
        row["hint"] = f.hint
    if not f.enabled:
        row["enabled"] = False
    if f.aliases:
        row["aliases"] = list(f.aliases)
    return row


def write_fields(path: Path, fields: list[FieldSpec]) -> None:
    """Validate the whole list with the loader's rules, then replace the file atomically.
    Any problem raises ConfigError (or OSError) and leaves the original file untouched."""
    path = Path(path)
    text = HEADER + yaml.dump({"fields": [_row(f) for f in fields]}, Dumper=_Dumper, sort_keys=False,
                              allow_unicode=True, width=10**6)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            _read(tmp, strict=True)
        except ConfigError as e:  # report the real file, not the temp one
            raise ConfigError(str(e).replace(str(tmp), str(path))) from None
        if path.exists():
            os.chmod(tmp, path.stat().st_mode & 0o7777)
        os.replace(tmp, path)
        try:  # make the rename itself durable; best effort, not every platform allows it
            dfd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError:
            pass
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
