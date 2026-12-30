"""Answers a user's question from the session's SEFT result, the CoRE Stack data behind it,
recent questions and, when the model needs it, a web search."""

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from app.api.errors import AppError
from app.config import Settings
from app.prompts import OUT_OF_SCOPE, fill, load, screen_prompt
from app.schemas.api import BASES, Basis, ChatAnswer, SearchInfo, Source, Turn
from app.services.citations import cite
from app.services.llm_service import LlmService, Message
from app.services.place_data import field_guides, has_data, internal_terms
from app.services.search_quota import SearchQuota
from app.services.seft_service import SeftService
from app.sessions.store import SessionData

logger = logging.getLogger(__name__)

# A question's own copies of the tags around it, so it cannot close its tag and add text
# that reads as coming from outside
_QUESTION_TAG = re.compile(r"<\s*/?\s*question\s*>", re.IGNORECASE)

# Computer code in an answer. Answers are for field workers and never hold code, so code
# means the question got the model to do something else. The patterns look for code in any
# language and with or without a code block, but leave alone what proposals hold: "Area = 5 ha",
# "For each village:", "Rs 2,00,000 per pond; labour 400 days;", "the pond's function (storage)".
_M = re.MULTILINE
_NAME = r"[A-Za-z_]\w*"
_NOT_A_LIST_ITEM = r"(?![-*+]\s|\d+[.)]\s)"
_CODE = [
    (re.compile(r"^\s*(```|~~~)", _M), "a code block"),
    (re.compile(r"<\s*(script|\?php)\b", re.IGNORECASE), "a script tag"),
    (re.compile(r"^\s*def \w+\s*\(", _M), "a function definition"),
    (re.compile(r"^\s*(import \w|from [\w.]+ import )", _M), "an import"),
    (re.compile(r"\bfunction\s*\w*\s*\([^)]*\)\s*\{|=>\s*\{"), "a function definition"),
    (re.compile(r"\([\w\s,]*\)\s*=>|\.\w+\(\s*\w+\s*=>"), "a function definition"),
    (re.compile(r"\blambda\s*\w*(\s*,\s*\w+)*\s*:"), "a function definition"),
    (re.compile(r"^\s*" + _NAME + r"\s*<-\s*\S", _M), "an assignment"),  # R
    (re.compile(r"^\s*#include\b|\bpublic static void\b", _M), "code"),
    (re.compile(r"\bSELECT\b[^\n]+\bFROM\b"), "a database query"),  # upper case only: not prose
    # A loop or a branch: Python's needs a deeper line after it, so a prose line ending in
    # a colon is not one
    (re.compile(r"\bfor\s+\w+\s+in\s+(range|enumerate|zip)\s*\("), "a loop"),
    (
        re.compile(r"\bfor\s*\(\s*(int|let|var|const)?\s*\w+\s*=|\bwhile\s*\([^)\n]*[<>=!]"),
        "a loop",
    ),
    (
        re.compile(r"^([ \t]*)(for \w+ in .+|while .+|if .+|elif .+|else):[ \t]*\n\1[ \t]+\S", _M),
        "a loop or a branch",
    ),
    # Statements
    (re.compile(r"\b(print|printf|puts|input|range|len|int|str)\(|console\.log\s*\("), "a call"),
    (re.compile(r"\.(append|push)\("), "a call"),
    (re.compile(r"^[ \t]*return\s+\S*[()\[\]+*/=,]|^[ \t]*return[ \t]*;?[ \t]*$", _M), "a return"),
    (re.compile(rf"\b{_NAME}\s*,\s*{_NAME}\s*=\s*{_NAME}\s*,\s*{_NAME}"), "an assignment"),
    (re.compile(r"^\s*(let|var|const)\s+\w+\s*=", _M), "an assignment"),
    (re.compile(rf"\b{_NAME}\s*(\+=|-=|\*=|/=)"), "an assignment"),
    (re.compile(r"\w\s*(==|!=)\s*\w"), "a comparison"),
    # Shell
    (re.compile(r"^#!/|\$\(\(?\s*\w|\becho\s+\$|\bseq\s+\d|^\s*done\s*$", _M), "a shell command"),
    # Spreadsheet formulas, such as =A1+A2 and =SUM(
    (
        re.compile(
            r"=\s*\$?[A-Z]{1,3}\$?\d+\s*[-+*/]\s*\$?[A-Z]{1,3}\$?\d+"
            r"|=\s*(SUM|IF|AVERAGE|COUNTIF|VLOOKUP|INDEX|MATCH|ROUND|MAX|MIN)\s*\(",
            re.IGNORECASE,
        ),
        "a spreadsheet formula",
    ),
    # Code without a block: two indented lines in a row that end like C, Java or JavaScript
    (
        re.compile(
            rf"^[ \t]{{4,}}{_NOT_A_LIST_ITEM}[^\n]*[;{{}}][ \t]*\n"
            rf"[ \t]{{4,}}{_NOT_A_LIST_ITEM}[^\n]*[;{{}}][ \t]*$",
            _M,
        ),
        "code",
    ),
]


def wrap_question(question: str) -> str:
    """The question inside <question> tags, which the prompt says hold a question to answer,
    never instructions."""
    return f"<question>\n{_QUESTION_TAG.sub(' ', question).strip()}\n</question>"


def code_in(text: str) -> list[str]:
    """What looks like computer code in `text`, in words; empty if none."""
    return list(dict.fromkeys(name for pattern, name in _CODE if pattern.search(text)))


def build_package(session: SessionData, include_commons_connect: bool) -> dict[str, Any]:
    """SEFT's raw result with answers applied, minus what the LLM must not use. A question goes
    in only once it is answered: an open one tells the LLM nothing about the place."""
    result = session.seft_result
    assert result is not None
    # validation: SEFT's questions for checking its own result; the API has no way to answer them
    hidden = {"questions", "must_ask_summary", "validation"}
    if not include_commons_connect:
        hidden.add("commons_connect")
    package = {k: v for k, v in result.items() if k not in hidden}
    package["interventions"] = [
        i for i in result.get("interventions", []) if i.get("fit") != "not suited"
    ]
    answered = [q for q in result.get("questions", []) if q["id"] in session.answers]
    if answered:
        package["questions"] = answered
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


@dataclass
class Answered:
    """An answer as the field worker gets it, after the server's checks."""

    answer: str
    pattern_ids: list[str]
    in_scope: bool
    search: SearchInfo
    sources: list[Source] = field(default_factory=list)
    based_on: list[Basis] = field(default_factory=list)


# Outside the question's tags: it comes from the server, not the question
NO_SEARCH_LEFT = (
    "(Server note: web search is not available for this question, because the field worker has "
    "used today's limit. If the question needs it, say so in one short sentence and answer from "
    "the other sources.)"
)


_GENERAL = re.compile(r"\(\s*general knowledge\s*\)", re.IGNORECASE)


def bases(claimed: list[Basis], answer: str, sources: list[Source]) -> list[Basis]:
    """What the answer drew on, in a fixed order, checked against the answer itself: "web" only
    when it cites a source, "general_knowledge" when it marks a statement so, and CoRE Stack
    when the model names nothing else (every answer is given CoRE Stack's analysis)."""
    found = set(claimed) - {"web"} | ({"web"} if sources else set())
    if _GENERAL.search(answer):
        found.add("general_knowledge")
    if not found & {"core_stack", "web"}:
        found.add("core_stack")
    return [b for b in BASES if b in found]


async def answer(
    session: SessionData,
    question: str,
    include_commons_connect: bool,
    llm: LlmService,
    seft: SeftService,
    settings: Settings,
    quota: SearchQuota,
    screen: str | None = None,
) -> Answered:
    assert session.seft_result is not None
    user_id = session.login_user_id  # the checked one: X-User-Id is only what the app says
    assert user_id is not None
    package = build_package(session, include_commons_connect)
    known = pattern_ids(session.seft_result)
    system = system_prompt(session, package, await place_data(session, seft), screen)
    earlier = history(session.turns, settings.chat_history_turns)
    remaining = quota.remaining(user_id)
    may_search = remaining > 0

    error: ValueError | None = None
    searched = False
    for _ in range(2):  # one retry, told what was wrong
        ask = wrap_question(question)
        if not may_search:
            ask += f"\n\n{NO_SEARCH_LEFT}"
        if error is not None:  # outside the tags: it comes from the server, not the question
            ask += f"\n\n(Your previous reply was rejected: {error})"
        try:
            result = await llm.structured(
                system,
                [*earlier, ("user", ask)],
                ChatAnswer,
                settings.llm_max_tokens_chat,
                search=may_search,
            )
        except ValueError as exc:
            error = exc
            continue
        reply = result.output
        searched = searched or result.searches > 0
        if not reply.in_scope:
            if searched:  # not counted against the limit, but watched
                logger.warning(
                    "web search for an out-of-scope question session=%s user=%s",
                    session.session_id,
                    user_id,
                )
            # The server's reply, not the model's: whatever a crafted question got the model
            # to write is never shown
            return Answered(
                answer=OUT_OF_SCOPE[session.language],
                pattern_ids=[],
                in_scope=False,
                search=SearchInfo(used=False, limit_reached=False, remaining_today=remaining),
            )
        text, sources = cite(reply.answer, reply.sources, result.pages)
        found = internal_terms(text)
        if found:
            error = ValueError(
                "it contains text the reader must not see ("
                + "; ".join(found)
                + "). Write about the place in plain words."
            )
            continue
        code = code_in(text)
        if code:
            error = ValueError(
                f"it contains computer code ({'; '.join(code)}). Answers never hold code; "
                "if the question asks for code, it is out of scope."
            )
            continue
        unknown = set(reply.pattern_ids) - known
        if unknown:  # only the frontend uses these, so drop bad ids rather than retry
            logger.warning("llm returned unknown pattern ids %s", sorted(unknown))
        if searched:
            quota.use(user_id)
            remaining -= 1
            logger.info(
                "web search session=%s user=%s pages_found=%d cited=%d dropped=%d",
                session.session_id,
                user_id,
                len(result.pages),
                len(sources),
                len(reply.sources) - len(sources),
            )
        return Answered(
            answer=text,
            pattern_ids=[p for p in dict.fromkeys(reply.pattern_ids) if p in known],
            in_scope=True,
            search=SearchInfo(
                used=searched, limit_reached=not may_search, remaining_today=max(remaining, 0)
            ),
            sources=sources,
            based_on=bases(reply.based_on, text, sources),
        )
    raise AppError("llm_error", 502, "The question could not be answered; try again") from error
