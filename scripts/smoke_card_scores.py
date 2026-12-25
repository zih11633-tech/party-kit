"""真实 WebSocket：用完整对局验证斗地主和21点的房间积分继承。"""
import asyncio
from contextlib import AsyncExitStack

import websockets
from smoke_m1 import Client, URL
from smoke_room_presence import recv, snapshot


async def smoke(game_type):
    async with AsyncExitStack() as stack:
        clients = [Client(await stack.enter_async_context(websockets.connect(URL)), f"玩家{i+1}")
                   for i in range(3)]

        async def states():
            ss = await asyncio.gather(*(snapshot(c) for c in clients))
            assert all(s["cardScores"] == ss[0]["cardScores"] for s in ss)
            assert all(s["completedRounds"] == ss[0]["completedRounds"] for s in ss)
            return ss

        async def act(ss, i, action, **payload):
            await clients[i].send("game.action", {"action": action, "turnId": ss[i]["game"]["turnId"], **payload})
            return await states()

        def actor(ss):
            return next(i for i, s in enumerate(ss) if s["you"]["playerId"] == ss[0]["game"]["currentPlayerId"])

        await clients[0].send("room.create", {"gameType": game_type, "nickname": "房主"})
        created = await snapshot(clients[0])
        room_id = created["roomId"]
        for i in (1, 2):
            await clients[i].send("room.join", {"roomId": room_id, "nickname": f"好友{i}"})
            ss = await asyncio.gather(*(snapshot(c) for c in clients[:i+1]))
        for i in (1, 2):
            await clients[i].send("player.ready", {"ready": True})
            ss = await states()
        config = {"dealerMode": "rotate"} if game_type == "blackjack" else {}
        await clients[0].send("game.start", config)
        ss = await states()

        if game_type == "doudizhu":
            ss = await act(ss, actor(ss), "bid", bid=3)
            for i in range(3):
                ss = await act(ss, i, "double", factor=1)
            for _ in range(65):
                if ss[0]["phase"] == "finished":
                    break
                i = actor(ss)
                g = ss[i]["game"]
                ss = await act(ss, i, "play", cards=[g["myHand"][0]]) if g["lastPlay"] is None else await act(ss, i, "pass")
        else:
            for _ in range(30):
                if ss[0]["phase"] == "finished":
                    break
                i = actor(ss)
                actions = ss[i]["game"]["availableActions"]
                selected = "surrender" if "surrender" in actions else "stand" if "stand" in actions else "hit"
                ss = await act(ss, i, selected)
        assert ss[0]["phase"] == "finished" and ss[0]["completedRounds"] == 1
        saved = ss[0]["cardScores"].copy()
        assert saved == {p: ss[0]["game"]["scores"][p] for p in saved}
        await clients[0].send("game.start", config)
        ss = await states()
        assert ss[0]["game"]["round"] == 2 and ss[0]["completedRounds"] == 1
        leaving = clients.pop()
        seat = ss[-1]["you"]
        await leaving.send("room.leave", {"roomId": room_id, "token": seat["token"]})
        await recv(leaving, "room.leave.ack")
        ss = await states()
        expected = {p:v for p,v in saved.items() if p != seat["playerId"]}
        assert ss[0]["phase"] == "waiting" and ss[0]["game"] is None
        assert ss[0]["cardScores"] == expected and ss[0]["completedRounds"] == 1
        await leaving.send("room.join", {"roomId": room_id, "nickname": "好友2"})
        clients.append(leaving)
        ss = await states()
        new = ss[-1]["you"]["playerId"]
        assert new != seat["playerId"] and ss[0]["cardScores"][new] == 0
        expected[new] = 0
        for i in (1, 2):
            await clients[i].send("player.ready", {"ready": True})
            ss = await states()
        await clients[0].send("game.start", config)
        ss = await states()
        assert ss[0]["game"]["round"] == 2
        assert {p: ss[0]["game"]["scores"][p] for p in expected} == expected
        print(f"{game_type}: 真实结算、取消、剩余成员保分、新成员0分、局号继承 OK")


async def main():
    await smoke("doudizhu")
    await smoke("blackjack")
    print("SMOKE CARD SCORES OK")


if __name__ == "__main__":
    asyncio.run(main())
