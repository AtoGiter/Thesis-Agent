"""Settings, read from environment variables prefixed THESIS_ and from .env."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="THESIS_", env_file=".env", extra="ignore")

    db_path: Path = Path("data/thesis.db")
    cache_dir: Path = Path("data/cache")
    papers_dir: Path | None = None
    monthly_cap_eur: float = 0.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
