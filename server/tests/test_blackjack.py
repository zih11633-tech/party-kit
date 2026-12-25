from contextlib import ExitStack

import pytest

from server.games import blackjack as bj, doudizhu as dd


def card(rank, copy=0):
    return rank-1+copy*13


def rig(monkeypatch, sequence):
    def shuffle(deck):
        assert len(set(sequence)) == len(sequence)
        deck[:] = [c for c in deck if c not in sequence]+list(reversed(sequence))
    monkeypatch.setattr(bj.random,"shuffle",shuffle)


def act(g,p,action):
    players=[p for p in g["scores"] if p!=bj.AI_DEALER]
    return bj.apply_action(g,players,p,action,{})


def finish_ai(g):
    for _ in range(30):
        if g["phase"]=="finished":return
        bj.expire_turn(g,[],g["deadlineAt"])
    assert False,"庄家未结算"


@pytest.mark.parametrize("ranks,value", [([1,13],21),([1,1,9],21),([1,1,10],12),([13,11,2],22),([1,6],17)])
def test_points(ranks,value):
    assert bj.points([card(r,i) for i,r in enumerate(ranks)])==value


def test_natural_and_hidden_hole(monkeypatch):
    rig(monkeypatch,[card(1),card(10),card(13,1),card(13),card(7),card(12)])
    g=bj.start_game(["a","b"],"a",{"dealerMode":"ai","truthDare":True})
    assert g["stage"]=="players" and g["currentPlayerId"]=="b"
    s=bj.public_snapshot(g,"playing","a")
    assert s["dealerCards"][1] is None and s["dealerPoints"] is None and "shoe" not in s
    assert s["hands"]["a"][0]["natural"]
    assert s["availableActions"]==[]
    act(g,"b","stand")
    finish_ai(g)
    assert g["roundScores"]=={"a":3,"b":-2,bj.AI_DEALER:-1}
    assert set(g["challenges"])=={"b"}
    assert sum(g["scores"].values())==0
    assert g["deadlineAt"] is None


def test_dealer_natural_push_and_loss(monkeypatch):
    rig(monkeypatch,[card(1),card(10),card(1,1),card(13),card(9),card(12)])
    g=bj.start_game(["a","b"],"a",{"dealerMode":"ai"})
    assert g["stage"]=="dealer"
    finish_ai(g)
    assert g["roundScores"]=={"a":0,"b":-2,bj.AI_DEALER:2}


def test_split_double_surrender_and_limit(monkeypatch):
    # A两张8、B 10+6、庄家10+7；分牌补3/2；加倍补K。
    rig(monkeypatch,[card(8),card(10),card(10,1),card(8,1),card(6),card(7),card(3),card(2),card(13)])
    g=bj.start_game(["a","b"],"a",{"dealerMode":"ai","truthDare":True})
    act(g,"a","split")
    assert len(g["hands"]["a"])==2 and g["currentHandIndex"]==0
    with pytest.raises(bj.GameError):act(g,"a","split")
    with pytest.raises(bj.GameError):act(g,"a","surrender")
    act(g,"a","double")
    assert g["currentHandIndex"]==1
    act(g,"a","stand")
    act(g,"b","surrender")
    finish_ai(g)
    assert g["roundScores"]=={"a":2,"b":-1,bj.AI_DEALER:-1}
    assert g["hands"]["a"][0]["factor"]==2
    assert g["hands"]["a"][0]["result"]=="win"
    assert g["hands"]["a"][1]["result"]=="loss"
    assert set(g["challenges"])=={"b"}


def test_split_aces_no_natural_premium(monkeypatch):
    rig(monkeypatch,[card(1),card(10),card(1,1),card(7),card(13),card(9)])
    g=bj.start_game(["a"],"a")
    act(g,"a","split")
    assert g["stage"]=="dealer"
    assert all(not bj.natural(h) and h["status"]=="stood" for h in g["hands"]["a"])
    finish_ai(g)
    assert g["roundScores"]["a"]==4


def test_human_rotation_soft17_and_timeout(monkeypatch):
    rig(monkeypatch,[card(10),card(1),card(8),card(6)])
    g=bj.start_game(["a","b"],"a",{"dealerMode":"rotate"})
    assert g["dealerId"]=="a" and g["currentPlayerId"]=="b"
    assert bj.public_snapshot(g,"playing","b")["dealerCards"][1] is None
    assert bj.public_snapshot(g,"playing","a")["dealerPoints"]==17
    old=g["turnId"]
    assert bj.expire_turn(g,["a","b"],g["deadlineAt"]-1) is None
    assert bj.expire_turn(g,["a","b"],g["deadlineAt"])=="playing"
    assert g["lastAutoAction"]["turnId"]==old and g["stage"]=="dealer"
    with pytest.raises(bj.GameError):act(g,"a","hit")
    act(g,"a","stand")
    assert g["roundScores"]=={"b":2,"a":-2}
    scores=g["scores"].copy()
    g2=bj.start_game(["a","b"],"a",previous=g)
    assert g2["dealerId"]=="b" and g2["round"]==2 and g2["scores"]==scores
    with pytest.raises(bj.GameError):bj.start_game(["a"],"a",{"dealerMode":"rotate"})


def test_bust_and_dealer_draw(monkeypatch):
    rig(monkeypatch,[card(10),card(9),card(7),card(6),card(11),card(10,1)])
    g=bj.start_game(["a"],"a")
    act(g,"a","hit")
    assert g["hands"]["a"][0]["status"]=="bust"
    finish_ai(g)
    assert g["roundScores"]["a"]==-2
    assert len(g["dealerCards"])==2  # 所有闲家爆牌，无需再摸


def test_dealer_bust_and_challenge_toggle(monkeypatch):
    rig(monkeypatch,[card(10),card(10,1),card(8),card(6),card(12)])
    g=bj.start_game(["a"],"a")
    act(g,"a","stand")
    finish_ai(g)
    assert g["roundScores"]["a"]==2
    bj.set_linkage(g,True)
    assert not g["challenges"] # AI 庄家败方无挑战


def test_ws_solo_timer_restart_and_linkage(client,monkeypatch):
    tick=[1000]
    monkeypatch.setattr(bj,"now_ms",lambda:tick[0])
    rig(monkeypatch,[card(10),card(10,1),card(6),card(7)])
    with client.websocket_connect("/ws") as ws:
        def send(type,**payload):
            ws.send_json({"type":type,"seq":9,"payload":payload})
        def recv():
            m=ws.receive_json()
            assert m["type"]=="state",m
            return m["payload"]
        send("room.create",gameType="blackjack",nickname="测试")
        s=recv()
        me=s["you"]["playerId"]
        send("game.start",truthDare=True)
        s=recv()
        assert s["game"]["dealerCards"][1] is None
        send("game.action",action="hit",turnId="old")
        assert ws.receive_json()["payload"]["code"]=="STALE_TURN"
        tick[0]=s["game"]["deadlineAt"]
        s=recv()
        assert s["game"]["lastAutoAction"]["action"]=="stand"
        tick[0]=s["game"]["deadlineAt"]
        s=recv()
        assert s["phase"]=="finished" and s["game"]["scores"][me]==-2
        send("game.action",action="challenge.choose",kind="skip")
        assert recv()["game"]["challenges"][0]["status"]=="skipped"
        send("room.join",roomId=s["roomId"],token=s["you"]["token"])
        assert recv()["game"]["scores"][me]==-2
        send("game.start")
        s=recv()
        assert s["game"]["round"]==2 and s["game"]["scores"][me]==-2


def test_dd_solo_bot_fill_and_cleanup(client,monkeypatch):
    from server import room_manager
    monkeypatch.setattr(room_manager,"TIMER_POLL_SECONDS",0.005)
    tick=[1000]
    monkeypatch.setattr(dd,"now_ms",lambda:tick[0])
    with client.websocket_connect("/ws") as ws:
        def send(type,**payload):
            ws.send_json({"type":type,"seq":9,"payload":payload})
        def recv():
            m=ws.receive_json()
            assert m["type"]=="state",m
            return m["payload"]
        send("room.create",gameType="doudizhu",nickname="测试")
        s=recv(); room=s["roomId"]; me=s["you"]["playerId"]
        send("game.start",fillBots="true")
        assert ws.receive_json()["payload"]["code"]=="INVALID_CONFIG"
        send("game.start",fillBots=True,truthDare=True)
        s=recv()
        bots=[p["playerId"] for p in s["players"] if p.get("bot")]
        assert len(bots)==2 and set(s["game"]["botIds"])==set(bots)
        assert len(s["game"]["myHand"])==17 and "hands" not in s["game"]
        for _ in range(200):
            if s["phase"]=="finished":break
            g=s["game"]
            if g["stage"]=="doubling":
                assert all(g["doubles"][p]==1 for p in bots)
            tick[0]=g["deadlineAt"]
            s=recv()
        assert s["phase"]=="finished"
        assert sum(s["game"]["scores"].values())==0
        assert all(c["playerId"]==me for c in s["game"]["challenges"])
        old=s["game"]["scores"]
        send("game.start")
        s=recv()
        assert s["game"]["botIds"]==bots and s["game"]["scores"]==old
        send("room.leave")
        # 切换建房确保旧房间被删除，不保留机器人房主。
        send("room.create",gameType="blackjack",nickname="测试")
        recv()
        send("room.join",roomId=room,nickname="测试")
        assert ws.receive_json()["payload"]["code"]=="ROOM_NOT_FOUND"


def test_blackjack_multiplayer_rotating_ws(client,monkeypatch):
    rig(monkeypatch,[card(10),card(1),card(8),card(6)])
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as guest:
        def send(ws,type,**payload):
            ws.send_json({"type":type,"seq":11,"payload":payload})
        def states():
            msgs=[host.receive_json(),guest.receive_json()]
            assert all(m["type"]=="state" for m in msgs),msgs
            return [m["payload"] for m in msgs]
        send(host,"room.create",gameType="blackjack",nickname="一")
        s=host.receive_json()["payload"]
        send(guest,"room.join",roomId=s["roomId"],nickname="二")
        states()
        send(guest,"player.ready",ready=True)
        states()
        send(host,"game.start",dealerMode="rotate",truthDare=True)
        a,b=states()
        assert a["game"]["dealerId"]==a["you"]["playerId"]
        assert a["game"]["dealerPoints"]==17 and b["game"]["dealerCards"][1] is None
        send(guest,"game.action",action="stand",turnId=b["game"]["turnId"])
        a,b=states()
        assert a["game"]["availableActions"]==["stand"] and not b["game"]["availableActions"]
        send(host,"game.action",action="stand",turnId=a["game"]["turnId"])
        a,b=states()
        assert a["phase"]==b["phase"]=="finished"
        assert a["game"]["roundScores"]=={a["you"]["playerId"]:-2,b["you"]["playerId"]:2}
        assert a["game"]["challenges"][0]["playerId"]==a["you"]["playerId"]
        send(host,"game.start")
        a,b=states()
        assert a["game"]["dealerId"]==b["you"]["playerId"] and a["game"]["round"]==2


def test_dd_two_humans_one_bot_and_host_transfer(client):
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as guest:
        def send(ws, type, **payload):
            ws.send_json({"type": type, "seq": 13, "payload": payload})
        def recv(ws):
            m = ws.receive_json()
            assert m["type"] == "state", m
            return m["payload"]
        send(host, "room.create", gameType="doudizhu", nickname="房主")
        room = recv(host)["roomId"]
        send(guest, "room.join", roomId=room, nickname="好友")
        recv(host)
        other = recv(guest)["you"]["playerId"]
        send(guest, "player.ready", ready=True)
        recv(host)
        recv(guest)
        send(host, "game.start", fillBots=False)
        assert host.receive_json()["payload"]["code"] == "NEED_THREE_PLAYERS"
        send(host, "game.start", fillBots=True)
        a, b = recv(host), recv(guest)
        assert len(a["players"]) == 3
        bots = a["game"]["botIds"]
        assert len(bots) == 1 and bots == b["game"]["botIds"]
        assert b["game"]["myHand"] != a["game"]["myHand"]
        send(host, "room.leave")
        b = recv(guest)
        assert b["phase"] == "waiting" and b["hostId"] == other
        assert len(b["players"]) == 1 and not b["players"][0].get("bot")
