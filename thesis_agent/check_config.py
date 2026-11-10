"""Checks the config files and prints one line. Run:  .venv/bin/python -m thesis_agent.check_config

Exit 0 when all is well, 2 with one plain message naming the file when something is wrong."""
import argparse
import os
import sys
from pathlib import Path

from pydantic import ValidationError

from thesis_agent.config import Settings
from thesis_agent.core.errors import ConfigError
from thesis_agent.fields import load_all_fields, load_fields
from thesis_agent.pipeline import load_pipeline
from thesis_agent.stages.prompts import THINKING_PLACEHOLDERS, load_template, prompt_hash


def _overrides() -> list[str]:
    """Names (never values) of the places that override config/pipeline.yaml: THESIS_* variables and .env."""
    names = sorted(n for n in os.environ if n.upper().startswith("THESIS_"))
    if Path(".env").is_file():
        names.insert(0, ".env")
    return names


def _check(settings: Settings) -> str:
    enabled = load_fields(settings.fields_path)  # refuses a file with no enabled field
    fields = load_all_fields(settings.fields_path)
    load_pipeline(settings.pipeline_path)
    template = load_template(settings.template_path)
    load_template(settings.thinking_template_path, THINKING_PLACEHOLDERS)
    return (f"Config OK: {len(fields)} fields ({len(enabled)} enabled), "
            f"prompt hash {prompt_hash(template, fields)}, provider {settings.llm_provider}\n"
            f"Effective: model {settings.llm_model or '(chosen on the page)'}, "
            f"ollama timeout {settings.ollama_timeout_s:g} s, num_ctx {settings.ollama_num_ctx}, "
            f"chunk_chars {settings.chunk_chars}, max_pages {settings.max_pages}; "
            f"thinking {'on' if settings.thinking_enabled else 'off'}, provider {settings.effective_thinking_provider}, "
            f"model {settings.thinking_model or '(the pipeline model)'}, "
            f"max context {settings.thinking_max_context_chars} chars")


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(prog="check_config", description=__doc__.splitlines()[0]).parse_args(argv)
    try:
        print(_check(Settings()))  # Settings() reads config/pipeline.yaml itself, so it can raise too
        if names := _overrides():
            print("Note: settings from the environment/.env override config/pipeline.yaml: " + ", ".join(names))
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
