"""M1 房间与数字炸弹的 WebSocket 集成测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from server.games import bomb
from server.main import app

client = TestClient(app)


def recv_state(ws):
    msg = ws.receive_json()
    assert msg["type"] == "state", f"expected state, got {msg}"
    return msg["payload"]


def recv_error(ws):
    msg = ws.receive_json()
    assert msg["type"] == "error", f"expected error, got {msg}"
    return msg["payload"]


def send_create(ws, nickname: str = "房主") -> None:
    ws.send_json(
        {
            "type": "room.create",
            "seq": 1,
            "payload": {"nickname": nickname, "gameType": "bomb"},
        }
    )


def send_join(ws, room_id: str, nickname: str = "玩家", token: str | None = None) -> None:
    payload: dict = {"roomId": room_id, "nickname": nickname}
    if token:
        payload["token"] = token
    ws.send_json({"type": "room.join", "seq": 2, "payload": payload})


def create_room(ws, nickname: str = "房主") -> dict:
    send_create(ws, nickname)
    return recv_state(ws)


def start_two_player_game(host_ws, guest_ws) -> tuple[str, dict, dict]:
    host_state = create_room(host_ws)
    room_id = host_state["roomId"]
    send_join(guest_ws, room_id, nickname="小明")
    recv_state(host_ws)
    guest_state = recv_state(guest_ws)
    guest_ws.send_json({"type": "player.ready", "seq": 3, "payload": {"ready": True}})
    recv_state(host_ws)
    recv_state(guest_ws)
    host_ws.send_json({"type": "game.start", "seq": 4, "payload": {}})
    host_state = recv_state(host_ws)
    guest_state = recv_state(guest_ws)
    return room_id, host_state, guest_state


def test_create_room_returns_initial_state() -> None:
    with client.websocket_connect("/ws") as ws:
        state = create_room(ws)

    assert len(state["roomId"]) == 6 and state["roomId"].isdigit()
    assert state["gameType"] == "bomb"
    assert state["phase"] == "waiting"
    assert len(state["players"]) == 1
    assert state["players"][0]["isHost"] is True
    assert state["players"][0]["ready"] is True
    assert state["you"]["isHost"] is True
    assert state["you"]["token"]
    assert state["game"] is None


def test_second_player_join_broadcasts_to_both() -> None:
    with client.websocket_connect("/ws") as host_ws, client.websocket_connect(
        "/ws"
    ) as guest_ws:
        host_state = create_room(host_ws)
        send_join(guest_ws, host_state["roomId"], nickname="小明")
        host_state = recv_state(host_ws)
        guest_state = recv_state(guest_ws)

    assert [p["nickname"] for p in host_state["players"]] == ["房主", "小明"]
    assert host_state["players"][1]["ready"] is False
    assert guest_state["you"]["isHost"] is False
    assert guest_state["players"][0]["isHost"] is True


def test_start_requires_guest_ready_and_hides_bomb() -> None:
    with client.websocket_connect("/ws") as host_ws, client.websocket_connect(
        "/ws"
    ) as guest_ws:
        host_state = create_room(host_ws)
        room_id = host_state["roomId"]
        send_join(guest_ws, room_id)
        recv_state(host_ws)
        recv_state(guest_ws)

        host_ws.send_json({"type": "game.start", "seq": 9, "payload": {}})
        error = recv_error(host_ws)
        assert error["code"] == "NOT_READY"

        guest_ws.send_json({"type": "player.ready", "seq": 10, "payload": {"ready": True}})
        host_state = recv_state(host_ws)
        recv_state(guest_ws)
        assert host_state["players"][1]["ready"] is True

        host_ws.send_json({"type": "game.start", "seq": 11, "payload": {}})
        host_state = recv_state(host_ws)
        guest_state = recv_state(guest_ws)

    assert host_state["phase"] == "playing"
    assert host_state["game"]["low"] == 1
    assert host_state["game"]["high"] == 100
    assert host_state["game"]["bomb"] is None
    assert host_state["game"]["currentPlayerId"] == host_state["you"]["playerId"]
    assert guest_state["phase"] == "playing"


def test_guess_flow_and_finish(monkeypatch) -> None:
    monkeypatch.setattr(bomb.random, "randint", lambda low, high: 50)

    with client.websocket_connect("/ws") as host_ws, client.websocket_connect(
        "/ws"
    ) as guest_ws:
        _, host_state, guest_state = start_two_player_game(host_ws, guest_ws)
        host_id = host_state["you"]["playerId"]
        guest_id = guest_state["you"]["playerId"]

        host_ws.send_json(
            {"type": "game.action", "seq": 20, "payload": {"action": "guess", "number": 0}}
        )
        error = recv_error(host_ws)
        assert error["code"] == "OUT_OF_RANGE"

        host_ws.send_json(
            {"type": "game.action", "seq": 21, "payload": {"action": "guess", "number": "abc"}}
        )
        error = recv_error(host_ws)
        assert error["code"] == "INVALID_NUMBER"

        host_ws.send_json(
            {"type": "game.action", "seq": 22, "payload": {"action": "guess", "number": 25}}
        )
        host_state = recv_state(host_ws)
        guest_state = recv_state(guest_ws)
        assert host_state["game"]["low"] == 26
        assert host_state["game"]["high"] == 100
        assert host_state["game"]["currentPlayerId"] == guest_id
        assert host_state["game"]["bomb"] is None

        guest_ws.send_json(
            {"type": "game.action", "seq": 23, "payload": {"action": "guess", "number": 75}}
        )
        host_state = recv_state(host_ws)
        recv_state(guest_ws)
        assert host_state["game"]["low"] == 26
        assert host_state["game"]["high"] == 74
        assert host_state["game"]["currentPlayerId"] == host_id

        guest_ws.send_json(
            {"type": "game.action", "seq": 24, "payload": {"action": "guess", "number": 40}}
        )
        error = recv_error(guest_ws)
        assert error["code"] == "NOT_YOUR_TURN"

        host_ws.send_json(
            {"type": "game.action", "seq": 25, "payload": {"action": "guess", "number": 50}}
        )
        host_state = recv_state(host_ws)
        guest_state = recv_state(guest_ws)

    assert host_state["phase"] == "finished"
    assert host_state["game"]["bomb"] == 50
    assert host_state["game"]["loserId"] == host_id
    assert host_state["game"]["winnerIds"] == [guest_id]
    assert guest_state["phase"] == "finished"


def test_host_can_restart_after_finish(monkeypatch) -> None:
    monkeypatch.setattr(bomb.random, "randint", lambda low, high: 50)

    with client.websocket_connect("/ws") as host_ws, client.websocket_connect(
        "/ws"
    ) as guest_ws:
        _, host_state, _ = start_two_player_game(host_ws, guest_ws)
        host_ws.send_json(
            {"type": "game.action", "seq": 30, "payload": {"action": "guess", "number": 50}}
        )
        recv_state(host_ws)
        recv_state(guest_ws)

        host_ws.send_json({"type": "game.start", "seq": 31, "payload": {}})
        host_state = recv_state(host_ws)
        guest_state = recv_state(guest_ws)

    assert host_state["phase"] == "playing"
    assert host_state["game"]["low"] == 1
    assert host_state["game"]["high"] == 100
    assert host_state["game"]["turnCount"] == 0
    assert guest_state["phase"] == "playing"


def test_reconnect_with_token_restores_seat() -> None:
    with client.websocket_connect("/ws") as host_ws:
        host_state = create_room(host_ws)
        room_id = host_state["roomId"]

        with client.websocket_connect("/ws") as guest_ws:
            send_join(guest_ws, room_id, nickname="小明")
            recv_state(host_ws)
            guest_state = recv_state(guest_ws)
            token = guest_state["you"]["token"]
            guest_id = guest_state["you"]["playerId"]

        offline_state = recv_state(host_ws)
        assert offline_state["players"][1]["online"] is False

        with client.websocket_connect("/ws") as guest_ws2:
            send_join(guest_ws2, room_id, nickname="小明", token=token)
            host_state = recv_state(host_ws)
            rejoined = recv_state(guest_ws2)
            assert host_state["players"][1]["online"] is True
            assert rejoined["you"]["playerId"] == guest_id
            assert rejoined["you"]["token"] == token


def test_host_leave_transfers_host_and_empty_room_removed() -> None:
    with client.websocket_connect("/ws") as host_ws, client.websocket_connect(
        "/ws"
    ) as guest_ws:
        host_state = create_room(host_ws)
        room_id = host_state["roomId"]
        send_join(guest_ws, room_id)
        recv_state(host_ws)
        guest_state = recv_state(guest_ws)
        guest_id = guest_state["you"]["playerId"]

        host_ws.send_json({"type": "room.leave", "seq": 40, "payload": {}})
        guest_state = recv_state(guest_ws)
        assert guest_state["hostId"] == guest_id
        assert guest_state["you"]["isHost"] is True
        assert len(guest_state["players"]) == 1

        guest_ws.send_json({"type": "room.leave", "seq": 41, "payload": {}})

    with client.websocket_connect("/ws") as ws:
        send_join(ws, room_id)
        error = recv_error(ws)
        assert error["code"] == "ROOM_NOT_FOUND"


def test_join_errors() -> None:
    with client.websocket_connect("/ws") as ws:
        send_join(ws, "000000")
        error = recv_error(ws)
        assert error["code"] == "ROOM_NOT_FOUND"

        ws.send_json({"type": "room.create", "seq": 2, "payload": {"nickname": "   "}})
        error = recv_error(ws)
        assert error["code"] == "INVALID_NICKNAME"

        ws.send_json({"type": "player.ready", "seq": 3, "payload": {"ready": True}})
        error = recv_error(ws)
        assert error["code"] == "NOT_IN_ROOM"


def test_join_rejected_while_playing() -> None:
    with client.websocket_connect("/ws") as host_ws, client.websocket_connect(
        "/ws"
    ) as guest_ws, client.websocket_connect("/ws") as third_ws:
        room_id, _, _ = start_two_player_game(host_ws, guest_ws)
        send_join(third_ws, room_id, nickname="路人")
        error = recv_error(third_ws)
        assert error["code"] == "ROOM_PLAYING"


# ---------- M1 稳定性回归测试（fix/m1-reconnect-stability） ----------


def send_join_raw(ws, room_id: str, payload_extra: dict | None = None) -> None:
    payload: dict = {"roomId": room_id}
    if payload_extra:
        payload.update(payload_extra)
    ws.send_json({"type": "room.join", "seq": 50, "payload": payload})


def test_repeat_token_join_same_connection_keeps_seat() -> None:
    """同一连接重复带 token join：不丢座位、不产生重复玩家、playerId 不变。"""
    with client.websocket_connect("/ws") as host_ws, client.websocket_connect(
        "/ws"
    ) as guest_ws:
        host_state = create_room(host_ws)
        room_id = host_state["roomId"]
        send_join(guest_ws, room_id, nickname="小明")
        recv_state(host_ws)
        guest_state = recv_state(guest_ws)
        guest_id = guest_state["you"]["playerId"]
        token = guest_state["you"]["token"]

        # 同一连接再次用 token 加入
        send_join(guest_ws, room_id, nickname="", token=token)
        host_state = recv_state(host_ws)
        rejoined = recv_state(guest_ws)

    assert rejoined["you"]["playerId"] == guest_id
    assert rejoined["you"]["token"] == token
    assert rejoined["you"]["isHost"] is False
    assert rejoined["hostId"] == host_state["hostId"]
    assert len(host_state["players"]) == 2
    assert [p["playerId"] for p in host_state["players"]].count(guest_id) == 1
    assert host_state["players"][1]["nickname"] == "小明"


def test_host_repeat_join_keeps_host_identity() -> None:
    """房主重复带 token join：仍是房主、仍是同一 playerId。"""
    with client.websocket_connect("/ws") as host_ws, client.websocket_connect(
        "/ws"
    ) as guest_ws:
        host_state = create_room(host_ws, nickname="房主")
        room_id = host_state["roomId"]
        host_id = host_state["you"]["playerId"]
        host_token = host_state["you"]["token"]
        send_join(guest_ws, room_id, nickname="小明")
        recv_state(host_ws)
        recv_state(guest_ws)

        send_join(host_ws, room_id, nickname="房主", token=host_token)
        host_state = recv_state(host_ws)
        guest_state = recv_state(guest_ws)

    assert host_state["you"]["playerId"] == host_id
    assert host_state["you"]["isHost"] is True
    assert host_state["hostId"] == host_id
    assert guest_state["hostId"] == host_id
    assert len(host_state["players"]) == 2
    assert host_state["players"][0]["isHost"] is True


def test_repeat_join_during_playing_restores_seat(monkeypatch) -> None:
    """游戏进行中重复带 token join：正常恢复座位，局面不被破坏。"""
    monkeypatch.setattr(bomb.random, "randint", lambda low, high: 50)

    with client.websocket_connect("/ws") as host_ws, client.websocket_connect(
        "/ws"
    ) as guest_ws:
        room_id, host_state, guest_state = start_two_player_game(host_ws, guest_ws)
        guest_id = guest_state["you"]["playerId"]
        token = guest_state["you"]["token"]
        current_id = host_state["game"]["currentPlayerId"]

        send_join(guest_ws, room_id, nickname="", token=token)
        host_state = recv_state(host_ws)
        rejoined = recv_state(guest_ws)

    assert rejoined["you"]["playerId"] == guest_id
    assert rejoined["phase"] == "playing"
    assert rejoined["game"]["currentPlayerId"] == current_id
    assert len(rejoined["players"]) == 2
    assert rejoined["players"][1]["online"] is True


def test_reconnect_with_empty_nickname_keeps_original() -> None:
    """重连传空字符串昵称：保留原昵称而不是报 INVALID_NICKNAME。"""
    with client.websocket_connect("/ws") as host_ws:
        host_state = create_room(host_ws)
        room_id = host_state["roomId"]
        with client.websocket_connect("/ws") as guest_ws:
            send_join(guest_ws, room_id, nickname="小明")
            recv_state(host_ws)
            guest_state = recv_state(guest_ws)
            token = guest_state["you"]["token"]
            guest_id = guest_state["you"]["playerId"]

        recv_state(host_ws)  # 掉线广播
        with client.websocket_connect("/ws") as guest_ws2:
            send_join_raw(guest_ws2, room_id, {"token": token, "nickname": ""})
            host_state = recv_state(host_ws)
            rejoined = recv_state(guest_ws2)

    assert rejoined["you"]["playerId"] == guest_id
    assert rejoined["players"][1]["nickname"] == "小明"
    assert rejoined["players"][1]["online"] is True
    assert host_state["players"][1]["nickname"] == "小明"


def test_reconnect_without_nickname_field_keeps_original() -> None:
    """重连不传 nickname（None）：保留原昵称。"""
    with client.websocket_connect("/ws") as host_ws:
        host_state = create_room(host_ws)
        room_id = host_state["roomId"]
        with client.websocket_connect("/ws") as guest_ws:
            send_join(guest_ws, room_id, nickname="小明")
            recv_state(host_ws)
            guest_state = recv_state(guest_ws)
            token = guest_state["you"]["token"]

        recv_state(host_ws)
        with client.websocket_connect("/ws") as guest_ws2:
            send_join_raw(guest_ws2, room_id, {"token": token})
            recv_state(host_ws)
            rejoined = recv_state(guest_ws2)

    assert rejoined["players"][1]["nickname"] == "小明"


def test_new_player_join_still_requires_nickname() -> None:
    """普通新玩家加入仍严格校验昵称（空串 / 缺省都不行）。"""
    with client.websocket_connect("/ws") as host_ws, client.websocket_connect(
        "/ws"
    ) as guest_ws:
        host_state = create_room(host_ws)
        room_id = host_state["roomId"]

        send_join_raw(guest_ws, room_id, {"nickname": ""})
        error = recv_error(guest_ws)
        assert error["code"] == "INVALID_NICKNAME"

        send_join_raw(guest_ws, room_id, {})
        error = recv_error(guest_ws)
        assert error["code"] == "INVALID_NICKNAME"


def test_second_connection_with_same_token_takes_over_seat() -> None:
    """不同连接用同一 token 恢复：不产生重复玩家，旧连接被解绑。"""
    with client.websocket_connect("/ws") as host_ws, client.websocket_connect(
        "/ws"
    ) as guest_ws:
        host_state = create_room(host_ws)
        room_id = host_state["roomId"]
        send_join(guest_ws, room_id, nickname="小明")
        recv_state(host_ws)
        guest_state = recv_state(guest_ws)
        token = guest_state["you"]["token"]
        guest_id = guest_state["you"]["playerId"]

        with client.websocket_connect("/ws") as guest_ws2:
            send_join_raw(guest_ws2, room_id, {"token": token, "nickname": "小明"})
            host_state = recv_state(host_ws)
            rejoined = recv_state(guest_ws2)

            assert rejoined["you"]["playerId"] == guest_id
            assert len(host_state["players"]) == 2
            assert host_state["players"][1]["online"] is True

            # 旧连接已解绑：再操作应得到 NOT_IN_ROOM
            guest_ws.send_json(
                {"type": "player.ready", "seq": 60, "payload": {"ready": True}}
            )
            error = recv_error(guest_ws)
            assert error["code"] == "NOT_IN_ROOM"


def test_join_finished_room_has_distinct_error(monkeypatch) -> None:
    """finished 阶段新玩家加入：报 ROOM_FINISHED，与进行中的 ROOM_PLAYING 区分。"""
    monkeypatch.setattr(bomb.random, "randint", lambda low, high: 50)

    with client.websocket_connect("/ws") as host_ws, client.websocket_connect(
        "/ws"
    ) as guest_ws, client.websocket_connect("/ws") as third_ws:
        room_id, _, _ = start_two_player_game(host_ws, guest_ws)
        host_ws.send_json(
            {"type": "game.action", "seq": 70, "payload": {"action": "guess", "number": 50}}
        )
        recv_state(host_ws)
        recv_state(guest_ws)

        send_join(third_ws, room_id, nickname="路人")
        error = recv_error(third_ws)
        assert error["code"] == "ROOM_FINISHED"
        assert "已结束" in error["message"]
