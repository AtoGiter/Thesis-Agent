"""Prompt building. The wording lives in config/prompts/system.md; the version is a hash of it."""
import hashlib

from thesis_agent.fields import FieldSpec
from thesis_agent.stages.chunking import Chunk


def build_system_prompt(template: str, fields: list[FieldSpec], sectors: tuple[str, ...]) -> str:
    """Fill {fields} (one line per enabled field) and {sectors} in the template. Plain replace, because
    the template contains literal JSON braces."""
    lines = "\n".join(f"- {f.name}: {f.question}" for f in fields if f.enabled)
    return template.replace("{sectors}", str(list(sectors))).replace("{fields}", lines)


def prompt_hash(template: str, fields: list[FieldSpec]) -> str:
    """Version of the prompt: first 8 hex characters of sha256 over the template and every enabled
    field's name and question, in order. Disabled fields do not change it."""
    h = hashlib.sha256(template.encode("utf-8"))
    for f in fields:
        if f.enabled:
            h.update(b"\0" + f.name.encode("utf-8") + b"\0" + f.question.encode("utf-8"))
    return h.hexdigest()[:8]


def build_user_prompt(chunk: Chunk) -> str:
    return (
        "Paper text (pages marked with [[PAGE n]]):\n"
        "<<<DOCUMENT\n"
        f"{chunk.text}\n"
        "DOCUMENT>>>\n\n"
        'Return the JSON object with keys "fields", "limitations" and "sector" now.'
    )
