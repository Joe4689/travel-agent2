import asyncio
import logging
import random
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

logger = logging.getLogger(__name__)

SQLITE_PREFIX = "sqlite:///"
PURGE_EVERY = 3600  # seconds
SETUP_ATTEMPTS = 30


def sqlite_path(database_url: str) -> str:
    if not database_url.startswith(SQLITE_PREFIX) or database_url == SQLITE_PREFIX:
        # never show the URL: it can hold a password
        raise ValueError("DATABASE_URL must look like sqlite:///chats.db")
    return database_url.removeprefix(SQLITE_PREFIX)


class SessionStore:
    """Where chats are saved, and when each was last used so that old ones can go."""

    def __init__(
        self,
        saver: BaseCheckpointSaver | None = None,
        conn: aiosqlite.Connection | None = None,
        ttl_seconds: float = 30 * 24 * 3600,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.saver = saver or InMemorySaver()
        self._conn = conn
        self._ttl = ttl_seconds
        self._clock = clock
        self._last_used: dict[str, float] = {}  # only without a database
        self._next_purge = 0.0

    async def _write(self, sql: str, values: tuple) -> None:
        # the saver uses the same connection, and holds this lock while it writes
        async with self.saver.lock:
            try:
                await self._conn.execute(sql, values)
                await self._conn.commit()
            except BaseException:
                await self._conn.rollback()
                raise

    async def recover(self) -> None:
        """End a write of the saver that failed half-way, such as after "database is locked".

        While its transaction stays open, every later write on this connection fails too.
        """
        if self._conn is not None:
            async with self.saver.lock:
                await self._conn.rollback()

    async def touch(self, thread_id: str, user_id: str | None = None) -> None:
        now = self._clock()
        if self._conn is None:
            self._last_used[thread_id] = now
        else:
            await self._write(
                "INSERT INTO chat_sessions (thread_id, last_used, user_id) VALUES (?, ?, ?) "
                "ON CONFLICT (thread_id) DO UPDATE SET last_used = excluded.last_used",
                (thread_id, now, user_id),
            )
        if now >= self._next_purge:
            self._next_purge = now + PURGE_EVERY
            await self.purge()

    async def purge(self) -> int:
        """Delete the chats that nobody used within the time limit."""
        cutoff = self._clock() - self._ttl
        if self._conn is None:
            old = [t for t, used in self._last_used.items() if used < cutoff]
        else:
            async with self._conn.execute(
                "SELECT thread_id FROM chat_sessions WHERE last_used < ?", (cutoff,)
            ) as rows:
                old = [row[0] async for row in rows]
        for thread_id in old:
            await self.saver.adelete_thread(thread_id)
            if self._conn is None:
                del self._last_used[thread_id]
            else:
                await self._write("DELETE FROM chat_sessions WHERE thread_id = ?", (thread_id,))
        if old:
            logger.info("deleted %d chats that were no longer used", len(old))
        return len(old)


async def _add_user_id(conn: aiosqlite.Connection) -> None:
    """Databases from before there were accounts miss the column; their chats have no user."""
    async with conn.execute("PRAGMA table_info(chat_sessions)") as rows:
        columns = [row[1] async for row in rows]
    if "user_id" not in columns:
        try:
            await conn.execute("ALTER TABLE chat_sessions ADD COLUMN user_id TEXT")
        except aiosqlite.OperationalError as exc:
            # another server process was faster
            if "duplicate column" not in str(exc):
                raise
    await conn.execute("CREATE INDEX IF NOT EXISTS chat_sessions_user ON chat_sessions (user_id)")


async def _create_tables(saver: AsyncSqliteSaver, conn: aiosqlite.Connection) -> None:
    # switching a new file to WAL ignores busy_timeout, so server processes that
    # start together can get "database is locked" here
    for attempt in range(SETUP_ATTEMPTS):
        try:
            await saver.setup()
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS chat_sessions "
                "(thread_id TEXT PRIMARY KEY, last_used REAL NOT NULL, user_id TEXT)"
            )
            await _add_user_id(conn)
            await conn.commit()
            return
        except aiosqlite.OperationalError as exc:
            if "locked" not in str(exc) or attempt == SETUP_ATTEMPTS - 1:
                raise
            await conn.rollback()
            await asyncio.sleep(random.uniform(0.05, 0.2))


@asynccontextmanager
async def open_sqlite_store(database_url: str, ttl_seconds: float) -> AsyncIterator[SessionStore]:
    path = sqlite_path(database_url)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(path) as conn:
        # wait for another server process instead of failing at once
        await conn.execute("PRAGMA busy_timeout = 5000")
        # chats are plain data, so never rebuild other Python objects from the file
        saver = AsyncSqliteSaver(conn, serde=JsonPlusSerializer(allowed_msgpack_modules=None))
        await _create_tables(saver, conn)
        yield SessionStore(saver, conn, ttl_seconds)
