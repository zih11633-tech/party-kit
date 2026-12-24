"""真实 WebSocket 三人斗地主闭环；先启动 uvicorn。
python scripts/smoke_doudizhu.py ws://127.0.0.1:8000/ws
"""
import asyncio
from contextlib import AsyncExitStack

import websockets
from smoke_m1 import Client, URL


async def main():
    async with AsyncExitStack() as stack:
        clients = [Client(await stack.enter_async_context(websockets.connect(URL)), str(i)) for i in range(3)]
        host = clients[0]
        async def states():
            return [await c.recv_state() for c in clients]
        await host.send("room.create", {"nickname":"房主","gameType":"doudizhu"})
        room = (await host.recv_state())["roomId"]
        for i in (1,2):
            await clients[i].send("room.join", {"roomId":room,"nickname":f"玩家{i}"})
            for c in clients[:i+1]: await c.recv_state()
        for c in clients[1:]:
            await c.send("player.ready", {"ready":True})
            await states()
        await host.send("game.start", {})
        ss = await states()
        assert len(set(sum([s["game"]["myHand"] for s in ss],[]))) == 51
        assert all("hands" not in s["game"] and not s["game"]["bottom"] for s in ss)
        idx = next(i for i,s in enumerate(ss) if s["you"]["playerId"]==ss[0]["game"]["currentPlayerId"])
        await clients[idx].send("game.action", {"action":"bid","bid":3})
        ss = await states()
        assert len(ss[idx]["game"]["myHand"])==20
        print("发牌、叫地主、手牌隔离 OK")
        # 另一玩家真实断线后恢复，手牌不得变化。
        target = (idx+1)%3
        before = ss[target]
        await clients[target].ws.close()
        for i,c in enumerate(clients):
            if i!=target:
                s=await c.recv_state()
                assert not next(p for p in s["players"] if p["playerId"]==before["you"]["playerId"])["online"]
        clients[target] = Client(await stack.enter_async_context(websockets.connect(URL)), "rejoin")
        host = clients[0]
        await clients[target].send("room.join", {"roomId":room,"token":before["you"]["token"]})
        ss=await states()
        assert ss[target]["game"]["myHand"]==before["game"]["myHand"]
        print("断线恢复 OK")
        # 始终由地主单张领出，另外两人选择不出，直至地主出完。
        for turn in range(60):
            if ss[0]["phase"]=="finished": break
            current=ss[0]["game"]["currentPlayerId"]
            i=next(i for i,s in enumerate(ss) if s["you"]["playerId"]==current)
            g=ss[i]["game"]
            payload={"action":"play","cards":[g["myHand"][0]]} if g["lastPlay"] is None else {"action":"pass"}
            await clients[i].send("game.action",payload)
            ss=await states()
        assert all(s["phase"]=="finished" and s["game"]["winnerSide"]=="landlord" for s in ss)
        await host.send("game.start",{})
        ss=await states()
        assert all(s["phase"]=="playing" and s["game"]["stage"]=="bidding" for s in ss)
        print("出牌、结算、重开 OK — SMOKE DOUDIZHU OK")


if __name__=="__main__":
    asyncio.run(main())
