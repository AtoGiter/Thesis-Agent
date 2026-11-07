"""Settings, read from environment variables prefixed THESIS_ and from .env."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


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
    max_pages: int = 80
    chunk_chars: int = 12000


@lru_cache
def get_settings() -> Settings:
    return Settings()
