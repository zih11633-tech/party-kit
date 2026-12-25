"""成员主动退出、断线宽限、回收、人数上限与随机庄家的回归测试。"""
import asyncio

import pytest

from server import room_manager as rm
from server.games import blackjack as bj


def send(ws, typ, seq=1, **payload):
    ws.send_json({"type": typ, "seq": seq, "payload": payload})


def receive(ws, typ="state"):
    msg = ws.receive_json()
    assert msg["type"] == typ, msg
    return msg


def state(ws):
    return receive(ws)["payload"]


def create(ws, game="bomb"):
    send(ws, "room.create", nickname="房主", gameType=game)
    return state(ws)


def join(host, guest, room):
    send(guest, "room.join", roomId=room, nickname="客人")
    state(host)
    return state(guest)


def targeted_leave(ws, room, token, seq=8):
    send(ws, "room.leave", seq, roomId=room, token=token)
    ack = receive(ws, "room.leave.ack")
    assert ack["seq"] == seq and ack["payload"]["roomId"] == room


@pytest.mark.parametrize("game", ["bomb", "truth", "werewolf", "doudizhu", "blackjack"])
def test_active_leave_is_confirmed_and_broadcast_to_every_room(game, client):
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as guest:
        room = create(host, game)["roomId"]
        seat = join(host, guest, room)["you"]
        targeted_leave(guest, room, seat["token"])
        assert len(state(host)["players"]) == 1
        targeted_leave(guest, room, seat["token"])  # 重发不影响已存在的其他座位
        send(guest, "room.join", roomId=room, token=seat["token"], nickname="旧客户端")
        assert receive(guest, "error")["payload"]["code"] == "INVALID_TOKEN"
        send(guest, "room.join", roomId=room, nickname="新加入")
        assert len(state(host)["players"]) == 2
        assert state(guest)["you"]["playerId"] != seat["playerId"]


def test_targeted_leave_can_release_disconnected_seat(client):
    with client.websocket_connect("/ws") as host:
        room = create(host)["roomId"]
        with client.websocket_connect("/ws") as guest:
            seat = join(host, guest, room)["you"]
        assert state(host)["players"][1]["online"] is False
        with client.websocket_connect("/ws") as fresh:
            targeted_leave(fresh, room, "wrong-token")  # 不能凭房间号移除其他成员
            targeted_leave(fresh, room, seat["token"])
            assert len(state(host)["players"]) == 1
            send(fresh, "room.join", roomId=room, token=seat["token"])
            assert receive(fresh, "error")["payload"]["code"] == "INVALID_TOKEN"


def test_offline_blocks_start_then_reconnect_keeps_seat(client, monkeypatch):
    with client.websocket_connect("/ws") as host:
        room = create(host)["roomId"]
        with client.websocket_connect("/ws") as guest:
            seat = join(host, guest, room)["you"]
            send(guest, "player.ready", ready=True)
            state(host)
            state(guest)
        assert not state(host)["players"][1]["online"]
        send(host, "game.start")
        assert receive(host, "error")["payload"]["code"] == "PLAYER_OFFLINE"
        with client.websocket_connect("/ws") as resumed:
            send(resumed, "room.join", roomId=room, token=seat["token"])
            assert state(host)["players"][1]["online"]
            assert state(resumed)["you"] == seat
            # 即使旧宽限期已过，已重连玩家也不会被回收。
            monkeypatch.setattr(rm, "OFFLINE_GRACE_SECONDS", 0)
            send(host, "game.start")
            assert state(host)["phase"] == "playing"
            assert state(resumed)["phase"] == "playing"


def test_expired_offline_host_transfers_to_online_member(client, monkeypatch):
    monkeypatch.setattr(rm, "TIMER_POLL_SECONDS", 0.01)
    with client.websocket_connect("/ws") as guest:
        with client.websocket_connect("/ws") as host:
            room = create(host)
            guest_seat = join(host, guest, room["roomId"])["you"]
        offline = state(guest)
        assert offline["hostId"] == room["hostId"] and not offline["players"][0]["online"]
        monkeypatch.setattr(rm, "OFFLINE_GRACE_SECONDS", 0)
        after = state(guest)
        assert after["hostId"] == guest_seat["playerId"] and after["you"]["isHost"]
        assert len(after["players"]) == 1
        with client.websocket_connect("/ws") as old_host:
            send(old_host, "room.join", roomId=room["roomId"], token=room["you"]["token"])
            assert receive(old_host, "error")["payload"]["code"] == "INVALID_TOKEN"


@pytest.mark.parametrize("game,config", [("blackjack", {"dealerMode": "random"}), ("doudizhu", {"fillBots": True})])
def test_card_departure_resets_table_and_syncs_remaining(client, game, config):
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as guest:
        room = create(host, game)["roomId"]
        seat = join(host, guest, room)["you"]
        send(guest, "player.ready", ready=True)
        state(host)
        state(guest)
        send(host, "game.start", **config)
        assert state(host)["phase"] == "playing"
        assert state(guest)["phase"] == "playing"
        targeted_leave(guest, room, seat["token"])
        after = state(host)
        assert after["phase"] == "waiting" and after["game"] is None
        assert len(after["players"]) == 1


def test_blackjack_capacity_authorized_and_enforced_and_random_dealer(client, monkeypatch):
    monkeypatch.setattr(bj.random, "choice", lambda ids: ids[-1])
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as guest, client.websocket_connect("/ws") as extra:
        s = create(host, "blackjack")
        room = s["roomId"]
        assert s["maxPlayers"] == bj.DEFAULT_CAPACITY
        send(host, "room.configure", maxPlayers=2)
        assert state(host)["maxPlayers"] == 2
        seat = join(host, guest, room)["you"]
        send(guest, "room.configure", maxPlayers=12)
        assert receive(guest, "error")["payload"]["code"] == "NOT_HOST"
        for cap in [1, 0, 13, True, 2.0, "3"]:
            send(host, "room.configure", maxPlayers=cap)
            assert receive(host, "error")["payload"]["code"] == "INVALID_CONFIG"
        send(extra, "room.join", roomId=room, nickname="第三名")
        assert receive(extra, "error")["payload"]["code"] == "ROOM_FULL"
        send(host, "room.configure", maxPlayers=12)
        assert state(host)["maxPlayers"] == state(guest)["maxPlayers"] == 12
        send(guest, "player.ready", ready=True)
        state(host)
        state(guest)
        # 未传模式时，多人默认随机真人庄家。
        send(host, "game.start")
        a, b = state(host), state(guest)
        assert a["game"]["dealerMode"] == "random"
        assert a["game"]["dealerId"] == b["game"]["dealerId"] == seat["playerId"]
        assert seat["playerId"] not in a["game"]["hands"]
        send(host, "room.configure", maxPlayers=3)
        assert receive(host, "error")["payload"]["code"] == "INVALID_CONFIG"


def test_random_dealer_drawn_each_round_and_twelve_players(monkeypatch):
    players = [str(i) for i in range(12)]
    draws = iter([players[5], players[5], players[2]])
    choices = []

    def choose(ids):
        choices.append(list(ids))
        return next(draws)

    monkeypatch.setattr(bj.random, "choice", choose)
    game = bj.start_game(players, players[0])
    assert game["dealerId"] == players[5]
    assert len(game["hands"]) == 11
    game["scores"][players[1]] = 4
    game2 = bj.start_game(players, players[0], previous=game)
    game3 = bj.start_game(players, players[0], previous=game2)
    assert [game2["dealerId"], game3["dealerId"]] == [players[5], players[2]]
    assert choices == [players, players, players]
    assert game3["scores"][players[1]] == 4 and game3["round"] == 3
    with pytest.raises(bj.GameError):
        bj.start_game(["one"], "one", {"dealerMode": "random"})


def test_broadcast_send_failure_corrects_previous_viewers():
    class Socket:
        def __init__(self, broken=False):
            self.broken = broken
            self.messages = []

        async def send_json(self, message):
            if self.broken:
                raise RuntimeError("connection lost")
            self.messages.append(message)

    async def exercise():
        manager = rm.RoomManager()
        host = Socket()
        guest = Socket()
        await manager.create_room(host, "房主")
        room = host.messages[-1]["payload"]["roomId"]
        await manager.join_room(guest, room, "好友")
        guest.broken = True
        await manager._broadcast_state(manager._rooms[room], host, 9)
        assert host.messages[-2]["seq"] == 9
        assert host.messages[-2]["payload"]["players"][1]["online"] is True
        assert host.messages[-1]["seq"] is None
        assert host.messages[-1]["payload"]["players"][1]["online"] is False
        assert manager._rooms[room].players[1].offline_since is not None

    asyncio.run(exercise())
