"""Accounts and their logins, in the same database as the chats and bookings."""

import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite

from schemas.user import User
from services.session_store import sqlite_path


class EmailTakenError(Exception):
    pass


class UserStore:
    """Keeps password hashes and hashes of login tokens, never the passwords or tokens."""

    def __init__(self, conn: aiosqlite.Connection, clock: Callable[[], float] = time.time) -> None:
        self._conn = conn
        self.clock = clock

    async def _write(self, sql: str, values: tuple) -> None:
        try:
            await self._conn.execute(sql, values)
        finally:
            await self._conn.commit()

    async def add(self, user: User, password_hash: str) -> None:
        try:
            await self._write(
                "INSERT INTO users (user_id, email, full_name, password_hash, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (user.user_id, user.email, user.full_name, password_hash, self.clock()),
            )
        except aiosqlite.IntegrityError as exc:
            raise EmailTakenError from exc

    async def by_email(self, email: str) -> tuple[User, str] | None:
        """The account and its password hash."""
        async with self._conn.execute(
            "SELECT user_id, full_name, email, password_hash FROM users WHERE email = ?", (email,)
        ) as rows:
            row = await rows.fetchone()
        return (User(user_id=row[0], full_name=row[1], email=row[2]), row[3]) if row else None

    async def add_login(self, token_hash: str, user_id: str, expires_at: float) -> None:
        now = self.clock()
        await self._write("DELETE FROM logins WHERE expires_at <= ?", (now,))
        await self._write(
            "INSERT INTO logins (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (token_hash, user_id, now, expires_at),
        )

    async def by_login(self, token_hash: str) -> User | None:
        async with self._conn.execute(
            "SELECT users.user_id, full_name, email FROM logins "
            "JOIN users ON users.user_id = logins.user_id "
            "WHERE token_hash = ? AND expires_at > ?",
            (token_hash, self.clock()),
        ) as rows:
            row = await rows.fetchone()
        return User(user_id=row[0], full_name=row[1], email=row[2]) if row else None

    async def end_login(self, token_hash: str) -> None:
        await self._write("DELETE FROM logins WHERE token_hash = ?", (token_hash,))


@asynccontextmanager
async def open_user_store(database_url: str | None) -> AsyncIterator[UserStore]:
    """Without a database, accounts are kept in memory until the app stops."""
    path = ":memory:"
    if database_url:
        path = sqlite_path(database_url)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(path) as conn:
        # wait for another server process instead of failing at once
        await conn.execute("PRAGMA busy_timeout = 5000")
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS users ("
            "user_id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, full_name TEXT NOT NULL, "
            "password_hash TEXT NOT NULL, created_at REAL NOT NULL)"
        )
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS logins ("
            "token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users (user_id), "
            "created_at REAL NOT NULL, expires_at REAL NOT NULL)"
        )
        await conn.commit()
        yield UserStore(conn)
