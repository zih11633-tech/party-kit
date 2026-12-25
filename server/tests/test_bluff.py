"""虚实牌局：私密发牌、质疑、三种模式、托管、积分与联动。"""
import random
from collections import Counter

import pytest

from server import main
from server.games import bluff, truth
from server.tests.test_rooms import recv_state, recv_error, send_join


def new_game(mode="reputation", **config):
    return bluff.start_game(["a", "b"], "a", {"mode": mode, **config})


def act(g, actor, name, **payload):
    return bluff.apply_action(g, g["order"], actor, name, payload)


def advance(g):
    return bluff.expire_turn(g, g["order"], g["deadlineAt"])


def setup_play(g, truthful):
    g["currentPlayerId"] = "a"
    g["hands"]["a"] = [{"id": 0, "pattern": g["target"] if truthful else next(p for p in bluff.PATTERNS if p != g["target"])},
                       {"id": 1, "pattern": "wild"}]
    assert act(g, "a", "play", cards=[0]) == "playing"
    assert g["currentPlayerId"] == "b"


def test_six_player_deal_and_private_snapshot():
    ids = list("abcdef")
    g = bluff.start_game(ids, "a")
    all_cards = [c for hand in g["hands"].values() for c in hand]
    assert len(all_cards) == 36 and len({c["id"] for c in all_cards}) == 36
    faces = Counter((c["pattern"], c.get("suit"), c.get("joker")) for c in all_cards)
    assert len(faces) == 18 and set(faces.values()) == {2}
    assert {rank for rank, _, _ in faces} == {"A", "J", "Q", "K", "wild"}
    for viewer in ids:
        view = bluff.public_snapshot(g, "playing", viewer, viewer == "a")
        assert view["myHand"] == g["hands"][viewer]
        assert "hands" not in view and "history" not in view
    actor = g["currentPlayerId"]
    act(g, actor, "play", cards=[g["hands"][actor][0]["id"]])
    view = bluff.public_snapshot(g, "playing", "a", True)
    assert set(view["lastPlay"]) == {"playerId", "count"}
    assert view["lastResult"] is None


@pytest.mark.parametrize("truthful,loser,winner", [(True, "b", "a"), (False, "a", "b")])
def test_challenge_result(truthful, loser, winner):
    g = new_game()
    setup_play(g, truthful)
    phase = act(g, "b", "challenge")
    assert phase == "playing" and g["stage"] == "between"
    assert g["lastResult"]["truthful"] == truthful
    assert g["lastResult"]["winnerId"] == winner
    assert g["lastResult"]["loserIds"] == [loser]
    assert g["reputation"][loser] == 2
    assert g["roundScores"] == {winner: 1, loser: -1}
    assert g["scores"] == {"a": 0, "b": 0}  # until final result
    assert advance(g) == "playing"
    assert g["handNumber"] == 2 and g["lastResult"] is None


def test_last_card_requires_challenge_or_accept():
    g = new_game()
    g["currentPlayerId"] = "a"
    g["hands"]["a"] = [{"id": 1, "pattern": "wild"}]
    act(g, "a", "play", cards=[1])
    assert bluff.public_snapshot(g, "playing", "b")["finalChoice"]
    with pytest.raises(bluff.GameError, match="最后"):
        act(g, "b", "play", cards=[g["hands"]["b"][0]["id"]])
    act(g, "b", "accept")
    assert g["lastResult"]["kind"] == "empty"
    assert g["lastResult"]["winnerId"] == "a"
    assert "revealed" not in g["lastResult"]


def test_validation_leaves_hands_unchanged():
    g = new_game()
    g["currentPlayerId"] = "a"
    saved = list(g["hands"]["a"])
    for cards in ([], [True], [10000], [saved[0]["id"]] * 2, [c["id"] for c in saved]):
        with pytest.raises(bluff.GameError):
            act(g, "a", "play", cards=cards)
        assert g["hands"]["a"] == saved
    with pytest.raises(bluff.GameError):
        act(g, "b", "play", cards=[g["hands"]["b"][0]["id"]])
    with pytest.raises(bluff.GameError):
        act(g, "a", "challenge")
    with pytest.raises(bluff.GameError):
        act(g, "a", "accept")


def test_optional_linkage_toggle_draw_skip_once_and_cumulative_scores():
    g = new_game()
    g["reputation"]["a"] = 1
    setup_play(g, False)
    assert act(g, "b", "challenge") == "finished"
    assert g["winnerIds"] == ["b"] and not g["challenges"]
    assert g["scores"] == {"a": -1, "b": 1}
    bluff.set_linkage(g, True)
    assert g["challenges"]["a"]["status"] == "pending"
    with pytest.raises(truth.GameError):
        bluff.choose_challenge(g, "b", {"kind": "truth"})
    bluff.set_linkage(g, False)
    with pytest.raises(truth.GameError):
        bluff.choose_challenge(g, "a", {"kind": "truth"})
    bluff.set_linkage(g, True)
    bluff.choose_challenge(g, "a", {"kind": "dare"})
    assert g["challenges"]["a"]["text"]
    with pytest.raises(truth.GameError):
        bluff.choose_challenge(g, "a", {"kind": "skip"})
    nextg = bluff.start_game(["a", "b"], "a", previous=g)
    assert nextg["round"] == 2 and nextg["scores"] == g["scores"]
    assert nextg["truthDare"] and not nextg["challenges"]


def test_heartbeat_penalty_is_bounded(monkeypatch):
    g = new_game("heartbeat", truthDare=True)
    monkeypatch.setattr(bluff.random, "random", lambda: 0.0)
    setup_play(g, False)
    act(g, "b", "challenge")
    assert g["reputation"]["a"] == 3
    assert g["lastResult"]["penalties"] == {"a": 2}
    assert g["losses"]["a"] == 1


def test_points_five_hands_no_elimination_and_skip():
    g = new_game("points", truthDare=True)
    for i in range(5):
        setup_play(g, False)
        act(g, "b", "challenge")
        if i < 4:
            assert g["stage"] == "between"
            advance(g)
    assert g["phase"] == "finished" and g["winnerIds"] == ["b"]
    assert not g["outIds"] and g["scores"] == {"a": -5, "b": 5}
    bluff.choose_challenge(g, "a", {"kind": "skip"})
    assert g["challenges"]["a"]["status"] == "skipped"


@pytest.mark.parametrize("mode", bluff.MODES)
def test_ai_can_complete_match_with_only_public_views(mode, monkeypatch):
    monkeypatch.setattr(bluff, "random", random.Random(20261225))
    g = bluff.start_game(list("abcdef"), "a", {"mode": mode, "aiLevel": "inferno"}, bot_ids=list("bcdef"))
    original = bluff._ai_choice
    def checked(view, actor, level):
        assert "hands" not in view and "cards" not in (view["lastPlay"] or {})
        assert view["myHand"] == g["hands"][actor]
        return original(view, actor, level)
    monkeypatch.setattr(bluff, "_ai_choice", checked)
    for _ in range(400):
        if g["phase"] == "finished":
            break
        advance(g)
    assert g["phase"] == "finished"
    assert sum(g["scores"].values()) == 0
    assert all(p not in g["botIds"] for p in g["challenges"])


def test_timeout_auto_and_cancel():
    g = new_game()
    actor = g["currentPlayerId"]
    old = g["turnId"]
    assert bluff.expire_turn(g, g["order"], g["deadlineAt"] - 1) is None
    advance(g)
    assert actor in g["autoPlayers"] and g["turnId"] != old
    with pytest.raises(bluff.GameError, match="托管"):
        act(g, actor, "play", cards=[1])
    act(g, actor, "auto.cancel")
    assert actor not in g["autoPlayers"]


def test_websocket_room_linkage_permission_stale_turn_and_reconnect(client):
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as guest:
        host.send_json({"type":"room.create","payload":{"nickname":"房主","gameType":"bluff"}})
        waiting = recv_state(host)
        assert waiting["maxPlayers"] == 6
        send_join(guest, waiting["roomId"])
        recv_state(host)
        gs = recv_state(guest)
        guest.send_json({"type":"player.ready","payload":{"ready":True}})
        recv_state(host); recv_state(guest)
        host.send_json({"type":"game.start","payload":{"mode":"points","truthDare":False}})
        hs, gs = recv_state(host), recv_state(guest)
        assert hs["game"]["myHand"] != gs["game"]["myHand"]
        guest.send_json({"type":"game.action","payload":{"action":"challenge.toggle","enabled":True}})
        assert recv_error(guest)["code"] == "NOT_HOST"
        host.send_json({"type":"game.action","payload":{"action":"challenge.toggle","enabled":True}})
        assert recv_state(host)["game"]["truthDare"]
        assert recv_state(guest)["game"]["truthDare"]
        host.send_json({"type":"game.action","payload":{"action":"play","turnId":"expired","cards":[0]}})
        assert recv_error(host)["code"] == "STALE_TURN"
        # Repeat token join on same live connection preserves private hand and seat.
        send_join(guest, gs["roomId"], token=gs["you"]["token"])
        recv_state(host)
        restored = recv_state(guest)
        assert restored["game"]["myHand"] == gs["game"]["myHand"]
        assert restored["you"]["playerId"] == gs["you"]["playerId"]


def test_solo_ai_seats_and_leave_cleanup(client):
    with client.websocket_connect("/ws") as host:
        host.send_json({"type":"room.create","payload":{"nickname":"房主","gameType":"bluff"}})
        s=recv_state(host)
        host.send_json({"type":"game.start","payload":{"fillBots":True,"tableSize":4,"mode":"heartbeat"}})
        s=recv_state(host)
        assert len(s["players"]) == 4 and len(s["game"]["botIds"]) == 3
        host.send_json({"type":"room.leave","payload":{"roomId":s["roomId"],"token":s["you"]["token"]}})
        while True:
            msg=host.receive_json()
            if msg["type"] == "room.leave.ack":
                break
        assert s["roomId"] not in main.rooms._rooms


def test_ai_loser_does_not_receive_linkage():
    g=bluff.start_game(["a","b"],"a",{"truthDare":True},bot_ids=["a"])
    g["reputation"]["a"]=1
    g["currentPlayerId"]="a"
    g["hands"]["a"]=[{"id":0,"pattern":next(p for p in bluff.PATTERNS if p!=g["target"])}]
    bluff._act(g,"a","play",{"cards":[0]})
    act(g,"b","challenge")
    assert g["phase"]=="finished" and g["challenges"]=={}


def test_room_settlement_survives_next_round_cancel_and_token_reconnect():
    import asyncio
    import copy
    from server.room_manager import RoomManager

    class Socket:
        async def send_json(self, message):
            self.state = copy.deepcopy(message["payload"])

    async def scenario():
        rooms = RoomManager()
        host, guest, friend = Socket(), Socket(), Socket()
        await rooms.create_room(host, "房主", "bluff")
        rid = host.state["roomId"]
        await rooms.join_room(guest, rid, "客人")
        await rooms.join_room(friend, rid, "朋友")
        await rooms.set_ready(guest, True)
        await rooms.set_ready(friend, True)
        await rooms.start_game(host, {"mode": "points"})
        room = rooms._rooms[rid]
        g = room.game
        hid, gid, fid = room.player_ids()
        token = guest.state["you"]["token"]
        await rooms.disconnect(guest)
        assert not next(p for p in host.state["players"] if p["playerId"] == gid)["online"]
        new_socket = Socket()
        await rooms.join_room(new_socket, rid, None, token)
        assert new_socket.state["you"]["playerId"] == gid
        assert new_socket.state["game"]["myHand"] == g["hands"][gid]

        # Arrange the final hand; perform actual validated WS manager actions.
        g["handNumber"] = bluff.POINT_HANDS
        g["currentPlayerId"] = hid
        g["hands"][hid] = [{"id": 0, "pattern": next(p for p in bluff.PATTERNS if p != g["target"])}]
        await rooms.game_action(host, "play", {"cards": [0], "turnId": g["turnId"]})
        await rooms.game_action(new_socket, "challenge", {"turnId": g["turnId"]})
        assert room.phase == "finished"
        assert room.card_scores == {hid: -1, gid: 1, fid: 0}
        assert room.completed_card_rounds == 1

        await rooms.start_game(host, {})
        assert room.game["round"] == 2 and room.game["scores"][gid] == 1
        await rooms.leave_room(friend)
        assert room.phase == "waiting" and room.game == {}
        assert room.card_scores == {hid: -1, gid: 1}
        assert host.state["cardScores"] == {hid: -1, gid: 1}
        assert host.state["completedRounds"] == 1

    asyncio.run(scenario())


@pytest.mark.parametrize("joker", ["small", "big"])
def test_poker_jokers_wild_and_reveal_only_challenged_cards(joker):
    g = new_game()
    g["currentPlayerId"] = "a"
    g["hands"]["a"] = [
        {"id": 0, "pattern": g["target"], "suit": "hearts"},
        {"id": 1, "pattern": "wild", "joker": joker},
        {"id": 2, "pattern": "K", "suit": "clubs"},
    ]
    act(g, "a", "play", cards=[0, 1])
    hidden = bluff.public_snapshot(g, "playing", "b")
    assert hidden["lastPlay"] == {"playerId": "a", "count": 2}
    assert not hidden["lastResult"]
    act(g, "b", "challenge")
    result = bluff.public_snapshot(g, "playing", "b")["lastResult"]
    assert result["truthful"]
    assert result["revealedCards"] == [
        {"pattern": g["target"], "suit": "hearts"},
        {"pattern": "wild", "joker": joker},
    ]
