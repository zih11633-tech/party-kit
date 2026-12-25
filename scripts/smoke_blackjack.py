"""真实 WebSocket：21 点单人/真人轮庄及斗地主 AI 补位。"""
import asyncio
import json
from contextlib import AsyncExitStack
import websockets
from smoke_m1 import Client, URL


async def main():
    async with AsyncExitStack() as stack:
        async def connect(name):
            return Client(await stack.enter_async_context(websockets.connect(URL)),name)
        async def receive(c):
            while True:
                m=json.loads(await asyncio.wait_for(c.ws.recv(),timeout=28))
                if m["type"]=="state":return m["payload"]
                if m["type"]=="error":raise AssertionError(m["payload"])
        async def states(cs):
            return await asyncio.gather(*(receive(c) for c in cs))
        host=await connect("host")
        await host.send("room.create",{"nickname":"房主","gameType":"blackjack"})
        await receive(host)
        await host.send("game.start",{"truthDare":True})
        s=await receive(host)
        me=s["you"]["playerId"]
        for _ in range(30):
            if s["phase"]=="finished":break
            g=s["game"]
            if g["currentPlayerId"]==me:
                await host.send("game.action",{"action":"stand","turnId":g["turnId"]})
            s=await receive(host)
        assert s["phase"]=="finished" and sum(s["game"]["scores"].values())==0
        await host.send("game.start",{})
        t=await receive(host)
        assert t["game"]["round"]==2 and t["game"]["scores"]==s["game"]["scores"]
        print("21 点单人、结算、保分重开 OK")
        await host.send("room.create",{"nickname":"房主","gameType":"blackjack"})
        room=(await receive(host))["roomId"]
        guest=await connect("guest")
        await guest.send("room.join",{"roomId":room,"nickname":"好友"})
        await states([host,guest])
        await guest.send("player.ready",{"ready":True})
        await states([host,guest])
        await host.send("game.start",{"dealerMode":"rotate"})
        ss=await states([host,guest])
        ids=[s["you"]["playerId"] for s in ss]
        assert ss[0]["game"]["dealerId"]==ids[0]
        for _ in range(30):
            if ss[0]["phase"]=="finished":break
            i=ids.index(ss[0]["game"]["currentPlayerId"])
            g=ss[i]["game"]
            action="stand" if "stand" in g["availableActions"] else "hit"
            await [host,guest][i].send("game.action",{"action":action,"turnId":g["turnId"]})
            ss=await states([host,guest])
        assert ss[0]["phase"]=="finished"
        assert ss[0]["game"]["scores"]==ss[1]["game"]["scores"]
        await host.send("game.start",{})
        ss=await states([host,guest])
        assert ss[0]["game"]["dealerId"]==ids[1]
        print("21 点多人真人轮庄、积分同步 OK")
        # 独立房间验证 AI 自动叫抢/出牌，测试进程可缩短时长。
        solo=await connect("solo")
        await solo.send("room.create",{"nickname":"单人","gameType":"doudizhu"})
        await receive(solo)
        await solo.send("game.start",{"fillBots":True,"truthDare":True})
        s=await receive(solo)
        bots=s["game"]["botIds"]; me=s["you"]["playerId"]
        assert len(bots)==2
        for _ in range(200):
            if s["phase"]=="finished":break
            g=s["game"]
            if g["stage"]=="doubling" and me not in g["doubles"]:
                await solo.send("game.action",{"action":"double","factor":1,"turnId":g["turnId"]})
            elif g["currentPlayerId"]==me and g["stage"]=="bidding":
                await solo.send("game.action",{"action":"bid","bid":3,"turnId":g["turnId"]})
            elif g["currentPlayerId"]==me and g["stage"]=="robbing":
                await solo.send("game.action",{"action":"rob","rob":False,"turnId":g["turnId"]})
            elif g["stage"]=="cards" and g["currentPlayerId"]==me and me not in g["autoPlayers"]:
                # 首出单张，跟牌不出。其他回合由机器人推进。
                payload={"action":"pass"} if g["lastPlay"] else {"action":"play","cards":[g["myHand"][0]]}
                await solo.send("game.action",{**payload,"turnId":g["turnId"]})
            s=await receive(solo)
        assert s["phase"]=="finished" and sum(s["game"]["scores"].values())==0
        assert all(c["playerId"]==me for c in s["game"]["challenges"])
        print("斗地主单人 AI 补位、自动出牌、积分结算 OK — SMOKE BLACKJACK OK")


if __name__=="__main__":
    asyncio.run(main())
