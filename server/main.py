"""FastAPI 入口：M0 健康检查与 WebSocket 协议连通性。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from .ws_manager import manager


APP_NAME = "party-kit-api"
APP_VERSION = "0.1.0"

app = FastAPI(
    title="Party Kit API",
    description="线下聚会辅助工具后端服务",
    version=APP_VERSION,
)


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
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    """M0 WebSocket 入口：验证 JSON 信封并响应 heartbeat。"""
    await manager.connect(websocket)
    try:
        while True:
            raw_message = await websocket.receive_text()

            try:
                message = json.loads(raw_message)
            except json.JSONDecodeError:
                await manager.send_json(
                    websocket,
                    make_error("INVALID_JSON", "消息必须是合法 JSON"),
                )
                continue

            if not isinstance(message, dict):
                await manager.send_json(
                    websocket,
                    make_error("INVALID_MESSAGE", "消息顶层必须是 JSON 对象"),
                )
                continue

            message_type = message.get("type")
            seq = message.get("seq")
            payload = message.get("payload", {})

            if not isinstance(message_type, str) or not message_type:
                await manager.send_json(
                    websocket,
                    make_error("INVALID_MESSAGE", "缺少有效的 type 字段", seq),
                )
                continue

            if seq is not None and (isinstance(seq, bool) or not isinstance(seq, int)):
                await manager.send_json(
                    websocket,
                    make_error("INVALID_MESSAGE", "seq 必须是整数", seq=None),
                )
                continue

            if not isinstance(payload, dict):
                await manager.send_json(
                    websocket,
                    make_error("INVALID_MESSAGE", "payload 必须是 JSON 对象", seq),
                )
                continue

            if message_type == "heartbeat":
                await manager.send_json(
                    websocket,
                    {
                        "type": "heartbeat.ack",
                        "seq": seq,
                        "payload": {"ok": True},
                        "ts": now_ms(),
                    },
                )
            else:
                await manager.send_json(
                    websocket,
                    make_error(
                        "UNSUPPORTED_MESSAGE",
                        f"M0 暂不支持消息类型：{message_type}",
                        seq,
                    ),
                )
    except WebSocketDisconnect:
        pass
    finally:
        await manager.disconnect(websocket)
