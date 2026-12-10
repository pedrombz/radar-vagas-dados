"""Typed configuration and YAML profile/source loaders."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _find_project_root() -> Path:
    current = Path(__file__).resolve()
    for parent in [current, *current.parents]:
        if (parent / "config").is_dir() or (parent / "pyproject.toml").is_file():
            return parent
    return Path.cwd()


PROJECT_ROOT = _find_project_root()


class Settings(BaseSettings):
    """Runtime settings loaded from .env and environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Telegram Bot
    telegram_bot_token: str = Field(default="")
    telegram_chat_id: str = Field(default="")

    # Optional Gemini AI enrichment
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-3.5-flash")
    ai_summary_enabled: bool = Field(default=True)

    # Optional Adzuna Brazil API & GitHub Token
    adzuna_app_id: str = Field(default="")
    adzuna_app_key: str = Field(default="")
    github_token: str = Field(default="")

    # Automatic monitoring schedule
    monitor_enabled: bool = Field(default=True)
    monitor_interval_minutes: int = Field(default=120, ge=5, le=1440)
    monitor_active_start_hour: int = Field(default=8, ge=0, le=23)
    monitor_active_end_hour: int = Field(default=21, ge=0, le=23)
    monitor_timezone: str = Field(default="America/Sao_Paulo")
    max_jobs_per_push: int = Field(default=8, ge=1, le=30)
    min_match_score: int = Field(default=55, ge=1, le=100)

    data_dir: Path = Field(default=Path("data"))
    config_dir: Path = Field(default=PROJECT_ROOT / "config")

    @property
    def resolved_data_dir(self) -> Path:
        path = self.data_dir if self.data_dir.is_absolute() else PROJECT_ROOT / self.data_dir
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def db_path(self) -> Path:
        return self.resolved_data_dir / "radar_vagas.db"

    @property
    def telegram_configured(self) -> bool:
        return bool(self.telegram_bot_token.strip() and self.telegram_chat_id.strip())

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key.strip() and self.ai_summary_enabled)

    @property
    def adzuna_configured(self) -> bool:
        return bool(self.adzuna_app_id.strip() and self.adzuna_app_key.strip())

    def load_yaml(self, filename: str) -> dict[str, Any]:
        path = self.config_dir / filename
        if not path.exists():
            return {}
        with path.open("r", encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}

    def load_profile(self) -> dict[str, Any]:
        return self.load_yaml("profile.yaml")

    def load_sources(self) -> dict[str, Any]:
        return self.load_yaml("sources.yaml")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
