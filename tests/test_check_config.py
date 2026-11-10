"""python -m thesis_agent.check_config: the shipped files pass; broken copies give one plain line and exit 2."""
import os
import shutil
from pathlib import Path

import pytest

from thesis_agent.check_config import main
from thesis_agent.config import Settings, get_settings

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    """Temp copies of the three config files, selected through the THESIS_ environment variables."""
    paths = {"fields": tmp_path / "fields.yaml", "pipeline": tmp_path / "pipeline.yaml", "prompt": tmp_path / "system.md",
             "thinking": tmp_path / "thinking.md"}
    shutil.copy(ROOT / "config" / "fields.yaml", paths["fields"])
    shutil.copy(ROOT / "config" / "pipeline.yaml", paths["pipeline"])
    shutil.copy(ROOT / "config" / "prompts" / "system.md", paths["prompt"])
    shutil.copy(ROOT / "config" / "prompts" / "thinking.md", paths["thinking"])
    monkeypatch.setenv("THESIS_FIELDS_PATH", str(paths["fields"]))
    monkeypatch.setenv("THESIS_PIPELINE_PATH", str(paths["pipeline"]))
    monkeypatch.setenv("THESIS_TEMPLATE_PATH", str(paths["prompt"]))
    monkeypatch.setenv("THESIS_THINKING_TEMPLATE_PATH", str(paths["thinking"]))
    return paths


def test_shipped_config_is_ok_and_exit_0(cfg, capsys):
    assert main([]) == 0
    out = capsys.readouterr().out.strip()
    first = out.splitlines()[0]
    assert first.startswith("Config OK: 16 fields (16 enabled), prompt hash ")
    assert first.endswith(", provider ollama")


def test_default_run_uses_the_shipped_files(monkeypatch, capsys):
    for name in [n for n in os.environ if n.startswith("THESIS_")]:
        monkeypatch.delenv(name)  # no THESIS_ variable of the owner's shell can change the result
    monkeypatch.setitem(Settings.model_config, "env_file", None)  # nor can a .env file in the repository
    monkeypatch.chdir(ROOT)
    assert main([]) == 0
    assert capsys.readouterr().out.startswith("Config OK:")


def test_broken_fields_exit_2_one_line_naming_the_file(cfg, capsys):
    cfg["fields"].write_text("fields:\n  - name: Bad Name\n    label: x\n    group: g\n    question: q\n", encoding="utf-8")
    assert main([]) == 2
    captured = capsys.readouterr()
    lines = (captured.err + captured.out).strip().splitlines()
    assert len(lines) == 1 and str(cfg["fields"]) in lines[0] and "Bad Name" in lines[0]


def test_all_fields_disabled_exit_2(cfg, capsys):
    cfg["fields"].write_text("fields:\n  - name: a\n    label: A\n    group: g\n    question: q?\n    enabled: false\n",
                             encoding="utf-8")
    assert main([]) == 2
    assert "At least one field must be enabled" in capsys.readouterr().err


@pytest.mark.parametrize("missing", ["{fields}", "{sectors}"])
def test_missing_prompt_placeholder_exit_2(cfg, capsys, missing):
    cfg["prompt"].write_text(cfg["prompt"].read_text(encoding="utf-8").replace(missing, "gone"), encoding="utf-8")
    assert main([]) == 2
    err = capsys.readouterr().err.strip()
    assert missing in err and str(cfg["prompt"]) in err and "\n" not in err


def test_missing_prompt_file_exit_2(cfg, capsys):
    cfg["prompt"].unlink()
    assert main([]) == 2
    assert str(cfg["prompt"]) in capsys.readouterr().err


def test_unknown_pipeline_key_exit_2(cfg, capsys):
    cfg["pipeline"].write_text("modle: x\n", encoding="utf-8")
    assert main([]) == 2
    err = capsys.readouterr().err.strip()
    assert "modle" in err and str(cfg["pipeline"]) in err and "\n" not in err


def test_prompt_file_that_is_not_utf8_exit_2_one_line(cfg, capsys):
    cfg["prompt"].write_bytes(b"{fields} {sectors} \xff\xfe\x80 broken")
    assert main([]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    lines = captured.err.strip().splitlines()
    assert len(lines) == 1 and str(cfg["prompt"]) in lines[0] and "UTF-8" in lines[0]


def test_fields_file_that_is_not_utf8_exit_2_one_line(cfg, capsys):
    cfg["fields"].write_bytes(b"fields: \xff\xfe\x80")
    assert main([]) == 2
    assert len(capsys.readouterr().err.strip().splitlines()) == 1


def test_bad_environment_value_exit_2_one_line(cfg, capsys, monkeypatch):
    monkeypatch.setenv("THESIS_MAX_PAGES", "abc")
    get_settings.cache_clear()
    try:
        assert main([]) == 2
    finally:
        get_settings.cache_clear()
    captured = capsys.readouterr()
    lines = captured.err.strip().splitlines()
    assert captured.out == "" and len(lines) == 1 and "max_pages" in lines[0] and "Traceback" not in lines[0]


def test_script_check_runs_check_config_before_pytest():
    text = (ROOT / "scripts" / "check").read_text(encoding="utf-8")
    assert "set -e" in text
    assert 0 <= text.index("thesis_agent.check_config") < text.index("pytest")
    assert (ROOT / "scripts" / "check").stat().st_mode & 0o111


def test_effective_line_shows_the_values_that_bite(cfg, capsys, monkeypatch):
    monkeypatch.setenv("THESIS_MAX_PAGES", "55")
    assert main([]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[1] == ("Effective: model (chosen on the page), ollama timeout 1200 s, num_ctx 16384, "
                        "chunk_chars 12000, max_pages 55; thinking on, provider ollama, model (the pipeline model), "
                        "max context 24000 chars")


def test_effective_line_shows_the_thinking_settings(cfg, capsys, monkeypatch):
    monkeypatch.setenv("THESIS_THINKING_ENABLED", "false")
    monkeypatch.setenv("THESIS_THINKING_MODEL", "qwen3:8b")
    monkeypatch.setenv("THESIS_THINKING_MAX_CONTEXT_CHARS", "9000")
    assert main([]) == 0
    assert "; thinking off, provider ollama, model qwen3:8b, max context 9000 chars" in capsys.readouterr().out


def test_thinking_settings_can_live_in_pipeline_yaml(cfg, capsys):
    text = cfg["pipeline"].read_text(encoding="utf-8")
    cfg["pipeline"].write_text(text + "\nthinking_model: qwen3:8b\nthinking_max_context_chars: 12000\n",
                               encoding="utf-8")
    assert main([]) == 0
    assert "model qwen3:8b, max context 12000 chars" in capsys.readouterr().out


def test_thinking_template_without_material_is_refused(cfg, capsys, monkeypatch, tmp_path):
    bad = tmp_path / "thinking.md"
    bad.write_text("Reply in {language}.", encoding="utf-8")
    monkeypatch.setenv("THESIS_THINKING_TEMPLATE_PATH", str(bad))
    assert main([]) == 2
    err = capsys.readouterr().err
    assert "must contain the placeholder {material}" in err and "Traceback" not in err


def test_effective_line_names_the_model_when_set(cfg, capsys, monkeypatch):
    monkeypatch.setenv("THESIS_LLM_MODEL", "qwen3:14b")
    assert main([]) == 0
    assert "Effective: model qwen3:14b," in capsys.readouterr().out


def test_note_lists_environment_overrides_by_name_only(cfg, capsys, monkeypatch):
    monkeypatch.setenv("THESIS_MAX_PAGES", "55")
    monkeypatch.setenv("THESIS_SECRET_THING", "hunter2")
    assert main([]) == 0
    out = capsys.readouterr().out
    note = [line for line in out.splitlines() if line.startswith("Note:")]
    assert len(note) == 1 and "override config/pipeline.yaml" in note[0]
    assert "THESIS_MAX_PAGES" in note[0] and "THESIS_SECRET_THING" in note[0] and "hunter2" not in out


def test_note_mentions_a_dotenv_file_in_the_working_directory(cfg, capsys, monkeypatch, tmp_path):
    for name in [n for n in os.environ if n.startswith("THESIS_")]:
        if name not in ("THESIS_FIELDS_PATH", "THESIS_PIPELINE_PATH", "THESIS_TEMPLATE_PATH",
                        "THESIS_THINKING_TEMPLATE_PATH"):
            monkeypatch.delenv(name)
    work = tmp_path / "work"
    work.mkdir()
    (work / ".env").write_text("THESIS_MAX_PAGES=40\n", encoding="utf-8")
    monkeypatch.chdir(work)
    assert main([]) == 0
    out = capsys.readouterr().out
    note = [line for line in out.splitlines() if line.startswith("Note:")]
    assert len(note) == 1 and ".env" in note[0] and "40" not in note[0]


def test_no_note_without_dotenv_or_environment(monkeypatch, capsys, tmp_path):
    for name in [n for n in os.environ if n.startswith("THESIS_")]:
        monkeypatch.delenv(name)
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.chdir(ROOT)  # shipped config files are found here; there is no .env tracked in the repository
    assert main([]) == 0
    assert "Note:" not in capsys.readouterr().out
