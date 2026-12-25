"""真实 WebSocket 五子棋五连、象棋走棋/认输、换先及单人 AI。"""
import asyncio
from contextlib import AsyncExitStack

import websockets
from smoke_m1 import Client, URL
from smoke_room_presence import recv, snapshot


async def smoke(kind):
    async with AsyncExitStack() as stack:
        host, guest = [Client(await stack.enter_async_context(websockets.connect(URL)), name) for name in ("房主","好友")]
        await host.send("room.create", {"nickname":"房主","gameType":kind})
        a=await snapshot(host);room=a["roomId"];me=a["you"]["playerId"]
        await guest.send("room.join", {"nickname":"好友","roomId":room})
        a,b=await asyncio.gather(snapshot(host),snapshot(guest))
        seat=b["you"]
        await guest.send("player.ready",{"ready":True})
        await asyncio.gather(snapshot(host),snapshot(guest))
        await host.send("game.start",{})
        a,b=await asyncio.gather(snapshot(host),snapshot(guest))
        assert a["game"]["currentPlayerId"]==me
        if kind=="gomoku":
            for i in range(5):
                await host.send("game.action",{"action":"place","row":7,"col":i,"turnId":a["game"]["turnId"]})
                a,b=await asyncio.gather(snapshot(host),snapshot(guest))
                if i<4:
                    await guest.send("game.action",{"action":"place","row":8,"col":i,"turnId":b["game"]["turnId"]})
                    a,b=await asyncio.gather(snapshot(host),snapshot(guest))
            assert a["phase"]=="finished" and a["game"]["resultReason"]=="five"
        else:
            await host.send("game.action",{"action":"move","fromRow":6,"fromCol":0,"toRow":5,"toCol":0,"turnId":a["game"]["turnId"]})
            a,b=await asyncio.gather(snapshot(host),snapshot(guest))
            assert a["game"]["board"][5][0]=="rP" and b["game"]["board"]==a["game"]["board"]
            await guest.send("game.action",{"action":"resign","turnId":b["game"]["turnId"]})
            a,b=await asyncio.gather(snapshot(host),snapshot(guest))
        assert a["game"]["winnerId"]==me and b["game"]["winnerId"]==me
        await host.send("game.start",{})
        a,b=await asyncio.gather(snapshot(host),snapshot(guest))
        assert a["game"]["currentPlayerId"]==seat["playerId"]
        await guest.send("room.leave",{"roomId":room,"token":seat["token"]})
        await recv(guest,"room.leave.ack")
        a=await snapshot(host)
        assert a["phase"]=="waiting" and len(a["players"])==1
        await host.send("game.start",{"fillBots":True})
        a=await snapshot(host)
        assert len(a["game"]["botIds"])==1
        move={"action":"place","row":7,"col":7} if kind=="gomoku" else {"action":"move",**a["game"]["legalMoves"][0]}
        await host.send("game.action",{**move,"turnId":a["game"]["turnId"]})
        a=await snapshot(host)
        assert a["game"]["moveCount"]==1
        a=await snapshot(host)
        assert a["game"]["moveCount"]==2 and a["game"]["currentPlayerId"]==me
        print(kind+": 双人真实对局、胜负、交换先手、退出、AI 自动走棋 OK")


async def smoke_inferno():
    async with AsyncExitStack() as stack:
        host, other = [Client(await stack.enter_async_context(websockets.connect(URL)), name)
                       for name in ("挑战者","另一房间")]
        await host.send("room.create",{"nickname":"挑战者","gameType":"xiangqi"})
        initial=await snapshot(host)
        await host.send("game.start",{"fillBots":True,"aiLevel":"inferno"})
        a=await snapshot(host)
        assert a["game"]["aiLevel"]=="inferno"
        await host.send("game.action",{"action":"move",**a["game"]["legalMoves"][0],"turnId":a["game"]["turnId"]})
        ai=await snapshot(host)
        assert ai["game"]["moveCount"]==1
        await other.send("room.create",{"nickname":"另一房间","gameType":"bomb"})
        assert (await snapshot(other))["gameType"]=="bomb"
        b=await snapshot(host,timeout=20)
        assert b["game"]["moveCount"]==2 and b["game"]["currentPlayerId"]==initial["you"]["playerId"]
        await host.send("game.action",{"action":"resign","turnId":b["game"]["turnId"]})
        assert (await snapshot(host))["phase"]=="finished"
        await host.send("game.start",{"aiLevel":"normal"})
        c=await snapshot(host)
        assert c["game"]["aiLevel"]=="normal" and c["game"]["round"]==2
        d=await snapshot(host)
        assert d["game"]["moveCount"]==1
        print("xiangqi inferno: 炼狱真实搜索、其他房间可用、换档重开 OK")


async def smoke_master_if_available():
    async with websockets.connect(URL) as socket:
        host=Client(socket,"宗师挑战者")
        await host.send("room.create",{"nickname":"宗师挑战者","gameType":"xiangqi"})
        initial=await snapshot(host)
        if not initial.get("xiangqiMasterAvailable"):
            print("xiangqi master: 未配置 Pikafish，跳过专业引擎实机测试")
            return
        await host.send("game.start",{"fillBots":True,"aiLevel":"master"})
        a=await snapshot(host)
        assert a["game"]["aiEngine"]=="pending"
        await host.send("game.action",{"action":"move",**a["game"]["legalMoves"][0],"turnId":a["game"]["turnId"]})
        await snapshot(host)
        a=await snapshot(host,timeout=25)
        assert a["game"]["moveCount"]==2 and a["game"]["aiEngine"]=="pikafish", a["game"]["aiEngine"]
        await host.send("room.leave",{"roomId":initial["roomId"],"token":initial["you"]["token"]})
        await recv(host,"room.leave.ack")
        print("xiangqi master: 宗师 UCI 引擎走棋 OK")


async def main():
    await smoke("gomoku")
    await smoke("xiangqi")
    await smoke_inferno()
    await smoke_master_if_available()
    print("SMOKE BOARD GAMES OK")


if __name__=="__main__":
    asyncio.run(main())
