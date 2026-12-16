from fastapi import APIRouter

from app.api.deps import Seft
from app.schemas.api import PatternCatalogue

router = APIRouter()


@router.get("/patterns")
async def list_patterns(seft: Seft) -> PatternCatalogue:
    return await seft.mws_patterns()
