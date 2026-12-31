"""Travellers' preferences, in the same database as the accounts, chats and bookings."""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite
from pydantic import ValidationError

from services.memory import TravelPreferences
from services.session_store import sqlite_path

logger = logging.getLogger(__name__)


class SQLiteMemoryStore:
    """One row per traveller. After "forget my data" it only says that nothing may be saved."""

    def __init__(self, conn: aiosqlite.Connection, clock: Callable[[], float] = time.time) -> None:
        self._conn = conn
        self._clock = clock
        self._lock = asyncio.Lock()

    async def _write(self, sql: str, values: tuple) -> None:
        async with self._lock:
            try:
                await self._conn.execute(sql, values)
                await self._conn.commit()
            except BaseException:
                # or every later write fails after "database is locked"
                await self._conn.rollback()
                raise

    async def retrieve(self, user_id: str) -> TravelPreferences | None:
        async with self._conn.execute(
            "SELECT preferences FROM memories WHERE user_id = ?", (user_id,)
        ) as rows:
            row = await rows.fetchone()
        return _read(row[0]) if row else None

    async def save(self, user_id: str, preferences: TravelPreferences) -> None:
        await self._write(
            "INSERT INTO memories (user_id, preferences, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT (user_id) DO UPDATE SET preferences = excluded.preferences, "
            "updated_at = excluded.updated_at",
            (user_id, preferences.model_dump_json(), self._clock()),
        )


def _read(saved: str) -> TravelPreferences:
    """One value that no longer fits the rules must not cost the traveller the rest."""
    known = {}
    for name, value in json.loads(saved).items():
        try:
            TravelPreferences.model_validate({name: value})
        except ValidationError:
            logger.warning("ignored a saved %s that is no longer valid", name)
            continue
        known[name] = value
    return TravelPreferences(**known)


@asynccontextmanager
async def open_memory_store(database_url: str) -> AsyncIterator[SQLiteMemoryStore]:
    path = sqlite_path(database_url)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(path) as conn:
        # wait for another server process instead of failing at once
        await conn.execute("PRAGMA busy_timeout = 5000")
        # so "forget my data" also overwrites the old data in the file
        await conn.execute("PRAGMA secure_delete = ON")
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS memories "
            "(user_id TEXT PRIMARY KEY, preferences TEXT NOT NULL, updated_at REAL NOT NULL)"
        )
        await conn.commit()
        yield SQLiteMemoryStore(conn)
