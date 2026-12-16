from fastapi import APIRouter

from app.api.deps import CurrentSession, Downloads, Seft, Store, UserId
from app.schemas.api import CreateSessionRequest, SessionCreated, SessionView
from app.services import session_service

router = APIRouter()


@router.post("/sessions", status_code=201)
async def create_session(
    body: CreateSessionRequest,
    user_id: UserId,
    store: Store,
    seft: Seft,
    downloads: Downloads,
) -> SessionCreated:
    return await session_service.create(body, user_id, store, seft, downloads)


@router.get("/sessions/{session_id}")
async def read_session(
    session: CurrentSession,
    store: Store,
    seft: Seft,
    downloads: Downloads,
) -> SessionView:
    return await session_service.view(session, store, seft, downloads)
