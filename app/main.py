"""Builds the FastAPI app. Run with: uv run uvicorn app.main:app --reload"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.deps import require_api_key
from app.api.errors import register_error_handlers
from app.api.routes import diagnose, follow_ups, health, patterns, sessions
from app.config import Settings, get_settings
from app.services.auth_service import AuthService, CoreStackAuth
from app.services.download_service import DownloadService
from app.services.llm_providers import LlmProviders
from app.services.search_quota import SearchQuota
from app.services.seft_service import SeftService
from app.sessions.history import PostgresHistory
from app.sessions.store import SessionStore


def create_app(
    settings: Settings | None = None,
    seft: SeftService | None = None,
    llm: LlmProviders | None = None,
    auth: AuthService | None = None,
) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Runs once at startup; the code after yield runs at shutdown
        app.state.seft = seft or SeftService(settings)
        app.state.llm = llm or LlmProviders(settings)
        app.state.auth = auth or CoreStackAuth(settings)
        app.state.downloads = DownloadService(app.state.seft, settings.download_retry_after_s)
        yield
        app.state.downloads.close()
        if seft is None:
            app.state.seft.close()
        if llm is None:
            await app.state.llm.close()
        if auth is None:
            await app.state.auth.close()

    app = FastAPI(title="Ask CoRE Stack", lifespan=lifespan)
    app.state.settings = settings
    history = PostgresHistory(settings) if settings.db_name else None
    app.state.store = SessionStore(settings.session_ttl_s, history)
    app.state.search_quota = SearchQuota(settings.llm_search_daily_limit)

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type", "X-API-Key", "X-User-Id"],
            allow_private_network=True,
        )
    register_error_handlers(app)

    v1 = APIRouter(prefix="/v1", dependencies=[Depends(require_api_key)])
    for module in (sessions, diagnose, follow_ups, patterns):
        v1.include_router(module.router)
    app.include_router(health.router)
    app.include_router(v1)
    return app


app = create_app()
