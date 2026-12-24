"""让一项集成测试的所有 WebSocket 共享同一事件循环和独立房间管理器。"""
import pytest
from fastapi.testclient import TestClient

from server import main
from server.room_manager import RoomManager
from server.ws_manager import ConnectionManager


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "rooms", RoomManager())
    monkeypatch.setattr(main, "connections", ConnectionManager())
    with TestClient(main.app) as test_client:
        yield test_client
