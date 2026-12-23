"""Session storage: in memory, with the chats of logged-in users also saved for good."""

import logging
import time
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import uuid4

from pydantic import BaseModel, Field

from app.api.errors import AppError
from app.schemas.api import (
    AnalysisOptions,
    ChatSummary,
    Entity,
    Language,
    Platform,
    Question,
    Status,
    Turn,
)

logger = logging.getLogger(__name__)


class SessionData(BaseModel):
    session_id: str = Field(default_factory=lambda: uuid4().hex)
    user_id: str  # X-User-Id, as the app sent it
    # The CoRE Stack user whose login token came with the first question; None before that
    login_user_id: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    entity: Entity
    language: Language
    platform: Platform = "KYL"
    options: AnalysisOptions = AnalysisOptions()
    status: Status = "preparing"
    seft_result: dict[str, Any] | None = None  # latest SEFT output, answers applied
    answers: dict[str, str] = {}  # question_id -> option_id
    answered_questions: dict[str, Question] = {}  # kept so answers can be changed
    turns: list[Turn] = []  # in-scope questions and answers only
    # Questions refused as out of scope. Kept on the server only (never in a response), so a
    # session can later be closed after too many; nothing enforces a limit yet.
    out_of_scope_count: int = 0
    error: str | None = None


class History(Protocol):
    """Where chats are saved for good (history.py)."""

    async def save(self, session: SessionData) -> None: ...

    async def get(self, session_id: str) -> SessionData | None: ...

    async def chats(
        self, user_id: str, platform: Platform, limit: int, offset: int
    ) -> list[ChatSummary]: ...


def _unavailable() -> AppError:
    return AppError("history_unavailable", 503, "Saved chats can't be reached; try again")


class SessionStore:
    """Sessions in use are in memory and leave it after `ttl_s` without use. Those in which a
    logged-in user got an answer are also saved in `history`, if there is one."""

    def __init__(
        self,
        ttl_s: int,
        history: History | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl_s = ttl_s
        self._history = history
        self._clock = clock
        self._items: OrderedDict[str, tuple[float, str]] = OrderedDict()  # least recent first

    def _drop_unused(self) -> None:
        oldest = self._clock() - self._ttl_s
        while self._items and next(iter(self._items.values()))[0] < oldest:
            self._items.popitem(last=False)

    def _put(self, session_id: str, raw: str) -> None:
        self._items[session_id] = (self._clock(), raw)
        self._items.move_to_end(session_id)

    async def keep(self, session: SessionData) -> None:
        """Keep it in memory only."""
        self._drop_unused()
        self._put(session.session_id, session.model_dump_json())

    async def save(self, session: SessionData) -> None:
        """Keep it, and save its chat if it has one. If that fails, the user still gets the
        answer: every save writes the whole chat, so the next one makes up for it."""
        await self.keep(session)
        if self._history is None or session.login_user_id is None or not session.turns:
            return
        try:
            await self._history.save(session)
        except Exception:
            logger.exception("could not save the chat of session %s", session.session_id)

    async def get(self, session_id: str) -> SessionData | None:
        self._drop_unused()
        item = self._items.get(session_id)
        if item is not None:
            self._put(session_id, item[1])
            return SessionData.model_validate_json(item[1])
        if self._history is None:
            return None
        try:
            return await self._history.get(session_id)
        except Exception as exc:  # not "not found": the app would drop the chat
            logger.exception("could not read session %s", session_id)
            raise _unavailable() from exc

    async def chats(
        self, user_id: str, platform: Platform, limit: int, offset: int
    ) -> list[ChatSummary]:
        if self._history is None:
            logger.error("DB_NAME is not set, so no chats are saved")
            raise _unavailable()
        try:
            return await self._history.chats(user_id, platform, limit, offset)
        except Exception as exc:
            logger.exception("could not list the chats of user %s", user_id)
            raise _unavailable() from exc
