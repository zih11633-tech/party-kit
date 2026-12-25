"""Start an isolated uvicorn subprocess, kill it, restart and verify SQLite.

Uses a temporary database/loopback port; never touches the running project DB.
Run at project root: python scripts/smoke_restart.py
"""
import asyncio
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

import websockets
from stress_party_kit import Client, context

ROOT=Path(__file__).resolve().parents[1]


def launch(port, db):
    env={**os.environ,"PARTY_KIT_ROOM_DB":str(db)}
    process=subprocess.Popen([sys.executable,"-m","uvicorn","server.main:app","--host","127.0.0.1",
                              "--port",str(port),"--log-level","warning"],cwd=ROOT,env=env)
    try:
        for _ in range(100):
            if process.poll() is not None:
                raise RuntimeError("测试服务启动失败")
            try:
                with urlopen(f"http://127.0.0.1:{port}/health",timeout=.2) as response:
                    if response.status==200:
                        return process
            except OSError:
                time.sleep(.1)
        raise RuntimeError("测试服务启动超时")
    except BaseException:
        stop(process)
        raise


def stop(process):
    if process and process.poll() is None:
        process.kill()
        process.wait(timeout=10)


async def first_run(url,process):
    async with websockets.connect(url) as ws:
        a=Client(ws)
        s=await a.request("room.create",{"nickname":"恢复测试","gameType":"blackjack"})
        seat=s["you"]; rid=s["roomId"]
        s=await a.request("game.start",{**context(s),"dealerMode":"ai","truthDare":True})
        gid=s["gameId"]
        for _ in range(20):
            if s["phase"]=="finished":
                break
            g=s["game"]
            if g["currentPlayerId"]==seat["playerId"]:
                s=await a.request("game.action",{**context(s),"action":"stand","turnId":g["turnId"]})
            else:
                s=await a.wait_state(lambda x:x["gameId"]==gid and x["game"]["turnId"]!=g["turnId"])
        assert s["phase"]=="finished" and s["roomRounds"]["blackjack"]==1
        scores=s["cardScores"]; history=s["roundHistory"]
        # Start a second round and require it to be uncompleted at checkpoint.
        s=await a.request("game.start",context(s))
        assert s["phase"]=="playing"
        # Kill while the client is still connected, immediately after a durable ack.
        stop(process)
        return rid,seat,scores,history,s["gameId"]


async def second_run(url,saved):
    rid,seat,scores,history,old_id=saved
    async with websockets.connect(url) as ws:
        a=Client(ws)
        s=await a.request("room.join",{"roomId":rid,"token":seat["token"]})
        assert s["you"]==seat and s["roomId"]==rid
        assert s["phase"]=="waiting" and s["game"] is None and s["gameId"]!=old_id
        assert s["cardScores"]==scores and s["roundHistory"]==history
        assert s["roomRounds"]["blackjack"]==1 and s["cardConfig"]["truthDare"]
        s=await a.request("game.start",context(s))
        assert s["game"]["round"]==2
        await a.leave(s)


def main():
    with tempfile.TemporaryDirectory(prefix="party-kit-restart-") as tmp:
        db=Path(tmp)/"rooms.sqlite3"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=sock.getsockname()[1]
        url=f"ws://127.0.0.1:{port}/ws"
        process=None
        try:
            process=launch(port,db)
            saved=asyncio.run(first_run(url,process))
            process=launch(port,db)
            asyncio.run(second_run(url,saved))
            print("RESTART OK: token, room, scores, history, config; unfinished round cancelled")
        finally:
            stop(process)


if __name__=="__main__":
    main()
