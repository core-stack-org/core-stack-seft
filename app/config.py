"""All settings, read from environment variables and the local .env file."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")

    # SEFT
    core_stack_api_key: SecretStr | None = None
    core_seft_data: Path = Path(".seft-data")

    # API
    ask_platform_keys: Annotated[list[str], NoDecode] = []
    cors_origins: Annotated[list[str], NoDecode] = []
    rate_limit_per_min: int = 20
    log_level: str = "INFO"

    # Sessions and workers
    redis_url: str = "redis://localhost:6379/0"
    session_ttl_s: int = 86400
    seft_pool_workers: int = 2

    # LLM (not used yet)
    anthropic_api_key: SecretStr | None = None
    llm_model: str = "claude-sonnet-5-5"
    llm_max_tokens_diagnosis: int = 4000
    llm_max_tokens_chat: int = 1500
    llm_timeout_s: int = 60
    chat_history_turns: int = 10

    @field_validator("ask_platform_keys", "cors_origins", mode="before")
    @classmethod
    def split_commas(cls, value: object) -> object:
        """Turn "a, b" into ["a", "b"]."""
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()