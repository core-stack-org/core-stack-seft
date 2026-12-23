from fastapi import APIRouter

from app.api.deps import AppSettings, ChatSession, Downloads, Llm, Quota, Seft, Store
from app.schemas.api import DiagnoseRequest, DiagnoseResponse
from app.services import session_service

router = APIRouter()


@router.post("/sessions/{session_id}/diagnose")
async def diagnose(
    session: ChatSession,
    store: Store,
    seft: Seft,
    downloads: Downloads,
    providers: Llm,
    settings: AppSettings,
    quota: Quota,
    body: DiagnoseRequest,  # required: every call answers one question
) -> DiagnoseResponse:
    return await session_service.diagnose(
        session, body, store, seft, downloads, providers, settings, quota
    )
