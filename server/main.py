"""party-kit 后端最小骨架（M0）。

只提供健康检查与 WebSocket 占位，房间管理与玩法模块在 M1 实现。
启动：python -m uvicorn main:app --reload --host 0.0.0.0 --port 8000
"""

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="party-kit server", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "party-kit", "version": "0.1.0"}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    """占位回显，用于验证 WebSocket 链路；M1 替换为正式协议。"""
    await ws.accept()
    try:
        while True:
            data = await ws.receive_json()
            await ws.send_json({"type": "pong", "echo": data})
    except WebSocketDisconnect:
        pass
