from fastapi import APIRouter

from app.api.deps import CurrentSession, Store
from app.schemas.api import DiagnoseResponse
from app.services import session_service

router = APIRouter()


@router.post("/sessions/{session_id}/diagnose")
async def diagnose(session: CurrentSession, store: Store) -> DiagnoseResponse:
    return await session_service.diagnose(session, store)