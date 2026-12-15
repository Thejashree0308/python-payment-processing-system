from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str
    redis_url: str = "redis://localhost:6379/0"
    api_key: SecretStr | None = Field(
        default=None,
        validation_alias="PAYMENT_API_KEY",
    )
    environment: str = "development"
    log_level: str = "INFO"
    idempotency_ttl_seconds: int = Field(default=86_400, gt=0)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
