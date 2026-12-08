"""Answers a user's question from the session's SEFT result and recent questions."""

import json
import logging
from typing import Any

from app.api.errors import AppError
from app.config import Settings
from app.prompts import fill, load
from app.schemas.api import ChatAnswer, Turn
from app.services.llm_service import LlmService, Message
from app.sessions.store import SessionData

logger = logging.getLogger(__name__)


def build_package(session: SessionData, include_commons_connect: bool) -> dict[str, Any]:
    """SEFT's raw result with answers applied, minus what the LLM must not use."""
    result = session.seft_result
    assert result is not None
    package = {k: v for k, v in result.items() if k != "commons_connect" or include_commons_connect}
    package["interventions"] = [
        i for i in result.get("interventions", []) if i.get("fit") != "not suited"
    ]
    package["questions"] = [
        q for q in result.get("questions", []) if q.get("applies") or q["id"] in session.answers
    ]
    package["answers"] = answers_as_text(session)
    return package


def answers_as_text(session: SessionData) -> list[dict[str, str]]:
    """The follow-up answers given so far, as question text and option label."""
    return [
        {
            "question": q.text,
            "answer": next(
                (o.label for o in q.options if o.id == session.answers[qid]),
                session.answers[qid],
            ),
        }
        for qid, q in session.answered_questions.items()
        if qid in session.answers
    ]


def package_json(package: dict[str, Any]) -> str:
    """Compact JSON: no spaces after "," and ":" (about 5% fewer tokens than the default)."""
    return json.dumps(package, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def history(turns: list[Turn], pairs: int) -> list[Message]:
    """The last `pairs` question+answer pairs, oldest first."""
    recent = turns[-2 * pairs :] if pairs > 0 else []
    return [(t.role, t.text) for t in recent]


def system_prompt(session: SessionData, package: dict[str, Any]) -> str:
    """Rules, task, the SEFT output, then the LLM opinion if there is one.
    Same text for every question until a follow-up."""
    rules = fill(load("system") + "\n\n" + load("answer"), session.language)
    prompt = f"{rules}\n\nSEFT output:\n{package_json(package)}"
    if session.llm_opinion is not None:
        prompt += (
            "\n\nLLM opinion (a second view; where it differs from the SEFT output, "
            "the SEFT output is correct):\n"
            f"Independent assessment:\n{session.llm_opinion.independent_assessment}\n\n"
            f"Review of SEFT:\n{session.llm_opinion.seft_review}"
        )
    return prompt


async def answer(
    session: SessionData,
    question: str,
    include_commons_connect: bool,
    llm: LlmService,
    settings: Settings,
) -> ChatAnswer:
    package = build_package(session, include_commons_connect)
    known = {p["id"] for p in package.get("pathways", [])}
    system = system_prompt(session, package)
    earlier = history(session.turns, settings.chat_history_turns)

    error: ValueError | None = None
    for _ in range(2):  # one retry, told what was wrong
        ask = (
            question
            if error is None
            else f"{question}\n\n(Your previous reply was rejected: {error})"
        )
        try:
            reply = await llm.structured(
                system, [*earlier, ("user", ask)], ChatAnswer, settings.llm_max_tokens_chat
            )
        except ValueError as exc:
            error = exc
            continue
        unknown = set(reply.pattern_ids) - known
        if unknown:  # only the frontend uses these, so drop bad ids rather than retry
            logger.warning("llm returned unknown pattern ids %s", sorted(unknown))
        reply.pattern_ids = [p for p in dict.fromkeys(reply.pattern_ids) if p in known]
        if not reply.in_scope:
            reply.pattern_ids = []
        return reply
    raise AppError("llm_error", 502, "The question could not be answered; try again") from error
