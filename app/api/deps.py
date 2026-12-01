"""Shared checks and objects that routes ask for."""

import secrets
from typing import Annotated

from fastapi import Depends, Header, Request

from app.api.errors import AppError
from app.services.seft_service import SeftService
from app.sessions.store import InMemorySessionStore, SessionData


def require_api_key(request: Request, x_api_key: Annotated[str | None, Header()] = None) -> None:
    given = (x_api_key or "").encode()
    keys = request.app.state.settings.ask_platform_keys
    if not any(secrets.compare_digest(given, key.encode()) for key in keys):
        raise AppError("invalid_api_key", 401, "X-API-Key is missing or not valid")


def require_user_id(x_user_id: Annotated[str | None, Header()] = None) -> str:
    if not x_user_id:
        raise AppError("missing_user_id", 400, "X-User-Id is required")
    if len(x_user_id) > 128:
        raise AppError("validation_error", 422, "X-User-Id must be at most 128 characters")
    return x_user_id


def get_store(request: Request) -> InMemorySessionStore:
    store: InMemorySessionStore = request.app.state.store
    return store


def get_seft(request: Request) -> SeftService:
    seft: SeftService = request.app.state.seft
    return seft


UserId = Annotated[str, Depends(require_user_id)]
Store = Annotated[InMemorySessionStore, Depends(get_store)]
Seft = Annotated[SeftService, Depends(get_seft)]


async def get_session(session_id: str, user_id: UserId, store: Store) -> SessionData:
    session = await store.get(session_id)
    if session is None or session.user_id != user_id:
        raise AppError("session_not_found", 404, "Session not found")
    return session


CurrentSession = Annotated[SessionData, Depends(get_session)]