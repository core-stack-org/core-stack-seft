"""What happens to a session at each step."""

import logging
from datetime import UTC, datetime

from app.api.errors import AppError
from app.config import Settings
from app.prompts import ANSWER_PROMPT_VERSION
from app.schemas.api import (
    Analysis,
    BlockAnalysis,
    BlockPatterns,
    CreateSessionRequest,
    DiagnoseRequest,
    DiagnoseResponse,
    FollowUpRequest,
    FollowUpResponse,
    Reply,
    SessionCreated,
    SessionView,
    Turn,
)
from app.services import diagnosis
from app.services.download_service import DownloadService
from app.services.llm_providers import LlmProviders
from app.services.llm_service import LlmService
from app.services.opinion_service import OPINION_FAILED, OpinionService
from app.services.opinion_service import write as write_opinion
from app.services.seft_service import (
    NotDownloaded,
    SeftService,
    pattern_changes,
    to_analysis,
    to_block_analysis,
    to_block_patterns,
)
from app.sessions.store import InMemorySessionStore, SessionData

logger = logging.getLogger(__name__)


def _opinion_llm(session: SessionData, providers: LlmProviders) -> LlmService | None:
    """The provider asked for in the options, or None if it is not configured."""
    try:
        return providers.get(session.options.provider)
    except AppError:
        logger.warning("Opinion provider %s is not configured", session.options.provider)
        return None


async def _load_result(
    session: SessionData,
    seft: SeftService,
    downloads: DownloadService,
    opinions: OpinionService,
    providers: LlmProviders,
) -> None:
    """Analyse from the local cache, then write the LLM opinion if it was asked for.
    The session is "ready" only once both are done."""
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
    if not session.options.include_llm_opinion:
        session.status = "ready"
        return

    job = opinions.get(session.session_id)
    if job is None:  # first time here, or the server restarted while it was running
        llm = _opinion_llm(session, providers)
        if llm is None:
            session.llm_opinion, session.llm_opinion_error = None, OPINION_FAILED
            session.status = "ready"
            return
        opinions.start(session, llm)
        session.status = "preparing"
        return
    if job.state == "running":
        session.status = "preparing"
        return
    opinions.pop(session.session_id)
    session.llm_opinion, session.llm_opinion_error = job.opinion, job.error
    session.status = "ready"


def _analysis(session: SessionData) -> Analysis | None:
    if session.seft_result is None or session.entity.kind == "tehsil":
        return None
    analysis = to_analysis(
        session.seft_result, session.answers, session.answered_questions, session.options
    )
    analysis.llm_opinion = session.llm_opinion
    analysis.llm_opinion_available = session.llm_opinion is not None
    analysis.llm_opinion_error = session.llm_opinion_error
    return analysis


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


def _require_ready(session: SessionData) -> Analysis:
    analysis = _analysis(session)
    if session.status != "ready" or analysis is None:  # includes "opinion still being written"
        raise AppError("district_preparing", 409, "Session is not ready yet")
    return analysis


async def create(
    request: CreateSessionRequest,
    user_id: str,
    store: InMemorySessionStore,
    seft: SeftService,
    downloads: DownloadService,
    opinions: OpinionService,
    providers: LlmProviders,
) -> SessionCreated:
    if request.options.include_llm_opinion:
        providers.get(request.options.provider)  # 422 provider_unavailable before any work
    session = SessionData(
        user_id=user_id,
        entity=request.entity,
        language=request.language,
        options=request.options,
    )
    await _load_result(session, seft, downloads, opinions, providers)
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


async def view(
    session: SessionData,
    store: InMemorySessionStore,
    seft: SeftService,
    downloads: DownloadService,
    opinions: OpinionService,
    providers: LlmProviders,
) -> SessionView:
    if session.status != "ready":  # "failed" retries too, once the cool-down has passed
        await _load_result(session, seft, downloads, opinions, providers)
        await store.save(session)
    block_analysis, block_patterns = _block(session)
    return SessionView(
        session_id=session.session_id,
        status=session.status,
        error=session.error,
        entity=session.entity,
        language=session.language,
        options=session.options,
        analysis=_analysis(session) if session.status == "ready" else None,
        block_analysis=block_analysis,
        block_patterns=block_patterns,
        answers=session.answers,
        turns=session.turns,
    )


async def diagnose(
    session: SessionData,
    request: DiagnoseRequest,
    store: InMemorySessionStore,
    seft: SeftService,
    providers: LlmProviders,
    settings: Settings,
) -> DiagnoseResponse:
    """Answer one question about the session's SEFT result and keep both turns."""
    _reject_block(session, "Questions are")
    _require_ready(session)
    llm = providers.get(request.provider)
    reply = await diagnosis.answer(
        session, request.question, request.include_commons_connect, llm, seft, settings
    )
    if not reply.in_scope:
        # Not saved as turns, so it never reaches the context of later questions; only counted
        session.out_of_scope_count += 1
        await store.save(session)
        logger.warning(
            "out-of-scope question session=%s user=%s count=%d",
            session.session_id,
            session.user_id,
            session.out_of_scope_count,
        )
        return DiagnoseResponse(
            session_id=session.session_id,
            reply=Reply(
                turn_index=None,
                question=request.question,
                answer=reply.answer,
                pattern_ids=[],
                in_scope=False,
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
            pattern_ids=reply.pattern_ids,
            in_scope=reply.in_scope,
            provider=llm.provider,
            model=llm.model,
            prompt=ANSWER_PROMPT_VERSION,
        )
    )
    await store.save(session)
    return DiagnoseResponse(
        session_id=session.session_id,
        reply=Reply(
            turn_index=len(session.turns) // 2,
            question=request.question,
            answer=reply.answer,
            pattern_ids=reply.pattern_ids,
            in_scope=reply.in_scope,
        ),
    )


async def follow_up(
    session: SessionData,
    request: FollowUpRequest,
    store: InMemorySessionStore,
    seft: SeftService,
    providers: LlmProviders,
    settings: Settings,
) -> FollowUpResponse:
    _reject_block(session, "Follow-up answers are")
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
    if session.options.include_llm_opinion:
        # Patterns may have changed, so the opinion is written again (20-60 s)
        llm = _opinion_llm(session, providers)
        if llm is None:
            session.llm_opinion, session.llm_opinion_error = None, OPINION_FAILED
        else:
            opinion, error = await write_opinion(session, seft, llm, settings)
            session.llm_opinion, session.llm_opinion_error = opinion, error
    after = _require_ready(session)
    await store.save(session)

    return FollowUpResponse(
        changed=pattern_changes(before.patterns, after.patterns),
        analysis=after,
        answers=session.answers,
    )
