"""五子棋、中国象棋规则和联机生命周期。"""
import pytest

from server import room_manager as rm
from server.games import board_common as common, gomoku as g, xiangqi as x
from test_room_presence import create, join, receive, send, state, targeted_leave


def gomoku():
    return g.start_game(["a","b"],"a")


@pytest.mark.parametrize("dr,dc",g.DIRECTIONS)
def test_gomoku_five_all_directions(dr,dc):
    game=gomoku()
    for i in range(4):
        game["board"][7+i*dr][7+i*dc]="black"
    assert g.apply_action(game,["a","b"],"a","place",{"row":7+4*dr,"col":7+4*dc})=="finished"
    assert game["winnerId"]=="a" and len(game["winningLine"])==5


def test_gomoku_overline_occupied_turn_and_resign():
    game=gomoku()
    for c in [2,3,4,6,7]:
        game["board"][5][c]="black"
    for pos in ({"row":True,"col":5},{"row":-1,"col":5},{"row":5,"col":15}):
        with pytest.raises(g.GameError,match="超出"):
            g.apply_action(game,["a","b"],"a","place",pos)
    with pytest.raises(g.GameError,match="已有"):
        g.apply_action(game,["a","b"],"a","place",{"row":5,"col":3})
    with pytest.raises(g.GameError,match="轮到"):
        g.apply_action(game,["a","b"],"b","place",{"row":5,"col":5})
    assert g.apply_action(game,["a","b"],"a","place",{"row":5,"col":5})=="finished"
    assert len(game["winningLine"])==6
    with pytest.raises(g.GameError):
        g.apply_action(game,["a","b"],"b","resign",{})
    rematch=g.start_game(["a","b"],"a",previous=game)
    assert rematch["sides"]["black"]=="b" and rematch["round"]==2
    assert all(p is None for row in rematch["board"] for p in row)
    assert g.apply_action(rematch,["a","b"],"a","resign",{})=="finished"
    assert rematch["winnerId"]=="b" and rematch["resultReason"]=="resign"


def test_gomoku_full_board_and_ai_win_or_block():
    game=gomoku()
    game["board"]=[["black" if (r+c//2)%2==0 else "white" for c in range(15)] for r in range(15)]
    color=game["board"][14][14]
    game["board"][14][14]=None
    game["currentSide"]=color
    game["currentPlayerId"]=game["sides"][color]
    game["moveCount"]=224
    assert g.apply_action(game,["a","b"],game["currentPlayerId"],"place",{"row":14,"col":14})=="finished"
    assert game["winnerId"] is None and game["resultReason"]=="board_full"
    game=gomoku()
    for c in range(4,8):
        game["board"][4][c]="white"
    assert g.choose_move(game) in ((4,3),(4,8))
    for c in range(4,8):
        game["board"][9][c]="black"
    assert g.choose_move(game) in ((9,3),(9,8))


def board(*pieces):
    b=[[None]*9 for _ in range(10)]
    for r,c,p in pieces:
        b[r][c]=p
    return b


def test_xiangqi_initial_layout_and_legal_moves():
    b=x.initial_board()
    assert sum(p is not None for row in b for p in row)==32
    assert b[0][4]=="bK" and b[9][4]=="rK"
    assert len(list(x.legal_moves(b,"red")))==len(list(x.legal_moves(b,"black")))==44
    assert not x.in_check(b,"red") and not x.in_check(b,"black")
    assert x.legal_move(b,"red",6,0,5,0)
    assert not x.legal_move(b,"red",6,0,6,1)
    assert not x.legal_move(b,"black",6,0,5,0)


def test_xiangqi_horse_leg_and_elephant_eye_river():
    b=board((7,4,"rN"),(6,4,"rP"))
    assert not x.pseudo_legal(b,7,4,5,3)
    assert x.pseudo_legal(b,7,4,6,2)
    b[6][4]=None
    assert x.pseudo_legal(b,7,4,5,3)
    b=board((7,4,"rB"),(6,3,"rP"))
    assert not x.pseudo_legal(b,7,4,5,2)
    assert x.pseudo_legal(b,7,4,5,6)
    b=board((5,4,"rB"),(4,2,"bB"))
    assert not x.pseudo_legal(b,5,4,3,2)
    assert not x.pseudo_legal(b,4,2,6,4)


def test_xiangqi_rook_cannon_and_palace():
    b=board((5,1,"rR"),(5,3,"rP"),(5,5,"bP"))
    assert x.pseudo_legal(b,5,1,5,2)
    assert not x.pseudo_legal(b,5,1,5,5)
    b[5][1]="rC"
    assert x.pseudo_legal(b,5,1,5,5)
    assert not x.pseudo_legal(b,5,1,5,4)
    b[5][3]=None
    assert not x.pseudo_legal(b,5,1,5,5)
    assert x.pseudo_legal(b,5,1,5,4)
    b=board((9,4,"rK"),(8,3,"rA"))
    assert x.pseudo_legal(b,9,4,8,4)
    assert not x.pseudo_legal(b,9,4,8,5)
    assert x.pseudo_legal(b,8,3,7,4)
    assert not x.pseudo_legal(b,8,3,7,2)


def test_xiangqi_soldier_crossing_and_no_retreat():
    b=board((6,2,"rP"),(3,6,"bP"),(4,4,"rP"),(5,4,"bP"))
    assert x.pseudo_legal(b,6,2,5,2)
    assert not x.pseudo_legal(b,6,2,6,3)
    assert x.pseudo_legal(b,3,6,4,6)
    assert not x.pseudo_legal(b,3,6,3,5)
    assert x.pseudo_legal(b,4,4,4,3)
    assert not x.pseudo_legal(b,4,4,5,4)
    assert x.pseudo_legal(b,5,4,5,5)
    assert not x.pseudo_legal(b,5,4,4,4)


def test_xiangqi_check_and_flying_general():
    b=board((0,4,"bK"),(9,4,"rK"),(5,4,"rR"))
    assert not x.in_check(b,"red")
    assert not x.legal_move(b,"red",5,4,5,3)  # 飞将不能直接见面
    assert x.legal_move(b,"red",5,4,4,4)
    b=board((0,5,"bK"),(9,4,"rK"),(8,4,"bR"),(6,0,"rP"))
    assert x.in_check(b,"red")
    assert not x.legal_move(b,"red",6,0,5,0)  # 必须应将
    assert x.legal_move(b,"red",9,4,8,4)


@pytest.mark.parametrize("mate",[True,False])
def test_xiangqi_checkmate_and_stalemate(mate):
    game=x.start_game(["a","b"],"a")
    base=[(0,4,"bK"),(9,4,"rK"),(5,4,"rP"),(1,3,"rR"),(1,5,"rR")]
    game["board"]=board(*base,*([(2,2,"rR")] if mate else [(6,0,"rP")]))
    move=(2,2,2,4) if mate else (6,0,5,0)
    assert x.apply_action(game,["a","b"],"a","move",x.encode(move))=="finished"
    assert game["winnerId"]=="a" and game["resultReason"]==("checkmate" if mate else "stalemate")


def test_xiangqi_repetition_and_quiet_draw():
    game=x.start_game(["a","b"],"a")
    moves=[(9,1,7,2),(0,1,2,2),(7,2,9,1),(2,2,0,1)]
    for move in moves*2:
        x.apply_action(game,["a","b"],game["currentPlayerId"],"move",x.encode(move))
    assert game["phase"]=="finished" and game["resultReason"]=="repetition" and game["winnerId"] is None
    fresh=x.start_game(["a","b"],"a")
    fresh["quietMoves"]=119
    x.apply_action(fresh,["a","b"],"a","move",x.encode(moves[0]))
    assert fresh["resultReason"]=="no_progress"


def test_xiangqi_ai_legal_and_validates_coordinate():
    game=x.start_game(["a","b"],"a")
    move=x.choose_move(game)
    assert x.legal_move(game["board"],"red",*move)
    assert x.public_snapshot(game,"playing","b")["legalMoves"]==[]
    assert len(x.public_snapshot(game,"playing","a")["legalMoves"])==44
    for invalid in ({"fromRow":False,"fromCol":0,"toRow":0,"toCol":1},{"fromRow":9,"fromCol":9,"toRow":0,"toCol":1}):
        with pytest.raises(x.GameError,match="超出"):
            x.apply_action(game,["a","b"],"a","move",invalid)
    assert game["moveCount"]==0


def move_for(kind, snapshot):
    game=snapshot["game"]
    payload={"turnId":game["turnId"]}
    if kind=="gomoku":
        for r,row in enumerate(game["board"]):
            for c,piece in enumerate(row):
                if piece is None:
                    return {**payload,"action":"place","row":r,"col":c}
    else:
        return {**payload,"action":"move",**game["legalMoves"][0]}


@pytest.mark.parametrize("kind",["gomoku","xiangqi"])
def test_two_player_ws_lifecycle(kind,client):
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as guest, client.websocket_connect("/ws") as third:
        initial=create(host,kind);room=initial["roomId"];me=initial["you"]["playerId"]
        send(host,"game.start")
        assert receive(host,"error")["payload"]["code"]=="NEED_TWO_PLAYERS"
        other=join(host,guest,room)["you"]
        send(third,"room.join",roomId=room,nickname="第三名")
        assert receive(third,"error")["payload"]["code"]=="ROOM_FULL"
        send(guest,"player.ready",ready=True);state(host);state(guest)
        send(host,"game.start");a,b=state(host),state(guest)
        assert a["game"]["currentPlayerId"]==me and a["game"]["board"]==b["game"]["board"]
        payload=move_for(kind,a)
        send(guest,"game.action",**payload)
        assert receive(guest,"error")["payload"]["code"]=="NOT_YOUR_TURN"
        send(host,"game.action",**{**payload,"turnId":"old"})
        assert receive(host,"error")["payload"]["code"]=="STALE_TURN"
        send(host,"game.action",**payload)
        a,b=state(host),state(guest)
        assert a["game"]["moveCount"]==b["game"]["moveCount"]==1
        assert b["game"]["currentPlayerId"]==other["playerId"]
        send(guest,"room.join",roomId=room,token=other["token"]);a,b=state(host),state(guest)
        assert b["you"]==other and a["game"]["board"]==b["game"]["board"]
        send(guest,"game.action",action="resign",turnId=b["game"]["turnId"])
        a,b=state(host),state(guest)
        assert a["phase"]=="finished" and a["game"]["winnerId"]==me
        send(host,"game.start");a,b=state(host),state(guest)
        assert a["game"]["round"]==2 and a["game"]["currentPlayerId"]==other["playerId"]
        targeted_leave(guest,room,other["token"])
        reset=state(host)
        assert reset["phase"]=="waiting" and reset["game"] is None and len(reset["players"])==1


@pytest.mark.parametrize("kind",["gomoku","xiangqi"])
def test_solo_ai_ws_and_room_cleanup(kind,client,monkeypatch):
    tick=[1000]
    monkeypatch.setattr(common,"now_ms",lambda:tick[0])
    monkeypatch.setattr(rm,"TIMER_POLL_SECONDS",0.005)
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as extra:
        initial=create(host,kind);room=initial["roomId"]
        send(host,"game.start",fillBots="yes")
        assert receive(host,"error")["payload"]["code"]=="INVALID_CONFIG"
        send(host,"game.start",fillBots=True)
        a=state(host);bots=a["game"]["botIds"]
        assert len(bots)==1 and a["game"]["deadlineAt"] is None
        send(host,"game.action",**move_for(kind,a));a=state(host)
        assert a["game"]["currentPlayerId"]==bots[0] and a["game"]["deadlineAt"] is not None
        tick[0]=a["game"]["deadlineAt"];a=state(host)
        assert a["game"]["moveCount"]==2 and a["game"]["currentPlayerId"]==initial["you"]["playerId"]
        send(host,"game.action",action="resign",turnId=a["game"]["turnId"])
        a=state(host);assert a["game"]["winnerId"]==bots[0]
        send(host,"game.start");a=state(host)
        assert a["game"]["currentPlayerId"]==bots[0] and a["game"]["botIds"]==bots
        tick[0]=a["game"]["deadlineAt"];a=state(host)
        assert a["game"]["moveCount"]==1 and a["game"]["currentPlayerId"]==initial["you"]["playerId"]
        targeted_leave(host,room,initial["you"]["token"])
        send(extra,"room.join",roomId=room,nickname="后来")
        assert receive(extra,"error")["payload"]["code"]=="ROOM_NOT_FOUND"


@pytest.mark.parametrize("kind",["gomoku","xiangqi"])
def test_chess_disconnect_restore(kind,client):
    with client.websocket_connect("/ws") as host:
        initial=create(host,kind)
        with client.websocket_connect("/ws") as guest:
            other=join(host,guest,initial["roomId"])["you"]
            send(guest,"player.ready",ready=True);state(host);state(guest)
            send(host,"game.start");a,b=state(host),state(guest)
            send(host,"game.action",**move_for(kind,a));a,b=state(host),state(guest)
        offline=state(host)
        assert offline["phase"]=="playing" and not offline["players"][1]["online"]
        with client.websocket_connect("/ws") as restored:
            send(restored,"room.join",roomId=initial["roomId"],token=other["token"])
            a,b=state(host),state(restored)
            assert b["you"]==other and b["game"]["board"]==offline["game"]["board"]
            assert other["playerId"] in offline["game"]["offlineAutoIds"]
            assert other["playerId"] not in b["game"]["offlineAutoIds"]
            assert b["game"]["turnId"]!=offline["game"]["turnId"]
            assert b["game"]["deadlineAt"] is None
