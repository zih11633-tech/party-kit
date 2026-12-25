"""房间积分账本独立于当前牌局；覆盖完整 WebSocket 结算及成员变动。"""
from contextlib import ExitStack

import pytest

from server import room_manager as rm
from server.games import blackjack as bj, doudizhu as dd
from test_blackjack import card, rig
from test_room_presence import create, receive, send, state, targeted_leave


def snapshots(clients):
    states = [state(ws) for ws in clients]
    assert all(s["cardScores"] == states[0]["cardScores"] for s in states)
    assert all(s["completedRounds"] == states[0]["completedRounds"] for s in states)
    return states


def prepare(clients, states):
    for ws, s in zip(clients, states):
        if not s["you"]["isHost"] and not next(p["ready"] for p in s["players"]
                                               if p["playerId"] == s["you"]["playerId"]):
            send(ws, "player.ready", ready=True)
            states = snapshots(clients)
    return states


def add_player(clients, room_id, guest, name="好友"):
    send(guest, "room.join", roomId=room_id, nickname=name)
    clients.append(guest)
    return snapshots(clients)


def start(clients, states, config):
    host_index = next(i for i, s in enumerate(states) if s["you"]["isHost"])
    send(clients[host_index], "game.start", **config)
    return snapshots(clients)


def action(clients, states, index, kind, **payload):
    send(clients[index], "game.action", action=kind, turnId=states[index]["game"]["turnId"], **payload)
    return snapshots(clients)


def actor(states):
    player_id = states[0]["game"]["currentPlayerId"]
    return next(i for i, s in enumerate(states) if s["you"]["playerId"] == player_id)


def finish_round(game, clients, states, tick, automatic_final=False):
    """真实游戏动作直至结算；自动结算用服务端定时器推进最后一步。"""
    if game == "doudizhu":
        if states[0]["game"]["stage"] == "bidding":
            states = action(clients, states, actor(states), "bid", bid=3)
        for i in range(len(clients)):
            states = action(clients, states, i, "double", factor=1)
        for _ in range(65):
            if states[0]["phase"] == "finished":
                break
            i = actor(states)
            g = states[i]["game"]
            if g["lastPlay"] is None:
                if automatic_final and len(g["myHand"]) == 1:
                    tick[0] = g["deadlineAt"]
                    states = snapshots(clients)
                else:
                    states = action(clients, states, i, "play", cards=[g["myHand"][0]])
            else:
                states = action(clients, states, i, "pass")
    else:
        for _ in range(20):
            if states[0]["phase"] == "finished":
                break
            i = actor(states)
            g = states[i]["game"]
            if automatic_final and g["stage"] == "dealer":
                tick[0] = g["deadlineAt"]
                states = snapshots(clients)
            else:
                states = action(clients, states, i, "stand" if "stand" in g["availableActions"] else "hit")
    assert states[0]["phase"] == "finished"
    return states


@pytest.mark.parametrize("game", ["doudizhu", "blackjack"])
@pytest.mark.parametrize("leave_stage", ["playing", "finished"])
def test_preserve_scores_after_roster_change(client, monkeypatch, game, leave_stage):
    tick = [1000]
    monkeypatch.setattr(rm, "TIMER_POLL_SECONDS", 0.005)
    if game == "blackjack":
        # 2 位闲家 18、19 点，真人庄家 17 点：保留者同时覆盖正负积分。
        monkeypatch.setattr(bj, "now_ms", lambda: tick[0])
        rig(monkeypatch, [card(10), card(10, 1), card(10, 2), card(8), card(9), card(7)])
        config = {"dealerMode": "rotate"}
    else:
        monkeypatch.setattr(dd, "now_ms", lambda: tick[0])
        monkeypatch.setattr(dd.random, "choice", lambda ids: ids[0])
        config = {}

    with ExitStack() as stack:
        clients = [stack.enter_context(client.websocket_connect("/ws"))]
        host_state = create(clients[0], game)
        room_id = host_state["roomId"]
        assert host_state["cardScores"] == {host_state["you"]["playerId"]: 0}
        assert host_state["completedRounds"] == 0
        for name in ("好友", "第三位"):
            states = add_player(clients, room_id, stack.enter_context(client.websocket_connect("/ws")), name)
        states = prepare(clients, states)
        states = start(clients, states, config)
        assert states[0]["game"]["round"] == 1
        states = finish_round(game, clients, states, tick, automatic_final=leave_stage == "finished")
        prior = states[0]["cardScores"].copy()
        assert states[0]["completedRounds"] == 1
        assert all(v != 0 for v in prior.values())
        assert all(states[0]["game"]["scores"][p] == score for p, score in prior.items())

        # 结算状态重发不能重复记分。
        seat = states[0]["you"]
        send(clients[0], "room.join", roomId=room_id, token=seat["token"])
        states = snapshots(clients)
        assert states[0]["cardScores"] == prior

        if leave_stage == "playing":
            states = start(clients, states, config)
            assert states[0]["game"]["round"] == 2
            i = actor(states)
            states = action(clients, states, i, "bid", bid=3) if game == "doudizhu" else action(clients, states, i, "stand")
            assert states[0]["phase"] == "playing"
            # 第三人退出，未结算的游戏动作不得改变累计历史。
            leaving_index = 2
        else:
            # 已结算后房主退出，则移交房主且保留其他两人结算结果。
            leaving_index = 0
        leaving = clients.pop(leaving_index)
        former = states[leaving_index]["you"]
        targeted_leave(leaving, room_id, former["token"])
        states = snapshots(clients)
        expected = {p: score for p, score in prior.items() if p != former["playerId"]}
        assert states[0]["phase"] == "waiting" and states[0]["game"] is None
        assert states[0]["cardScores"] == expected
        assert states[0]["completedRounds"] == 1
        assert states[0]["you"]["isHost"]
        assert states[0]["players"][0]["ready"] and not states[0]["players"][1]["ready"]

        # 原 token 已作废，新入场的相同昵称玩家分数为 0，不能继承原座位积分。
        send(leaving, "room.join", roomId=room_id, token=former["token"])
        assert receive(leaving, "error")["payload"]["code"] == "INVALID_TOKEN"
        states = add_player(clients, room_id, leaving, "第三位" if leaving_index == 2 else "房主")
        new_id = states[-1]["you"]["playerId"]
        assert new_id != former["playerId"]
        expected[new_id] = 0
        assert states[0]["cardScores"] == expected
        # 用仍在房间中的玩家凭证重连保持原累计分，人数与积分一致。
        send(clients[1], "room.join", roomId=room_id, token=states[1]["you"]["token"])
        states = snapshots(clients)
        assert states[0]["cardScores"] == expected
        states = prepare(clients, states)
        states = start(clients, states, config)
        assert states[0]["game"]["round"] == 2  # 取消的一局不算已完成
        assert states[0]["completedRounds"] == 1
        assert former["playerId"] not in states[0]["game"]["scores"]
        assert {p: states[0]["game"]["scores"][p] for p in expected} == expected
        states = finish_round(game, clients, states, tick)
        assert states[0]["completedRounds"] == 2
        result = states[0]["game"]["roundScores"]
        assert states[0]["cardScores"] == {p: expected[p] + result[p] for p in expected}


def test_blackjack_offline_reclaim_keeps_human_and_ai_scores(client, monkeypatch):
    monkeypatch.setattr(rm, "TIMER_POLL_SECONDS", 0.005)
    tick = [1000]
    monkeypatch.setattr(bj, "now_ms", lambda: tick[0])
    # 房主18、客人19、AI庄家17，房主+2、客人+2、AI-4。
    rig(monkeypatch, [card(10), card(10, 1), card(10, 2), card(8), card(9), card(7)])
    with client.websocket_connect("/ws") as host:
        created = create(host, "blackjack")
        me = created["you"]["playerId"]
        with client.websocket_connect("/ws") as guest:
            clients = [host]
            states = add_player(clients, created["roomId"], guest)
            states = prepare(clients, states)
            states = start(clients, states, {"dealerMode": "ai"})
            while states[0]["phase"] == "playing":
                tick[0] = states[0]["game"]["deadlineAt"]
                states = snapshots(clients)
            assert states[0]["cardScores"][me] == 2
            before = states[0]["game"]["scores"].copy()
            assert before[bj.AI_DEALER] == -4
            states = start(clients, states, {"dealerMode": "ai"})
            assert states[0]["completedRounds"] == 1
        disconnected = state(host)
        assert disconnected["phase"] == "playing" and disconnected["completedRounds"] == 1
        assert len(disconnected["cardScores"]) == 2
        monkeypatch.setattr(rm, "OFFLINE_GRACE_SECONDS", 0)
        reset = state(host)
        assert reset["phase"] == "waiting"
        assert reset["cardScores"] == {me: before[me]}
        assert reset["completedRounds"] == 1
        send(host, "game.start", dealerMode="ai")
        current = state(host)
        assert current["game"]["scores"] == {me: before[me], bj.AI_DEALER: before[bj.AI_DEALER]}
        assert current["game"]["round"] == 2


def test_dd_replacing_bots_preserves_surviving_human_score(client, monkeypatch):
    monkeypatch.setattr(rm, "TIMER_POLL_SECONDS", 0.005)
    tick = [1000]
    monkeypatch.setattr(dd, "now_ms", lambda: tick[0])
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as guest:
        created = create(host, "doudizhu")
        me = created["you"]["playerId"]
        clients = [host]
        states = add_player(clients, created["roomId"], guest)
        states = prepare(clients, states)
        states = start(clients, states, {"fillBots": True})
        old_bot = states[0]["game"]["botIds"][0]
        for _ in range(200):
            if states[0]["phase"] == "finished":
                break
            tick[0] = states[0]["game"]["deadlineAt"]
            states = snapshots(clients)
        assert states[0]["phase"] == "finished"
        saved = states[0]["cardScores"][me]
        assert saved != 0
        targeted_leave(guest, created["roomId"], states[1]["you"]["token"])
        after = state(host)
        assert after["cardScores"] == {me: saved}
        send(host, "game.start", fillBots=True)
        new = state(host)
        assert new["game"]["scores"][me] == saved
        assert old_bot not in new["game"]["scores"]
        assert all(new["game"]["scores"][bot] == 0 for bot in new["game"]["botIds"])
        assert new["game"]["round"] == 2
