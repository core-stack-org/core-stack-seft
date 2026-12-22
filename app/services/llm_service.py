"""The only module that talks to LLM APIs. One class per provider, same method on each."""

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol, TypeVar

import anthropic
import httpx2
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
from app.services.citations import WebPage

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# One message of the conversation: earlier questions and answers, then the new question last
Message = tuple[Literal["user", "assistant"], str]

# Outside the question's tags: it comes from the server, not the question
SEARCH_UNAVAILABLE = (
    "(Server note: web search is not available right now. If the question needs it, say in one "
    "short sentence that you could not search the web, and answer from the other sources. Do "
    "not write that you searched.)"
)

_MAX_PAUSES = 3  # a turn with web searches that the API pauses is continued this many times


@dataclass
class Structured[R: BaseModel]:
    """The reply, and what web search found while writing it."""

    output: R
    searches: int = 0
    pages: list[WebPage] = field(default_factory=list)


class LlmService(Protocol):
    """What the rest of the app may use; it never needs to know which provider it has."""

    provider: str
    model: str

    async def structured(
        self,
        system: str,
        messages: list[Message],
        output: type[T],
        max_tokens: int,
        search: bool = False,
    ) -> Structured[T]:
        """One call whose reply must match `output`. Raises ValueError if it doesn't. With
        `search`, the model may search the web; the pages it found come back too."""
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
        # The basic search tool: the newer one, which filters results with code first, failed
        # in tests (2026-12-21, docs/DECISIONS.md)
        self._search_tool = {
            "type": "web_search_20250305",
            "name": "web_search",
            "max_uses": settings.llm_search_max_uses,
            "user_location": {"type": "approximate", "country": "IN"},
        }

    async def structured(
        self,
        system: str,
        messages: list[Message],
        output: type[T],
        max_tokens: int,
        search: bool = False,
    ) -> Structured[T]:
        conversation: list[Any] = list(_claude_messages(messages))
        tools = {"tools": [self._search_tool]} if search else {}
        searches, pages = 0, []
        for _ in range(_MAX_PAUSES + 1):
            started = time.monotonic()
            try:
                # The raw response, so the stop reason is read before the reply is parsed: a
                # reply cut off by max_tokens would otherwise surface only as "Invalid JSON: EOF"
                raw = await self._client.beta.messages.with_raw_response.parse(
                    model=self.model,
                    max_tokens=max_tokens,
                    system=system,
                    messages=conversation,
                    output_format=output,
                    output_config={"effort": self._effort},
                    # If the model declines, the API retries on a fallback model in the same call
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",
                    **tools,  # type: ignore[arg-type]
                )
                body = await raw.json()
            except anthropic.APIError as exc:
                raise _unreachable("Claude", exc) from exc
            if not isinstance(body, dict):
                raise ValueError("the API returned an unexpected response")
            usage = body.get("usage") or {}
            stop = body.get("stop_reason")
            done = (usage.get("server_tool_use") or {}).get("web_search_requests") or 0
            searches += done
            pages += _claude_pages(body.get("content") or [])
            logger.info(
                "llm call provider=claude model=%s input_tokens=%s output_tokens=%s "
                "web_searches=%s seconds=%.1f stop=%s",
                body.get("model"),
                usage.get("input_tokens"),
                usage.get("output_tokens"),
                done,
                time.monotonic() - started,
                stop,
            )
            if stop != "pause_turn":
                break
            # A long search turn is paused: send it back as it is and the API goes on with it
            conversation.append({"role": "assistant", "content": body.get("content") or []})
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
        return Structured(result, searches, pages)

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
        self,
        system: str,
        messages: list[Message],
        output: type[T],
        max_tokens: int,
        search: bool = False,
    ) -> Structured[T]:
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
                    tools=[types.Tool(google_search=types.GoogleSearch())] if search else None,
                ),
            )
        except errors.APIError as exc:
            if search and exc.code == 429:
                # Google Search has its own quota; without it the question can still be answered
                logger.warning("Gemini refused web search (%s); answering without it", exc.status)
                # Told so, or the model writes as if it had searched and found nothing
                role, text = messages[-1]
                told = [*messages[:-1], (role, f"{text}\n\n{SEARCH_UNAVAILABLE}")]
                return await self.structured(system, told, output, max_tokens, search=False)
            raise _unreachable("Gemini", exc) from exc
        usage = response.usage_metadata
        candidate = response.candidates[0] if response.candidates else None
        finish = candidate.finish_reason if candidate else None
        grounding = candidate.grounding_metadata if candidate else None
        searches = len(grounding.web_search_queries or []) if grounding else 0
        logger.info(
            "llm call provider=gemini model=%s input_tokens=%s output_tokens=%s "
            "thinking_tokens=%s web_searches=%s seconds=%.1f stop=%s",
            response.model_version,
            usage.prompt_token_count if usage else None,
            usage.candidates_token_count if usage else None,
            usage.thoughts_token_count if usage else None,
            searches,
            time.monotonic() - started,
            finish,
        )
        if finish != types.FinishReason.STOP or not response.text:
            blocked = response.prompt_feedback.block_reason if response.prompt_feedback else None
            raise ValueError(f"the model stopped with {blocked or finish!r}")
        # Validate here rather than use response.parsed: the SDK hides validation errors there,
        # and the retry in diagnosis.py needs the reason. ValidationError is a ValueError.
        result = output.model_validate_json(response.text)
        return Structured(result, searches, await _gemini_pages(grounding))

    async def close(self) -> None:
        await self._client.aio.aclose()


def _claude_pages(content: list[Any]) -> list[WebPage]:
    """The pages in Claude's web search results."""
    pages = []
    for block in content:
        results = block.get("content") if block.get("type") == "web_search_tool_result" else None
        if isinstance(results, list):  # an error is an object, not a list
            pages += [
                WebPage(url=r["url"], title=r.get("title"), date=_page_date(r.get("page_age")))
                for r in results
                if r.get("type") == "web_search_result" and r.get("url")
            ]
    return pages


_DAYS_AGO = re.compile(r"(\d+) days? ago")


def _page_date(age: str | None) -> str | None:
    """Claude gives a page's age as a date ("June 5, 2020") or as "1068 days ago"; the second
    becomes a date (YYYY-MM-DD), as the age only holds on the day of the search."""
    match = _DAYS_AGO.fullmatch((age or "").strip())
    if match:
        return (datetime.now(UTC).date() - timedelta(days=int(match.group(1)))).isoformat()
    return age or None


_GOOGLE_REDIRECT = "vertexaisearch.cloud.google.com"


async def _gemini_pages(grounding: types.GroundingMetadata | None) -> list[WebPage]:
    """The pages Gemini's searches found. Gemini gives Google's redirect links; each is followed
    once to the page's own link, so both providers give links to the pages themselves."""
    chunks = (
        [c.web for c in (grounding.grounding_chunks or []) if c.web and c.web.uri]
        if grounding
        else []
    )
    if not chunks:
        return []
    async with httpx2.AsyncClient(timeout=10, follow_redirects=False) as client:

        async def page(web: types.GroundingChunkWeb) -> WebPage:
            link = web.uri or ""
            url = link
            if _GOOGLE_REDIRECT in link:
                try:
                    response = await client.get(link)
                    url = response.headers.get("location") or link
                except httpx2.HTTPError:
                    logger.warning("could not follow Gemini's link for %s", web.domain)
            return WebPage(url=url, title=web.title, aliases=(link,) if url != link else ())

        return list(await asyncio.gather(*(page(web) for web in chunks)))
