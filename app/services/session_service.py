"""What happens to a session at each step."""

from app.api.errors import AppError
from app.schemas.api import (
    CreateSessionRequest,
    DiagnoseResponse,
    FollowUpAnswer,
    FollowUpResponse,
    SessionView,
)
from app.services.seft_service import NotDownloaded, SeftService, pattern_changes, to_response
from app.sessions.store import InMemorySessionStore, SessionData


async def _load_result(session: SessionData, seft: SeftService) -> None:
    """Mark the session ready if SEFT can analyse the MWS from the local cache."""
    try:
        session.seft_result = await seft.analyse(session.entity, session.answers)
        session.status = "ready"
    except NotDownloaded:
        session.status = "preparing"


def _response(session: SessionData) -> DiagnoseResponse:
    assert session.seft_result is not None
    return to_response(session.seft_result, session.answers, session.answered_questions)


async def create(
    request: CreateSessionRequest, user_id: str, store: InMemorySessionStore, seft: SeftService
) -> SessionData:
    session = SessionData(user_id=user_id, entity=request.entity, language=request.language)
    await _load_result(session, seft)
    await store.save(session)
    return session


async def view(session: SessionData, store: InMemorySessionStore, seft: SeftService) -> SessionView:
    if session.status == "preparing":
        await _load_result(session, seft)
        await store.save(session)
    return SessionView(
        session_id=session.session_id,
        status=session.status,
        entity=session.entity,
        language=session.language,
        diagnosis=_response(session) if session.diagnosed else None,
        answers=session.answers,
        turns=session.turns,
    )


async def diagnose(session: SessionData, store: InMemorySessionStore) -> DiagnoseResponse:
    if session.status == "preparing":
        raise AppError("district_preparing", 409, "Data for this block is not ready yet")
    response = _response(session)
    session.diagnosed = True
    await store.save(session)
    return response


async def follow_up(
    session: SessionData, answer: FollowUpAnswer, store: InMemorySessionStore, seft: SeftService
) -> FollowUpResponse:
    if not session.diagnosed:
        raise AppError("diagnosis_required", 409, "Run diagnose before answering questions")

    before = _response(session)
    question = next((q for q in before.questions if q.id == answer.question_id), None)
    # SEFT silently ignores unknown ids, so check them here
    if question is None or answer.option_id not in {o.id for o in question.options}:
        raise AppError("invalid_answer", 422, "Unknown question or option for this session")

    session.answers[question.id] = answer.option_id
    session.answered_questions[question.id] = question
    try:
        session.seft_result = await seft.analyse(session.entity, session.answers)
    except NotDownloaded as exc:
        raise AppError("district_preparing", 409, "Data for this block is not ready") from exc
    after = _response(session)
    await store.save(session)

    return FollowUpResponse(
        changed=pattern_changes(before.patterns, after.patterns),
        patterns=after.patterns,
        answers=session.answers,
    )