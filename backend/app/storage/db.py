"""Async SQLite connection manager with WAL pragmas and sqlite-vec support."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import aiosqlite
import anyio

from app.core.errors import StorageError

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Single-connection async SQLite manager guarded by an asyncio.Lock."""

    def __init__(self, db_path: str, vector_backend_preference: str = "auto") -> None:
        self.db_path = db_path
        self.vector_backend_preference = vector_backend_preference
        self._conn: aiosqlite.Connection | None = None
        self._lock = asyncio.Lock()
        self.vector_backend: str = "numpy"
        self.fts5_ok: bool = False
        self.sqlite_version: str = ""

    @property
    def lock(self) -> asyncio.Lock:
        return self._lock

    @property
    def connection(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise StorageError("Database connection is not initialized.")
        return self._conn

    async def connect(self) -> None:
        """Open SQLite connection, apply WAL/foreign-key pragmas, and probe FTS5/sqlite-vec."""
        if self._conn is not None:
            return

        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

        conn = await aiosqlite.connect(self.db_path)
        conn.row_factory = aiosqlite.Row
        self._conn = conn

        try:
            await conn.execute("PRAGMA journal_mode = WAL")
            await conn.execute("PRAGMA busy_timeout = 5000")
            await conn.execute("PRAGMA foreign_keys = ON")
            await conn.execute("PRAGMA synchronous = NORMAL")

            cur = await conn.execute("SELECT sqlite_version()")
            row = await cur.fetchone()
            await cur.close()
            self.sqlite_version = str(row[0]) if row else ""

            # Probe FTS5 unicode61 capability
            await conn.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS _fts5_probe "
                "USING fts5(content, tokenize='unicode61')"
            )
            await conn.execute("DROP TABLE IF EXISTS _fts5_probe")
            await conn.commit()
            self.fts5_ok = True
        except Exception as exc:
            await self.close()
            raise StorageError(f"Failed to initialize SQLite database: {exc}") from exc

        await self._load_vector_extension()

    async def _load_vector_extension(self) -> None:
        if self.vector_backend_preference == "numpy":
            self.vector_backend = "numpy"
            return

        conn = self.connection
        try:
            import sqlite_vec

            await conn.enable_load_extension(True)
            try:
                await conn.load_extension(sqlite_vec.loadable_path())
            finally:
                await conn.enable_load_extension(False)

            cur = await conn.execute("SELECT vec_version()")
            row = await cur.fetchone()
            await cur.close()
            if row is not None:
                self.vector_backend = "sqlite_vec"
                logger.info("Loaded sqlite-vec extension version %s", row[0])
                return
        except Exception as exc:
            logger.warning("sqlite-vec unavailable, falling back to NumPy cosine: %s", exc)

        self.vector_backend = "numpy"

    async def close(self) -> None:
        """Close the active SQLite connection."""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    async def rollback_shielded(self) -> None:
        """Complete a rollback on the active connection even under AnyIO/asyncio cancellation."""
        conn = self._conn
        if conn is None:
            return
        task = asyncio.ensure_future(conn.rollback())
        pending_cancel: asyncio.CancelledError | None = None
        with anyio.CancelScope(shield=True):
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError as exc:
                    pending_cancel = exc
                except ValueError:
                    break
            with contextlib.suppress(ValueError):
                await task
        if pending_cancel is not None:
            raise pending_cancel

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[aiosqlite.Connection]:
        """Execute a locked SQLite transaction with automatic commit/rollback."""
        async with self._lock:
            conn = self.connection
            if conn.in_transaction:
                logger.warning(
                    "Detected stray active SQLite transaction before BEGIN; rolling back."
                )
                await self.rollback_shielded()
            try:
                await conn.execute("BEGIN")
                yield conn
                await conn.commit()
            except BaseException:
                await self.rollback_shielded()
                raise

    async def execute(
        self, sql: str, parameters: tuple[Any, ...] | list[Any] = ()
    ) -> aiosqlite.Cursor:
        async with self._lock:
            conn = self.connection
            if conn.in_transaction:
                logger.warning(
                    "Detected stray active SQLite transaction before execute; rolling back."
                )
                await self.rollback_shielded()
            try:
                cur = await conn.execute(sql, parameters)
                await conn.commit()
                return cur
            except BaseException:
                await self.rollback_shielded()
                raise

    async def fetchone(
        self, sql: str, parameters: tuple[Any, ...] | list[Any] = ()
    ) -> aiosqlite.Row | None:
        async with self._lock:
            cur = await self.connection.execute(sql, parameters)
            try:
                return await cur.fetchone()
            finally:
                with anyio.CancelScope(shield=True):
                    await cur.close()

    async def fetchall(
        self, sql: str, parameters: tuple[Any, ...] | list[Any] = ()
    ) -> list[aiosqlite.Row]:
        async with self._lock:
            cur = await self.connection.execute(sql, parameters)
            try:
                rows = await cur.fetchall()
                return list(rows)
            finally:
                with anyio.CancelScope(shield=True):
                    await cur.close()

    async def check_health(self) -> dict[str, Any]:
        """Verify DB connectivity, FTS5 status, and active vector backend."""
        db_ok = False
        if self._conn is not None:
            try:
                row = await self.fetchone("SELECT 1 AS ok")
                db_ok = bool(row and row["ok"] == 1)
            except Exception:
                db_ok = False
        return {
            "db_ok": db_ok,
            "fts5_ok": self.fts5_ok,
            "vector_backend": self.vector_backend,
            "sqlite_version": self.sqlite_version,
        }
