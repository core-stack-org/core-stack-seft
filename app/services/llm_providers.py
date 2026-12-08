"""Holds one client per configured LLM provider and picks one per request."""

from app.api.errors import AppError
from app.config import Settings
from app.services.llm_service import ClaudeLlm, GeminiLlm, LlmService


class LlmProviders:
    def __init__(self, settings: Settings) -> None:
        # A provider is offered only when its API key is set
        self._all: dict[str, LlmService] = {}
        if settings.gemini_api_key:
            self._all["gemini"] = GeminiLlm(settings)
        if settings.anthropic_api_key:
            self._all["claude"] = ClaudeLlm(settings)
        self.default = settings.llm_default_provider

    def get(self, name: str | None) -> LlmService:
        """The named provider, or the default one when no name is given."""
        name = name or self.default
        llm = self._all.get(name)
        if llm is None:
            raise AppError("provider_unavailable", 422, f"The {name} provider is not configured")
        return llm

    async def close(self) -> None:
        for llm in self._all.values():
            await llm.close()
