"""Concurrency regressions: actual lock/worker isolation, not just serial tests."""
import asyncio
import threading

import pytest

from server import room_manager as rm
from server.games import gomoku
from server.tests.test_room_hub import Socket


async def pair(mgr, game="bomb"):
    a,b = Socket(),Socket()
    await mgr.create_room(a,"甲",game)
    rid=a.state["roomId"]
    await mgr.join_room(b,rid,"乙")
    return a,b,mgr._rooms[rid]


def test_slow_room_does_not_block_other_existing_or_new_room():
    class Slow(Socket):
        def __init__(self):
            super().__init__()
            self.block=False
            self.entered=asyncio.Event()
            self.release=asyncio.Event()
        async def send_json(self,msg):
            if self.block:
                self.entered.set()
                await self.release.wait()
            await super().send_json(msg)
    async def run():
        mgr=rm.RoomManager()
        a,b=Slow(),Socket()
        await mgr.create_room(a,"甲")
        await mgr.join_room(b,a.state["roomId"],"乙")
        c,d,_=await pair(mgr)
        a.block=True
        pending=asyncio.create_task(mgr.set_ready(b,True))
        await asyncio.wait_for(a.entered.wait(),1)
        try:
            await asyncio.wait_for(mgr.set_ready(d,True),0.5)
            assert c.state["players"][1]["ready"]
            await asyncio.wait_for(mgr.create_room(Socket(),"其他房"),0.5)
            assert not pending.done()
        finally:
            a.release.set()
            await pending
    asyncio.run(run())


def test_cross_room_join_in_both_directions_is_deadlock_free():
    async def run():
        mgr=rm.RoomManager()
        a,b,ra=await pair(mgr)
        c,d,rb=await pair(mgr)
        await asyncio.wait_for(asyncio.gather(
            mgr.join_room(b,rb.room_id,"乙"),mgr.join_room(d,ra.room_id,"丁")),2)
        assert [p.nickname for p in ra.players]==["甲","丁"]
        assert [p.nickname for p in rb.players]==["甲","乙"]
        assert mgr._sessions[b][0]==rb.room_id and mgr._sessions[d][0]==ra.room_id
        assert len(mgr._sessions)==4
        # Two simultaneous operations on one new socket never create two seats.
        z=Socket()
        await asyncio.wait_for(asyncio.gather(
            mgr.create_room(z,"新房"),mgr.join_room(z,ra.room_id,"新房")),2)
        assert len([p for r in mgr._rooms.values() for p in r.players if p.websocket is z])==1
        assert mgr._sessions[z][0]==ra.room_id
    asyncio.run(run())


def test_slow_timer_room_does_not_block_later_timer_ticks(monkeypatch):
    monkeypatch.setattr(rm,"TIMER_POLL_SECONDS",0.005)
    class Slow(Socket):
        def __init__(self):
            super().__init__();self.block=False
            self.entered=asyncio.Event();self.release=asyncio.Event()
        async def send_json(self,msg):
            if self.block:
                self.entered.set()
                await self.release.wait()
            await super().send_json(msg)
    async def run():
        mgr=rm.RoomManager()
        a=Slow()
        await mgr.create_room(a,"慢房","blackjack")
        ra=mgr._rooms[a.state["roomId"]]
        await mgr.start_game(a,{"dealerMode":"ai"})
        ra.game["deadlineAt"]=0
        a.block=True
        b=Socket()
        await mgr.create_room(b,"快房","blackjack")
        rb=mgr._rooms[b.state["roomId"]]
        await mgr.start_game(b,{"dealerMode":"ai"})
        task=asyncio.create_task(mgr.run_timers())
        try:
            await asyncio.wait_for(a.entered.wait(),1)
            # Second room becomes due AFTER the first tick is already blocked.
            turn=rb.game["turnId"]
            rb.game["deadlineAt"]=0
            async def changed():
                while rb.game["turnId"]==turn:
                    await asyncio.sleep(.005)
            await asyncio.wait_for(changed(),.5)
            assert not a.release.is_set()
        finally:
            a.release.set()
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
    asyncio.run(run())


def test_ai_workers_bounded_and_other_room_responsive(monkeypatch):
    entered=threading.Event()
    release=threading.Event()
    guard=threading.Lock()
    active=0
    peak=0
    calls=0
    original=gomoku.choose_move
    def slow(game):
        nonlocal active,peak,calls
        with guard:
            active+=1;calls+=1;peak=max(peak,active)
            if active==4:
                entered.set()
        try:
            assert release.wait(5)
            return original(game)
        finally:
            with guard: active-=1
    monkeypatch.setattr(gomoku,"choose_move",slow)
    async def run():
        mgr=rm.RoomManager()
        rooms=[]
        for i in range(8):
            a=Socket()
            await mgr.create_room(a,str(i),"gomoku")
            await mgr.start_game(a,{"fillBots":True})
            r=mgr._rooms[a.state["roomId"]]
            # First side can be chosen randomly; force the AI side to move.
            bot=r.game["botIds"][0]
            r.game["currentSide"]=next(side for side,p in r.game["sides"].items() if p==bot)
            r.game["currentPlayerId"]=bot
            r.game["deadlineAt"]=0
            rooms.append(r)
        pending=asyncio.create_task(mgr.tick_timers())
        try:
            assert await asyncio.to_thread(entered.wait,2)
            await asyncio.wait_for(mgr.create_room(Socket(),"新房"),.5)
            assert peak==4
        finally:
            release.set()
            await asyncio.wait_for(pending,5)
        assert calls==8 and peak==4
        assert all(r.game["moveCount"]==1 for r in rooms)
    asyncio.run(run())


def test_parallel_rounds_reconnect_and_exactly_once_settlement():
    async def run():
        mgr=rm.RoomManager()
        async def play_room(i):
            a,b,r=await pair(mgr)
            await mgr.set_ready(b,True)
            for n in range(4):
                await mgr.start_game(a,{"low":1,"high":2})
                await mgr.game_action(a,"guess",{"number":1,"turnCount":0})
                if r.phase!="finished":
                    await mgr.game_action(b,"guess",{"number":2,"turnCount":1})
                assert r.phase=="finished"
                assert r.game_rounds["bomb"]==n+1
                with pytest.raises(rm.RoomError):
                    await mgr.game_action(a,"guess",{"number":1})
                token=b.state["you"]["token"]; pid=b.state["you"]["playerId"]
                await mgr.disconnect(b)
                b=Socket()
                await mgr.join_room(b,r.room_id,None,token)
                assert b.state["you"]["playerId"]==pid
            assert len(r.round_history)==4
            return r.room_id
        ids=await asyncio.wait_for(asyncio.gather(*(play_room(i) for i in range(32))),10)
        assert len(set(ids))==32 and len(mgr._sessions)==64
        assert sum(r.game_rounds["bomb"] for r in mgr._rooms.values())==128
    asyncio.run(run())


def test_parallel_card_ai_rounds_preserve_zero_sum_and_only_settle_once():
    async def run():
        mgr=rm.RoomManager()
        tables=[]
        for i,kind in enumerate(("doudizhu","doudizhu","blackjack","blackjack","bluff","bluff")):
            a=Socket()
            await mgr.create_room(a,f"AI房{i}",kind)
            room=mgr._rooms[a.state["roomId"]]
            config={"truthDare":True}
            if kind=="doudizhu":
                config.update(fillBots=True,aiLevel="hard")
            elif kind=="blackjack":
                await mgr.configure_room(a,{"botCount":2})
                config.update(dealerMode="random")
            else:
                config.update(fillBots=True,tableSize=4,mode="points",aiLevel="hard")
            tables.append((a,room,config))
        for n in range(2):
            await asyncio.gather(*(mgr.start_game(a,config) for a,_,config in tables))
            for step in range(600):
                playing=[r for _,r,_ in tables if r.phase!="finished"]
                if not playing:
                    break
                for r in playing:
                    r.game["deadlineAt"]=0
                await mgr.tick_timers()
            assert all(r.phase=="finished" for _,r,_ in tables)
            for _,r,_ in tables:
                assert r.completed_card_rounds==n+1
                assert r.game_rounds[r.game_type]==n+1 and len(r.round_history)==n+1
                assert sum(r.game["roundScores"].values())==0
                assert sum(r.game["scores"].values())==0
                before=dict(r.card_scores)
                mgr._record_card_settlement(r)
                assert r.card_scores==before and len(r.round_history)==n+1
    asyncio.run(asyncio.wait_for(run(),45))
