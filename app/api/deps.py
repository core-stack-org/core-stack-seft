"""Shared checks and objects that routes ask for."""

import secrets
from typing import Annotated

from fastapi import Depends, Header, Request

from app.api.errors import AppError
from app.config import Settings
from app.services.download_service import DownloadService
from app.services.llm_providers import LlmProviders
from app.services.opinion_service import OpinionService
from app.services.seft_service import SeftService
from app.sessions.store import InMemorySessionStore, SessionData


def get_llm_providers(request: Request) -> LlmProviders:
    providers: LlmProviders = request.app.state.llm
    return providers


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


Llm = Annotated[LlmProviders, Depends(get_llm_providers)]
AppSettings = Annotated[Settings, Depends(get_app_settings)]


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


def get_downloads(request: Request) -> DownloadService:
    downloads: DownloadService = request.app.state.downloads
    return downloads


def get_opinions(request: Request) -> OpinionService:
    opinions: OpinionService = request.app.state.opinions
    return opinions


UserId = Annotated[str, Depends(require_user_id)]
Store = Annotated[InMemorySessionStore, Depends(get_store)]
Seft = Annotated[SeftService, Depends(get_seft)]
Downloads = Annotated[DownloadService, Depends(get_downloads)]
Opinions = Annotated[OpinionService, Depends(get_opinions)]


async def get_session(session_id: str, user_id: UserId, store: Store) -> SessionData:
    session = await store.get(session_id)
    if session is None or session.user_id != user_id:
        raise AppError("session_not_found", 404, "Session not found")
    return session


CurrentSession = Annotated[SessionData, Depends(get_session)]
