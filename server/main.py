"""FastAPI 入口：REST 健康检查与 WebSocket 消息分发。"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
from typing import Any

from anyio import CancelScope
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from .games import bomb, truth, werewolf, doudizhu, blackjack, board_common, bluff
from .room_manager import RoomError, RoomManager
from .room_store import RoomStore
from .ws_manager import manager as connections

GAME_ERRORS = (RoomError, bomb.GameError, truth.GameError, werewolf.GameError, doudizhu.GameError, blackjack.GameError, board_common.GameError, bluff.GameError)


logger = logging.getLogger(__name__)

APP_NAME = "party-kit-api"
APP_VERSION = "0.2.0"
# 客户端每 20 秒心跳；长期无消息时主动关闭半开连接，避免幽灵在线座位。
WS_IDLE_SECONDS = 70

@asynccontextmanager
async def lifespan(app: FastAPI):
    await rooms.open()
    task = asyncio.create_task(rooms.run_timers())
    try:
        yield
    finally:
        task.cancel()
        try:
            with suppress(asyncio.CancelledError):
                await task
        finally:
            try:
                await rooms.stop_xiangqi_tasks()
            finally:
                await rooms.close()


app = FastAPI(
    lifespan=lifespan,
    title="Party Kit API",
    description="线下聚会辅助工具后端服务",
    version=APP_VERSION,
)

def _default_rooms():
    # Tests explicitly inject in-memory managers. Normal server launches default
    # to durable local SQLite. Use a single uvicorn worker per DB file.
    path = os.environ.get("PARTY_KIT_ROOM_DB")
    if path == ":memory:":
        return RoomManager()
    return RoomManager(RoomStore(path or Path(__file__).resolve().parent / "data" / "rooms.sqlite3"))


rooms = _default_rooms()


def now_ms() -> int:
    """返回 UTC Unix 毫秒时间戳。"""
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def make_error(code: str, message: str, seq: Any = None) -> dict[str, Any]:
    return {
        "type": "error",
        "seq": seq,
        "payload": {"code": code, "message": message},
        "ts": now_ms(),
    }


@app.get("/", tags=["system"])
async def index() -> dict[str, str]:
    return {"name": APP_NAME, "version": APP_VERSION, "health": "/health"}


@app.get("/health", tags=["system"])
async def health():
    if rooms.store is not None and not rooms.store.available:
        return JSONResponse({"status": "storage_unavailable"}, status_code=503)
    return {"status": "ok"}


async def _dispatch(
    websocket: WebSocket,
    message_type: str,
    payload: dict[str, Any],
    seq: int | None = None,
) -> bool:
    """把业务消息分发给 RoomManager；返回 False 表示消息类型不受支持。"""
    if message_type == "room.create":
        await rooms.create_room(
            websocket,
            payload.get("nickname"),
            payload.get("gameType", "bomb"),
            seq,
            category=payload.get("category"),
        )
    elif message_type == "room.join":
        await rooms.join_room(
            websocket,
            payload.get("roomId"),
            payload.get("nickname"),
            payload.get("token"),
            seq,
        )
    elif message_type == "room.leave":
        await rooms.leave_room(websocket, payload.get("roomId"), payload.get("token"))
        # 保留旧客户端空 payload 只广播的行为；定向退出需要确认。
        if "roomId" in payload or payload.get("ack") is True:
            await connections.send_json(websocket, {
                "type": "room.leave.ack", "seq": seq,
                "payload": {"roomId": payload.get("roomId")}, "ts": now_ms(),
            })
    elif message_type == "room.switch":
        await rooms.switch_game(websocket, payload, seq)
    elif message_type == "room.kick":
        await rooms.manage_player(websocket, payload, seq)
    elif message_type == "room.transfer":
        await rooms.manage_player(websocket, payload, seq, transfer=True)
    elif message_type == "room.configure":
        await rooms.configure_room(websocket, payload, seq)
    elif message_type == "player.ready":
        await rooms.set_ready(websocket, payload.get("ready"), seq, context=payload)
    elif message_type == "game.start":
        await rooms.start_game(websocket, payload, seq)
    elif message_type == "game.hint":
        await rooms.game_hint(websocket, payload, seq)
    elif message_type == "game.action":
        await rooms.game_action(websocket, payload.get("action"), payload, seq)
    else:
        return False
    return True


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    """WebSocket 入口：校验 JSON 信封，处理心跳与房间/玩法消息。"""
    await connections.connect(websocket)
    try:
        while True:
            raw_message = await asyncio.wait_for(websocket.receive_text(), timeout=WS_IDLE_SECONDS)

            try:
                message = json.loads(raw_message)
            except json.JSONDecodeError:
                await connections.send_json(
                    websocket,
                    make_error("INVALID_JSON", "消息必须是合法 JSON"),
                )
                continue

            if not isinstance(message, dict):
                await connections.send_json(
                    websocket,
                    make_error("INVALID_MESSAGE", "消息顶层必须是 JSON 对象"),
                )
                continue

            message_type = message.get("type")
            seq = message.get("seq")
            payload = message.get("payload", {})

            if not isinstance(message_type, str) or not message_type:
                await connections.send_json(
                    websocket,
                    make_error("INVALID_MESSAGE", "缺少有效的 type 字段", seq),
                )
                continue

            if seq is not None and (isinstance(seq, bool) or not isinstance(seq, int)):
                await connections.send_json(
                    websocket,
                    make_error("INVALID_MESSAGE", "seq 必须是整数", seq=None),
                )
                continue

            if not isinstance(payload, dict):
                await connections.send_json(
                    websocket,
                    make_error("INVALID_MESSAGE", "payload 必须是 JSON 对象", seq),
                )
                continue

            if message_type == "heartbeat":
                await connections.send_json(
                    websocket,
                    {
                        "type": "heartbeat.ack",
                        "seq": seq,
                        "payload": {"ok": True},
                        "ts": now_ms(),
                    },
                )
                continue

            try:
                handled = await _dispatch(websocket, message_type, payload, seq)
            except GAME_ERRORS as exc:
                await connections.send_json(
                    websocket, make_error(exc.code, exc.message, seq)
                )
                continue
            except Exception:
                logger.exception("WebSocket 业务异常: %s", message_type)
                await connections.send_json(
                    websocket,
                    make_error("INTERNAL_ERROR", "服务器内部错误", seq),
                )
                continue

            if not handled:
                await connections.send_json(
                    websocket,
                    make_error(
                        "UNSUPPORTED_MESSAGE",
                        f"暂不支持消息类型：{message_type}",
                        seq,
                    ),
                )
    except asyncio.TimeoutError:
        with suppress(Exception):
            await websocket.close(code=1001)
    except WebSocketDisconnect:
        pass
    finally:
        # ASGI 的取消可能在关闭连接后继续传播，打断房间离线标记或广播。
        # 完成清理再允许取消，避免其他玩家一直看到旧名单。
        with CancelScope(shield=True):
            try:
                await connections.disconnect(websocket)
            finally:
                try:
                    await rooms.disconnect(websocket)
                except RoomError as exc:
                    if exc.code != "STORAGE_UNAVAILABLE":
                        raise
                    logger.warning("数据库不可用，断开连接时未继续修改房间")
