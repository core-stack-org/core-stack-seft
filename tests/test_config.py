import pytest

from app.config import Settings


def test_comma_separated_values_become_lists(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASK_PLATFORM_KEYS", "key1, key2")
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:3000")

    settings = Settings(_env_file=None)

    assert settings.ask_platform_keys == ["key1", "key2"]
    assert settings.cors_origins == ["http://localhost:3000"]


def test_secrets_are_hidden_when_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORE_STACK_API_KEY", "very-secret")

    settings = Settings(_env_file=None)

    assert "very-secret" not in repr(settings)
