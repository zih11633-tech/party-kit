"""倒计时、托管策略及服务端自动推进测试。"""
from contextlib import ExitStack
from itertools import combinations
import random

import pytest

from server.games import doudizhu as dd
from server.games.doudizhu_ai import candidate_plays, choose_action

PLAYERS = ["a", "b", "c"]


@pytest.fixture
def clock(monkeypatch):
    current = [1_000_000]
    monkeypatch.setattr(dd, "now_ms", lambda: current[0])
    return current


def act(game, player, action, **payload):
    return dd.apply_action(game, PLAYERS, player, action, payload)


def timeout(game, clock):
    clock[0] = game["deadlineAt"]
    return dd.expire_turn(game, PLAYERS)


def fresh(clock):
    g = dd.start_game(PLAYERS, "a")
    g["currentPlayerId"] = "a"
    return g


def cards_stage(clock):
    g = fresh(clock)
    act(g, "a", "bid", bid=3)
    for p in PLAYERS:
        act(g, p, "double", factor=1)
    return g


def test_bid_timeout_redeal_and_unique_turn(clock):
    g = fresh(clock)
    g["scores"]["a"] = 20
    assert g["deadlineAt"] == clock[0]+dd.BID_MS
    assert dd.expire_turn(g, PLAYERS, g["deadlineAt"]-1) is None
    ids = []
    for p in PLAYERS:
        ids.append(g["turnId"])
        assert timeout(g, clock) == "playing"
        assert g["lastAutoAction"]["action"] == "bid"
        assert g["lastAutoAction"]["playerIds"] == [p]
    assert g["stage"] == "bidding" and g["bids"] == []
    assert g["round"] == 1 and g["scores"]["a"] == 20
    assert len(set(ids + [g["turnId"]])) == 4
    assert g["deadlineAt"] == clock[0] + dd.BID_MS


def test_rob_and_doubling_timeout_keep_deadline(clock):
    g = fresh(clock)
    act(g, "a", "bid", bid=1)
    assert g["deadlineAt"] == clock[0]+dd.ROB_MS
    assert timeout(g, clock) == "playing"
    assert g["robs"][-1] == {"playerId":"b","rob":False}
    assert timeout(g, clock) == "playing"
    assert g["landlordId"] == "a" and g["multiplier"] == 1
    deadline, turn = g["deadlineAt"], g["turnId"]
    clock[0] += 2_000
    act(g, "b", "double", factor=4)
    assert (g["deadlineAt"],g["turnId"]) == (deadline,turn)
    assert timeout(g, clock) == "playing"
    assert g["doubles"] == {"a":1,"b":4,"c":1}
    assert g["lastAutoAction"] == {"playerIds":["a","c"],"action":"double","turnId":turn}
    assert g["stage"] == "cards" and g["deadlineAt"] == clock[0]+dd.PLAY_MS


def test_invalid_actions_do_not_extend_timer(clock):
    g = cards_stage(clock)
    old = g["deadlineAt"],g["turnId"]
    clock[0] += 5_000
    with pytest.raises(dd.GameError):
        act(g, "a", "pass")
    with pytest.raises(dd.GameError):
        act(g, "b", "play", cards=g["hands"]["b"][:1])
    dd.set_linkage(g, True)
    assert (g["deadlineAt"], g["turnId"]) == old


def test_auto_lead_follow_and_cancel(clock):
    g = cards_stage(clock)
    g["hands"] = {"a":[0,16], "b":[1,20], "c":[2,24]}
    assert timeout(g, clock) == "playing"
    assert g["autoPlayers"] == ["a"] and g["lastPlay"]["playerId"] == "a"
    assert len(g["hands"]["a"]) == 1
    # 托管玩家不能手动操作；其他玩家出牌阶段正常计时。
    assert g["deadlineAt"] == clock[0]+dd.PLAY_MS
    with pytest.raises(dd.GameError) as e:
        act(g, "a", "play", cards=g["hands"]["a"])
    assert e.value.code == "AUTO_ACTIVE"
    act(g, "b", "pass")
    act(g, "c", "pass")
    assert g["currentPlayerId"] == "a" and g["deadlineAt"] == clock[0]+dd.AUTO_MS
    prev = g["turnId"]
    act(g, "a", "auto.cancel")
    assert g["autoPlayers"] == [] and g["deadlineAt"] == clock[0]+dd.PLAY_MS
    assert g["turnId"] != prev
    assert act(g, "a", "play", cards=g["hands"]["a"]) == "finished"
    assert g["deadlineAt"] is None and g["turnId"] is None
    assert dd.expire_turn(g, PLAYERS) is None


def test_cancel_other_turn_does_not_reset_timer(clock):
    g = cards_stage(clock)
    timeout(g, clock)
    deadline, token = g["deadlineAt"],g["turnId"]
    act(g, "a", "auto.cancel")
    assert g["autoPlayers"] == []
    assert (g["deadlineAt"],g["turnId"]) == (deadline,token)
    with pytest.raises(dd.GameError):
        act(g, "a", "auto.cancel")


def test_ai_cannot_beat_and_teammate_pass_or_finish():
    last = {"shape":dd.classify([52,53]),"playerId":"a"}
    assert choose_action([0,1,2,3], last, "b", "a") == ("pass", {})
    last = {"shape":dd.classify([0]),"playerId":"b"}
    assert choose_action([4,8], last, "c", "a") == ("pass", {})
    assert choose_action([4], last, "c", "a") == ("play", {"cards":[4]})
    last = {"shape":dd.classify([0,1]),"playerId":"a"}
    action, payload = choose_action([4,5,8,9,12],last,"b","a")
    assert action == "play" and dd.beats(dd.classify(payload["cards"]),last["shape"])


def test_ai_candidate_shapes_match_bruteforce_small_hands():
    rng = random.Random(42)
    hands = [rng.sample(range(54), 11) for _ in range(12)]
    hands += [[0,1,2,3,4,5,6,8,9,12,13], [0,1,2,4,5,6,8,9,12,13,52,53]]
    for hand in hands:
        expected = set()
        for n in range(1,len(hand)+1):
            for subset in combinations(hand,n):
                shape = dd.classify(subset)
                if shape:
                    expected.add(shape)
        actual = {dd.classify(p) for p in candidate_plays(hand)} - {None}
        assert expected == actual


@pytest.mark.parametrize("seed", range(8))
def test_all_three_auto_players_complete_and_score_once(clock, seed):
    rng = random.Random(seed)
    # Fixed shuffling, not global random state across tests.
    g = cards_stage(clock)
    deck = rng.sample(range(54),54)
    g["hands"] = {"a":sorted(deck[:20]),"b":sorted(deck[20:37]),"c":sorted(deck[37:])}
    for _ in range(200):
        if g["stage"] == "finished":
            break
        p = g["currentPlayerId"]
        hand = set(g["hands"][p])
        phase = timeout(g, clock)
        assert phase in ("playing","finished")
        assert p in g["autoPlayers"]
        assert set(g["hands"][p]) <= hand
        assert sum(g["scores"].values()) == 0
    assert g["stage"] == "finished"
    scores = g["scores"].copy()
    assert dd.expire_turn(g, PLAYERS, clock[0]+100_000) is None
    assert g["scores"] == scores
    snap = dd.public_snapshot(g,"finished","b")
    assert "hands" not in snap and snap["myHand"] == g["hands"]["b"]
    new = dd.start_game(PLAYERS,"a",previous=g)
    assert new["autoPlayers"] == [] and new["scores"] == scores


def test_websocket_background_timer_stale_action_reconnect_and_cancel(client, clock):
    """不发送任何消息也会广播超时；真实 TestClient 生命周期后台任务。"""
    with ExitStack() as stack:
        clients = [stack.enter_context(client.websocket_connect("/ws")) for _ in range(3)]
        host = clients[0]
        def send(ws, msg, **payload):
            ws.send_json({"type":msg,"seq":19,"payload":payload})
        def recv(ws):
            msg = ws.receive_json()
            assert msg["type"] == "state", msg
            return msg["payload"]
        def states():
            return [recv(ws) for ws in clients]
        send(host,"room.create",nickname="房主",gameType="doudizhu")
        room = recv(host)["roomId"]
        for i in (1,2):
            send(clients[i],"room.join",roomId=room,nickname=str(i))
            for c in clients[:i+1]:
                recv(c)
        for c in clients[1:]:
            send(c,"player.ready",ready=True)
            states()
        send(host,"game.start")
        ss = states()
        ids = [s["you"]["playerId"] for s in ss]
        g = ss[0]["game"]
        assert all(s["game"]["deadlineAt"] == g["deadlineAt"] for s in ss)
        actor = ids.index(g["currentPlayerId"])
        old_turn = g["turnId"]
        clock[0] = g["deadlineAt"]
        ss = states()  # server timer, no request
        assert all(s["game"]["bids"][-1]["bid"] == 0 for s in ss)
        send(clients[actor],"game.action",action="bid",bid=3,turnId=old_turn)
        assert clients[actor].receive_json()["payload"]["code"] == "STALE_TURN"
        actor = ids.index(ss[0]["game"]["currentPlayerId"])
        send(clients[actor],"game.action",action="bid",bid=1,turnId=ss[0]["game"]["turnId"])
        ss = states()
        for _ in range(2):
            clock[0] = ss[0]["game"]["deadlineAt"]
            ss = states()
        assert all(s["game"]["stage"] == "doubling" for s in ss)
        clock[0] = ss[0]["game"]["deadlineAt"]
        ss = states()
        assert all(s["game"]["stage"] == "cards" and s["game"]["doubles"] == dict.fromkeys(ids,1) for s in ss)
        actor = ids.index(ss[0]["game"]["currentPlayerId"])
        before = ss[actor]
        # 断线后立即进入临时 AI 托管，重连自动恢复手动控制。
        clients[actor].close()
        offline = [recv(c) for i,c in enumerate(clients) if i != actor]
        assert all(s["game"]["deadlineAt"] < before["game"]["deadlineAt"] for s in offline)
        assert all(s["game"]["turnId"] != before["game"]["turnId"] and ids[actor] in s["game"]["offlineAutoIds"] for s in offline)
        clock[0] = offline[0]["game"]["deadlineAt"]
        online = [recv(c) for i,c in enumerate(clients) if i != actor]
        assert all(ids[actor] not in s["game"]["autoPlayers"] and s["game"]["lastAutoAction"]["action"] == "play" for s in online)
        clients[actor] = stack.enter_context(client.websocket_connect("/ws"))
        send(clients[actor],"room.join",roomId=room,token=before["you"]["token"])
        ss = states()
        assert all(ids[actor] not in s["game"]["offlineAutoIds"] and ids[actor] not in s["game"]["autoPlayers"] for s in ss)
        assert len(ss[actor]["game"]["myHand"]) < len(before["game"]["myHand"])
        assert all(s["game"]["deadlineAt"] == online[0]["game"]["deadlineAt"] for s in ss)



def test_late_manual_action_and_timeout_are_serialized(clock):
    import asyncio
    from server.room_manager import Room, RoomManager, Player, RoomError

    class Socket:
        def __init__(self):
            self.messages = []

        async def send_json(self, message):
            self.messages.append(message)

    async def run():
        manager = RoomManager()
        game = cards_stage(clock)
        game["hands"] = {"a":[0,16], "b":[4,20], "c":[8,24]}
        sockets = [Socket() for _ in PLAYERS]
        players = [Player(p,p,p,True,True,ws) for p,ws in zip(PLAYERS,sockets)]
        room = Room("123456","doudizhu","a",players,phase="playing",game=game)
        manager._rooms[room.room_id] = room
        for ws,p in zip(sockets,players):
            manager._bind(ws,room.room_id,p.player_id)
        old = game["turnId"]
        clock[0] = game["deadlineAt"]  # 同一锁内优先处理到期动作，不等待轮询
        with pytest.raises(RoomError) as e:
            await manager.game_action(sockets[0],"play",{"cards":[16],"turnId":old},seq=6)
        assert e.value.code == "STALE_TURN"
        assert len(game["hands"]["a"]) == 1 and game["playCounts"]["a"] == 1
        assert all(len(ws.messages) == 1 and ws.messages[0]["seq"] is None for ws in sockets)
        await manager.tick_timers()
        assert game["playCounts"]["a"] == 1
        assert all(len(ws.messages) == 1 for ws in sockets)

    asyncio.run(run())
