"""The fields the agent extracts, read from config/fields.yaml."""
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

SHOWN = "config/fields.yaml"
ALLOWED = ("name", "label", "group", "question", "hint", "enabled")


class ConfigError(Exception):
    """The fields file is missing or wrong. The message is plain English for the owner."""


class FieldSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    label: str
    group: str
    question: str
    hint: str = ""
    enabled: bool = True


def _one(item: object, index: int) -> FieldSpec:
    if not isinstance(item, dict):
        raise ConfigError(f"{SHOWN}: entry {index} is not a field. Each entry needs name, label, group and question.")
    name = item.get("name", f"#{index}")
    unknown = [k for k in item if k not in ALLOWED]
    if unknown:
        raise ConfigError(
            f'{SHOWN}: field "{name}" has an unknown setting "{unknown[0]}". Allowed: {", ".join(ALLOWED)}.'
        )
    try:
        spec = FieldSpec(**item)
    except ValidationError as e:
        err = e.errors()[0]
        key = ".".join(str(p) for p in err["loc"]) or "value"
        raise ConfigError(f'{SHOWN}: field "{name}" has a problem with "{key}": {err["msg"]}.') from None
    if not spec.question.strip():
        raise ConfigError(f'{SHOWN}: field "{spec.name}" has an empty question.')
    return spec


def load_fields(path: Path) -> list[FieldSpec]:
    """Return the enabled fields in file order. Raise ConfigError with a plain message on any problem."""
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"Fields file not found: {path}. It should be at {SHOWN}.")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError) as e:
        reason = " ".join(str(e).split())
        raise ConfigError(f"{SHOWN} could not be read: {reason}.") from None
    items = data.get("fields") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        raise ConfigError(f"{SHOWN}: expected a list called \"fields\" with at least one field.")
    specs = [_one(item, i + 1) for i, item in enumerate(items)]
    names: dict[str, FieldSpec] = {}
    questions: dict[str, FieldSpec] = {}
    for s in specs:
        if s.name in names:
            raise ConfigError(f'{SHOWN}: two fields are called "{s.name}". Field names must be unique.')
        names[s.name] = s
        key = " ".join(s.question.lower().split())
        if key in questions:
            raise ConfigError(f'{SHOWN}: fields "{questions[key].name}" and "{s.name}" ask the same question.')
        questions[key] = s
    return [s for s in specs if s.enabled]
