"""Durable room metadata, checkpoint-before-ack and restart policy."""
import asyncio
import json
import sqlite3

import pytest

from server import room_manager as rm
from server.games import blackjack
from server.room_store import RoomStore, StoreError
from server.tests.test_room_hub import Socket


async def open_manager(path):
    mgr = rm.RoomManager(RoomStore(path))
    await mgr.open()
    return mgr


async def settle_blackjack(mgr, host, guest, room):
    """Play valid stand/automatic dealer actions without real-time waiting."""
    await mgr.start_game(host, {"dealerMode": "ai", "truthDare": True})
    sockets = {p.state["you"]["playerId"]: p for p in (host, guest)}
    for _ in range(30):
        if room.phase == "finished":
            return
        game = room.game
        if game["stage"] == "players" and game["currentPlayerId"] in sockets:
            await mgr.game_action(sockets[game["currentPlayerId"]], "stand",
                                  {"turnId": game["turnId"]})
        else:
            game["deadlineAt"] = 0
            await mgr.tick_timers()
    raise AssertionError("21 点未结算")


def test_restore_room_seats_configs_archived_scores_and_cancel_incomplete(tmp_path):
    async def run():
        db = tmp_path / "rooms.sqlite3"
        mgr = await open_manager(db)
        try:
            a, b = Socket(), Socket()
            await mgr.create_room(a, "甲", "blackjack")
            rid = a.state["roomId"]
            await mgr.join_room(b, rid, "乙")
            await mgr.set_ready(b, True)
            await mgr.configure_room(a, {"maxPlayers": 4, "botCount": 1})
            room = mgr._rooms[rid]
            await settle_blackjack(mgr, a, b, room)
            assert room.completed_card_rounds == 1
            scores = dict(room.card_scores)
            history = json.loads(json.dumps(room.round_history))
            seats = a.state["you"], b.state["you"]
            await mgr.switch_game(a, {"gameType": "bomb"})
            await mgr.set_ready(b, True)
            await mgr.start_game(a, {"low": -10, "high": 50, "truthDare": True})
            old_game = room.game_id
            assert room.phase == "playing"
            # No active game/private cards or in-flight deadlines appear on disk.
            with sqlite3.connect(db) as conn:
                raw = json.loads(conn.execute("SELECT snapshot FROM rooms").fetchone()[0])
            assert "game" not in raw and "deadlineAt" not in raw and "shoe" not in raw
            assert raw["round_history"] == history
        finally:
            await mgr.close()

        mgr = await open_manager(db)
        try:
            room = mgr._rooms[rid]
            assert room.phase == "waiting" and room.game == {} and room.game_id != old_game
            assert all(not p.online for p in room.players)
            assert mgr._sessions == {}
            # Normal expired grace does not eat restart seats.
            for p in room.players:
                p.offline_since -= rm.OFFLINE_GRACE_SECONDS * 2
            await mgr.tick_timers()
            x, y = Socket(), Socket()
            await mgr.join_room(x, rid, None, seats[0]["token"])
            await mgr.join_room(y, rid, None, seats[1]["token"])
            assert x.state["you"] == seats[0] and y.state["you"] == seats[1]
            assert x.state["gameConfig"] == {"low": -10, "high": 50, "truthDare": True}
            assert x.state["roundHistory"] == history
            assert x.state["scoresByGame"]["blackjack"] == {p["playerId"]: scores[p["playerId"]] for p in (seats[0],seats[1])}
            with pytest.raises(rm.RoomError) as err:
                await mgr.start_game(x, {"gameId": old_game})
            assert err.value.code == "STALE_GAME"
            await mgr.switch_game(x, {"gameType": "blackjack"})
            assert room.completed_card_rounds == 1
            await mgr.set_ready(y, True)
            await mgr.start_game(x, {})
            assert room.game["round"] == 2 and room.game["truthDare"] is True
            assert room.game["scores"][seats[0]["playerId"]] == scores[seats[0]["playerId"]]
        finally:
            await mgr.close()
    asyncio.run(run())


def test_checkpoint_precedes_ack_and_storage_failure_is_fail_closed(tmp_path, monkeypatch):
    async def run():
        db = tmp_path / "rooms.sqlite3"
        mgr = await open_manager(db)
        try:
            class Checked(Socket):
                async def send_json(self, msg):
                    with sqlite3.connect(db) as conn:
                        raw = json.loads(conn.execute("SELECT snapshot FROM rooms WHERE room_id=?",
                                                       (msg["payload"]["roomId"],)).fetchone()[0])
                    assert raw["game_type"] == msg["payload"]["gameType"]
                    await super().send_json(msg)
            a = Checked()
            await mgr.create_room(a, "甲", "bomb")
            n = len(a.messages)
            def broken(*args):
                raise sqlite3.OperationalError("disk unavailable")
            monkeypatch.setattr(mgr.store, "_save_sync", broken)
            with pytest.raises(rm.RoomError) as err:
                await mgr.switch_game(a, {"gameType":"truth"})
            assert err.value.code == "STORAGE_UNAVAILABLE"
            assert len(a.messages) == n and mgr.store.failed
            with pytest.raises(rm.RoomError, match="数据库"):
                await mgr.create_room(Socket(), "乙")
        finally:
            await mgr.close()
        # Last acknowledged room remains intact in SQLite.
        reopened = await open_manager(db)
        try:
            assert list(reopened._rooms.values())[0].game_type == "bomb"
        finally:
            await reopened.close()
    asyncio.run(run())


def test_explicit_exit_and_recovery_expiry_remove_database_rows(tmp_path):
    async def run():
        db = tmp_path / "rooms.sqlite3"
        mgr = await open_manager(db)
        try:
            a,b = Socket(),Socket()
            await mgr.create_room(a,"甲")
            await mgr.create_room(b,"乙")
            rida,ridb = a.state["roomId"],b.state["roomId"]
            await mgr.leave_room(a)
            with sqlite3.connect(db) as conn:
                assert conn.execute("SELECT room_id FROM rooms").fetchall()==[(ridb,)]
        finally:
            await mgr.close()
        mgr = await open_manager(db)
        try:
            room = mgr._rooms[ridb]
            room.players[0].recovery_until = 0
            await mgr.tick_timers()
            assert not mgr._rooms
        finally:
            await mgr.close()
        mgr = await open_manager(db)
        try:
            assert not mgr._rooms
        finally:
            await mgr.close()
    asyncio.run(run())


def test_database_single_owner_and_unknown_schema(tmp_path):
    async def run():
        db = tmp_path / "rooms.sqlite3"
        first = RoomStore(db)
        await first.open()
        second = RoomStore(db)
        try:
            with pytest.raises(StoreError, match="另一个"):
                await second.open()
            await second.close()
        finally:
            await first.close()
        with sqlite3.connect(db) as conn:
            conn.execute("PRAGMA user_version=99")
        with pytest.raises(StoreError, match="版本"):
            await RoomStore(db).open()
    asyncio.run(run())


def test_persistence_preserves_live_bot_seat_and_host_transfer(tmp_path):
    async def run():
        path = tmp_path / "rooms.sqlite3"
        mgr = await open_manager(path)
        try:
            a,b=Socket(),Socket()
            await mgr.create_room(a,"甲","blackjack")
            rid=a.state["roomId"]
            await mgr.join_room(b,rid,"乙")
            await mgr.configure_room(a,{"botCount":2,"maxPlayers":4})
            await mgr.manage_player(a,{"playerId":b.state["you"]["playerId"]},transfer=True)
            players=[p["playerId"] for p in b.state["players"]]
            seat=b.state["you"]
        finally:
            await mgr.close()
        mgr=await open_manager(path)
        try:
            x=Socket()
            await mgr.join_room(x,rid,None,seat["token"])
            assert x.state["you"]==seat and x.state["maxPlayers"]==4
            assert [p["playerId"] for p in x.state["players"]]==players
            assert sum(p.get("bot",False) for p in x.state["players"])==2
            assert x.state["you"]["isHost"]
        finally:
            await mgr.close()
    asyncio.run(run())
