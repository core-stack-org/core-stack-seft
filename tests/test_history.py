"""Saved chats: kept for logged-in users, listed, and continued after a restart.

The tests of the Postgres table run only with ASK_TEST_DB=1. They use the database in .env, in
a schema of their own that is dropped afterwards."""

import asyncio
import os
from collections.abc import Coroutine, Iterator
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from test_api import ENTITY, HEADERS
from test_diagnose import FakeLlm, ask, make_client, session_url

from app.api.errors import AppError
from app.config import Settings
from app.schemas.api import ChatAnswer, ChatSummary, Entity, Platform, Turn
from app.sessions.history import PostgresHistory
from app.sessions.store import SessionData, SessionStore


class FakeHistory:
    def __init__(self) -> None:
        self.rows: dict[str, SessionData] = {}
        self.down = False

    def _check(self) -> None:
        if self.down:
            raise OSError("database down")

    async def save(self, session: SessionData) -> None:
        self._check()
        self.rows[session.session_id] = session.model_copy(
            deep=True, update={"seft_result": None, "status": "preparing"}
        )

    async def get(self, session_id: str) -> SessionData | None:
        self._check()
        row = self.rows.get(session_id)
        return None if row is None else row.model_copy(deep=True)

    async def chats(
        self, user_id: str, platform: Platform, limit: int, offset: int
    ) -> list[ChatSummary]:
        self._check()
        rows = [
            ChatSummary(
                session_id=s.session_id,
                platform=s.platform,
                entity=s.entity,
                first_question=s.turns[0].text,
                n_questions=len(s.turns) // 2,
                created_at=s.created_at,
                updated_at=s.turns[-1].at,  # type: ignore[arg-type]
            )
            for s in reversed(self.rows.values())
            if (s.login_user_id, s.platform) == (user_id, platform)
        ]
        return rows[offset : offset + limit]


@pytest.fixture
def gemini() -> FakeLlm:
    return FakeLlm("gemini")


@pytest.fixture
def history() -> FakeHistory:
    return FakeHistory()


@pytest.fixture
def client(gemini: FakeLlm, history: FakeHistory) -> Iterator[TestClient]:
    with make_client(gemini=gemini) as test_client:
        restart(test_client, history)
        yield test_client


def restart(client: TestClient, history: FakeHistory) -> None:
    """Forget what is in memory."""
    client.app.state.store = SessionStore(86400, history)  # type: ignore[attr-defined]


def listed(client: TestClient, query: str = "platform=KYL", token: str = "165") -> Any:
    headers = {"X-API-Key": "test-key", "Authorization": f"Bearer {token}"}
    return client.get(f"/v1/sessions?{query}", headers=headers)


def test_a_chat_is_listed_once_it_has_an_answer(client: TestClient, gemini: FakeLlm) -> None:
    url = session_url(client)
    assert listed(client).json() == {"chats": [], "has_more": False}
    gemini.replies = [ChatAnswer(answer="", pattern_ids=[], in_scope=False)]
    ask(client, url, question="Cricket score?")
    assert listed(client).json()["chats"] == []

    ask(client, url, question="Why is water short?")
    ask(client, url, question="And in summer?")
    (chat,) = listed(client).json()["chats"]

    assert chat["session_id"] == url.rsplit("/", 1)[1]
    assert (chat["first_question"], chat["n_questions"]) == ("Why is water short?", 2)
    assert chat["entity"]["mws_id"] == ENTITY["mws_id"]


def test_only_own_chats_of_one_app_are_listed(client: TestClient) -> None:
    ask(client, session_url(client))
    cc = client.post("/v1/sessions", json={"entity": ENTITY, "platform": "CC"}, headers=HEADERS)
    ask(client, f"/v1/sessions/{cc.json()['session_id']}")

    assert [c["platform"] for c in listed(client).json()["chats"]] == ["KYL"]
    assert [c["platform"] for c in listed(client, "platform=CC").json()["chats"]] == ["CC"]
    assert listed(client, token="7").json()["chats"] == []


def test_the_list_needs_a_login_and_a_platform(client: TestClient) -> None:
    no_login = client.get("/v1/sessions?platform=KYL", headers={"X-API-Key": "test-key"})

    assert no_login.json()["error"]["code"] == "login_required"
    assert listed(client, "").json()["error"]["code"] == "validation_error"
    assert listed(client, "platform=KYL&limit=0").status_code == 422


def test_pages(client: TestClient) -> None:
    for _ in range(3):
        ask(client, session_url(client))
    first = listed(client, "platform=KYL&limit=2").json()
    second = listed(client, "platform=KYL&limit=2&offset=2").json()

    assert (len(first["chats"]), first["has_more"]) == (2, True)
    assert (len(second["chats"]), second["has_more"]) == (1, False)


def test_a_chat_continues_after_a_restart(
    client: TestClient, gemini: FakeLlm, history: FakeHistory
) -> None:
    url = session_url(client)
    question = client.get(url, headers=HEADERS).json()["analysis"]["questions"][0]
    answer = {"question_id": question["id"], "option_id": question["options"][0]["id"]}
    client.post(f"{url}/follow-ups", json={"answers": [answer]}, headers=HEADERS)
    ask(client, url, question="First?")
    before = client.get(url, headers=HEADERS).json()
    restart(client, history)

    # Another device: a different X-User-Id
    after = client.get(url, headers=HEADERS | {"X-User-Id": "phone"}).json()
    assert after == before
    restart(client, history)

    # Straight to the next question, without opening the chat first
    reply = ask(client, url, question="Second?").json()["reply"]
    assert reply["turn_index"] == 2
    assert len(gemini.calls[-1][1]) == 3  # the first question and answer, and the new question
    assert listed(client).json()["chats"][0]["n_questions"] == 2

    restart(client, history)
    other = client.post(
        f"{url}/diagnose", json={"question": "Q"}, headers=HEADERS | {"Authorization": "Bearer 7"}
    )
    assert other.json()["error"]["code"] == "not_session_owner"


def test_follow_ups_work_after_a_restart(client: TestClient, history: FakeHistory) -> None:
    url = session_url(client)
    question = client.get(url, headers=HEADERS).json()["analysis"]["questions"][0]
    ask(client, url)
    restart(client, history)
    answer = {"question_id": question["id"], "option_id": question["options"][0]["id"]}
    response = client.post(f"{url}/follow-ups", json={"answers": [answer]}, headers=HEADERS)

    assert response.status_code == 200
    assert next(iter(history.rows.values())).answers == {question["id"]: answer["option_id"]}


def test_sessions_without_a_chat_are_lost_on_restart(
    client: TestClient, history: FakeHistory
) -> None:
    url = session_url(client)
    restart(client, history)
    assert client.get(url, headers=HEADERS).status_code == 404


def test_the_database_being_down(client: TestClient, history: FakeHistory) -> None:
    url = session_url(client)
    history.down = True
    assert ask(client, url).status_code == 200  # the answer still comes
    assert listed(client).json()["error"]["code"] == "history_unavailable"
    unknown = client.get("/v1/sessions/unknown", headers=HEADERS)
    assert unknown.json()["error"]["code"] == "history_unavailable"

    history.down = False
    ask(client, url)
    assert listed(client).json()["chats"][0]["n_questions"] == 2  # nothing was lost


def test_without_a_database_nothing_is_listed() -> None:
    with make_client(gemini=FakeLlm("gemini")) as client:
        assert ask(client, session_url(client)).status_code == 200
        assert listed(client).json()["error"]["code"] == "history_unavailable"


def test_unused_sessions_leave_memory() -> None:
    now = 0.0
    store = SessionStore(100, clock=lambda: now)

    async def run() -> list[bool]:
        nonlocal now
        used, unused = saved_session(), saved_session()
        await store.save(used)
        await store.save(unused)
        now = 60
        await store.get(used.session_id)  # counts as use
        now = 120
        return [await store.get(s.session_id) is not None for s in (used, unused)]

    assert asyncio.run(run()) == [True, False]


# --- The Postgres table ---


def saved_session(user: str = "165", platform: Platform = "KYL", minute: int = 0) -> SessionData:
    at = f"2026-12-23T10:{minute:02}:00+00:00"
    return SessionData(
        user_id="user-1",
        login_user_id=user,
        entity=Entity(**ENTITY),
        language="hi",
        platform=platform,
        status="ready",
        seft_result={"big": "result"},
        answers={"q": "yes"},
        turns=[
            Turn(role="user", text="पानी कम क्यों है? \x00 'quote' \\u0000 --", at=at),
            Turn(role="assistant", text="A", at=at),
        ],
    )


@pytest.fixture
def postgres() -> Iterator[PostgresHistory]:
    if os.environ.get("ASK_TEST_DB") != "1":
        pytest.skip("set ASK_TEST_DB=1 to test with the database in .env")
    settings = Settings()
    assert settings.db_password is not None
    schema = f"ask_test_{uuid4().hex[:8]}"
    with psycopg.connect(
        host=settings.db_host,
        port=settings.db_port,
        dbname=settings.db_name,
        user=settings.db_user,
        password=settings.db_password.get_secret_value(),
        autocommit=True,
    ) as admin:
        admin.execute(f"CREATE SCHEMA {schema}".encode())
        try:
            yield PostgresHistory(settings, schema)
        finally:
            admin.execute(f"DROP SCHEMA {schema} CASCADE".encode())


def run[T](work: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(work)


def test_postgres_gives_back_what_was_saved(postgres: PostgresHistory) -> None:
    session = saved_session()
    run(postgres.save(session))
    found = run(postgres.get(session.session_id))

    assert found is not None
    assert (found.seft_result, found.status) == (None, "preparing")
    assert found.turns[0].text == "पानी कम क्यों है?  'quote' \\u0000 --"  # without the NUL
    same = {"seft_result", "status", "turns"}
    assert found.model_dump(exclude=same) == session.model_dump(exclude=same)
    assert run(postgres.get("unknown")) is None


def test_postgres_lists_the_last_used_first(postgres: PostgresHistory) -> None:
    old, new = saved_session(minute=1), saved_session(minute=2)
    for session in (old, new, saved_session(user="7"), saved_session(platform="CC")):
        run(postgres.save(session))
    assert [c.session_id for c in run(postgres.chats("165", "KYL", 10, 0))] == [
        new.session_id,
        old.session_id,
    ]
    old.turns += saved_session(minute=3).turns
    run(postgres.save(old))
    (first,) = run(postgres.chats("165", "KYL", 1, 0))

    assert (first.session_id, first.n_questions) == (old.session_id, 2)
    assert first.updated_at.minute == 3


def test_postgres_that_does_not_answer() -> None:
    settings = Settings(_env_file=None, db_name="x", db_user="x", db_port=1)
    store = SessionStore(100, PostgresHistory(settings))
    with pytest.raises(AppError) as error:
        run(store.get("some-id"))
    assert error.value.code == "history_unavailable"
