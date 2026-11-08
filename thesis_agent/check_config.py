"""Checks the three config files and prints one line. Run:  .venv/bin/python -m thesis_agent.check_config

Exit 0 when all is well, 2 with one plain message naming the file when something is wrong."""
import argparse
import sys

from pydantic import ValidationError

from thesis_agent.config import Settings
from thesis_agent.core.errors import ConfigError
from thesis_agent.fields import load_all_fields, load_fields
from thesis_agent.pipeline import load_pipeline
from thesis_agent.stages.prompts import prompt_hash

PLACEHOLDERS = ("{fields}", "{sectors}")


def _check(settings: Settings) -> str:
    enabled = load_fields(settings.fields_path)  # refuses a file with no enabled field
    fields = load_all_fields(settings.fields_path)
    load_pipeline(settings.pipeline_path)
    try:
        template = settings.template_path.read_text(encoding="utf-8")
    except OSError:
        raise ConfigError(f"Prompt template not found: {settings.template_path}.") from None
    except UnicodeDecodeError:
        raise ConfigError(f"{settings.template_path} is not valid UTF-8 text. Save it as UTF-8.") from None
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
        message = str(e)
    except UnicodeDecodeError as e:
        message = f"A config file is not valid UTF-8 text ({e.reason}). Save it as UTF-8."
    except ValidationError as e:
        first = e.errors()[0]
        key = ".".join(str(p) for p in first["loc"]) or "a setting"
        message = f'A setting is wrong: "{key}": {first["msg"]}. Check the THESIS_ environment variables and .env.'
    except OSError as e:
        message = f"A config file could not be read: {e.strerror or type(e).__name__}."
    else:
        return 0
    print(" ".join(message.split()), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
