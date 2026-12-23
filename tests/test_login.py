"""The login token on /diagnose: the check with CoRE Stack, and the session's one user."""

import asyncio
from collections.abc import Callable, Iterator
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient
from test_api import HEADERS
from test_diagnose import FakeLlm, make_client, session_url

from app.api.errors import AppError
from app.config import Settings
from app.main import create_app
from app.services.auth_service import CoreStackAuth

TOKEN = "aaa.bbb.ccc"
VERIFIED = {
    "valid": True,
    "expires_at": "2027-03-22T14:36:32+00:00",
    "user": {"id": 165, "username": "u", "first_name": "A", "last_name": "B"},
}


def check(handler: Callable[[httpx2.Request], httpx2.Response], token: str = TOKEN) -> str:
    settings = Settings(
        _env_file=None, core_stack_auth_url="http://core/", core_stack_platform_key="pk"
    )

    async def run() -> str:
        auth = CoreStackAuth(settings, httpx2.MockTransport(handler))
        try:
            return await auth.user_id(token)
        finally:
            await auth.close()

    return asyncio.run(run())


def test_a_valid_token_gives_the_user_id() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=VERIFIED)

    assert check(handler) == "165"
    assert str(seen[0].url) == "http://core/api/v1/auth/verify/"
    assert seen[0].headers["X-Platform-Key"] == "pk"
    assert seen[0].headers["Authorization"] == f"Bearer {TOKEN}"


@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (401, {"code": "token_not_valid"}, "invalid_token"),
        (200, VERIFIED | {"valid": False}, "invalid_token"),
        (403, {"detail": "X-Platform-Key is missing or not valid"}, "auth_unavailable"),
        (500, {}, "auth_unavailable"),
        (302, {}, "auth_unavailable"),
        (200, {"valid": True}, "auth_unavailable"),
    ],
)
def test_other_answers_are_refused(status: int, body: Any, code: str) -> None:
    with pytest.raises(AppError) as error:
        check(lambda _: httpx2.Response(status, json=body))
    assert error.value.code == code


def test_no_answer_is_refused() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("down")

    with pytest.raises(AppError) as error:
        check(handler)
    assert (error.value.code, error.value.status) == ("auth_unavailable", 503)


@pytest.mark.parametrize("token", ["abc", "a.b", "a.b.é", "a.b.c d"])
def test_what_is_not_a_jwt_is_not_sent(token: str) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError("sent")

    with pytest.raises(AppError) as error:
        check(handler, token)
    assert error.value.code == "invalid_token"


def test_without_settings_nobody_gets_in() -> None:
    auth = CoreStackAuth(Settings(_env_file=None))
    with pytest.raises(AppError) as error:
        asyncio.run(auth.user_id(TOKEN))
    assert error.value.code == "auth_unavailable"


@pytest.fixture
def gemini() -> FakeLlm:
    return FakeLlm("gemini")


@pytest.fixture
def client(gemini: FakeLlm) -> Iterator[TestClient]:
    with make_client(gemini=gemini) as test_client:
        yield test_client


def ask_as(client: TestClient, url: str, authorization: str | None) -> Any:
    headers = {k: v for k, v in HEADERS.items() if k != "Authorization"}
    if authorization is not None:
        headers["Authorization"] = authorization
    return client.post(f"{url}/diagnose", json={"question": "Why?"}, headers=headers)


@pytest.mark.parametrize(
    ("authorization", "code"),
    [
        (None, "login_required"),
        ("Bearer ", "login_required"),
        ("Basic abc", "login_required"),
        ("Bearer expired", "invalid_token"),
    ],
)
def test_no_question_without_a_login(
    client: TestClient, gemini: FakeLlm, authorization: str | None, code: str
) -> None:
    url = session_url(client)
    response = ask_as(client, url, authorization)

    assert (response.status_code, response.json()["error"]["code"]) == (401, code)
    assert gemini.calls == []
    assert client.get(url, headers=HEADERS).status_code == 200  # the session is still there


def test_only_diagnose_needs_a_login(client: TestClient) -> None:
    headers = {k: v for k, v in HEADERS.items() if k != "Authorization"}
    assert client.get(session_url(client), headers=headers).status_code == 200


def test_another_users_token_is_refused_and_the_session_kept(
    client: TestClient, gemini: FakeLlm
) -> None:
    url = session_url(client)
    assert ask_as(client, url, "Bearer 165").status_code == 200
    assert ask_as(client, url, "Bearer 165").status_code == 200

    other = ask_as(client, url, "Bearer 7")

    assert (other.status_code, other.json()["error"]["code"]) == (403, "not_session_owner")
    assert len(gemini.calls) == 2
    assert len(client.get(url, headers=HEADERS).json()["turns"]) == 4
    assert ask_as(client, url, "Bearer 165").json()["reply"]["turn_index"] == 3


def test_a_failed_first_question_still_ties_the_session(
    client: TestClient, gemini: FakeLlm
) -> None:
    gemini.replies = [ValueError("bad"), ValueError("bad")]
    url = session_url(client)

    assert ask_as(client, url, "Bearer 165").status_code == 502
    assert ask_as(client, url, "Bearer 7").status_code == 403


def test_searches_are_counted_for_the_checked_user(client: TestClient) -> None:
    quota = client.app.state.search_quota  # type: ignore[attr-defined]
    quota.use("165")
    quota.use("user-1")  # the X-User-Id
    quota.use("user-1")
    reply = ask_as(client, session_url(client), "Bearer 165").json()["reply"]

    assert reply["search"]["remaining_today"] == 19


def test_browsers_may_send_the_token() -> None:
    settings = Settings(_env_file=None, cors_origins=["http://app"])
    response = TestClient(create_app(settings)).options(
        "/v1/sessions/x/diagnose",
        headers={
            "Origin": "http://app",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,x-api-key",
        },
    )
    assert response.status_code == 200
