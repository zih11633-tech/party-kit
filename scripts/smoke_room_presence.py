"""真实 WebSocket 冒烟：人数配置、随机庄家、离开确认、离线重连及超时回收。

默认服务端 60 秒离线宽限，测试约 1 分钟。客户端在等待时继续发心跳。
"""
import asyncio
import json
from contextlib import AsyncExitStack

import websockets
from smoke_m1 import Client, URL


async def recv(client, kind="state", timeout=8):
    async def read():
        while True:
            msg = json.loads(await client.ws.recv())
            if msg["type"] == kind:
                return msg
            if msg["type"] == "error":
                raise AssertionError(msg["payload"])
    return await asyncio.wait_for(read(), timeout)


async def snapshot(client, timeout=8):
    return (await recv(client, timeout=timeout))["payload"]


async def keepalive(client):
    while True:
        await asyncio.sleep(15)
        await client.send("heartbeat", {})


async def main():
    async with AsyncExitStack() as stack:
        async def connect(name):
            return Client(await stack.enter_async_context(websockets.connect(URL)), name)

        host, guest, third = [await connect(name) for name in ("房主", "好友", "第三名")]
        await host.send("room.create", {"gameType": "blackjack", "nickname": "房主"})
        initial = await snapshot(host)
        room = initial["roomId"]
        await host.send("room.configure", {"maxPlayers": 2})
        assert (await snapshot(host))["maxPlayers"] == 2
        await guest.send("room.join", {"roomId": room, "nickname": "好友"})
        await snapshot(host)
        seat = (await snapshot(guest))["you"]
        await third.send("room.join", {"roomId": room, "nickname": "第三名"})
        assert (await recv(third, "error"))["payload"]["code"] == "ROOM_FULL"
        await host.send("room.configure", {"maxPlayers": 3})
        assert (await snapshot(host))["maxPlayers"] == (await snapshot(guest))["maxPlayers"] == 3
        await guest.send("player.ready", {"ready": True})
        await snapshot(host)
        await snapshot(guest)
        await host.send("game.start", {"dealerMode": "random"})
        a, b = await asyncio.gather(snapshot(host), snapshot(guest))
        assert a["game"]["dealerId"] == b["game"]["dealerId"]
        assert a["game"]["dealerId"] in {initial["you"]["playerId"], seat["playerId"]}
        assert a["game"]["dealerMode"] == "random"
        await guest.send("room.leave", {"roomId": room, "token": seat["token"]})
        ack = await recv(guest, "room.leave.ack")
        assert ack["seq"] == guest.seq and ack["payload"]["roomId"] == room
        after = await snapshot(host)
        assert len(after["players"]) == 1 and after["phase"] == "waiting"
        print("21 点人数上限、随机真人庄家、主动离开同步 OK")

        await guest.send("room.join", {"roomId": room, "nickname": "好友"})
        await snapshot(host)
        seat = (await snapshot(guest))["you"]
        await guest.ws.close()
        assert not (await snapshot(host))["players"][1]["online"]
        resumed = await connect("重连")
        await resumed.send("room.join", {"roomId": room, "token": seat["token"]})
        assert (await snapshot(host))["players"][1]["online"]
        assert (await snapshot(resumed))["you"] == seat
        await host.ws.close()
        offline = await snapshot(resumed)
        assert offline["hostId"] == initial["you"]["playerId"]
        assert not offline["players"][0]["online"]
        heartbeat = asyncio.create_task(keepalive(resumed))
        try:
            after = await snapshot(resumed, timeout=75)
        finally:
            heartbeat.cancel()
            await asyncio.gather(heartbeat, return_exceptions=True)
        assert after["hostId"] == seat["playerId"] and len(after["players"]) == 1
        await third.send("room.join", {"roomId": room, "token": initial["you"]["token"]})
        assert (await recv(third, "error"))["payload"]["code"] == "INVALID_TOKEN"
        print("断线重连、离线超时回收、房主转移、旧 token 失效 OK — SMOKE ROOM PRESENCE OK")


if __name__ == "__main__":
    asyncio.run(main())
