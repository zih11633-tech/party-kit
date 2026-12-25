"""Regression tests for stale context, transport backpressure and settlement."""
import asyncio
import copy

import pytest

from server import room_manager as rm
from server.games import blackjack, bomb, doudizhu as dd
from server.tests.test_room_hub import Socket, setup


def context(state):
    return {**{k: state[k] for k in ("roomId", "gameId", "gameEpoch")},
            "actorId": state["you"]["playerId"]}


def test_round_and_room_context_rejects_stale_actions(monkeypatch):
    async def run():
        mgr, (a, b), room = await setup("bomb")
        monkeypatch.setattr(bomb.random, "randint", lambda low, high: high)
        waiting = context(a.state)
        await mgr.start_game(a, {**waiting, "low": 1, "high": 10})
        first = context(a.state)
        assert waiting["gameId"] != first["gameId"]
        await mgr.game_action(a, "guess", {**first, "turnCount": 0, "number": 10})
        assert room.phase == "finished"
        await mgr.start_game(a, first)
        second = context(a.state)
        assert first["gameEpoch"] == second["gameEpoch"]
        assert first["gameId"] != second["gameId"]
        with pytest.raises(rm.RoomError) as exc:
            await mgr.game_action(a, "guess", {**first, "number": 3})
        assert exc.value.code == "STALE_GAME"
        assert room.game["turnCount"] == 0
        await mgr.game_action(a, "guess", {**second, "turnCount": 0, "number": 3})
        with pytest.raises(rm.RoomError) as exc:
            await mgr.game_action(b, "guess", {**context(b.state), "turnCount": 0, "number": 4})
        assert exc.value.code == "STALE_TURN"
        await mgr.switch_game(a, {**second, "gameType":"truth","cancelCurrent":True})
        with pytest.raises(rm.RoomError) as exc:
            await mgr.configure_room(a, {**second,"botCount":1})
        assert exc.value.code == "STALE_GAME"
        with pytest.raises(rm.RoomError) as exc:
            await mgr.set_ready(b, True, context={**second,"actorId":b.state["you"]["playerId"]})
        assert exc.value.code == "STALE_GAME"
        assert not room.players[1].ready
        stale = context(a.state)
        # Room ids use a different generator than the bomb.
        monkeypatch.undo()
        await mgr.create_room(a, "新房主", "bomb")
        with pytest.raises(rm.RoomError) as exc:
            await mgr.start_game(a, stale)
        assert exc.value.code == "STALE_ROOM"
    asyncio.run(run())


def test_bomb_current_departure_keeps_clockwise_order_and_cancels_solo(monkeypatch):
    async def run():
        mgr, (a,b,c), room = await setup("bomb", 3)
        monkeypatch.setattr(bomb.random,"randint",lambda low,high:high)
        await mgr.start_game(a, {"low": 1, "high":10})
        await mgr.game_action(a,"guess",{"number":3})
        assert room.game["currentPlayerId"] == b.state["you"]["playerId"]
        await mgr.leave_room(b)
        assert room.game["currentPlayerId"] == c.state["you"]["playerId"]
        assert room.game["low"] == 4
        old = room.game_id
        await mgr.leave_room(c)
        assert room.phase == "waiting" and not room.game
        assert room.game_id != old and not room.round_history
        assert room.game_rounds == {}
    asyncio.run(run())


def test_slow_socket_is_bounded_and_healthy_peers_receive_corrected_roster(monkeypatch):
    class Slow(Socket):
        stuck = False
        closed = False
        async def send_json(self, msg):
            if self.stuck:
                await asyncio.Event().wait()
            await super().send_json(msg)
        async def close(self, code):
            self.closed = True
    async def run():
        mgr = rm.RoomManager()
        a, b, c = Socket(), Slow(), Socket()
        await mgr.create_room(a,"甲","bomb")
        rid = a.state["roomId"]
        await mgr.join_room(b,rid,"乙")
        await mgr.join_room(c,rid,"丙")
        await mgr.set_ready(b,True)
        b.stuck = True
        a.messages.clear()
        c.messages.clear()
        await asyncio.wait_for(mgr.set_ready(c,True,seq=44),1)
        assert b.closed
        assert a.messages[0]["payload"]["players"][1]["online"]
        assert not a.state["players"][1]["online"]
        assert not c.state["players"][1]["online"]
        assert [m["seq"] for m in c.messages] == [44,None]
        assert b not in mgr._sessions
        other = Socket()
        await asyncio.wait_for(mgr.create_room(other,"其他房主","truth"),1)
        assert other.state["roomId"] != rid
    monkeypatch.setattr(rm,"STATE_SEND_TIMEOUT",0.02)
    asyncio.run(run())


def test_partial_offline_doubling_does_not_discard_other_human_choice():
    async def run():
        mgr, (a,b,c), room = await setup("doudizhu",3)
        await mgr.start_game(a,{})
        aid,bid,cid = room.player_ids()
        dd.assign_landlord(room.game,aid)
        dd.reset_timer(room.game)
        turn = room.game["turnId"]
        await mgr.disconnect(b)
        await mgr.game_action(a,"double",{**context(a.state),"turnId":turn,"factor":2})
        assert room.game["stage"] == "doubling"
        assert room.game["doubles"] == {bid:1,aid:2}
        assert room.game["turnId"] == turn
        await mgr.game_action(c,"double",{**context(c.state),"turnId":turn,"factor":4})
        assert room.game["stage"] == "cards"
        assert room.game["doubles"][cid] == 4
    asyncio.run(run())


def test_duplicate_settlement_cannot_change_scores_or_challenges():
    ids = ["a","b","c"]
    g = dd.start_game(ids,"a",{"truthDare":True})
    dd.assign_landlord(g,"a")
    dd.finish(g,ids,"a")
    before = copy.deepcopy(g)
    assert dd.finish(g,ids,"a") == "finished" and g == before
    assert sum(g["scores"].values()) == 0
    g = blackjack.start_game(ids,"a",{"dealerMode":"ai","truthDare":True})
    blackjack.settle(g)
    before = copy.deepcopy(g)
    blackjack.settle(g)
    assert g == before
    assert sum(g["scores"].values()) == 0
