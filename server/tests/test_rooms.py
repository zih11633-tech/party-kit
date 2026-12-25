"""M1 房间与数字炸弹的 WebSocket 集成测试。"""

from __future__ import annotations


from server.games import bomb, truth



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


def test_create_room_returns_initial_state(client) -> None:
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


def test_second_player_join_broadcasts_to_both(client) -> None:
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


def test_start_requires_guest_ready_and_hides_bomb(client) -> None:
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


def test_guess_flow_and_finish(client, monkeypatch) -> None:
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


def test_host_can_restart_after_finish(client, monkeypatch) -> None:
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


def test_reconnect_with_token_restores_seat(client) -> None:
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


def test_host_leave_transfers_host_and_empty_room_removed(client) -> None:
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


def test_join_errors(client) -> None:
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


def test_join_rejected_while_playing(client) -> None:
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


def test_repeat_token_join_same_connection_keeps_seat(client) -> None:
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


def test_host_repeat_join_keeps_host_identity(client) -> None:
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


def test_repeat_join_during_playing_restores_seat(client, monkeypatch) -> None:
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


def test_reconnect_with_empty_nickname_keeps_original(client) -> None:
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


def test_reconnect_without_nickname_field_keeps_original(client) -> None:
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


def test_new_player_join_still_requires_nickname(client) -> None:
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


def test_second_connection_with_same_token_takes_over_seat(client) -> None:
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


def test_join_finished_room_has_distinct_error(client, monkeypatch) -> None:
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


# ---------- M2 玩法接入测试（真心话大冒险 / 狼人杀） ----------


def send_create_game(ws, game_type: str, nickname: str = "房主") -> None:
    ws.send_json(
        {
            "type": "room.create",
            "seq": 1,
            "payload": {"nickname": nickname, "gameType": game_type},
        }
    )


def test_create_room_rejects_unsupported_game(client) -> None:
    with client.websocket_connect("/ws") as ws:
        send_create_game(ws, "chess")
        error = recv_error(ws)
        assert error["code"] == "UNSUPPORTED_GAME"


def test_truth_room_draw_and_custom_question(client) -> None:
    with client.websocket_connect("/ws") as host_ws, client.websocket_connect(
        "/ws"
    ) as guest_ws:
        send_create_game(host_ws, "truth")
        host_state = recv_state(host_ws)
        room_id = host_state["roomId"]
        send_join(guest_ws, room_id, nickname="小明")
        recv_state(host_ws)
        recv_state(guest_ws)

        guest_ws.send_json({"type": "player.ready", "seq": 3, "payload": {"ready": True}})
        recv_state(host_ws)
        recv_state(guest_ws)

        host_ws.send_json({"type": "game.start", "seq": 4, "payload": {}})
        host_state = recv_state(host_ws)
        guest_state = recv_state(guest_ws)
        assert host_state["phase"] == "playing"
        game = host_state["game"]
        builtin = truth.load_questions()
        truth_total = sum(1 for q in builtin if q["kind"] == "truth")
        dare_total = sum(1 for q in builtin if q["kind"] == "dare")
        assert game["current"] is None
        assert game["pack"] == "mixed"
        assert game["packName"] == "混合类"
        assert game["counts"]["truth"]["total"] == truth_total
        assert game["counts"]["dare"]["total"] == dare_total
        assert "deck" not in game

        # 客人抽一张真心话，两端同步
        guest_ws.send_json(
            {"type": "game.action", "seq": 5, "payload": {"action": "draw", "kind": "truth"}}
        )
        host_state = recv_state(host_ws)
        guest_state = recv_state(guest_ws)
        current = host_state["game"]["current"]
        assert current["kind"] == "truth"
        assert current["text"]
        assert current["byPlayerId"] == guest_state["you"]["playerId"]
        assert host_state["game"]["counts"]["truth"]["remaining"] == truth_total - 1

        # 房间内自定义题目：只进本房间牌堆
        guest_ws.send_json(
            {
                "type": "game.action",
                "seq": 6,
                "payload": {"action": "add", "kind": "dare", "text": "学猫叫三声"},
            }
        )
        host_state = recv_state(host_ws)
        recv_state(guest_ws)
        assert host_state["game"]["customCount"] == 1
        assert host_state["game"]["counts"]["dare"]["total"] == dare_total + 1

        # 非法动作返回错误码
        guest_ws.send_json(
            {"type": "game.action", "seq": 7, "payload": {"action": "add", "kind": "x", "text": "有效题目"}}
        )
        error = recv_error(guest_ws)
        assert error["code"] == "INVALID_KIND"


def test_werewolf_requires_enough_players(client) -> None:
    with client.websocket_connect("/ws") as host_ws, client.websocket_connect(
        "/ws"
    ) as guest_ws:
        send_create_game(host_ws, "werewolf")
        host_state = recv_state(host_ws)
        send_join(guest_ws, host_state["roomId"], nickname="小明")
        recv_state(host_ws)
        recv_state(guest_ws)
        guest_ws.send_json({"type": "player.ready", "seq": 3, "payload": {"ready": True}})
        recv_state(host_ws)
        recv_state(guest_ws)

        host_ws.send_json({"type": "game.start", "seq": 4, "payload": {}})
        error = recv_error(host_ws)
        assert error["code"] == "NEED_MORE_PLAYERS"
        assert "6" in error["message"]


def test_werewolf_room_roles_and_host_flow(client) -> None:
    from contextlib import ExitStack

    with ExitStack() as stack:
        host_ws = stack.enter_context(client.websocket_connect("/ws"))
        guests = [
            stack.enter_context(client.websocket_connect("/ws")) for _ in range(6)
        ]
        send_create_game(host_ws, "werewolf")
        host_state = recv_state(host_ws)
        room_id = host_state["roomId"]

        joined = [host_ws]
        for index, gws in enumerate(guests):
            send_join(gws, room_id, nickname=f"玩家{index + 1}")
            for ws in joined:
                recv_state(ws)
            recv_state(gws)
            joined.append(gws)

        for gws in guests:
            gws.send_json({"type": "player.ready", "seq": 3, "payload": {"ready": True}})
            for ws in joined:
                recv_state(ws)

        host_ws.send_json({"type": "game.start", "seq": 4, "payload": {}})
        states = {id(ws): recv_state(ws) for ws in joined}
        host_state = states[id(host_ws)]
        assert host_state["phase"] == "night"
        game = host_state["game"]
        assert game["boardSize"] == 6
        assert len(game["roles"]) == 6
        assert game["roleCounts"]["werewolf"] == 2
        assert game["yourRole"] is None
        assert game["phaseName"] == "夜晚"

        guest_state = states[id(guests[0])]
        guest_game = guest_state["game"]
        assert "roles" not in guest_game
        assert "roleCounts" not in guest_game
        assert guest_game["yourRole"] in {"werewolf", "seer", "witch", "villager"}
        assert guest_game["yourRoleName"]
        guest_id = guest_state["you"]["playerId"]

        # 非主持人不能操作
        guests[0].send_json(
            {"type": "game.action", "seq": 5, "payload": {"action": "phase.next"}}
        )
        error = recv_error(guests[0])
        assert error["code"] == "NOT_HOST"

        # 主持人推进到白天并开启 60 秒倒计时
        host_ws.send_json(
            {"type": "game.action", "seq": 6, "payload": {"action": "phase.next"}}
        )
        for ws in joined:
            recv_state(ws)
        host_ws.send_json(
            {
                "type": "game.action",
                "seq": 7,
                "payload": {"action": "timer.start", "seconds": 60},
            }
        )
        states = {id(ws): recv_state(ws) for ws in joined}
        assert states[id(host_ws)]["phase"] == "day"
        timer = states[id(guests[0])]["game"]["timer"]
        assert timer["running"] is True
        assert timer["totalSeconds"] == 60
        assert timer["remainingMs"] > 0

        # 暂停后倒计时冻结
        host_ws.send_json(
            {"type": "game.action", "seq": 8, "payload": {"action": "timer.pause"}}
        )
        states = {id(ws): recv_state(ws) for ws in joined}
        paused = states[id(guests[0])]["game"]["timer"]
        assert paused["running"] is False
        assert paused["endsAt"] is None

        # 推进到投票并放逐一名玩家
        host_ws.send_json(
            {"type": "game.action", "seq": 9, "payload": {"action": "phase.next"}}
        )
        states = {id(ws): recv_state(ws) for ws in joined}
        assert states[id(host_ws)]["phase"] == "voting"
        assert states[id(host_ws)]["game"]["timer"] is None, "阶段切换应清空上一阶段倒计时"
        host_ws.send_json(
            {
                "type": "game.action",
                "seq": 10,
                "payload": {"action": "vote.result", "targetId": guest_id},
            }
        )
        states = {id(ws): recv_state(ws) for ws in joined}
        host_state = states[id(host_ws)]
        assert host_state["phase"] in {"night", "finished"}
        assert guest_id in host_state["game"]["eliminated"]
        assert host_state["game"]["round"] == 2
        # 被放逐玩家的视角：自己仍能看到自己的身份，且已不在存活列表
        eliminated_view = states[id(guests[0])]["game"]
        assert eliminated_view["yourRole"] is not None
        assert guest_id not in eliminated_view["aliveIds"]


def test_join_denied_preserves_current_room_and_host(client):
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as other:
        old = create_room(host)
        target = create_room(other)
        send_join(host, target["roomId"], nickname="")
        assert recv_error(host)["code"] == "INVALID_NICKNAME"
        send_join(host, old["roomId"], nickname="房主", token=old["you"]["token"])
        restored = recv_state(host)
        assert restored["roomId"] == old["roomId"]
        assert restored["you"] == old["you"]


def test_repeat_join_without_token_keeps_existing_host(client):
    with client.websocket_connect("/ws") as ws:
        old = create_room(ws)
        send_join(ws, old["roomId"], nickname="房主")
        state = recv_state(ws)
        assert state["you"] == old["you"]
        assert len(state["players"]) == 1


def test_state_seq_only_echoed_to_requester(client):
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as guest:
        send_create(host)
        created = host.receive_json()
        assert created["seq"] == 1
        send_join(guest, created["payload"]["roomId"])
        broadcast = host.receive_json()
        reply = guest.receive_json()
        assert broadcast["type"] == reply["type"] == "state"
        assert broadcast["seq"] is None
        assert reply["seq"] == 2


def test_truth_restarts_and_resets_deck_for_all_players(client):
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as guest:
        send_create_game(host, "truth")
        room = recv_state(host)
        send_join(guest, room["roomId"])
        recv_state(host)
        recv_state(guest)
        guest.send_json({"type": "player.ready", "seq": 3, "payload": {"ready": True}})
        recv_state(host)
        recv_state(guest)
        # 客户端传入的牌堆不能替换内置题库。
        host.send_json({"type": "game.start", "seq": 4, "payload": {"questions": []}})
        recv_state(host)
        recv_state(guest)
        guest.send_json({"type": "game.action", "seq": 5, "payload": {"action": "draw"}})
        recv_state(host)
        recv_state(guest)
        guest.send_json({"type": "game.action", "seq": 6, "payload": {"action": "add", "kind": "dare", "text": "学猫叫三声"}})
        recv_state(host)
        recv_state(guest)
        guest.send_json({"type": "game.start", "seq": 7, "payload": {}})
        assert recv_error(guest)["code"] == "NOT_HOST"
        host.send_json({"type": "game.start", "seq": 8, "payload": {}})
        a, b = recv_state(host), recv_state(guest)
        assert a["game"] == b["game"]
        assert a["phase"] == "playing"
        assert a["game"]["current"] is None
        assert a["game"]["customCount"] == a["game"]["historyCount"] == 0
        builtin = truth.load_questions()
        for kind in ("truth", "dare"):
            expected = sum(1 for q in builtin if q["kind"] == kind)
            assert a["game"]["counts"][kind]["total"] == a["game"]["counts"][kind]["remaining"] == expected


def test_custom_werewolf_deal_rejoin_finish_and_reset(client):
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as guest:
        send_create_game(host, "werewolf")
        state = recv_state(host)
        room_id = state["roomId"]
        send_join(guest, room_id)
        recv_state(host)
        guest_state = recv_state(guest)
        guest.send_json({"type": "player.ready", "seq": 3, "payload": {"ready": True}})
        recv_state(host)
        recv_state(guest)
        config = {"hostParticipates": True, "roleConfig": [{"name": "猎人", "count": 1}, {"name": "守卫", "count": 1}]}
        guest.send_json({"type": "game.start", "seq": 4, "payload": config})
        assert recv_error(guest)["code"] == "NOT_HOST"
        host.send_json({"type": "game.start", "seq": 5, "payload": config})
        a, b = recv_state(host), recv_state(guest)
        assert {a["game"]["yourRoleName"], b["game"]["yourRoleName"]} == {"猎人", "守卫"}
        assert "roles" not in a["game"] and "roles" not in b["game"]
        assert "roleSetup" not in b
        send_join(guest, room_id, nickname="", token=guest_state["you"]["token"])
        recv_state(host)
        restored = recv_state(guest)
        assert restored["game"]["yourRoleName"] == b["game"]["yourRoleName"]
        guest.send_json({"type": "game.action", "seq": 6, "payload": {"action": "round.reset"}})
        assert recv_error(guest)["code"] == "NOT_HOST"
        host.send_json({"type": "game.action", "seq": 7, "payload": {"action": "round.finish"}})
        a, b = recv_state(host), recv_state(guest)
        assert a["phase"] == b["phase"] == "finished"
        assert a["game"]["winner"] is None
        host.send_json({"type": "game.action", "seq": 8, "payload": {"action": "round.reset"}})
        a, b = recv_state(host), recv_state(guest)
        assert a["phase"] == b["phase"] == "waiting"
        assert a["game"] is b["game"] is None
        assert a["roleSetup"] == config
        assert a["players"][1]["ready"] is False
        with client.websocket_connect("/ws") as another:
            send_join(another, room_id, nickname="新玩家")
            assert len(recv_state(host)["players"]) == 3
            recv_state(guest)
            recv_state(another)


def test_werewolf_room_supports_24_members_and_rejects_25th(client):
    from contextlib import ExitStack

    with ExitStack() as stack:
        host = stack.enter_context(client.websocket_connect("/ws"))
        send_create_game(host, "werewolf")
        state = recv_state(host)
        clients = [host]
        assert state["maxPlayers"] == 24
        for index in range(1, 24):
            guest = stack.enter_context(client.websocket_connect("/ws"))
            send_join(guest, state["roomId"], nickname=f"玩家{index}")
            clients.append(guest)
            states = [recv_state(ws) for ws in clients]
            assert len(states[0]["players"]) == index + 1
        extra = stack.enter_context(client.websocket_connect("/ws"))
        send_join(extra, state["roomId"], nickname="多出的玩家")
        assert recv_error(extra)["code"] == "ROOM_FULL"
        for guest in clients[1:]:
            guest.send_json({"type": "player.ready", "seq": 3, "payload": {"ready": True}})
            for member in clients:
                recv_state(member)
        host.send_json({"type": "game.start", "seq": 4, "payload": {
            "hostParticipates": True,
            "roleConfig": [{"name": "猎人", "count": 12}, {"name": "守卫", "count": 12}],
        }})
        from collections import Counter
        games = [recv_state(member)["game"] for member in clients]
        assert Counter(game["yourRoleName"] for game in games) == {"猎人": 12, "守卫": 12}
        assert all("roles" not in game for game in games)


def test_custom_role_survives_new_socket_reconnect(client):
    with client.websocket_connect("/ws") as host:
        send_create_game(host, "werewolf")
        room = recv_state(host)
        with client.websocket_connect("/ws") as guest:
            send_join(guest, room["roomId"])
            recv_state(host)
            seat = recv_state(guest)["you"]
            guest.send_json({"type": "player.ready", "seq": 3, "payload": {"ready": True}})
            recv_state(host)
            recv_state(guest)
            host.send_json({"type": "game.start", "seq": 4, "payload": {
                "roleConfig": [{"name": "自定义侦探", "count": 1}],
            }})
            recv_state(host)
            assert recv_state(guest)["game"]["yourRoleName"] == "自定义侦探"
        offline = recv_state(host)
        assert not offline["players"][1]["online"]
        with client.websocket_connect("/ws") as resumed:
            send_join(resumed, room["roomId"], nickname="", token=seat["token"])
            recv_state(host)
            after = recv_state(resumed)
            assert after["you"] == seat
            assert after["game"]["yourRoleName"] == "自定义侦探"
            assert "roles" not in after["game"]


def test_bomb_custom_range_restarts_and_can_be_changed(client, monkeypatch):
    monkeypatch.setattr(bomb.random, "randint", lambda low, high: 0)
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as guest:
        state = create_room(host)
        send_join(guest, state["roomId"])
        recv_state(host)
        recv_state(guest)
        guest.send_json({"type": "player.ready", "seq": 3, "payload": {"ready": True}})
        recv_state(host)
        recv_state(guest)
        host.send_json({"type": "game.start", "seq": 4, "payload": {"low": -20, "high": 1500}})
        a, b = recv_state(host), recv_state(guest)
        assert a["game"] == b["game"]
        assert (a["game"]["low"], a["game"]["high"]) == (-20, 1500)
        assert a["game"]["bomb"] is None
        host.send_json({"type": "game.action", "seq": 5, "payload": {"action": "guess", "number": -10}})
        a, b = recv_state(host), recv_state(guest)
        assert a["game"]["low"] == -9
        assert a["game"]["initialLow"] == -20
        guest.send_json({"type": "game.action", "seq": 6, "payload": {"action": "guess", "number": 0}})
        a, b = recv_state(host), recv_state(guest)
        assert a["phase"] == "finished"
        host.send_json({"type": "game.start", "seq": 7, "payload": {}})
        a, b = recv_state(host), recv_state(guest)
        assert a["phase"] == "playing"
        assert (a["game"]["low"], a["game"]["high"]) == (-20, 1500)
        assert a["game"]["turnCount"] == 0
        host.send_json({"type": "game.action", "seq": 8, "payload": {"action": "guess", "number": 0}})
        recv_state(host)
        recv_state(guest)
        host.send_json({"type": "game.start", "seq": 9, "payload": {"low": -5, "high": 50}})
        a, b = recv_state(host), recv_state(guest)
        assert (a["game"]["low"], a["game"]["high"]) == (-5, 50)
        assert a["game"] == b["game"]


def test_truth_room_create_rejects_invalid_category(client) -> None:
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "type": "room.create",
                "seq": 1,
                "payload": {"nickname": "房主", "gameType": "truth", "category": "adult"},
            }
        )
        assert recv_error(ws)["code"] == "INVALID_CATEGORY"


def test_truth_room_category_pack_and_switch(client) -> None:
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as guest:
        host.send_json(
            {
                "type": "room.create",
                "seq": 1,
                "payload": {"nickname": "房主", "gameType": "truth", "category": "family"},
            }
        )
        room = recv_state(host)
        assert room["gameType"] == "truth"
        assert room["category"] == "family"
        room_id = room["roomId"]
        send_join(guest, room_id)
        recv_state(host)
        recv_state(guest)
        guest.send_json({"type": "player.ready", "seq": 3, "payload": {"ready": True}})
        recv_state(host)
        recv_state(guest)

        host.send_json({"type": "game.start", "seq": 4, "payload": {}})
        a, b = recv_state(host), recv_state(guest)
        assert a["game"]["pack"] == b["game"]["pack"] == "family"
        assert a["game"]["packName"] == "家庭类"
        assert a["category"] == "family"
        packs = {p["key"]: p for p in a["game"]["packs"]}
        assert set(packs) == set(truth.PACKS)
        for category in truth.CATEGORIES:
            expected = 25 if category in ("couple", "holiday") else 60
            assert packs[category]["truth"] == packs[category]["dare"] == expected
            assert packs[category]["total"] == 2 * expected
        assert packs["mixed"]["total"] == 820
        assert packs["mixed"]["truth"] == packs["mixed"]["dare"] == 410
        assert a["game"]["counts"]["truth"]["total"] == 60
        assert a["game"]["counts"]["dare"]["total"] == 60

        # 抽到的题只能来自家庭类（或混合类）
        guest.send_json({"type": "game.action", "seq": 5, "payload": {"action": "draw", "kind": "truth"}})
        recv_state(host)
        guest_state = recv_state(guest)
        assert guest_state["game"]["current"]["categoryName"] == "家庭类"

        # 自定义题在当前分类下也能抽到，并且不写回内置题库
        guest.send_json(
            {
                "type": "game.action",
                "seq": 6,
                "payload": {"action": "add", "kind": "dare", "text": "给家人一个微笑"},
            }
        )
        host_state = recv_state(host)
        recv_state(guest)
        assert host_state["game"]["customCount"] == 1
        assert host_state["game"]["counts"]["dare"]["total"] == 61

        # 房主切换题库：重新洗牌、清空自定义题与记录，新分类立即生效
        host.send_json({"type": "game.start", "seq": 7, "payload": {"category": "crush"}})
        a, b = recv_state(host), recv_state(guest)
        assert a["game"]["pack"] == b["game"]["pack"] == "crush"
        assert a["category"] == "crush"
        assert a["game"]["customCount"] == a["game"]["historyCount"] == 0
        assert a["game"]["counts"]["truth"]["total"] == 60

        # 新增场景同样可独立建包、切换和抽题。
        for category, label, expected in (("icebreaker", "破冰新人类", 60), ("workplace", "职场同事类", 60), ("couple", "情侣类", 25), ("holiday", "节日聚会类", 25)):
            host.send_json({"type": "game.start", "seq": 10, "payload": {"category": category}})
            a, b = recv_state(host), recv_state(guest)
            assert a["game"]["pack"] == b["game"]["pack"] == category
            assert a["game"]["counts"]["truth"]["total"] == expected
            assert a["game"]["counts"]["dare"]["total"] == expected
            guest.send_json({"type": "game.action", "seq": 11, "payload": {"action": "draw", "kind": "dare"}})
            a, b = recv_state(host), recv_state(guest)
            assert a["game"]["current"] == b["game"]["current"]
            assert a["game"]["current"]["categoryName"] == label

        # 非房主不能切换；非法分类返回 INVALID_CATEGORY
        guest.send_json({"type": "game.start", "seq": 8, "payload": {"category": "friends"}})
        assert recv_error(guest)["code"] == "NOT_HOST"
        host.send_json({"type": "game.start", "seq": 9, "payload": {"category": "unknown"}})
        assert recv_error(host)["code"] == "INVALID_CATEGORY"


def test_bomb_optional_challenge_ws(client, monkeypatch):
    monkeypatch.setattr(bomb.random, "randint", lambda a,b: a)
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as guest:
        room_id, _, _ = start_two_player_game(host, guest)
        def send(ws, msg, payload):
            ws.send_json({"type":msg,"seq":11,"payload":payload})
        send(host,"game.action",{"action":"guess","number":1})
        assert recv_state(host)["game"]["challenge"] is None
        recv_state(guest)
        send(host,"game.start",{"low":1,"high":2,"truthDare":True})
        recv_state(host); recv_state(guest)
        send(host,"game.action",{"action":"guess","number":1})
        assert recv_state(host)["game"]["challenge"]["status"]=="pending"
        assert recv_state(guest)["game"]["challenge"]["status"]=="pending"
        send(guest,"game.action",{"action":"challenge.choose","kind":"dare"})
        assert recv_error(guest)["code"]=="NOT_LOSER"
        send(host,"game.action",{"action":"challenge.choose","kind":"skip"})
        assert recv_state(host)["game"]["challenge"]["status"]=="skipped"
        assert recv_state(guest)["game"]["challenge"]["status"]=="skipped"
        send(host,"game.start",{})
        assert recv_state(host)["game"]["truthDare"] is True
        recv_state(guest)


def test_doudizhu_room_limit_private_deal_and_leave(client):
    from contextlib import ExitStack
    with ExitStack() as stack:
        host, guest, third, extra = [stack.enter_context(client.websocket_connect("/ws")) for _ in range(4)]
        def send(ws, msg, payload):
            ws.send_json({"type":msg,"seq":22,"payload":payload})
        send(host,"room.create",{"nickname":"房主","gameType":"doudizhu"})
        state=recv_state(host)
        room_id=state["roomId"]
        send_join(guest, room_id,"二号")
        recv_state(host); recv_state(guest)
        send(guest,"player.ready",{"ready":True})
        recv_state(host); recv_state(guest)
        send(host,"game.start",{})
        assert recv_error(host)["code"]=="NEED_THREE_PLAYERS"
        send_join(third, room_id,"三号")
        for ws in (host,guest,third): recv_state(ws)
        send_join(extra, room_id,"四号")
        assert recv_error(extra)["code"]=="ROOM_FULL"
        send(third,"player.ready",{"ready":True})
        for ws in (host,guest,third): recv_state(ws)
        send(host,"game.start",{})
        states=[recv_state(ws) for ws in (host,guest,third)]
        assert len(set(sum([s["game"]["myHand"] for s in states],[])))==51
        assert all("hands" not in s["game"] and not s["game"]["bottom"] for s in states)
        actor=states[0]["game"]["currentPlayerId"]
        actor_ws=next(ws for ws,s in zip((host,guest,third),states) if s["you"]["playerId"]==actor)
        send(actor_ws,"game.action",{"action":"bid","bid":3})
        states=[recv_state(ws) for ws in (host,guest,third)]
        assert all(s["game"]["landlordId"]==actor for s in states)
        assert sorted(len(s["game"]["myHand"]) for s in states)==[17,17,20]
        # 同连接重复 token 恢复，保留原手牌。
        send_join(guest,room_id,"",states[1]["you"]["token"])
        new_states=[recv_state(ws) for ws in (host,guest,third)]
        assert new_states[1]["game"]["myHand"]==states[1]["game"]["myHand"]
        send(third,"room.leave",{})
        assert recv_state(host)["phase"]=="waiting"
        assert recv_state(guest)["game"] is None
        send_join(extra, room_id,"四号")
        assert len(recv_state(host)["players"])==3
        recv_state(guest); recv_state(extra)


def test_bomb_toggle_during_play_and_after_result(client, monkeypatch):
    monkeypatch.setattr(bomb.random, "randint", lambda a,b: a)
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as guest:
        start_two_player_game(host, guest)
        def action(ws, **payload):
            ws.send_json({"type":"game.action","seq":31,"payload":payload})
        action(guest, action="challenge.toggle", enabled=True)
        assert recv_error(guest)["code"] == "NOT_HOST"
        action(host, action="challenge.toggle", enabled="true")
        assert recv_error(host)["code"] == "INVALID_CONFIG"
        action(host, action="challenge.toggle", enabled=True)
        assert recv_state(host)["game"]["truthDare"]
        assert recv_state(guest)["game"]["truthDare"]
        action(host, action="challenge.toggle", enabled=False)
        assert not recv_state(host)["game"]["truthDare"]
        recv_state(guest)
        action(host, action="guess", number=1)
        assert recv_state(host)["game"]["challenge"] is None
        recv_state(guest)
        action(host, action="challenge.toggle", enabled=True)
        assert recv_state(host)["game"]["challenge"]["status"] == "pending"
        recv_state(guest)
        action(host, action="challenge.choose", kind="skip")
        assert recv_state(host)["game"]["challenge"]["status"] == "skipped"
        recv_state(guest)
        for flag in (False, True):
            action(host, action="challenge.toggle", enabled=flag)
            assert recv_state(host)["game"]["challenge"]["status"] == "skipped"
            recv_state(guest)
        action(host, action="challenge.choose", kind="truth")
        assert recv_error(host)["code"] == "CHALLENGE_UNAVAILABLE"


def test_doudizhu_three_way_scoring_linkage_reconnect_and_restart(client):
    from contextlib import ExitStack
    with ExitStack() as stack:
        host, guest, third = clients = [stack.enter_context(client.websocket_connect("/ws")) for _ in range(3)]
        def send(ws, msg, **payload):
            ws.send_json({"type":msg,"seq":32,"payload":payload})
        def states():
            return [recv_state(ws) for ws in clients]
        def action(ws, **payload):
            send(ws, "game.action", **payload)
            return states()
        send(host, "room.create", nickname="房主", gameType="doudizhu")
        room = recv_state(host)["roomId"]
        send_join(guest, room, "二号")
        recv_state(host); recv_state(guest)
        send_join(third, room, "三号")
        states()
        for ws in (guest, third):
            send(ws, "player.ready", ready=True)
            states()
        send(host, "game.start")
        ss = states()
        ids = [s["you"]["playerId"] for s in ss]
        assert all(s["game"]["scores"] == dict.fromkeys(ids, 0) for s in ss)
        send(guest, "game.action", action="challenge.toggle", enabled=True)
        assert recv_error(guest)["code"] == "NOT_HOST"
        ss = action(host, action="challenge.toggle", enabled=True)
        assert all(s["game"]["truthDare"] for s in ss)
        ss = action(guest, action="reveal")
        assert all(s["game"]["landlordId"] == ids[1] for s in ss)
        assert all(s["game"]["revealedHand"] == ss[1]["game"]["myHand"] for s in ss)
        assert all("hands" not in s["game"] for s in ss)
        for ws, factor in zip(clients, (4,2,1)):
            ss = action(ws, action="double", factor=factor)
        assert all(s["game"]["stage"] == "cards" for s in ss)
        for _ in range(60):
            if ss[0]["phase"] == "finished":
                break
            i = ids.index(ss[0]["game"]["currentPlayerId"])
            if i == 1:
                ss = action(clients[i], action="play", cards=[ss[i]["game"]["myHand"][0]])
            else:
                ss = action(clients[i], action="pass")
        assert all(s["phase"] == "finished" for s in ss)
        # 明牌 ×2，春天 ×2，地主 ×2，农民 ×4 和 ×1。
        expected = {ids[0]:-32, ids[1]:40, ids[2]:-8}
        assert all(s["game"]["scores"] == expected and s["game"]["spring"] == "spring" for s in ss)
        assert all({c["playerId"] for c in s["game"]["challenges"]} == {ids[0],ids[2]} for s in ss)
        send(guest, "game.action", action="challenge.choose", kind="truth")
        assert recv_error(guest)["code"] == "NOT_LOSER"
        ss = action(host, action="challenge.choose", kind="truth")
        ss = action(third, action="challenge.choose", kind="skip")
        assert all({c["status"] for c in s["game"]["challenges"]} == {"drawn","skipped"} for s in ss)
        send_join(guest, room, "", ss[1]["you"]["token"])
        ss = states()
        assert ss[1]["game"]["scores"] == expected
        send(host, "game.start")
        ss = states()
        assert all(s["game"]["scores"] == expected and s["game"]["round"] == 2 and s["game"]["truthDare"] for s in ss)
        assert all(s["game"]["stage"] == "bidding" and not s["game"]["challenges"] and not s["game"]["revealedHand"] for s in ss)
