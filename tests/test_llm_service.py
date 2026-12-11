"""ClaudeLlm against a fake Messages API (httpx2 mock transport); no network calls."""

import asyncio
import json
from typing import Any

import anthropic
import httpx2 as httpx
import pytest

from app.config import Settings
from app.schemas.api import OpinionOutput
from app.services.llm_service import ClaudeLlm

REPLY = {"independent_assessment": "Water fell.", "core_stack_review": "I agree."}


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


def ask(llm: ClaudeLlm) -> OpinionOutput:
    return asyncio.run(llm.structured("system", [("user", "hi")], OpinionOutput, 8000))


def test_reply_cut_off_by_max_tokens_says_so() -> None:
    llm = claude_replying("max_tokens", '{"independent_assessment": "Water fe')

    with pytest.raises(ValueError, match="used all 8000 output tokens"):
        ask(llm)


def test_thinking_only_reply_says_so() -> None:
    with pytest.raises(ValueError, match="used all 8000 output tokens"):
        ask(claude_replying("max_tokens", ""))


def test_complete_reply_is_parsed() -> None:
    output = ask(claude_replying("end_turn", json.dumps(REPLY)))

    assert output == OpinionOutput(**REPLY)


def test_complete_reply_of_the_wrong_shape_is_a_value_error() -> None:
    with pytest.raises(ValueError):
        ask(claude_replying("end_turn", '{"independent_assessment": "only one"}'))
