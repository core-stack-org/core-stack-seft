from fastapi import APIRouter

from app.api.deps import AppSettings, CurrentSession, Llm, Quota, Seft, Store
from app.schemas.api import DiagnoseRequest, DiagnoseResponse
from app.services import session_service

router = APIRouter()


@router.post("/sessions/{session_id}/diagnose")
async def diagnose(
    session: CurrentSession,
    store: Store,
    seft: Seft,
    providers: Llm,
    settings: AppSettings,
    quota: Quota,
    body: DiagnoseRequest,  # required: every call answers one question
) -> DiagnoseResponse:
    return await session_service.diagnose(session, body, store, seft, providers, settings, quota)
