from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import CurrentSession, Downloads, LoginUserId, Seft, Store, UserId
from app.schemas.api import ChatList, CreateSessionRequest, Platform, SessionCreated, SessionView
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


@router.get("/sessions")
async def list_chats(
    login_user_id: LoginUserId,
    store: Store,
    platform: Platform,  # required, so that an app never shows the other's chats by mistake
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> ChatList:
    """The logged-in user's saved chats in one app."""
    return await session_service.chats(login_user_id, platform, limit, offset, store)


@router.get("/sessions/{session_id}")
async def read_session(
    session: CurrentSession,
    store: Store,
    seft: Seft,
    downloads: Downloads,
) -> SessionView:
    return await session_service.view(session, store, seft, downloads)
