"""同房间切换、成员管理、独立积分与新增游戏辅助回归。"""
import asyncio
import copy
import random

import pytest

from server.games import blackjack, doudizhu as dd, doudizhu_ai, gomoku, xiangqi
from server.room_manager import RoomManager, RoomError
from server.tests.test_rooms import recv_state, recv_error, send_join

class Socket:
    def __init__(self):
        self.messages = []
    async def send_json(self, msg):
        self.messages.append(copy.deepcopy(msg))
    @property
    def state(self):
        return next(m["payload"] for m in reversed(self.messages) if m["type"] == "state")

async def setup(kind, count=2):
    rms = RoomManager()
    clients = [Socket() for _ in range(count)]
    await rms.create_room(clients[0], "甲", kind)
    rid = clients[0].state["roomId"]
    for i, c in enumerate(clients[1:]):
        await rms.join_room(c, rid, f"好友{i}")
        await rms.set_ready(c, True)
    return rms, clients, rms._rooms[rid]

def test_switch_preserves_identity_and_independent_scores_and_history():
    async def run():
        rms, (a,b), room = await setup("blackjack")
        aid,bid = room.player_ids()
        tokens = [c.state["you"]["token"] for c in (a,b)]
        await rms.configure_room(a, {"botCount":1})
        await rms.start_game(a, {"dealerMode":"ai","truthDare":True})
        game = room.game
        game["dealerCards"] = [9,24]
        game["hands"] = {p:[blackjack.make_hand([0,9] if p==aid else [3,4])] for p in room.player_ids()}
        blackjack.settle(game)
        room.phase = "finished"
        rms._record_card_settlement(room)
        old = {p:room.card_scores[p] for p in (aid,bid)}
        assert old[aid] > 0 and old[bid] < 0
        await rms.switch_game(a, {"gameType":"doudizhu"}, 5)
        assert a.messages[-1]["seq"] == 5
        assert room.player_ids() == [aid,bid] and room.phase=="waiting" and not room.game
        assert [c.state["you"]["token"] for c in (a,b)] == tokens
        assert a.state["scoresByGame"]["blackjack"] == old
        assert a.state["cardScores"] == {aid:0,bid:0}
        assert a.state["roomRounds"] == {"blackjack":1}
        assert len(a.state["roundHistory"]) == 1
        assert a.state["playerStats"]["blackjack"][aid] == {"played":1,"wins":1}
        assert a.state["playerStats"]["blackjack"][bid] == {"played":1,"wins":0}
        assert "hands" not in str(a.state["roundHistory"])
        await rms.set_ready(b, True)
        await rms.start_game(a, {"fillBots":True,"aiLevel":"inferno"})
        assert room.game["aiLevel"]=="inferno"
        with pytest.raises(RoomError,match="结束"):
            await rms.switch_game(a, {"gameType":"bomb"})
        await rms.switch_game(a, {"gameType":"blackjack","cancelCurrent":True})
        assert room.card_scores[aid]==old[aid] and room.card_scores[bid]==old[bid]
        assert room.completed_card_rounds==1 and len(room.round_history)==1
        assert a.state["cardConfig"]["truthDare"] is True
        assert not room.game and len(room.players)==2
        await rms.set_ready(b, True)
        with pytest.raises(RoomError) as err:
            await rms.start_game(a, {"gameEpoch":0})
        assert err.value.code=="STALE_GAME"
        await rms.start_game(a, {"gameEpoch":2})
        assert room.game["round"]==2 and room.game["dealerMode"]=="ai"
    asyncio.run(run())

def test_invalid_switch_does_not_change_room_and_host_permissions():
    async def run():
        rms, clients, room = await setup("bomb",4)
        a,b,*_ = clients
        before=copy.deepcopy(a.state)
        with pytest.raises(RoomError) as err:
            await rms.switch_game(b,{"gameType":"truth"})
        assert err.value.code=="NOT_HOST"
        with pytest.raises(RoomError) as err:
            await rms.switch_game(a,{"gameType":"doudizhu"})
        assert err.value.code=="ROOM_FULL" and a.state==before
        await rms.start_game(a,{"low":-10,"high":80})
        with pytest.raises(RoomError):
            await rms.manage_player(a,{"playerId":room.player_ids()[1]})
        await rms.switch_game(a,{"gameType":"truth","cancelCurrent":True})
        await rms.switch_game(a,{"gameType":"bomb"})
        assert a.state["gameConfig"]["low"]==-10 and a.state["gameConfig"]["high"]==80
        assert room.game_rounds=={} and not room.round_history
    asyncio.run(run())

def test_host_transfer_kick_event_and_old_token_invalid(client):
    with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
        a.send_json({"type":"room.create","payload":{"nickname":"甲","gameType":"bomb"}})
        sa=recv_state(a); rid=sa["roomId"]
        send_join(b,rid,"乙"); recv_state(a); sb=recv_state(b)
        aid,bid=sa["you"]["playerId"],sb["you"]["playerId"]
        a.send_json({"type":"room.transfer","seq":10,"payload":{"playerId":bid}})
        event=a.receive_json(); assert event["seq"]==10 and not event["payload"]["you"]["isHost"]
        assert recv_state(b)["you"]["isHost"]
        a.send_json({"type":"room.kick","payload":{"playerId":bid}})
        assert recv_error(a)["code"]=="NOT_HOST"
        b.send_json({"type":"room.kick","seq":11,"payload":{"playerId":aid}})
        event=b.receive_json(); assert event["seq"]==11 and len(event["payload"]["players"])==1
        removed=a.receive_json(); assert removed["type"]=="room.removed" and removed["payload"]["playerId"]==aid
        send_join(a,rid,token=sa["you"]["token"])
        assert recv_error(a)["code"]=="INVALID_TOKEN"
        b.send_json({"type":"room.switch","seq":12,"payload":{"gameType":"truth"}})
        msg=b.receive_json(); assert msg["seq"]==12 and msg["payload"]["roomId"]==rid

@pytest.mark.parametrize("module",[gomoku,xiangqi])
def test_chess_undo_draw_requires_two_players_and_restores_turn(module):
    game=module.start_game(["a","b"],"a")
    start=copy.deepcopy(game["board"])
    if module is gomoku:
        action,payload="place",{"row":7,"col":7}
    else:
        action,payload="move",xiangqi.encode(next(xiangqi.legal_moves(game["board"],game["currentSide"])))
    module.apply_action(game,["a","b"],"a",action,payload)
    assert game["moveCount"]==1 and game["board"]!=start
    turn=game["turnId"]
    module.apply_action(game,["a","b"],"a","chess.undo",{"turnId":turn})
    offer=game["agreement"]["id"]
    with pytest.raises(module.GameError):
        module.apply_action(game,["a","b"],"a","chess.reply",{"turnId":turn,"offerId":offer,"accept":True})
    module.apply_action(game,["a","b"],"b","chess.reply",{"turnId":turn,"offerId":offer,"accept":True})
    assert game["board"]==start and game["currentPlayerId"]=="a" and game["turnId"]!=turn
    assert game["moveCount"]==0 and game["agreement"] is None
    assert "_undo" not in module.public_snapshot(game,"playing","a")
    turn=game["turnId"]
    module.apply_action(game,["a","b"],"b","chess.draw",{"turnId":turn})
    offer=game["agreement"]["id"]
    assert module.apply_action(game,["a","b"],"a","chess.reply",{"turnId":turn,"offerId":offer,"accept":True})=="finished"
    assert game["winnerId"] is None and game["resultReason"]=="agreement"

def test_chess_board_move_invalidates_old_offer_and_bots_cannot_agree():
    g=gomoku.start_game(["a","b"],"a")
    gomoku.apply_action(g,["a","b"],"b","chess.draw",{"turnId":g["turnId"]})
    gomoku.apply_action(g,["a","b"],"a","place",{"row":1,"col":1})
    assert g["agreement"] is None
    g=gomoku.start_game(["a","b"],"a",bot_ids=["b"])
    with pytest.raises(gomoku.GameError):
        gomoku.apply_action(g,["a","b"],"a","chess.draw",{"turnId":g["turnId"]})

@pytest.mark.parametrize("level",["normal","hard","inferno"])
def test_dd_levels_return_legal_actions(level):
    rng=random.Random(37)
    for _ in range(12):
        hand=rng.sample(range(54),20)
        action,payload=doudizhu_ai.choose_action(hand,None,"a","a",level,{"a":20,"b":5,"c":2})
        assert action=="play" and set(payload["cards"])<=set(hand) and dd.classify(payload["cards"])
        old={"playerId":"b","shape":("single",9,1)}
        action,payload=doudizhu_ai.choose_action(hand,old,"a","a",level,{"a":20,"b":1,"c":2})
        assert action=="pass" or dd.beats(dd.classify(payload["cards"]),old["shape"])
    g=dd.start_game(["a","b","c"],"a",{"aiLevel":level})
    assert dd.public_snapshot(g,"playing","b")["aiLevel"]==level
    assert dd.start_game(["a","b","c"],"a",previous=g)["aiLevel"]==level

def test_hint_private_no_mutation_or_other_player_broadcast():
    async def run():
        rms, (a,b,c), room=await setup("doudizhu",3)
        await rms.start_game(a,{"aiLevel":"hard"})
        game=room.game; aid,bid,cid=room.player_ids()
        game.update(stage="cards",currentPlayerId=aid,landlordId=aid,lastPlay=None)
        game["hands"]={aid:[0,1,8],bid:[4,5],cid:[12,13]}
        dd.reset_timer(game)
        saved=copy.deepcopy(game)
        lengths=[len(x.messages) for x in (a,b,c)]
        with pytest.raises(RoomError):
            await rms.game_hint(b,{"turnId":game["turnId"]})
        await rms.game_hint(a,{"turnId":game["turnId"]},seq=32)
        m=a.messages[-1]
        assert m["type"]=="game.hint" and m["seq"]==32
        assert set(m["payload"]["cards"])<=set(saved["hands"][aid])
        assert game==saved and [len(x.messages) for x in (a,b,c)]==[lengths[0]+1,*lengths[1:]]
    asyncio.run(run())

def test_blackjack_ai_uses_soft_totals_and_legal_split_double():
    assert blackjack.ai_player_action(blackjack.make_hand([0,13]),9)=="split"
    assert blackjack.ai_player_action(blackjack.make_hand([4,5]),5)=="double"
    assert blackjack.ai_player_action(blackjack.make_hand([0,5]),9)=="hit"
    assert blackjack.ai_player_action(blackjack.make_hand([9,2]),5)=="stand"
