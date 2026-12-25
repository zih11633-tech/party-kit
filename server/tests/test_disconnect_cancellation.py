"""WebSocket cancellation must not interrupt offline notification and seat retention."""
import asyncio

import anyio
import pytest
from fastapi import WebSocketDisconnect

from server import main
from server.room_manager import RoomManager
from server.ws_manager import ConnectionManager


class Socket:
    def __init__(self):
        self.messages = []
        self.before_send = None

    async def accept(self):
        pass

    async def receive_text(self):
        raise WebSocketDisconnect(code=1000)

    async def send_json(self, message):
        if self.before_send is not None:
            self.before_send(message)
        # ASGI send has cancellation checkpoints (e.g. TestClient's memory stream).
        await anyio.sleep(0)
        self.messages.append(message)

    @property
    def state(self):
        return self.messages[-1]["payload"]


@pytest.mark.parametrize("cancel_at", ["connection_cleanup", "offline_broadcast"])
def test_cancelled_websocket_still_notifies_room_and_retains_seat(monkeypatch, cancel_at):
    async def scenario():
        rooms = RoomManager()
        connections = ConnectionManager()
        monkeypatch.setattr(main, "rooms", rooms)
        monkeypatch.setattr(main, "connections", connections)
        host, guest = Socket(), Socket()
        await rooms.create_room(host, "房主")
        room_id = host.state["roomId"]
        await rooms.join_room(guest, room_id, "客人")
        guest_id = guest.state["you"]["playerId"]
        token = guest.state["you"]["token"]

        with anyio.CancelScope() as scope:
            if cancel_at == "connection_cleanup":
                original_disconnect = connections.disconnect

                async def cancel_disconnect(socket):
                    scope.cancel()
                    await anyio.sleep(0)
                    await original_disconnect(socket)

                monkeypatch.setattr(connections, "disconnect", cancel_disconnect)
            else:
                def cancel_offline_broadcast(message):
                    if any(p["playerId"] == guest_id and not p["online"]
                           for p in message["payload"]["players"]):
                        scope.cancel()

                host.before_send = cancel_offline_broadcast

            await main.websocket_endpoint(guest)

        assert scope.cancel_called
        assert await connections.connection_count() == 0
        assert len(host.state["players"]) == 2
        assert next(p for p in host.state["players"] if p["playerId"] == guest_id)["online"] is False

        host.before_send = None
        reconnected = Socket()
        await rooms.join_room(reconnected, room_id, None, token=token)
        assert reconnected.state["you"]["playerId"] == guest_id
        assert reconnected.state["you"]["token"] == token
        assert next(p for p in host.state["players"] if p["playerId"] == guest_id)["online"] is True

    asyncio.run(scenario())
