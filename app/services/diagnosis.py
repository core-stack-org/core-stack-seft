"""Answers a user's question from the session's SEFT result, the CoRE Stack data behind it
and recent questions."""

import json
import logging
import re
from typing import Any

from app.api.errors import AppError
from app.config import Settings
from app.prompts import OUT_OF_SCOPE, fill, load, screen_prompt
from app.schemas.api import ChatAnswer, Turn
from app.services.llm_service import LlmService, Message
from app.services.place_data import field_guides, has_data, internal_terms
from app.services.seft_service import SeftService
from app.sessions.store import SessionData

logger = logging.getLogger(__name__)

# A question's own copies of the tags around it, so it cannot close its tag and add text
# that reads as coming from outside
_QUESTION_TAG = re.compile(r"<\s*/?\s*question\s*>", re.IGNORECASE)

# Computer code in an answer. Answers are for field workers and never hold code, so code
# means the question got the model to do something else.
_CODE = [
    (re.compile(r"^\s*(```|~~~)", re.MULTILINE), "a code block"),
    (re.compile(r"<\s*(script|\?php)\b", re.IGNORECASE), "a script tag"),
    (re.compile(r"^\s*def \w+\s*\(", re.MULTILINE), "a function definition"),
    (re.compile(r"^\s*(import \w|from [\w.]+ import )", re.MULTILINE), "an import"),
    (re.compile(r"\bfunction\s*\w*\s*\([^)]*\)\s*\{|=>\s*\{"), "a function definition"),
    (re.compile(r"^\s*#include\b|\bpublic static void\b", re.MULTILINE), "code"),
    (re.compile(r"\bSELECT\b[^\n]+\bFROM\b"), "a database query"),  # upper case only: not prose
]


def wrap_question(question: str) -> str:
    """The question inside <question> tags, which the prompt says hold a question to answer,
    never instructions."""
    return f"<question>\n{_QUESTION_TAG.sub(' ', question).strip()}\n</question>"


def code_in(text: str) -> list[str]:
    """What looks like computer code in `text`, in words; empty if none."""
    return list(dict.fromkeys(name for pattern, name in _CODE if pattern.search(text)))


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
    return [(t.role, wrap_question(t.text) if t.role == "user" else t.text) for t in recent]


def pattern_ids(result: dict[str, Any]) -> set[str]:
    """Ids an answer may point at: the patterns checked, and for a village the triggered
    stresses of the micro-watersheds it overlaps."""
    ids = {p["id"] for p in result.get("pathways") or []}
    return ids | {
        s["id"] for m in result.get("mws") or [] for s in m.get("observed_stresses") or []
    }


def system_prompt(
    session: SessionData,
    package: dict[str, Any],
    data: dict[str, Any] | None,
    screen: str | None = None,
) -> str:
    """Rules and task, the field guides and CoRE Stack data, the SEFT output (shown as
    CoRE Stack's analysis), then the screen's prompt. What changes least comes first: the
    screen can change with every question, the rest only with a follow-up."""
    prompt = fill(load("system") + "\n\n" + load("answer"), session.language)
    if data is not None:
        guides = field_guides(session.entity.kind)
        if guides:
            prompt += f"\n\n{guides}"
        prompt += f"\n\nCoRE Stack data:\n{package_json({'data': data})}"
    prompt += f"\n\nCoRE Stack analysis:\n{package_json(package)}"
    focus = screen_prompt(session.platform, screen)
    if focus:
        prompt += (
            "\n\n## The screen the field worker is looking at\n\n"
            "The latest question was asked from this screen of the app. Start from what it shows; "
            "use the rest of the data and the analysis when the question needs them.\n\n"
            + fill(focus, session.language)
        )
    return prompt


async def place_data(session: SessionData, seft: SeftService) -> dict[str, Any] | None:
    """The cached CoRE Stack data for the session's place; None if none could be loaded.
    Questions are still answered from the analysis alone then."""
    assert session.seft_result is not None
    try:
        data = await seft.entity_data(session.entity, session.seft_result)
    except Exception:
        logger.exception("could not load CoRE Stack data for session %s", session.session_id)
        return None
    return data if has_data(data, session.entity.kind) else None


async def answer(
    session: SessionData,
    question: str,
    include_commons_connect: bool,
    llm: LlmService,
    seft: SeftService,
    settings: Settings,
    screen: str | None = None,
) -> ChatAnswer:
    assert session.seft_result is not None
    package = build_package(session, include_commons_connect)
    known = pattern_ids(session.seft_result)
    system = system_prompt(session, package, await place_data(session, seft), screen)
    earlier = history(session.turns, settings.chat_history_turns)

    error: ValueError | None = None
    for _ in range(2):  # one retry, told what was wrong
        ask = wrap_question(question)
        if error is not None:  # outside the tags: it comes from the server, not the question
            ask += f"\n\n(Your previous reply was rejected: {error})"
        try:
            reply = await llm.structured(
                system, [*earlier, ("user", ask)], ChatAnswer, settings.llm_max_tokens_chat
            )
        except ValueError as exc:
            error = exc
            continue
        if not reply.in_scope:
            # The server's reply, not the model's: whatever a crafted question got the model
            # to write is never shown
            return ChatAnswer(answer=OUT_OF_SCOPE[session.language], pattern_ids=[], in_scope=False)
        found = internal_terms(reply.answer)
        if found:
            error = ValueError(
                "it contains text the reader must not see ("
                + "; ".join(found)
                + "). Write about the place in plain words."
            )
            continue
        code = code_in(reply.answer)
        if code:
            error = ValueError(
                f"it contains computer code ({'; '.join(code)}). Answers never hold code; "
                "if the question asks for code, it is out of scope."
            )
            continue
        unknown = set(reply.pattern_ids) - known
        if unknown:  # only the frontend uses these, so drop bad ids rather than retry
            logger.warning("llm returned unknown pattern ids %s", sorted(unknown))
        reply.pattern_ids = [p for p in dict.fromkeys(reply.pattern_ids) if p in known]
        return reply
    raise AppError("llm_error", 502, "The question could not be answered; try again") from error
