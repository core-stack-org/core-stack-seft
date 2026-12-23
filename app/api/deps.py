"""Shared checks and objects that routes ask for."""

import secrets
from typing import Annotated

from fastapi import Depends, Header, Request

from app.api.errors import AppError
from app.config import Settings
from app.services import session_service
from app.services.auth_service import AuthService
from app.services.download_service import DownloadService
from app.services.llm_providers import LlmProviders
from app.services.search_quota import SearchQuota
from app.services.seft_service import SeftService
from app.sessions.store import SessionData, SessionStore


def get_llm_providers(request: Request) -> LlmProviders:
    providers: LlmProviders = request.app.state.llm
    return providers


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_search_quota(request: Request) -> SearchQuota:
    quota: SearchQuota = request.app.state.search_quota
    return quota


Llm = Annotated[LlmProviders, Depends(get_llm_providers)]
Quota = Annotated[SearchQuota, Depends(get_search_quota)]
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


def get_auth(request: Request) -> AuthService:
    auth: AuthService = request.app.state.auth
    return auth


async def require_login(
    auth: Annotated[AuthService, Depends(get_auth)],
    authorization: Annotated[str | None, Header()] = None,
) -> str:
    """The CoRE Stack user id behind the login token, checked with CoRE Stack on every call."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AppError("login_required", 401, "Log in to ask questions")
    return await auth.user_id(token.strip())


def get_store(request: Request) -> SessionStore:
    store: SessionStore = request.app.state.store
    return store


def get_seft(request: Request) -> SeftService:
    seft: SeftService = request.app.state.seft
    return seft


def get_downloads(request: Request) -> DownloadService:
    downloads: DownloadService = request.app.state.downloads
    return downloads


UserId = Annotated[str, Depends(require_user_id)]
LoginUserId = Annotated[str, Depends(require_login)]
Store = Annotated[SessionStore, Depends(get_store)]
Seft = Annotated[SeftService, Depends(get_seft)]
Downloads = Annotated[DownloadService, Depends(get_downloads)]


async def get_session(session_id: str, user_id: UserId, store: Store) -> SessionData:
    session = await store.get(session_id)
    # A session with a login has a checked owner (get_chat_session), and must open on the
    # user's other devices, whose X-User-Id may differ
    if session is None or (session.login_user_id is None and session.user_id != user_id):
        raise AppError("session_not_found", 404, "Session not found")
    return session


CurrentSession = Annotated[SessionData, Depends(get_session)]


async def get_chat_session(
    login_user_id: LoginUserId, session: CurrentSession, store: Store
) -> SessionData:
    """The session, for its logged-in user only."""
    await session_service.check_login(session, login_user_id, store)
    return session


ChatSession = Annotated[SessionData, Depends(get_chat_session)]
