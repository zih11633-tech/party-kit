"""统一 AI 座位、随机庄家、断线托管与恢复：房间及游戏回归。"""
import asyncio
import copy

import pytest

from server import main
from server.games import blackjack, bluff, doudizhu, gomoku, xiangqi
from server.room_manager import RoomManager, RoomError
from server.tests.test_rooms import recv_state, recv_error, send_join


class Socket:
    async def send_json(self, message):
        self.state = copy.deepcopy(message["payload"])


async def two_humans(rooms, kind):
    a, b = Socket(), Socket()
    await rooms.create_room(a, "甲", kind)
    rid = a.state["roomId"]
    await rooms.join_room(b, rid, "乙")
    await rooms.set_ready(b, True)
    return a, b, rid


@pytest.mark.parametrize("kind", ["doudizhu", "blackjack", "bluff"])
def test_preview_bot_add_remove_replace_and_no_midgame_join(kind):
    async def run():
        rooms = RoomManager()
        a = Socket()
        await rooms.create_room(a, "房主", kind)
        rid = a.state["roomId"]
        room = rooms._rooms[rid]
        await rooms.configure_room(a, {"botCount": 2})
        assert len(room.players) == 3 and a.state["players"][1]["bot"]
        bots = [p.player_id for p in room.players if p.bot]
        await rooms.configure_room(a, {"botCount": 1})
        assert [p.player_id for p in room.players if p.bot] == bots[:1]
        await rooms.configure_room(a, {"botCount": 2})
        b = Socket()
        # Even with a full 斗地主 table, a friend can take the last AI's seat.
        await rooms.join_room(b, rid, "好友")
        assert len(room.players) == 3 and [p.player_id for p in room.players if p.bot] == bots[:1]
        assert b.state["cardScores"][b.state["you"]["playerId"]] == 0
        with pytest.raises(RoomError) as no_host:
            await rooms.configure_room(b, {"botCount": 0})
        assert no_host.value.code == "NOT_HOST"
        with pytest.raises(RoomError):
            await rooms.configure_room(a, {"botCount": 99})
        await rooms.set_ready(b, True)
        await rooms.start_game(a, {})
        assert room.game["botIds"] == bots[:1]
        with pytest.raises(RoomError) as playing:
            await rooms.join_room(Socket(), rid, "旁观者")
        assert playing.value.code == "ROOM_PLAYING"
        with pytest.raises(RoomError):
            await rooms.configure_room(a, {"botCount": 0})
    asyncio.run(run())


def test_blackjack_random_bot_dealer_and_ai_loser_never_draws(monkeypatch):
    # Force a bot to be the random dealer; the nondealer human/bot still have hands.
    monkeypatch.setattr(blackjack.random, "choice", lambda items: "bot-dealer")
    g = blackjack.start_game(["human", "bot-player", "bot-dealer"], "human",
                             {"dealerMode": "random", "truthDare": True}, bot_ids=["bot-player", "bot-dealer"])
    assert g["dealerId"] == "bot-dealer"
    assert set(g["hands"]) == {"human", "bot-player"}
    g["dealerCards"] = [9, 24]  # 10 + Q = 20
    g["hands"] = {"human": [blackjack.make_hand([4, 5])],
                  "bot-player": [blackjack.make_hand([6, 7])]}
    blackjack.settle(g)
    assert g["roundScores"]["bot-player"] < 0
    assert set(g["challenges"]) == {"human"}
    assert sum(g["roundScores"].values()) == 0
    blackjack.set_linkage(g, False)
    blackjack.set_linkage(g, True)
    assert set(g["challenges"]) == {"human"}


def test_blackjack_bot_and_offline_player_uses_public_upcard_and_short_timer():
    g = blackjack.start_game(["host", "bot"], "host", {"dealerMode": "ai"}, bot_ids=["bot"])
    g["stage"] = "players"
    g["currentPlayerId"] = "bot"
    g["currentHandIndex"] = 0
    g["hands"]["bot"] = [blackjack.make_hand([3, 4])]
    g["dealerCards"] = [9, 1]  # public 10, hidden 2
    g["shoe"] = [6]
    blackjack.reset_timer(g, 0)
    assert g["deadlineAt"] == blackjack.AI_MS
    assert blackjack.expire_turn(g, ["host", "bot"], blackjack.AI_MS) == "playing"
    assert g["lastAutoAction"]["action"] == "hit"
    assert blackjack.points(g["hands"]["bot"][0]["cards"]) == 16


def test_replacing_bot_after_finish_preserves_human_points_and_settings():
    async def run():
        rooms = RoomManager()
        a, b, rid = await two_humans(rooms, "blackjack")
        await rooms.configure_room(a, {"botCount": 1})
        room = rooms._rooms[rid]
        bot = next(p.player_id for p in room.players if p.bot)
        aid, bid = a.state["you"]["playerId"], b.state["you"]["playerId"]
        await rooms.start_game(a, {"dealerMode": "ai", "truthDare": True})
        g = room.game
        # Natural finish through the same settlement path.
        g["hands"] = {aid: [blackjack.make_hand([0, 9])], bid: [blackjack.make_hand([3,4])],
                      bot: [blackjack.make_hand([0,9])]}
        g["dealerCards"] = [9,24]
        blackjack.settle(g)
        room.phase = g["phase"]
        rooms._record_card_settlement(room)
        old = dict(room.card_scores)
        assert bot in old and old[bot] != 0
        c = Socket()
        await rooms.join_room(c, rid, "新好友")
        assert room.phase == "waiting" and not room.game
        assert bot not in room.card_scores
        assert c.state["cardScores"] == {aid:old[aid], bid:old[bid], c.state["you"]["playerId"]:0}
        assert c.state["cardConfig"]["truthDare"] and c.state["completedRounds"] == 1
        await rooms.set_ready(b, True)
        await rooms.set_ready(c, True)
        await rooms.start_game(a, {})
        assert room.game["truthDare"] and room.game["round"] == 2
        assert room.game["scores"][aid] == old[aid]
    asyncio.run(run())


@pytest.mark.parametrize("kind", ["doudizhu", "blackjack", "bluff", "gomoku", "xiangqi"])
def test_disconnect_turn_shortens_then_reconnect_restores_control(kind, monkeypatch):
    # Avoid slow chess search; real room worker, turn validation and legal move still used.
    monkeypatch.setattr(xiangqi, "choose_move", lambda game: next(xiangqi.legal_moves(game["board"], game["currentSide"])))
    async def run():
        rooms = RoomManager()
        a, b, rid = await two_humans(rooms, kind)
        sockets = {a.state["you"]["playerId"]:a, b.state["you"]["playerId"]:b}
        if kind == "doudizhu":
            c = Socket()
            await rooms.join_room(c, rid, "丙")
            await rooms.set_ready(c, True)
            sockets[c.state["you"]["playerId"]] = c
        cfg = {"dealerMode":"random"} if kind == "blackjack" else {}
        await rooms.start_game(a, cfg)
        room = rooms._rooms[rid]
        g = room.game
        actor = g["currentPlayerId"]
        sock = sockets[actor]
        token = sock.state["you"]["token"]
        old_turn = g["turnId"]
        await rooms.disconnect(sock)
        assert actor in g["offlineAutoIds"] and g["turnId"] != old_turn
        assert g["deadlineAt"] is not None
        auto_turn = g["turnId"]
        restored = Socket()
        await rooms.join_room(restored, rid, None, token)
        assert restored.state["you"]["playerId"] == actor
        assert actor not in g["offlineAutoIds"] and actor not in g.get("autoPlayers", [])
        assert g["turnId"] != auto_turn
        if kind in ("gomoku","xiangqi"):
            assert g["deadlineAt"] is None
        # A repeated join from the same online connection is idempotent.
        restored_turn = g["turnId"]
        await rooms.join_room(restored, rid, None, token)
        assert g["turnId"] == restored_turn
        # Disconnect again and actually let the server's timer perform an action.
        await rooms.disconnect(restored)
        g["deadlineAt"] = 0
        await rooms.tick_timers()
        if kind == "xiangqi":
            await asyncio.wait_for(asyncio.gather(*rooms._xiangqi_tasks.values()), timeout=5)
        if kind in ("gomoku","xiangqi"):
            assert g["moveCount"] == 1
        elif kind in ("doudizhu","blackjack"):
            assert actor in g["lastAutoAction"]["playerIds"]
        else:
            assert g["lastPlay"]["playerId"] == actor
        restored2 = Socket()
        await rooms.join_room(restored2, rid, None, token)
        assert actor not in g["offlineAutoIds"] and actor not in g.get("autoPlayers", [])
        await rooms.stop_xiangqi_tasks()
    asyncio.run(run())


def test_doudizhu_redeal_keeps_offline_trustees(monkeypatch):
    from server.games import doudizhu_ai
    monkeypatch.setattr(doudizhu_ai, "choose_bid", lambda *args: 0)
    g = doudizhu.start_game(["a","b","c"], "a")
    g["currentPlayerId"] = "a"
    g["offlineAutoIds"] = ["a"]
    for _ in range(3):
        doudizhu.expire_turn(g, ["a","b","c"], g["deadlineAt"])
    assert g["stage"] == "bidding" and g["round"] == 1
    assert g["offlineAutoIds"] == ["a"]


def test_doudizhu_offline_doubling_does_not_renew_others_clock():
    g = doudizhu.start_game(["a","b","c"], "a")
    doudizhu.assign_landlord(g, "a")
    doudizhu.reset_timer(g, 100)
    deadline = g["deadlineAt"]
    turn = g["turnId"]
    g["offlineAutoIds"] = ["b"]
    assert doudizhu.expire_turn(g, ["a","b","c"], 101) == "playing"
    assert g["doubles"] == {"b":1} and g["stage"] == "doubling"
    assert g["turnId"] == turn and g["deadlineAt"] == deadline


def test_bomb_stays_human_only():
    async def run():
        rooms = RoomManager()
        a,b,rid = await two_humans(rooms,"bomb")
        with pytest.raises(RoomError):
            await rooms.configure_room(a, {"botCount": 1})
        await rooms.start_game(a,{})
        await rooms.disconnect(b)
        g = rooms._rooms[rid].game
        assert not g.get("offlineAutoIds")
        assert len(rooms._rooms[rid].players) == 2
    asyncio.run(run())


def test_all_offline_table_pauses():
    async def run():
        rooms = RoomManager()
        a,b,rid = await two_humans(rooms,"bluff")
        await rooms.start_game(a,{})
        room=rooms._rooms[rid]
        await rooms.disconnect(a); await rooms.disconnect(b)
        room.game["deadlineAt"]=0
        await rooms.tick_timers()
        assert room.game["lastPlay"] is None
    asyncio.run(run())


def test_ws_config_ai_bot_count_and_friend_join(client):
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as guest:
        host.send_json({"type":"room.create","payload":{"nickname":"主","gameType":"blackjack"}})
        s=recv_state(host)
        host.send_json({"type":"room.configure","seq":10,"payload":{"botCount":2}})
        msg=host.receive_json()
        assert msg["seq"]==10 and len(msg["payload"]["players"])==3
        send_join(guest,s["roomId"])
        assert len(recv_state(host)["players"])==3
        joined=recv_state(guest)
        assert sum(bool(p.get("bot")) for p in joined["players"])==1
        guest.send_json({"type":"room.configure","payload":{"botCount":0}})
        assert recv_error(guest)["code"]=="NOT_HOST"


def test_chess_reconnection_invalidates_pending_ai_search(monkeypatch):
    import threading
    entered, release = threading.Event(), threading.Event()
    def choose(snapshot):
        entered.set()
        assert release.wait(5)
        return next(xiangqi.legal_moves(snapshot["board"], snapshot["currentSide"]))
    monkeypatch.setattr(xiangqi, "choose_move", choose)
    async def run():
        rooms = RoomManager()
        a,b,rid = await two_humans(rooms, "xiangqi")
        await rooms.start_game(a,{})
        room=rooms._rooms[rid]
        g=room.game
        assert g["currentPlayerId"]==a.state["you"]["playerId"]
        token=a.state["you"]["token"]
        await rooms.disconnect(a)
        g["deadlineAt"]=0
        await rooms.tick_timers()
        pending=list(rooms._xiangqi_tasks.values())
        try:
            assert await asyncio.to_thread(entered.wait, 3)
            restored=Socket()
            await rooms.join_room(restored,rid,None,token)
            assert g["deadlineAt"] is None and not g["offlineAutoIds"]
        finally:
            release.set()
            await asyncio.wait_for(asyncio.gather(*pending),5)
        assert g["moveCount"]==0
        await rooms.stop_xiangqi_tasks()
    asyncio.run(run())
