import json

import pytest

from tests.conftest import make_lang_pdf, make_scanned_pdf
from tests.fakes import FakeProvider
from thesis_agent.store.db import connect
from thesis_agent.extract_cli import main
from thesis_agent.stages.ingest import scan_folder
from thesis_agent.providers.base import ProviderUnavailable

PAGE = "Introduction. The controller minimizes the primary energy consumption of the brick plant while raising self-sufficiency."
GOOD = json.dumps({"fields": {"objective": {"value": "x", "quote": "minimizes the primary energy consumption of the brick plant", "page": 1}},
                   "limitations": [], "sector": None})


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("THESIS_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("THESIS_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("THESIS_LLM_MODEL", raising=False)
    make_lang_pdf(tmp_path / "p" / "a.pdf", [PAGE])
    make_scanned_pdf(tmp_path / "p" / "s.pdf")
    conn = connect(tmp_path / "t.db")
    scan_folder(tmp_path / "p", conn)
    ids = {r["filename"]: r["id"] for r in conn.execute("SELECT id, filename FROM papers")}
    conn.close()
    return ids


def test_extracts_single_paper_and_prints_summary(env, capsys):
    rc = main(["--paper", str(env["a.pdf"])], provider=FakeProvider([GOOD]))
    out = capsys.readouterr().out
    assert rc == 0 and "a.pdf" in out and "done" in out and "verified=1" in out


def test_all_skips_scanned_and_reports_it(env, capsys):
    rc = main(["--all"], provider=FakeProvider([GOOD]))
    out = capsys.readouterr().out
    assert rc == 0 and "skipped_scanned" in out and "1 extracted" in out


def test_missing_model_is_usage_error(env, capsys):
    rc = main(["--paper", "1"])
    assert rc == 2 and "--model" in capsys.readouterr().err


def test_neither_paper_nor_all_is_usage_error(env, capsys):
    assert main([], provider=FakeProvider([GOOD])) == 2
    assert "--paper" in capsys.readouterr().err


def test_unknown_paper_id_reported_not_crash(env, capsys):
    rc = main(["--paper", "999"], provider=FakeProvider([GOOD]))
    assert rc == 1 and "not found" in capsys.readouterr().out


def test_exit_code_1_when_provider_unavailable(env, capsys):
    class Down(FakeProvider):
        def complete_json(self, system, user):
            raise ProviderUnavailable("Ollama is not running. Start the Ollama app, then try again.")

    rc = main(["--paper", str(env["a.pdf"])], provider=Down([GOOD]))
    assert rc == 1 and "Ollama is not running" in capsys.readouterr().out


def test_one_crashing_paper_does_not_stop_the_run(env, tmp_path, capsys):
    make_lang_pdf(tmp_path / "p" / "b.pdf", [PAGE + " second paper"])
    conn = connect(tmp_path / "t.db")
    scan_folder(tmp_path / "p", conn)
    conn.close()

    class Flaky(FakeProvider):
        def complete_json(self, system, user):
            if not self.calls:
                self.calls.append(1)
                raise RuntimeError("kaboom")
            return super().complete_json(system, user)

    rc = main(["--all"], provider=Flaky([GOOD]))
    out = capsys.readouterr().out
    assert rc == 1 and "kaboom" in out and "done" in out


def test_bad_fields_file_prints_one_line_and_exits_2(env, tmp_path, monkeypatch, capsys):
    bad = tmp_path / "fields.yaml"
    bad.write_text("fields: [unclosed\n", encoding="utf-8")
    monkeypatch.setenv("THESIS_FIELDS_PATH", str(bad))
    rc = main(["--all"], provider=FakeProvider([GOOD]))
    err = capsys.readouterr().err
    assert rc == 2 and "fields.yaml" in err and len(err.strip().splitlines()) == 1


def test_cli_unknown_provider_exits_2_with_one_line(env, capsys, monkeypatch):
    monkeypatch.setenv("THESIS_LLM_PROVIDER", "claude")
    rc = main(["--paper", "1", "--model", "m"])
    err = capsys.readouterr().err
    assert rc == 2 and 'Unknown provider "claude"' in err and "pipeline.yaml" in err
    assert len(err.strip().splitlines()) == 1


def test_cli_broken_pipeline_yaml_exits_2_with_one_line(env, capsys, monkeypatch, tmp_path):
    bad = tmp_path / "pipeline.yaml"
    bad.write_text("bogus: 1\n")
    monkeypatch.setenv("THESIS_PIPELINE_PATH", str(bad))
    rc = main(["--paper", "1", "--model", "m"])
    err = capsys.readouterr().err
    assert rc == 2 and "bogus" in err and len(err.strip().splitlines()) == 1


def test_cli_template_without_a_placeholder_exits_2_with_one_line(env, tmp_path, monkeypatch, capsys):
    bad = tmp_path / "system.md"
    bad.write_text("Extract. {sectors}", encoding="utf-8")
    monkeypatch.setenv("THESIS_TEMPLATE_PATH", str(bad))
    provider = FakeProvider([GOOD])
    rc = main(["--all"], provider=provider)
    err = capsys.readouterr().err
    assert rc == 2 and str(bad) in err and "{fields}" in err and len(err.strip().splitlines()) == 1
    assert provider.calls == []


def test_cli_missing_template_exits_2_with_one_line_naming_the_path(env, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("THESIS_TEMPLATE_PATH", str(tmp_path / "gone.md"))
    rc = main(["--all"], provider=FakeProvider([GOOD]))
    err = capsys.readouterr().err
    assert rc == 2 and str(tmp_path / "gone.md") in err and len(err.strip().splitlines()) == 1
