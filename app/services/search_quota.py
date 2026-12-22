"""How many questions with a web search each user may ask per day."""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta, timezone

INDIA = timezone(timedelta(hours=5, minutes=30))  # no daylight saving time


def _today() -> date:
    return datetime.now(UTC).astimezone(INDIA).date()


class SearchQuota:
    """Counts per user id, in memory: the counts are lost when the server restarts. A day is
    India's calendar day."""

    def __init__(self, per_day: int, today: Callable[[], date] = _today) -> None:
        self._per_day = per_day
        self._today = today
        self._day: date | None = None
        self._used: dict[str, int] = {}

    def _new_day(self) -> None:
        day = self._today()
        if day != self._day:
            self._day = day
            self._used.clear()

    def remaining(self, user_id: str) -> int:
        self._new_day()
        return max(self._per_day - self._used.get(user_id, 0), 0)

    def use(self, user_id: str) -> None:
        self._new_day()
        self._used[user_id] = self._used.get(user_id, 0) + 1
