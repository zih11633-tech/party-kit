"""真实 WebSocket 倒计时冒烟（默认时长下需约 1 分钟）。
先启动 uvicorn，再运行 python scripts/smoke_doudizhu_timer.py ws://127.0.0.1:8000/ws
"""
import asyncio
import json
from contextlib import AsyncExitStack

import websockets
from smoke_m1 import Client, URL


async def main():
    async with AsyncExitStack() as stack:
        clients = [Client(await stack.enter_async_context(websockets.connect(URL)), str(i)) for i in range(3)]
        host = clients[0]

        async def states(timeout=5):
            async def recv(c):
                while True:
                    msg = json.loads(await c.ws.recv())
                    if msg["type"] == "state":
                        return msg["payload"]
                    if msg["type"] == "error":
                        raise AssertionError(msg["payload"])
            return await asyncio.wait_for(asyncio.gather(*(recv(c) for c in clients)), timeout=timeout)

        async def wait_timeout(ss):
            g = ss[0]["game"]
            return await states(max(0, g["deadlineAt"]-g["serverNow"])/1000+5)

        await host.send("room.create", {"nickname":"房主","gameType":"doudizhu"})
        room = (await host.recv_state())["roomId"]
        for i in (1,2):
            await clients[i].send("room.join", {"roomId":room,"nickname":str(i)})
            for c in clients[:i+1]:
                await c.recv_state()
        for c in clients[1:]:
            await c.send("player.ready", {"ready":True})
            await states()
        await host.send("game.start", {})
        ss = await states()
        ids = [s["you"]["playerId"] for s in ss]
        g = ss[0]["game"]
        assert all(s["game"]["deadlineAt"] == g["deadlineAt"] for s in ss)
        ss = await wait_timeout(ss)
        assert ss[0]["game"]["bids"][-1]["bid"] == 0
        print("叫地主超时不叫，三端同步 OK")
        actor = ids.index(ss[0]["game"]["currentPlayerId"])
        await clients[actor].send("game.action", {"action":"bid","bid":1,"turnId":ss[0]["game"]["turnId"]})
        ss = await states()
        for _ in range(2):
            ss = await wait_timeout(ss)
        assert ss[0]["game"]["stage"] == "doubling" and all(not rob["rob"] for rob in ss[0]["game"]["robs"])
        ss = await wait_timeout(ss)
        assert all(s["game"]["stage"] == "cards" and s["game"]["doubles"] == dict.fromkeys(ids,1) for s in ss)
        print("抢地主超时不抢，加倍超时不加倍 OK")
        landlord = ids.index(ss[0]["game"]["landlordId"])
        before = len(ss[landlord]["game"]["myHand"])
        ss = await wait_timeout(ss)
        assert all(ids[landlord] in s["game"]["autoPlayers"] and s["game"]["lastAutoAction"]["action"] == "play" for s in ss)
        assert len(ss[landlord]["game"]["myHand"]) < before
        print("出牌超时自动托管，合法出牌 OK")
        await clients[landlord].send("game.action",{"action":"auto.cancel"})
        ss = await states()
        assert all(ids[landlord] not in s["game"]["autoPlayers"] for s in ss)
        print("取消托管三端同步 OK — SMOKE DOUDIZHU TIMER OK")


if __name__ == "__main__":
    asyncio.run(main())
