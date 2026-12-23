from fastapi import APIRouter

from app.api.deps import CurrentSession, Downloads, Seft, Store
from app.schemas.api import FollowUpRequest, FollowUpResponse
from app.services import session_service

router = APIRouter()


@router.post("/sessions/{session_id}/follow-ups")
async def follow_up(
    body: FollowUpRequest,
    session: CurrentSession,
    store: Store,
    seft: Seft,
    downloads: Downloads,
) -> FollowUpResponse:
    return await session_service.follow_up(session, body, store, seft, downloads)
