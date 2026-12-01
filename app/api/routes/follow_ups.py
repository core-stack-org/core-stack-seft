from fastapi import APIRouter

from app.api.deps import CurrentSession, Seft, Store
from app.schemas.api import FollowUpAnswer, FollowUpResponse
from app.services import session_service

router = APIRouter()


@router.post("/sessions/{session_id}/follow-ups")
async def follow_up(
    body: FollowUpAnswer, session: CurrentSession, store: Store, seft: Seft
) -> FollowUpResponse:
    return await session_service.follow_up(session, body, store, seft)