"""Settings, read from environment variables prefixed THESIS_ and from .env."""
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from thesis_agent.core.limits import (DEFAULT_VOICE_MAX_SPOKEN_CHARS, MAX_VOICE_MAX_SPOKEN_CHARS,
                                       MIN_VOICE_MAX_SPOKEN_CHARS)
from thesis_agent.pipeline import load_pipeline

# The downloaded Whisper model (same path as thesis_agent.voice.whisper_stt.DEFAULT_MODEL_PATH, which needs numpy
# to import, so it is repeated here; a test keeps the two equal).
DEFAULT_MODEL_PATH = Path.home() / ".thesis-agent" / "models" / "ggml-large-v3-turbo-q5_0.bin"

# pipeline.yaml key -> Settings field
PIPELINE_FIELDS = {
    "provider": "llm_provider", "model": "llm_model", "think": "ollama_think", "timeout_s": "ollama_timeout_s",
    "num_ctx": "ollama_num_ctx", "chunk_chars": "chunk_chars", "max_pages": "max_pages", "ollama_host": "ollama_host",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="THESIS_", env_file=".env", extra="ignore")

    db_path: Path = Path("data/thesis.db")
    fields_path: Path = Path("config/fields.yaml")
    template_path: Path = Path("config/prompts/system.md")
    cache_dir: Path = Path("data/cache")
    papers_dir: Path | None = None
    monthly_cap_eur: float = 0.0
    llm_provider: str = "ollama"
    llm_model: str | None = None
    ollama_host: str = "http://127.0.0.1:11434"
    ollama_num_ctx: int = 16384
    ollama_timeout_s: float = 1200.0  # one model call; 16 fields on a 12000-character chunk can exceed 300 s
    ollama_think: bool = False
    max_pages: int = 80
    chunk_chars: int = 12000
    pipeline_path: Path = Path("config/pipeline.yaml")
    voice_enabled: bool = True
    # Optional cap on a spoken reply, in characters. 0 = no limit (the whole answer is spoken). With a cap
    # (120..5000) a longer answer ends on a whole sentence and "More on screen." THESIS_VOICE_MAX_SPOKEN_CHARS.
    voice_max_spoken_chars: int = DEFAULT_VOICE_MAX_SPOKEN_CHARS

    @field_validator("voice_max_spoken_chars")
    @classmethod
    def _spoken_cap(cls, v: int) -> int:
        if v != 0 and not MIN_VOICE_MAX_SPOKEN_CHARS <= v <= MAX_VOICE_MAX_SPOKEN_CHARS:
            raise ValueError(f"must be 0 (no limit) or between {MIN_VOICE_MAX_SPOKEN_CHARS} and "
                             f"{MAX_VOICE_MAX_SPOKEN_CHARS}, not {v}")
        return v
    whisper_model_path: Path = DEFAULT_MODEL_PATH

    @classmethod
    def settings_customise_sources(cls, settings_cls, init_settings, env_settings, dotenv_settings,
                                   file_secret_settings) -> tuple[PydanticBaseSettingsSource, ...]:
        # Highest first: arguments, environment, .env, then config/pipeline.yaml, then the defaults above.
        def pipeline_yaml() -> dict:
            path = init_settings().get("pipeline_path") or env_settings().get("pipeline_path") \
                or dotenv_settings().get("pipeline_path") or cls.model_fields["pipeline_path"].default
            data = load_pipeline(Path(path))
            return {PIPELINE_FIELDS[k]: v for k, v in data.items() if v is not None}

        return (init_settings, env_settings, dotenv_settings, pipeline_yaml, file_secret_settings)


@lru_cache
def get_settings() -> Settings:
    return Settings()
