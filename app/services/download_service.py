"""Block downloads, run in the background inside the API process.

Moves to an arq worker when Redis is added; the methods stay the same.
"""

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Literal

from app.schemas.api import Entity
from app.services.seft_service import NotDownloaded, SeftService

logger = logging.getLogger(__name__)

DownloadKey = tuple[str, str, str, str]  # state, district, block, "base" | "waterbody"


@dataclass
class Download:
    state: Literal["running", "done", "failed"] = "running"
    finished_at: float = 0.0  # time.monotonic()
    error: str | None = None


def _key(entity: Entity) -> DownloadKey:
    part = "waterbody" if entity.kind == "waterbody" else "base"
    return (entity.state, entity.district, entity.block, part)


class DownloadService:
    def __init__(self, seft: SeftService, retry_after_s: int) -> None:
        self._seft = seft
        self._retry_after_s = retry_after_s
        self._downloads: dict[DownloadKey, Download] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def get(self, entity: Entity) -> Download | None:
        return self._downloads.get(_key(entity))

    def start(self, entity: Entity) -> Download:
        """Start the block's download unless it is running or failed only a moment ago."""
        key = _key(entity)
        current = self._downloads.get(key)
        if current is not None:
            recent_failure = (
                current.state == "failed"
                and time.monotonic() - current.finished_at < self._retry_after_s
            )
            if current.state == "running" or recent_failure:
                return current
        download = Download()
        self._downloads[key] = download
        task = asyncio.create_task(self._run(entity, download))
        self._tasks.add(task)  # keep a reference, or the task can be garbage-collected
        task.add_done_callback(self._tasks.discard)
        return download

    async def _run(self, entity: Entity, download: Download) -> None:
        try:
            await self._seft.fetch(entity)
            await self._seft.analyse(entity, {})  # check SEFT can now use the data
            download.state = "done"
        except NotDownloaded:
            download.state = "failed"
            download.error = "Some data for this block could not be downloaded"
        except TimeoutError:
            download.state, download.error = "failed", "The download took too long"
        except Exception:
            logger.exception("Download failed for %s", _key(entity))
            download.state, download.error = "failed", "The download failed"
        download.finished_at = time.monotonic()

    def close(self) -> None:
        for task in self._tasks:
            task.cancel()
