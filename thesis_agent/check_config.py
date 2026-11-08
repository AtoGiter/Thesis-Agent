"""Checks the three config files and prints one line. Run:  .venv/bin/python -m thesis_agent.check_config

Exit 0 when all is well, 2 with one plain message naming the file when something is wrong."""
import argparse
import sys

from thesis_agent.config import Settings
from thesis_agent.core.errors import ConfigError
from thesis_agent.fields import load_all_fields
from thesis_agent.pipeline import load_pipeline
from thesis_agent.stages.prompts import prompt_hash

PLACEHOLDERS = ("{fields}", "{sectors}")


def _check(settings: Settings) -> str:
    fields = load_all_fields(settings.fields_path)  # also refuses a file with no enabled field
    enabled = [f for f in fields if f.enabled]
    load_pipeline(settings.pipeline_path)
    try:
        template = settings.template_path.read_text(encoding="utf-8")
    except OSError:
        raise ConfigError(f"Prompt template not found: {settings.template_path}.") from None
    for placeholder in PLACEHOLDERS:
        if placeholder not in template:
            raise ConfigError(f"{settings.template_path} must contain the placeholder {placeholder}.")
    return (f"Config OK: {len(fields)} fields ({len(enabled)} enabled), "
            f"prompt hash {prompt_hash(template, fields)}, provider {settings.llm_provider}")


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(prog="check_config", description=__doc__.splitlines()[0]).parse_args(argv)
    try:
        print(_check(Settings()))  # Settings() reads config/pipeline.yaml itself, so it can raise too
    except ConfigError as e:
        print(" ".join(str(e).split()), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
