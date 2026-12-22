"""ClaudeLlm against a fake Messages API (httpx2 mock transport); no network calls."""

import asyncio
import json
from typing import Any

import anthropic
import httpx2 as httpx
import pytest

from app.config import Settings
from app.schemas.api import ChatAnswer
from app.services.llm_service import ClaudeLlm

REPLY = {"answer": "Water fell.", "pattern_ids": [], "in_scope": True}


def claude_replying(stop_reason: str, text: str) -> ClaudeLlm:
    """A ClaudeLlm whose API answers every call with one message."""

    def answer(request: httpx.Request) -> httpx.Response:
        content: list[dict[str, Any]] = [{"type": "thinking", "thinking": "...", "signature": "s"}]
        if text:
            content.append({"type": "text", "text": text})
        return httpx.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-test",
                "content": content,
                "stop_reason": stop_reason,
                "stop_sequence": None,
                "usage": {"input_tokens": 100, "output_tokens": 50},
            },
        )

    llm = ClaudeLlm(Settings(_env_file=None, anthropic_api_key="test"))
    llm._client = anthropic.AsyncAnthropic(
        api_key="test", http_client=httpx.AsyncClient(transport=httpx.MockTransport(answer))
    )
    return llm


def ask(llm: ClaudeLlm) -> ChatAnswer:
    return asyncio.run(llm.structured("system", [("user", "hi")], ChatAnswer, 8000)).output


def test_reply_cut_off_by_max_tokens_says_so() -> None:
    llm = claude_replying("max_tokens", '{"answer": "Water fe')

    with pytest.raises(ValueError, match="used all 8000 output tokens"):
        ask(llm)


def test_thinking_only_reply_says_so() -> None:
    with pytest.raises(ValueError, match="used all 8000 output tokens"):
        ask(claude_replying("max_tokens", ""))


def test_complete_reply_is_parsed() -> None:
    output = ask(claude_replying("end_turn", json.dumps(REPLY)))

    assert output == ChatAnswer(**REPLY)


def test_complete_reply_of_the_wrong_shape_is_a_value_error() -> None:
    with pytest.raises(ValueError):
        ask(claude_replying("end_turn", '{"answer": "only one"}'))


def test_a_paused_search_turn_is_continued_and_its_pages_kept() -> None:
    found = {
        "type": "web_search_result",
        "url": "https://a.org/r",
        "title": "R",
        "page_age": "2020",
    }
    turns = [
        (
            "pause_turn",
            [
                {
                    "type": "server_tool_use",
                    "id": "s1",
                    "name": "web_search",
                    "input": {"query": "q"},
                },
                {"type": "web_search_tool_result", "tool_use_id": "s1", "content": [found]},
            ],
        ),
        ("end_turn", [{"type": "text", "text": json.dumps(REPLY)}]),
    ]
    sent: list[dict[str, Any]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        stop, content = turns[len(sent) - 1]
        usage = {
            "input_tokens": 1,
            "output_tokens": 1,
            "server_tool_use": {"web_search_requests": 1},
        }
        return httpx.Response(
            200,
            json={
                "id": "m",
                "type": "message",
                "role": "assistant",
                "model": "claude-test",
                "content": content,
                "stop_reason": stop,
                "stop_sequence": None,
                "usage": usage,
            },
        )

    llm = ClaudeLlm(Settings(_env_file=None, anthropic_api_key="test", llm_search_max_uses=4))
    llm._client = anthropic.AsyncAnthropic(
        api_key="test", http_client=httpx.AsyncClient(transport=httpx.MockTransport(answer))
    )
    result = asyncio.run(llm.structured("s", [("user", "hi")], ChatAnswer, 8000, search=True))

    assert result.output == ChatAnswer(**REPLY)
    assert (result.searches, [p.url for p in result.pages]) == (2, ["https://a.org/r"])
    assert sent[0]["tools"][0]["type"] == "web_search_20250305"
    assert sent[0]["tools"][0]["max_uses"] == 4
    assert sent[1]["messages"][-1] == {"role": "assistant", "content": turns[0][1]}


def test_no_tools_without_search() -> None:
    sent: list[dict[str, Any]] = []
    llm = claude_replying("end_turn", json.dumps(REPLY))
    transport = llm._client._client._transport  # type: ignore[attr-defined]
    real = transport.handle_async_request

    async def spy(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return await real(request)

    transport.handle_async_request = spy
    ask(llm)

    assert "tools" not in sent[0]


def test_gemini_without_search_quota_answers_without_search_and_is_told() -> None:
    from google.genai import errors

    from app.services.llm_service import SEARCH_UNAVAILABLE, GeminiLlm

    llm = GeminiLlm(Settings(_env_file=None, gemini_api_key="test"))
    calls: list[Any] = []

    async def generate_content(**kwargs: Any) -> Any:
        calls.append(kwargs)
        if kwargs["config"].tools:
            raise errors.ClientError(429, {"error": {"status": "RESOURCE_EXHAUSTED"}})
        raise RuntimeError("stop here")  # the second call is all this test needs

    llm._client.aio.models.generate_content = generate_content  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="stop here"):
        asyncio.run(
            llm.structured("s", [("user", "<question>q</question>")], ChatAnswer, 100, True)
        )

    assert [bool(c["config"].tools) for c in calls] == [True, False]
    assert calls[1]["contents"][-1].parts[0].text.endswith(SEARCH_UNAVAILABLE)
