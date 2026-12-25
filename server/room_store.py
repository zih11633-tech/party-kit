"""Durable room checkpoints. One server process owns one SQLite file.

Only stable room metadata and settled results are stored, not the live game
object, pending challenges, socket handles or in-flight AI state.
"""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from anyio import CancelScope


class StoreError(RuntimeError):
    pass


class RoomStore:
    def __init__(self, path):
        self.path = Path(path).expanduser().resolve()
        self._lock = asyncio.Lock()
        self._owner = None
        self._conn = None
        self._executor = None
        self.failed = False

    @property
    def available(self):
        return not self.failed and self._owner is not None

    def check(self):
        if not self.available:
            raise StoreError("房间数据库不可用，请联系管理员重启服务")

    def _claim(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # OS advisory lock is released on process exit, including crashes.
        # Never unlink the lock file, which could allow a second owner on POSIX.
        fd = os.open(str(self.path) + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
        owner = os.fdopen(fd, "r+b")
        try:
            if os.name == "nt":
                import msvcrt
                if os.fstat(owner.fileno()).st_size == 0:
                    owner.write(b"0")
                    owner.flush()
                owner.seek(0)
                msvcrt.locking(owner.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(owner.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            owner.close()
            raise StoreError("数据库已被另一个服务进程使用；请使用单 worker") from None
        self._owner = owner

    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=5)
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA synchronous=FULL")
            return conn
        except BaseException:
            conn.close()
            raise

    def _open_sync(self):
        self._claim()
        try:
            # Restrictive permissions for newly-created databases on POSIX.
            fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
            os.close(fd)
            self._conn = self._connect()
            with self._conn as conn:
                version = conn.execute("PRAGMA user_version").fetchone()[0]
                if version not in (0, 1):
                    raise StoreError("不支持的房间数据库版本")
                if conn.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower() != "wal":
                    raise StoreError("房间数据库无法启用 WAL 模式")
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS rooms (
                        room_id TEXT PRIMARY KEY,
                        snapshot TEXT NOT NULL
                    )
                """)
                conn.execute("PRAGMA user_version=1")
                rows = conn.execute("SELECT room_id, snapshot FROM rooms").fetchall()
                result = []
                for room_id, raw in rows:
                    item = json.loads(raw)
                    if not isinstance(item, dict) or item.get("room_id") != room_id:
                        raise StoreError("房间快照无效")
                    result.append(item)
                return result
        except BaseException:
            self._close_sync()
            raise

    def _close_sync(self):
        try:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
        finally:
            if self._owner is not None:
                self._owner.close()
                self._owner = None

    async def _run(self, operation, *args, check=True):
        # Hold only the DB write queue here, never wait for network I/O under it.
        # An acknowledged checkpoint must be committed even if the WS drops.
        with CancelScope(shield=True):
            async with self._lock:
                if check:
                    self.check()
                # One dedicated worker owns the connection for its whole lifetime.
                task = asyncio.get_running_loop().run_in_executor(self._executor, operation, *args)
                try:
                    return await asyncio.shield(task)
                except asyncio.CancelledError:
                    # asyncio cancellation (e.g. server shutdown) is distinct
                    # from ASGI CancelScope; don't release DB ownership early.
                    try:
                        await task
                    except Exception:
                        self.failed = True
                        raise
                    raise
                except Exception as exc:
                    self.failed = True
                    if isinstance(exc, StoreError):
                        raise
                    raise StoreError("房间数据库读写失败") from exc

    async def open(self):
        if self._executor is not None:
            raise StoreError("房间数据库已经打开")
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="room-sqlite")
        self.failed = False
        try:
            return await self._run(self._open_sync, check=False)
        except BaseException:
            await self.close()
            raise

    def _save_sync(self, room_id, raw):
        with self._conn as conn:
            conn.execute(
                "INSERT INTO rooms(room_id,snapshot) VALUES (?,?) "
                "ON CONFLICT(room_id) DO UPDATE SET snapshot=excluded.snapshot",
                (room_id, raw),
            )

    async def save(self, snapshot):
        try:
            # ASCII JSON also survives lone surrogate characters from untrusted
            # client text without triggering a SQLite UTF-8 encoding error.
            raw = json.dumps(snapshot, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            self.failed = True
            raise StoreError("房间快照无法序列化") from exc
        await self._run(self._save_sync, snapshot["room_id"], raw)

    def _delete_sync(self, room_id):
        with self._conn as conn:
            conn.execute("DELETE FROM rooms WHERE room_id=?", (room_id,))

    async def delete(self, room_id):
        await self._run(self._delete_sync, room_id)

    async def close(self):
        if self._executor is None:
            return
        try:
            await self._run(self._close_sync, check=False)
        finally:
            self._executor.shutdown(wait=True)
            self._executor = None
