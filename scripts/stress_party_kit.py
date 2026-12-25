"""Local-only, real WebSocket concurrent room and AI stress test.

Start uvicorn with a temporary DB, then run:
python scripts/stress_party_kit.py --rooms 24 --rounds 5 --ai-rooms 8
No external load testing; clients close and explicitly leave their test rooms.
"""
import argparse
import asyncio
import json
import math
import time
from contextlib import AsyncExitStack
from urllib.parse import urlsplit

import websockets


def context(state):
    return {**{k: state[k] for k in ("roomId","gameId","gameEpoch")},
            "actorId": state["you"]["playerId"]}


class Client:
    def __init__(self, ws, latencies=None):
        self.ws = ws
        self.seq = 0
        self.latencies = latencies

    async def read(self, accept, timeout=15):
        async def receive():
            while True:
                msg=json.loads(await self.ws.recv())
                if msg["type"]=="error":
                    raise AssertionError(msg["payload"])
                if accept(msg):
                    return msg["payload"]
        return await asyncio.wait_for(receive(),timeout)

    async def request(self, kind, payload, response="state"):
        self.seq+=1
        t=time.perf_counter()
        await self.ws.send(json.dumps({"type":kind,"seq":self.seq,"payload":payload}))
        result=await self.read(lambda m:m["type"]==response and m.get("seq")==self.seq)
        if self.latencies is not None:
            self.latencies.append((time.perf_counter()-t)*1000)
        return result

    async def wait_state(self, predicate):
        return await self.read(lambda m:m["type"]=="state" and predicate(m["payload"]))

    async def leave(self, state):
        return await self.request("room.leave",{"roomId":state["roomId"],"token":state["you"]["token"]},"room.leave.ack")


async def run(url, rooms, rounds, ai_rooms):
    latency=[]
    room_ids=[]
    begin=time.perf_counter()
    async def bomb_room(i):
        async with AsyncExitStack() as stack:
            async def connect():
                return Client(await stack.enter_async_context(websockets.connect(url)),latency)
            a,b,c=await asyncio.gather(connect(),connect(),connect())
            sa=await a.request("room.create",{"nickname":f"房主{i}","gameType":"bomb"})
            rid=sa["roomId"];room_ids.append(rid)
            sb=await b.request("room.join",{"roomId":rid,"nickname":"好友"})
            seat=sb["you"]
            sc=await c.request("room.join",{"roomId":rid,"nickname":"临时好友"})
            await c.leave(sc)
            await c.ws.close()
            sa=await a.wait_state(lambda s:len(s["players"])==2 and all(p["nickname"]!="临时好友" for p in s["players"]))
            sb=await b.request("player.ready",{**context(sb),"ready":True})
            for n in range(rounds):
                sa=await a.request("game.start",{**context(sa),"low":1,"high":2})
                gid=sa["gameId"]
                assert sa["game"]["bomb"] is None and len(sa["players"])==2
                sa=await a.request("game.action",{**context(sa),"action":"guess","number":1,"turnCount":0})
                if sa["phase"]!="finished":
                    sb=await b.wait_state(lambda s:s["gameId"]==gid and s["game"].get("turnCount")==1)
                    sb=await b.request("game.action",{**context(sb),"action":"guess","number":2,"turnCount":1})
                    sa=await a.wait_state(lambda s:s["gameId"]==gid and s["phase"]=="finished")
                assert sa["roomRounds"]["bomb"]==n+1
                if n%2==0:
                    await b.ws.close()
                    sa=await a.wait_state(lambda s:any(p["playerId"]==seat["playerId"] and not p["online"] for p in s["players"]))
                    b=await connect()
                    sb=await b.request("room.join",{"roomId":rid,"token":seat["token"]})
                    assert sb["you"]==seat and sb["gameId"]==gid
            assert len(sa["roundHistory"])==min(rounds,30)
            await b.leave(sb)
            await a.leave(sa)
            return rounds

    async def ai_room(i):
        async with websockets.connect(url) as ws:
            a=Client(ws,latency)
            # Mix the two board games with bounded professional-engine-independent AI.
            kind="gomoku" if i%2==0 else "xiangqi"
            s=await a.request("room.create",{"nickname":f"AI测试{i}","gameType":kind})
            room_ids.append(s["roomId"])
            s=await a.request("game.start",{**context(s),"fillBots":True,**({"aiLevel":"normal"} if kind=="xiangqi" else {})})
            gid=s["gameId"]; me=s["you"]["playerId"]
            for n in range(2):
                g=s["game"]
                assert g["currentPlayerId"]==me
                if kind=="gomoku":
                    row,col=next((r,c) for r in range(15) for c in range(15) if g["board"][r][c] is None)
                    move={"action":"place","row":row,"col":col}
                else:
                    move={"action":"move",**g["legalMoves"][0]}
                s=await a.request("game.action",{**context(s),**move,"turnId":g["turnId"]})
                s=await a.wait_state(lambda state:state["gameId"]==gid and
                                     (state["phase"]=="finished" or state["game"]["moveCount"]>=2*(n+1)))
                assert s["game"]["moveCount"]==2*(n+1)
            await a.leave(s)
            return 2

    results=await asyncio.gather(*(bomb_room(i) for i in range(rooms)),
                                 *(ai_room(i) for i in range(ai_rooms)))
    assert len(set(room_ids))==rooms+ai_rooms
    values=sorted(latency)
    def percentile(p):
        return round(values[math.ceil(p*len(values))-1],2)
    summary={"rooms":rooms+ai_rooms,"human_rooms":rooms,"ai_rooms":ai_rooms,
             "settled_bomb_rounds":sum(results[:rooms]),"ai_moves":sum(results[rooms:]),
             "token_reconnects":rooms*((rounds+1)//2),"request_count":len(values),
             "p50_ms":percentile(.5),"p95_ms":percentile(.95),"p99_ms":percentile(.99),
             "max_ms":round(max(values),2),"elapsed_s":round(time.perf_counter()-begin,2)}
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    print("STRESS OK")
    return summary


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--url",default="ws://127.0.0.1:8010/ws")
    p.add_argument("--rooms",type=int,default=24)
    p.add_argument("--rounds",type=int,default=5)
    p.add_argument("--ai-rooms",type=int,default=8)
    a=p.parse_args()
    if urlsplit(a.url).hostname not in ("127.0.0.1","localhost","::1"):
        p.error("只允许本地测试地址")
    if not (1<=a.rooms<=100 and 1<=a.rounds<=30 and 0<=a.ai_rooms<=24):
        p.error("rooms:1~100, rounds:1~30, ai-rooms:0~24")
    asyncio.run(run(a.url,a.rooms,a.rounds,a.ai_rooms))


if __name__=="__main__":
    main()
