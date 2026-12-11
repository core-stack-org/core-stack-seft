"""The only module that talks to LLM APIs. One class per provider, same method on each."""

import logging
import time
from typing import Literal, Protocol, TypeVar

import anthropic
from anthropic.types.beta import (
    BetaAssistantMessageParam,
    BetaMessageParam,
    BetaUserMessageParam,
)
from google import genai
from google.genai import errors, types
from pydantic import BaseModel

from app.api.errors import AppError
from app.config import Settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# One message of the conversation: earlier questions and answers, then the new question last
Message = tuple[Literal["user", "assistant"], str]


class LlmService(Protocol):
    """What the rest of the app may use; it never needs to know which provider it has."""

    provider: str
    model: str

    async def structured(
        self, system: str, messages: list[Message], output: type[T], max_tokens: int
    ) -> T:
        """One call whose reply must match `output`. Raises ValueError if it doesn't."""
        ...

    async def close(self) -> None: ...


def _unreachable(provider: str, exc: Exception) -> AppError:
    logger.exception("%s API call failed", provider)
    return AppError("llm_error", 502, "The language model could not be reached")


def _claude_messages(messages: list[Message]) -> list[BetaMessageParam]:
    return [
        BetaUserMessageParam(role="user", content=text)
        if role == "user"
        else BetaAssistantMessageParam(role="assistant", content=text)
        for role, text in messages
    ]


class ClaudeLlm:
    provider = "claude"

    def __init__(self, settings: Settings) -> None:
        key = settings.anthropic_api_key
        self._client = anthropic.AsyncAnthropic(
            api_key=key.get_secret_value() if key else None,
            timeout=settings.llm_timeout_s,
            max_retries=2,
        )
        self.model = settings.claude_model
        self._effort = settings.claude_effort

    async def structured(
        self, system: str, messages: list[Message], output: type[T], max_tokens: int
    ) -> T:
        started = time.monotonic()
        try:
            # The raw response, so the stop reason is read before the reply is parsed: a reply
            # cut off by max_tokens would otherwise surface only as "Invalid JSON: EOF ..."
            raw = await self._client.beta.messages.with_raw_response.parse(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=_claude_messages(messages),
                output_format=output,
                output_config={"effort": self._effort},
                # If the model declines, the API retries on a fallback model in the same call
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
            body = await raw.json()
        except anthropic.APIError as exc:
            raise _unreachable("Claude", exc) from exc
        if not isinstance(body, dict):
            raise ValueError("the API returned an unexpected response")
        usage = body.get("usage") or {}
        stop = body.get("stop_reason")
        logger.info(
            "llm call provider=claude model=%s input_tokens=%s output_tokens=%s "
            "seconds=%.1f stop=%s",
            body.get("model"),
            usage.get("input_tokens"),
            usage.get("output_tokens"),
            time.monotonic() - started,
            stop,
        )
        if stop == "max_tokens":
            raise ValueError(
                f"the model used all {max_tokens} output tokens (thinking included) "
                "before finishing its reply"
            )
        if stop != "end_turn":
            raise ValueError(f"the model stopped with {stop!r}")
        # A complete reply that does not fit `output` raises ValidationError (a ValueError)
        parsed = (await raw.parse()).parsed_output
        if parsed is None:
            raise ValueError("the model's reply had no structured output")
        result: T = parsed
        return result

    async def close(self) -> None:
        await self._client.close()


class GeminiLlm:
    provider = "gemini"

    def __init__(self, settings: Settings) -> None:
        key = settings.gemini_api_key
        self._client = genai.Client(
            api_key=key.get_secret_value() if key else None,
            http_options=types.HttpOptions(
                timeout=settings.llm_timeout_s * 1000,  # this SDK counts in milliseconds
                retry_options=types.HttpRetryOptions(attempts=3),
            ),
        )
        self.model = settings.gemini_model
        self._thinking = types.ThinkingLevel(settings.gemini_thinking_level.upper())

    async def structured(
        self, system: str, messages: list[Message], output: type[T], max_tokens: int
    ) -> T:
        started = time.monotonic()
        try:
            response = await self._client.aio.models.generate_content(
                model=self.model,
                contents=[
                    # Gemini calls the assistant role "model"
                    types.Content(
                        role="model" if role == "assistant" else "user",
                        parts=[types.Part(text=text)],
                    )
                    for role, text in messages
                ],
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    max_output_tokens=max_tokens,
                    response_mime_type="application/json",
                    # Plain JSON Schema from pydantic; the older response_schema takes a subset
                    response_json_schema=output.model_json_schema(),
                    thinking_config=types.ThinkingConfig(thinking_level=self._thinking),
                ),
            )
        except errors.APIError as exc:
            raise _unreachable("Gemini", exc) from exc
        usage = response.usage_metadata
        candidate = response.candidates[0] if response.candidates else None
        finish = candidate.finish_reason if candidate else None
        logger.info(
            "llm call provider=gemini model=%s input_tokens=%s output_tokens=%s "
            "thinking_tokens=%s seconds=%.1f stop=%s",
            response.model_version,
            usage.prompt_token_count if usage else None,
            usage.candidates_token_count if usage else None,
            usage.thoughts_token_count if usage else None,
            time.monotonic() - started,
            finish,
        )
        if finish != types.FinishReason.STOP or not response.text:
            blocked = response.prompt_feedback.block_reason if response.prompt_feedback else None
            raise ValueError(f"the model stopped with {blocked or finish!r}")
        # Validate here rather than use response.parsed: the SDK hides validation errors there,
        # and the retry in diagnosis.py needs the reason. ValidationError is a ValueError.
        return output.model_validate_json(response.text)

    async def close(self) -> None:
        await self._client.aio.aclose()
