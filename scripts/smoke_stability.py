"""真实 uvicorn + WebSocket 多客户端验收。

终端 A：python -m uvicorn server.main:app --port 8010
终端 B：python scripts/smoke_stability.py [ws://127.0.0.1:8010/ws]
"""
import asyncio
import json
from contextlib import AsyncExitStack

import websockets
from smoke_m1 import Client, URL


def context(state):
    return {**{k: state[k] for k in ("roomId","gameId","gameEpoch")},
            "actorId": state["you"]["playerId"]}


async def recv(client, kind="state", seq=None):
    async def read():
        while True:
            msg = json.loads(await client.ws.recv())
            if msg["type"] == kind and (seq is None or msg["seq"] == seq):
                return msg["payload"]
            if msg["type"] == "error":
                raise AssertionError(msg["payload"])
    return await asyncio.wait_for(read(),5)


async def main():
    async with AsyncExitStack() as stack:
        async def connect(name):
            return Client(await stack.enter_async_context(websockets.connect(URL)),name)

        a,b,c,other = [await connect(name) for name in ("甲","乙","丙","另一房")]
        await a.send("room.create",{"nickname":"甲","gameType":"bomb"})
        sa = await recv(a,seq=a.seq)
        rid = sa["roomId"]
        for guest in (b,c):
            await guest.send("room.join",{"roomId":rid,"nickname":guest.name})
            sg = await recv(guest,seq=guest.seq)
            await guest.send("player.ready",{**context(sg),"ready":True})
            await recv(guest,seq=guest.seq)
        # 等待房主收到第三名已准备，以免竞争测试自身的消息队列。
        while len(sa["players"])!=3 or not all(p["ready"] for p in sa["players"]):
            sa = await recv(a)
        await a.send("game.start",{**context(sa),"low":1,"high":100,"truthDare":True})
        sa = await recv(a,seq=a.seq)
        old = context(sa)
        assert sa["game"]["bomb"] is None
        async def playing(client):
            state = await recv(client)
            while state["phase"] != "playing":
                state = await recv(client)
            return state
        sb,sc = await asyncio.gather(playing(b),playing(c))
        assert sb["gameId"] == sc["gameId"] == sa["gameId"]
        seat = sb["you"]
        await b.ws.close()
        offline = await recv(a)
        assert not next(p for p in offline["players"] if p["playerId"]==seat["playerId"])["online"]
        await other.send("room.create",{"nickname":"独立房","gameType":"truth"})
        assert (await recv(other,seq=other.seq))["roomId"]!=rid
        b = await connect("恢复")
        await b.send("room.join",{"roomId":rid,"token":seat["token"]})
        sb = await recv(b,seq=b.seq)
        assert sb["you"] == seat and sb["gameId"] == old["gameId"]
        assert next(p for p in sb["players"] if p["playerId"]==seat["playerId"])["online"]
        print("真实三客户端：掉线广播、独立房间、token 恢复原座位和对局 OK")

        await a.send("room.switch",{**old,"gameType":"doudizhu","cancelCurrent":True})
        sa = await recv(a,seq=a.seq)
        assert sa["roomId"] == rid and sa["gameId"] != old["gameId"]
        assert len(sa["players"])==3 and not sa["roundHistory"]
        await a.send("game.action",{**old,"action":"guess","number":3})
        assert (await recv(a,"error",a.seq))["code"]=="STALE_GAME"
        stale_b = context(sb)
        async def new_game(client):
            state = await recv(client)
            while state["gameType"]!="doudizhu":
                state = await recv(client)
            return state
        sb,sc = await asyncio.gather(new_game(b),new_game(c))
        await b.send("player.ready",{**stale_b,"ready":True})
        assert (await recv(b,"error",b.seq))["code"]=="STALE_GAME"
        for guest,state in ((b,sb),(c,sc)):
            await guest.send("player.ready",{**context(state),"ready":True})
            await recv(guest,seq=guest.seq)
        while not all(p["ready"] for p in sa["players"]):
            sa = await recv(a)
        await a.send("game.start",context(sa))
        sa = await recv(a,seq=a.seq)
        sb,sc = await asyncio.gather(playing(b),playing(c))
        cards = [p["game"]["myHand"] for p in (sa,sb,sc)]
        assert all(len(hand)==17 for hand in cards)
        assert len(set(x for hand in cards for x in hand))==51
        assert all("hands" not in p["game"] and not p["game"]["bottom"] for p in (sa,sb,sc))
        await c.send("room.leave",{"roomId":rid,"token":sc["you"]["token"]})
        assert (await recv(c,"room.leave.ack",c.seq))["roomId"]==rid
        after = await recv(a)
        assert after["phase"]=="waiting" and len(after["players"])==2
        assert after["gameId"]!=sa["gameId"] and not after["roundHistory"]
        print("同房换玩法、拒绝陈旧操作、三人手牌隔离、离场取消未结算局 OK")
        print("STABILITY SMOKE OK")


if __name__=="__main__":
    asyncio.run(main())
