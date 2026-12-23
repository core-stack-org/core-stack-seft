"""Saved chats of logged-in users, in the table `ask_sessions` of the CoRE Stack backend's
Postgres database. That database is shared: touch nothing but our own table."""

import re
from typing import Any

import psycopg
from psycopg.rows import dict_row

from app.config import Settings
from app.schemas.api import ChatSummary, Platform
from app.sessions.store import SessionData

_CREATE = (
    """
    CREATE TABLE IF NOT EXISTS ask_sessions (
        session_id text PRIMARY KEY,
        user_id bigint NOT NULL,  -- the CoRE Stack user
        platform text NOT NULL,  -- KYL or CC
        created_at timestamptz NOT NULL,
        updated_at timestamptz NOT NULL,  -- the last answer
        data jsonb NOT NULL  -- the place, follow-up answers and chat
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS ask_sessions_user_idx
        ON ask_sessions (user_id, platform, updated_at DESC)
    """,
)

# Rebuilt when the session is opened again. SEFT's result alone is about 200 KB
_NOT_SAVED = {"seft_result", "status", "error"}

# An escaped NUL in JSON text, which jsonb refuses
_NUL = re.compile(r"((?<!\\)(?:\\\\)*)\\u0000")


class PostgresHistory:
    """One connection per call: there is about one write per answer, and nothing to repair
    after the database restarts."""

    def __init__(self, settings: Settings, schema: str | None = None) -> None:
        password = settings.db_password
        options = "-c statement_timeout=5000 -c timezone=UTC"
        if schema:  # tests use their own
            options += f" -c search_path={schema}"
        self._connect_args: dict[str, Any] = {
            "host": settings.db_host,
            "port": settings.db_port,
            "dbname": settings.db_name,
            "user": settings.db_user,
            "password": password.get_secret_value() if password else None,
            "connect_timeout": 5,
            "options": options,
            "application_name": "ask-core-stack",
        }
        self._table_ready = False

    async def _connect(self) -> psycopg.AsyncConnection[dict[str, Any]]:
        connection = await psycopg.AsyncConnection.connect(
            **self._connect_args, row_factory=dict_row
        )
        # Here, not at startup, so that the API also starts while the database is down
        if not self._table_ready:
            try:
                for statement in _CREATE:
                    await connection.execute(statement)
                await connection.commit()
            except BaseException:
                await connection.close()
                raise
            self._table_ready = True
        return connection

    async def save(self, session: SessionData) -> None:
        assert session.login_user_id is not None
        data = _NUL.sub(r"\1", session.model_dump_json(exclude=_NOT_SAVED))
        async with await self._connect() as connection:
            await connection.execute(
                """
                INSERT INTO ask_sessions
                    (session_id, user_id, platform, created_at, updated_at, data)
                VALUES (%s, %s, %s, %s, %s::timestamptz, %s::jsonb)
                ON CONFLICT (session_id) DO UPDATE
                    SET updated_at = EXCLUDED.updated_at, data = EXCLUDED.data
                """,
                (
                    session.session_id,
                    int(session.login_user_id),
                    session.platform,
                    session.created_at,
                    session.turns[-1].at,
                    data,
                ),
            )

    async def get(self, session_id: str) -> SessionData | None:
        """The session without SEFT's result, so with the status "preparing"."""
        async with await self._connect() as connection:
            cursor = await connection.execute(
                "SELECT data FROM ask_sessions WHERE session_id = %s", (session_id,)
            )
            row = await cursor.fetchone()
        return None if row is None else SessionData.model_validate(row["data"])

    async def chats(
        self, user_id: str, platform: Platform, limit: int, offset: int
    ) -> list[ChatSummary]:
        async with await self._connect() as connection:
            cursor = await connection.execute(
                """
                SELECT session_id, platform, created_at, updated_at,
                    data -> 'entity' AS entity,
                    data -> 'turns' -> 0 ->> 'text' AS first_question,
                    jsonb_array_length(data -> 'turns') / 2 AS n_questions
                FROM ask_sessions
                WHERE user_id = %s AND platform = %s
                ORDER BY updated_at DESC, session_id
                LIMIT %s OFFSET %s
                """,
                (int(user_id), platform, limit, offset),
            )
            rows = await cursor.fetchall()
        return [ChatSummary(**row) for row in rows]
