"""LLM opinions written in the background while a new session shows "preparing".

The job never writes the session itself: a GET picks up the result and saves it, so a GET
that loaded the session a moment earlier cannot overwrite it. Same pattern as downloads.
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import Literal

from app.api.errors import AppError
from app.config import Settings
from app.schemas.api import LlmOpinion
from app.services import opinion
from app.services.llm_service import LlmService
from app.services.seft_service import SeftService
from app.sessions.store import SessionData

logger = logging.getLogger(__name__)

OPINION_FAILED = "The LLM opinion could not be written"


@dataclass
class OpinionJob:
    state: Literal["running", "done", "failed"] = "running"
    opinion: LlmOpinion | None = None
    error: str | None = None


async def write(
    session: SessionData, seft: SeftService, llm: LlmService, settings: Settings
) -> tuple[LlmOpinion | None, str | None]:
    """The opinion, or None and the reason. Never raises: a failed opinion must not fail
    the session, which still has SEFT's result."""
    try:
        return await opinion.make(session, seft, llm, settings), None
    except opinion.OpinionSkipped as exc:
        logger.info("No LLM opinion for session %s: %s", session.session_id, exc)
        return None, str(exc)
    except (ValueError, AppError):
        logger.exception("LLM opinion failed for session %s", session.session_id)
        return None, OPINION_FAILED


class OpinionService:
    def __init__(self, seft: SeftService, settings: Settings) -> None:
        self._seft = seft
        self._settings = settings
        self._jobs: dict[str, OpinionJob] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def get(self, session_id: str) -> OpinionJob | None:
        return self._jobs.get(session_id)

    def pop(self, session_id: str) -> OpinionJob | None:
        return self._jobs.pop(session_id, None)

    def start(self, session: SessionData, llm: LlmService) -> OpinionJob:
        """Start writing the opinion unless a job for this session already exists."""
        job = self._jobs.get(session.session_id)
        if job is not None:
            return job
        job = OpinionJob()
        self._jobs[session.session_id] = job
        # A copy: the job must not see later changes made to the request's session object
        task = asyncio.create_task(self._run(session.model_copy(deep=True), llm, job))
        self._tasks.add(task)  # keep a reference, or the task can be garbage-collected
        task.add_done_callback(self._tasks.discard)
        return job

    async def _run(self, session: SessionData, llm: LlmService, job: OpinionJob) -> None:
        job.opinion, job.error = await write(session, self._seft, llm, self._settings)
        job.state = "done" if job.opinion is not None else "failed"

    def close(self) -> None:
        for task in self._tasks:
            task.cancel()
