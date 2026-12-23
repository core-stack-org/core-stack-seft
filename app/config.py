"""All settings, read from environment variables and the local .env file."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")

    # SEFT
    core_stack_api_key: SecretStr | None = None
    core_seft_data: Path = Path(".seft-data")

    # Login: the CoRE Stack backend that checks users' tokens for /diagnose. Without both, no
    # question is answered
    core_stack_auth_url: str = ""  # e.g. http://127.0.0.1:8001, without the path
    core_stack_platform_key: SecretStr | None = None
    core_stack_auth_timeout_s: int = 10

    # API
    ask_platform_keys: Annotated[list[str], NoDecode] = []
    cors_origins: Annotated[list[str], NoDecode] = []
    rate_limit_per_min: int = 20
    log_level: str = "INFO"

    # Saved chats: the CoRE Stack backend's Postgres. Without db_name, chats are not saved
    db_host: str = "127.0.0.1"
    db_port: int = 5432
    db_name: str = ""
    db_user: str = ""
    db_password: SecretStr | None = None

    # Sessions and workers
    redis_url: str = "redis://localhost:6379/0"
    session_ttl_s: int = 86400  # a session leaves memory after this long without use
    seft_pool_workers: int = 2

    # LLM: shared
    llm_default_provider: Literal["gemini", "claude"] = "gemini"  # used when /diagnose names none
    llm_max_tokens_chat: int = 16000  # per answer; Gemini counts its thinking tokens in this too
    llm_timeout_s: int = 120  # an answer that searches the web can take a minute
    # Web search in /diagnose: searches the model may make for one question, and questions
    # with a search per user per day (India's date)
    llm_search_max_uses: int = 5
    llm_search_daily_limit: int = 20
    chat_history_turns: int = 4  # earlier question+answer pairs sent with each new question

    # LLM: Claude
    anthropic_api_key: SecretStr | None = None
    claude_model: str = "claude-sonnet-5-5"
    claude_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"  # thinking depth

    # LLM: Gemini
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_thinking_level: Literal["minimal", "low", "medium", "high"] = "low"

    seft_download_workers: int = (
        1  # downloads in parallel; 1 keeps a district's files from being written twice at once
    )
    seft_download_timeout_s: int = 1800
    download_retry_after_s: int = 300  # a failed download starts again on a GET after this long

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
