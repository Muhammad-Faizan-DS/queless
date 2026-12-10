"""Application configuration loaded via Pydantic Settings."""

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Central settings for the QueueLess FastAPI application."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "QueueLess – Smart Waiting Management Platform"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False
    ENVIRONMENT: str = "development"

    # Database URLs (async for I/O endpoints, sync for ML/schema helpers)
    DATABASE_URL: str = f"sqlite+aiosqlite:///{(BASE_DIR / 'queless.db').as_posix()}"
    SYNC_DATABASE_URL: str = f"sqlite:///{(BASE_DIR / 'queless.db').as_posix()}"

    # JWT Security
    SECRET_KEY: str = Field(
        default="queless-dev-secret-key-change-in-production-2026",
        min_length=16,
    )
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 120
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Explicit CORS Origins for frontend apps (never wildcard with credentials)
    CORS_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8080",
    ]

    # ML Model Artifact Path
    ML_ARTIFACT_DIR: Path = BASE_DIR / "artifacts"


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
