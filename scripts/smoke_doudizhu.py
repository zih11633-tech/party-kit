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
        ids = [s["you"]["playerId"] for s in ss]
        assert all(s["game"]["scores"] == dict.fromkeys(ids, 0) for s in ss)
        await clients[idx].send("game.action", {"action":"bid","bid":1})
        ss = await states()
        # 第二座位抢，第三座不抢，首叫者反抢。
        for decision in (True, False, True):
            actor = ids.index(ss[0]["game"]["currentPlayerId"])
            await clients[actor].send("game.action", {"action":"rob","rob":decision})
            ss = await states()
        assert all(s["game"]["landlordId"] == ids[idx] and s["game"]["multiplier"] == 4 for s in ss)
        assert len(ss[idx]["game"]["myHand"])==20
        assert all(not s["game"]["revealedHand"] for s in ss)
        for n, c in enumerate(clients):
            await c.send("game.action", {"action":"double","factor":4 if n==idx else 2})
            ss = await states()
        assert all(s["game"]["stage"] == "cards" for s in ss)
        await host.send("game.action", {"action":"challenge.toggle","enabled":True})
        ss = await states()
        assert all(s["game"]["truthDare"] for s in ss)
        print("发牌、叫抢地主、超级加倍、对局中开启联动、手牌隔离 OK")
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
        expected = {p: 128 if p==ids[idx] else -64 for p in ids}
        assert all(s["game"]["scores"] == expected and s["game"]["spring"] == "spring" for s in ss)
        losers = [i for i in range(3) if i!=idx]
        for i, kind in zip(losers, ("truth", "skip")):
            await clients[i].send("game.action", {"action":"challenge.choose","kind":kind})
            ss = await states()
        assert all({c["status"] for c in s["game"]["challenges"]} == {"drawn", "skipped"} for s in ss)
        await host.send("game.start",{})
        ss=await states()
        assert all(s["phase"]=="playing" and s["game"]["stage"]=="bidding" and s["game"]["scores"]==expected and s["game"]["truthDare"] for s in ss)
        # 新一局任意人明牌，直接成为地主，其余手牌仍然保密。
        await clients[0].send("game.action", {"action":"reveal"})
        ss = await states()
        assert all(s["game"]["landlordId"]==ids[0] and s["game"]["revealedHand"]==ss[0]["game"]["myHand"] for s in ss)
        assert all("hands" not in s["game"] for s in ss)
        print("春天、积分守恒、败方独立抽题、跨局积分、明牌 OK — SMOKE DOUDIZHU OK")



if __name__=="__main__":
    asyncio.run(main())
