from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[4]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_ENV: str = "local"
    DATABASE_URL: str = "postgresql+asyncpg://tablepilot:tablepilot@localhost:5433/tablepilot"
    TEST_DATABASE_URL: str = (
        "postgresql+asyncpg://tablepilot:tablepilot@localhost:5433/tablepilot_test"
    )
    PUBLIC_APP_URL: str = "http://localhost:3000"
    NEXT_PUBLIC_API_URL: str = "http://localhost:8000/v1"
    SESSION_SECRET: str = "local-dev-secret-change-in-staging-min-32-chars"
    PROVIDER_MODE: str = "fake"
    LOG_LEVEL: str = "INFO"
    DEMO_CLOCK_ENABLED: bool = True
    GEMINI_API_KEY: str | None = None
    GEMINI_MODEL: str = "gemini-helium"

    @property
    def is_production(self) -> bool:
        return self.APP_ENV.lower() == "production"

    @property
    def demo_features_enabled(self) -> bool:
        return not self.is_production and self.DEMO_CLOCK_ENABLED

    @property
    def gemini_configured(self) -> bool:
        return bool(self.GEMINI_API_KEY and self.GEMINI_API_KEY.strip())


def get_settings() -> Settings:
    return Settings()
