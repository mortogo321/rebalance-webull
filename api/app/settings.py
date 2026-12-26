from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Settings from environment variables. The README describes each one."""

    # Error messages end up in the log, so they must not contain the keys
    model_config = SettingsConfigDict(env_ignore_empty=True, hide_input_in_errors=True)

    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    # The time between two checks, in seconds
    CHECK_INTERVAL: int = Field(default=15, ge=1)

    JWT_SECRET: SecretStr = Field(min_length=32)
    # 32 bytes, as hexadecimal digits
    ENCRYPTION_KEY: SecretStr = Field(min_length=64, max_length=64)

    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "rebalance"
    API_DB_PASSWORD: SecretStr


settings = Settings()
