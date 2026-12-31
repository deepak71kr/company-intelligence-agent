"""Settings, read from environment variables or a local .env file."""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")

    database_url: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    google_service_account_json: SecretStr | None = None
    sheet_id: str | None = None
    pipeline_token: SecretStr | None = None

    # Optional. A GitHub token with no permissions gives us our own request limit, instead of
    # sharing one with every other app on the same host.
    github_token: SecretStr | None = None
    # Optional. Wikimedia asks automated clients to say where they can be contacted.
    contact_url: str | None = None

    # Free-tier models. Change these without touching the code if a provider renames one.
    gemini_model: str = "gemini-3.5-flash-lite"
    groq_model: str = "openai/gpt-oss-120b"

    browser_timeout_seconds: float = 60


@lru_cache
def get_settings() -> Settings:
    return Settings()
