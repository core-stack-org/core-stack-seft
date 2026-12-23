"""What happens to a session at each step."""

import logging
from datetime import UTC, datetime

from app.api.errors import AppError
from app.config import Settings
from app.prompts import SCREENS, answer_prompt_version
from app.schemas.api import (
    Analysis,
    BlockAnalysis,
    BlockPatterns,
    ChatList,
    CreateSessionRequest,
    DiagnoseRequest,
    DiagnoseResponse,
    FollowUpRequest,
    FollowUpResponse,
    Platform,
    Reply,
    SessionCreated,
    SessionView,
    Turn,
)
from app.services import diagnosis
from app.services.download_service import DownloadService
from app.services.llm_providers import LlmProviders
from app.services.search_quota import SearchQuota
from app.services.seft_service import (
    NotDownloaded,
    SeftService,
    pattern_changes,
    to_analysis,
    to_block_analysis,
    to_block_patterns,
)
from app.sessions.store import SessionData, SessionStore

logger = logging.getLogger(__name__)


async def _reload(session: SessionData, seft: SeftService, downloads: DownloadService) -> None:
    """A saved chat comes back without SEFT's result: work it out again."""
    if session.seft_result is None and session.turns:
        await _load_result(session, seft, downloads)


async def _load_result(session: SessionData, seft: SeftService, downloads: DownloadService) -> None:
    """Analyse from the local cache; if the block is not there yet, start its download."""
    if session.seft_result is None:
        running = downloads.get(session.entity)
        if running is not None and running.state == "running":
            session.status = "preparing"  # don't read files that are still being written
            return
        try:
            session.seft_result = await seft.analyse(session.entity, session.answers)
        except NotDownloaded:
            download = downloads.start(session.entity)
            session.status = "failed" if download.state == "failed" else "preparing"
            session.error = download.error
            return
    session.error = None
    session.status = "ready"


def _analysis(session: SessionData) -> Analysis | None:
    if session.seft_result is None or session.entity.kind == "tehsil":
        return None
    return to_analysis(
        session.seft_result, session.answers, session.answered_questions, session.options
    )


def _block(session: SessionData) -> tuple[BlockAnalysis | None, BlockPatterns | None]:
    """A ready block's result, as entity.type asked: (analysis, None) or (None, patterns)."""
    result = session.seft_result
    if session.entity.kind != "tehsil" or session.status != "ready" or result is None:
        return None, None
    if session.entity.type == "patterns":
        return None, to_block_patterns(result)
    return to_block_analysis(result), None


def _reject_block(session: SessionData, what: str) -> None:
    if session.entity.kind == "tehsil":
        raise AppError("not_supported", 422, f"{what} not available for a block (kind 'tehsil')")


def _check_screen(session: SessionData, screen: str | None) -> None:
    screens = SCREENS[session.platform]
    if screen is None or screen in screens:
        return
    allowed = f"must be one of: {', '.join(screens)}" if screens else "is not available"
    raise AppError("validation_error", 422, f"screen {allowed} for platform {session.platform}")


def _require_ready(session: SessionData) -> Analysis:
    analysis = _analysis(session)
    if session.status != "ready" or analysis is None:
        raise AppError("district_preparing", 409, "Session is not ready yet")
    return analysis


async def create(
    request: CreateSessionRequest,
    user_id: str,
    store: SessionStore,
    seft: SeftService,
    downloads: DownloadService,
) -> SessionCreated:
    session = SessionData(
        user_id=user_id,
        entity=request.entity,
        language=request.language,
        platform=request.platform,
        options=request.options,
    )
    await _load_result(session, seft, downloads)
    await store.save(session)
    block_analysis, block_patterns = _block(session)
    return SessionCreated(
        session_id=session.session_id,
        status=session.status,
        analysis=_analysis(session) if session.status == "ready" else None,
        block_analysis=block_analysis,
        block_patterns=block_patterns,
        error=session.error,
    )


async def chats(
    user_id: str, platform: Platform, limit: int, offset: int, store: SessionStore
) -> ChatList:
    found = await store.chats(user_id, platform, limit + 1, offset)  # one more: is there a next?
    return ChatList(chats=found[:limit], has_more=len(found) > limit)


async def view(
    session: SessionData,
    store: SessionStore,
    seft: SeftService,
    downloads: DownloadService,
) -> SessionView:
    if session.status != "ready":  # "failed" retries too, once the cool-down has passed
        await _load_result(session, seft, downloads)
        await store.keep(session)
    block_analysis, block_patterns = _block(session)
    return SessionView(
        session_id=session.session_id,
        status=session.status,
        error=session.error,
        entity=session.entity,
        language=session.language,
        platform=session.platform,
        options=session.options,
        analysis=_analysis(session) if session.status == "ready" else None,
        block_analysis=block_analysis,
        block_patterns=block_patterns,
        answers=session.answers,
        turns=session.turns,
    )


async def check_login(session: SessionData, login_user_id: str, store: SessionStore) -> None:
    """Tie the session to the user of its first question. Another user's token is refused
    later; the session stays as it is, or anyone with its id could delete the owner's chat."""
    if session.login_user_id is None:
        session.login_user_id = login_user_id
        await store.keep(session)
    elif session.login_user_id != login_user_id:
        logger.warning(
            "refused: login does not match session=%s owner=%s login=%s",
            session.session_id,
            session.login_user_id,
            login_user_id,
        )
        raise AppError("not_session_owner", 403, "This session belongs to another user")


async def diagnose(
    session: SessionData,
    request: DiagnoseRequest,
    store: SessionStore,
    seft: SeftService,
    downloads: DownloadService,
    providers: LlmProviders,
    settings: Settings,
    quota: SearchQuota,
) -> DiagnoseResponse:
    """Answer one question about the session's SEFT result and keep both turns."""
    _reject_block(session, "Questions are")
    _check_screen(session, request.screen)
    await _reload(session, seft, downloads)
    _require_ready(session)
    llm = providers.get(request.provider)
    reply = await diagnosis.answer(
        session,
        request.question,
        request.include_commons_connect,
        llm,
        seft,
        settings,
        quota,
        request.screen,
    )
    if not reply.in_scope:
        # Not saved as turns, so it never reaches the context of later questions; only counted
        session.out_of_scope_count += 1
        await store.save(session)
        logger.warning(
            "out-of-scope question session=%s user=%s platform=%s count=%d",
            session.session_id,
            session.login_user_id,
            session.platform,
            session.out_of_scope_count,
        )
        return DiagnoseResponse(
            session_id=session.session_id,
            reply=Reply(
                turn_index=None,
                question=request.question,
                answer=reply.answer,
                search=reply.search,
                pattern_ids=[],
                in_scope=False,
                screen=request.screen,
            ),
        )

    # Saved only after a good answer, so a failed call leaves no half turn behind
    now = datetime.now(UTC).isoformat()
    session.turns.append(Turn(role="user", text=request.question, at=now))
    session.turns.append(
        Turn(
            role="assistant",
            text=reply.answer,
            at=datetime.now(UTC).isoformat(),
            sources=reply.sources,
            based_on=reply.based_on,
            pattern_ids=reply.pattern_ids,
            in_scope=reply.in_scope,
            provider=llm.provider,
            model=llm.model,
            prompt=answer_prompt_version(session.platform, request.screen),
            screen=request.screen,
        )
    )
    await store.save(session)
    return DiagnoseResponse(
        session_id=session.session_id,
        reply=Reply(
            turn_index=len(session.turns) // 2,
            question=request.question,
            answer=reply.answer,
            sources=reply.sources,
            based_on=reply.based_on,
            search=reply.search,
            pattern_ids=reply.pattern_ids,
            in_scope=reply.in_scope,
            screen=request.screen,
        ),
    )


async def follow_up(
    session: SessionData,
    request: FollowUpRequest,
    store: SessionStore,
    seft: SeftService,
    downloads: DownloadService,
) -> FollowUpResponse:
    _reject_block(session, "Follow-up answers are")
    await _reload(session, seft, downloads)
    before = _require_ready(session)
    shown = {q.id: q for q in before.questions}

    # Check every answer before applying any; SEFT silently ignores unknown ids
    seen: set[str] = set()
    for answer in request.answers:
        question = shown.get(answer.question_id)
        if question is None or answer.option_id not in {o.id for o in question.options}:
            raise AppError(
                "invalid_answer", 422, f"Unknown question or option: {answer.question_id}"
            )
        if answer.question_id in seen:
            raise AppError("invalid_answer", 422, f"Question answered twice: {answer.question_id}")
        seen.add(answer.question_id)

    answers = session.answers | {a.question_id: a.option_id for a in request.answers}
    try:
        result = await seft.analyse(session.entity, answers)  # one run for the whole batch
    except NotDownloaded as exc:
        raise AppError("district_preparing", 409, "Data for this block is not ready") from exc

    # Change the session only after SEFT succeeded, so a failure leaves it as it was
    session.answers = answers
    session.seft_result = result
    for answer in request.answers:
        session.answered_questions[answer.question_id] = shown[answer.question_id]
    after = _require_ready(session)
    await store.save(session)

    return FollowUpResponse(
        changed=pattern_changes(before.patterns, after.patterns),
        analysis=after,
        answers=session.answers,
    )
