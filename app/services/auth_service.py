"""Checks a user's login token with the CoRE Stack backend."""

import logging
import re
from typing import Protocol

import httpx2
from pydantic import BaseModel, ValidationError

from app.api.errors import AppError
from app.config import Settings

logger = logging.getLogger(__name__)

_VERIFY_PATH = "/api/v1/auth/verify/"
_JWT = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


class AuthService(Protocol):
    async def user_id(self, token: str) -> str:
        """The id of the user the token belongs to. Raises AppError if it isn't valid."""
        ...

    async def close(self) -> None: ...


class _User(BaseModel):
    id: int  # the name and phone number that come with it are not kept


class _Verified(BaseModel):
    valid: bool
    user: _User


def _invalid() -> AppError:
    return AppError("invalid_token", 401, "The login token is not valid or has expired")


def _unavailable() -> AppError:
    return AppError("auth_unavailable", 503, "The login could not be checked; try again")


class CoreStackAuth:
    def __init__(
        self, settings: Settings, transport: httpx2.AsyncBaseTransport | None = None
    ) -> None:
        key = settings.core_stack_platform_key
        self._url = settings.core_stack_auth_url.rstrip("/") + _VERIFY_PATH
        self._configured = bool(settings.core_stack_auth_url and key)
        self._client = httpx2.AsyncClient(
            headers={"X-Platform-Key": key.get_secret_value()} if key else {},
            timeout=settings.core_stack_auth_timeout_s,
            transport=transport,
        )

    async def user_id(self, token: str) -> str:
        if not self._configured:  # refuse rather than let everyone in
            logger.error("CORE_STACK_AUTH_URL or CORE_STACK_PLATFORM_KEY is not set")
            raise _unavailable()
        if not _JWT.fullmatch(token):
            raise _invalid()
        try:
            response = await self._client.get(
                self._url, headers={"Authorization": f"Bearer {token}"}
            )
        except httpx2.HTTPError as exc:
            logger.error("could not reach the login check: %r", exc)
            raise _unavailable() from exc
        if response.status_code == 401:
            raise _invalid()
        if response.status_code != 200:  # 403: our platform key was refused
            logger.error("the login check answered %d", response.status_code)
            raise _unavailable()
        try:
            verified = _Verified.model_validate_json(response.content)
        except ValidationError as exc:
            # Only the fields: the body holds the user's details
            fields = [e["loc"] for e in exc.errors()]
            logger.error("the login check's answer has an unexpected shape: %s", fields)
            raise _unavailable() from None
        if not verified.valid:
            raise _invalid()
        return str(verified.user.id)

    async def close(self) -> None:
        await self._client.aclose()
