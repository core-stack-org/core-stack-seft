"""Session storage. In memory for now; Redis will replace this with the same methods."""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from app.schemas.api import AnalysisOptions, Entity, Language, LlmOpinion, Question, Status, Turn


class SessionData(BaseModel):
    session_id: str = Field(default_factory=lambda: uuid4().hex)
    user_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    entity: Entity
    language: Language
    options: AnalysisOptions = AnalysisOptions()
    status: Status = "preparing"
    seft_result: dict[str, Any] | None = None  # latest SEFT output, answers applied
    answers: dict[str, str] = {}  # question_id -> option_id
    answered_questions: dict[str, Question] = {}  # kept so answers can be changed
    turns: list[Turn] = []  # in-scope questions and answers only
    # Questions refused as out of scope. Kept on the server only (never in a response), so a
    # session can later be closed after too many; nothing enforces a limit yet.
    out_of_scope_count: int = 0
    llm_opinion: LlmOpinion | None = None  # rewritten after every follow-up
    llm_opinion_error: str | None = None
    error: str | None = None


class InMemorySessionStore:
    """Sessions are lost when the server restarts."""

    def __init__(self) -> None:
        self._items: dict[str, str] = {}

    async def save(self, session: SessionData) -> None:
        # Stored as JSON text, as Redis will store it
        self._items[session.session_id] = session.model_dump_json()

    async def get(self, session_id: str) -> SessionData | None:
        raw = self._items.get(session_id)
        return None if raw is None else SessionData.model_validate_json(raw)
