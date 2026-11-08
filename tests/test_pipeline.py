from pathlib import Path

import pytest

from thesis_agent.config import Settings, get_settings
from thesis_agent.fields import ConfigError
from thesis_agent.pipeline import load_pipeline

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("PROVIDER", "MODEL", "THINK", "TIMEOUT_S", "NUM_CTX", "CHUNK_CHARS", "MAX_PAGES", "HOST",
              "LLM_PROVIDER", "LLM_MODEL", "OLLAMA_THINK", "OLLAMA_TIMEOUT_S", "OLLAMA_NUM_CTX", "OLLAMA_HOST",
              "PIPELINE_PATH"):
        monkeypatch.delenv(f"THESIS_{k}", raising=False)


def _write(tmp_path, text):
    p = tmp_path / "pipeline.yaml"
    p.write_text(text, encoding="utf-8")
    return p


def test_pipeline_yaml_overrides_defaults(tmp_path):
    p = _write(tmp_path, "provider: other\nmodel: m1\nthink: true\ntimeout_s: 30\nnum_ctx: 2048\n"
                         "chunk_chars: 5000\nmax_pages: 10\nollama_host: http://127.0.0.1:1\n")
    s = Settings(pipeline_path=p)
    assert (s.llm_provider, s.llm_model, s.ollama_think, s.ollama_timeout_s, s.ollama_num_ctx,
            s.chunk_chars, s.max_pages, s.ollama_host) == ("other", "m1", True, 30.0, 2048, 5000, 10,
                                                           "http://127.0.0.1:1")


def test_env_overrides_pipeline_yaml(tmp_path, monkeypatch):
    p = _write(tmp_path, "provider: other\nmodel: m1\nthink: true\ntimeout_s: 30\nnum_ctx: 2048\n"
                         "chunk_chars: 5000\nmax_pages: 10\nollama_host: http://127.0.0.1:1\n")
    for k, v in {"LLM_PROVIDER": "envp", "LLM_MODEL": "envm", "OLLAMA_THINK": "false", "OLLAMA_TIMEOUT_S": "9",
                 "OLLAMA_NUM_CTX": "1024", "CHUNK_CHARS": "2000", "MAX_PAGES": "3",
                 "OLLAMA_HOST": "http://127.0.0.1:2"}.items():
        monkeypatch.setenv(f"THESIS_{k}", v)
    s = Settings(pipeline_path=p)
    assert (s.llm_provider, s.llm_model, s.ollama_think, s.ollama_timeout_s, s.ollama_num_ctx,
            s.chunk_chars, s.max_pages, s.ollama_host) == ("envp", "envm", False, 9.0, 1024, 2000, 3,
                                                           "http://127.0.0.1:2")


def test_pipeline_path_from_env(tmp_path, monkeypatch):
    p = _write(tmp_path, "max_pages: 7\n")
    monkeypatch.setenv("THESIS_PIPELINE_PATH", str(p))
    assert Settings().max_pages == 7


def test_get_settings_picks_up_pipeline_yaml(tmp_path, monkeypatch):
    p = _write(tmp_path, "max_pages: 7\n")
    monkeypatch.setenv("THESIS_PIPELINE_PATH", str(p))
    get_settings.cache_clear()
    try:
        assert get_settings().max_pages == 7
    finally:
        get_settings.cache_clear()


def test_missing_pipeline_file_means_defaults(tmp_path):
    s = Settings(pipeline_path=tmp_path / "nope.yaml")
    assert load_pipeline(tmp_path / "nope.yaml") == {}
    assert (s.llm_provider, s.llm_model, s.ollama_think, s.ollama_timeout_s, s.ollama_num_ctx,
            s.chunk_chars, s.max_pages) == ("ollama", None, False, 1200.0, 16384, 12000, 80)


def test_empty_pipeline_file_is_fine(tmp_path):
    p = _write(tmp_path, "")
    assert load_pipeline(p) == {}
    assert Settings(pipeline_path=p).max_pages == 80


def test_unknown_pipeline_key_raises_plain_error_naming_path_and_key(tmp_path):
    p = _write(tmp_path, "max_page: 5\n")
    with pytest.raises(ConfigError) as e:
        load_pipeline(p)
    msg = str(e.value)
    assert str(p) in msg and "max_page" in msg and "max_pages" in msg and "chunk_chars" in msg


@pytest.mark.parametrize("text, key", [
    ('think: "yes"\n', "think"), ("think: 1\n", "think"),
    ("timeout_s: 0\n", "timeout_s"), ("timeout_s: fast\n", "timeout_s"),
    ("num_ctx: 1.5\n", "num_ctx"), ("num_ctx: 0\n", "num_ctx"),
    ("chunk_chars: 10\n", "chunk_chars"), ("max_pages: 0\n", "max_pages"),
    ("provider: 3\n", "provider"), ("model: 5\n", "model"), ("ollama_host: 5\n", "ollama_host"),
])
def test_wrong_types_raise_plain_errors(tmp_path, text, key):
    p = _write(tmp_path, text)
    with pytest.raises(ConfigError) as e:
        load_pipeline(p)
    assert str(p) in str(e.value) and f'"{key}"' in str(e.value)


def test_not_a_mapping_or_bad_yaml_raises(tmp_path):
    with pytest.raises(ConfigError, match="pipeline.yaml"):
        load_pipeline(_write(tmp_path, "- a\n- b\n"))
    with pytest.raises(ConfigError, match="pipeline.yaml"):
        load_pipeline(_write(tmp_path, "a: [unclosed\n"))


def test_shipped_pipeline_yaml_matches_current_defaults():
    shipped = load_pipeline(ROOT / "config" / "pipeline.yaml")
    assert shipped == {"provider": "ollama", "model": None, "think": False, "timeout_s": 1200,
                       "num_ctx": 16384, "chunk_chars": 12000, "max_pages": 80,
                       "thinking_enabled": True, "thinking_provider": None, "thinking_model": None,
                       "thinking_max_context_chars": 24000}
    plain = Settings(pipeline_path=ROOT / "nonexistent.yaml")
    with_file = Settings(pipeline_path=ROOT / "config" / "pipeline.yaml")
    assert with_file.model_dump(exclude={"pipeline_path"}) == plain.model_dump(exclude={"pipeline_path"})
    assert (plain.llm_provider, plain.llm_model, plain.ollama_think, plain.ollama_timeout_s,
            plain.ollama_num_ctx, plain.chunk_chars, plain.max_pages) == ("ollama", None, False, 1200.0, 16384, 12000, 80)


def test_broken_pipeline_yaml_stops_settings_with_config_error(tmp_path):
    p = _write(tmp_path, "bogus: 1\n")
    with pytest.raises(ConfigError):
        Settings(pipeline_path=p)


def test_create_app_stops_with_config_error_on_a_broken_pipeline_yaml(tmp_path):
    from thesis_agent.api import create_app
    p = _write(tmp_path, "bogus: 1\n")
    with pytest.raises(ConfigError) as e:
        create_app(Settings(pipeline_path=p, db_path=tmp_path / "t.db", cache_dir=tmp_path / "c"))
    assert "bogus" in str(e.value)


def test_dotenv_ranks_above_the_yaml_and_below_the_environment(tmp_path, monkeypatch):
    p = _write(tmp_path, "max_pages: 10\nchunk_chars: 5000\n")
    (tmp_path / ".env").write_text("THESIS_MAX_PAGES=33\nTHESIS_CHUNK_CHARS=4000\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    s = Settings(pipeline_path=p)
    assert (s.max_pages, s.chunk_chars) == (33, 4000)
    monkeypatch.setenv("THESIS_MAX_PAGES", "44")
    s = Settings(pipeline_path=p)
    assert (s.max_pages, s.chunk_chars) == (44, 4000)


def test_shipped_pipeline_yaml_comments_tell_the_truth():
    text = (ROOT / "config" / "pipeline.yaml").read_text(encoding="utf-8")
    assert "cut off" not in text
    assert "# Papers with more pages than this (books) are skipped and reported, not read.\nmax_pages: 80" in text
    assert ".env" in text.splitlines()[1]  # the header names every way to override a value


@pytest.mark.parametrize("text,key", [
    ("thinking_enabled: yes please\n", "thinking_enabled"), ("thinking_provider: 3\n", "thinking_provider"),
    ("thinking_model: 5\n", "thinking_model"), ("thinking_max_context_chars: 10\n", "thinking_max_context_chars"),
])
def test_wrong_thinking_settings_raise_plain_errors(tmp_path, text, key):
    p = _write(tmp_path, text)
    with pytest.raises(ConfigError) as e:
        load_pipeline(p)
    assert f'"{key}"' in str(e.value)
