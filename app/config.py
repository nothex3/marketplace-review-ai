"""Application settings loaded from environment variables."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "marketplace-review-ai"
    database_url: str = "sqlite:///./data/reviews.db"
    llm_provider: str = "stub"  # stub | openai (OpenAI-compatible HTTP)
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_max_retries: int = 2
    llm_timeout_seconds: float = 30.0  # used by OpenAICompatibleProvider


@lru_cache
def get_settings() -> Settings:
    return Settings()
