"""象棋 AI 棋力回归、合法走法等价性、后台计算和难度配置。"""
import copy
import random
import threading

import pytest

from server import room_manager as rm
from server.games import board_common as common, xiangqi as x
from server.games.xiangqi_ai import MATE, LIMITS, search
from test_room_presence import create, receive, send, state, targeted_leave
from test_board_games import board


def position(*pieces):
    game=x.start_game(["a","b"],"a")
    game["board"]=board(*pieces)
    game["positions"]={x.position_key(game["board"],"red"):1}
    return game


def test_search_refuses_poisoned_cannon_and_does_not_mutate_board():
    g=position((9,4,"rK"),(0,4,"bK"),(5,4,"rP"),(6,0,"rR"),(4,0,"bC"),(4,8,"bR"))
    trap=(6,0,4,0)
    assert x.legal_move(g["board"],"red",*trap)
    after=x.moved(g["board"],*trap)
    assert x.legal_move(after,"black",4,8,4,0)
    original=copy.deepcopy(g)
    result=search(g,max_depth=3,seconds=3)
    assert result.depth==3 and result.move!=trap
    assert x.legal_move(g["board"],"red",*result.move)
    assert g==original


def test_search_protects_attacked_horse():
    g=position((9,4,"rK"),(0,4,"bK"),(5,4,"rP"),(6,0,"rN"),(4,0,"bR"),(9,8,"rR"),(3,8,"bP"))
    assert x.legal_move(g["board"],"black",4,0,6,0)
    result=search(g,max_depth=3,seconds=3)
    nxt=x.moved(g["board"],*result.move)
    horse=next((r,c) for r,row in enumerate(nxt) for c,p in enumerate(row) if p=="rN")
    # The rook can defend the horse via a recapture, not just retreat it.
    if x.legal_move(nxt,"black",4,0,*horse):
        attacked=x.moved(nxt,4,0,*horse)
        assert any(m[2:]==horse for m in x.legal_moves(attacked,"red"))


def test_search_finds_forced_mate_in_two():
    g=position((0,4,"bK"),(5,0,"bR"),(5,3,"rR"),(5,4,"rP"),(5,7,"rR"),(6,0,"rC"),(9,4,"rK"))
    chosen=search(g,max_depth=3,seconds=3)
    assert chosen.depth==3 and chosen.score==MATE-3
    b=x.moved(g["board"],*chosen.move)
    replies=list(x.legal_moves(b,"black"))
    assert replies
    for reply in replies:
        c=x.moved(b,*reply)
        assert any(not list(x.legal_moves(x.moved(c,*m),"black")) for m in x.legal_moves(c,"red"))


def test_search_check_defense_and_timeout_fallback():
    g=position((0,5,"bK"),(9,4,"rK"),(8,4,"bR"),(6,0,"rP"))
    assert x.in_check(g["board"],"red")
    for seconds in (0,0.1):
        result=search(g,seconds=seconds,max_depth=3)
        assert x.legal_move(g["board"],"red",*result.move)
        assert not x.in_check(x.moved(g["board"],*result.move),"red")
    assert search(g,seconds=0,max_depth=3).depth==0


def test_fast_move_generation_matches_exhaustive_rules():
    rng=random.Random(103)
    b=x.initial_board()
    side="red"
    for _ in range(34):
        # Independent check reference uses original pseudo_legal attack scan.
        for color in ("red","black"):
            king=x.PREFIX[color]+"K"
            r,c=next((r,c) for r,row in enumerate(b) for c,p in enumerate(row) if p==king)
            assert x.in_check(b,color)==x.attacked(b,r,c,x.enemy(color))
        expected={(r,c,tr,tc) for r,row in enumerate(b) for c,p in enumerate(row)
                  if p and p[0]==x.PREFIX[side] for tr in range(10) for tc in range(9)
                  if x.legal_move(b,side,r,c,tr,tc)}
        original=copy.deepcopy(b)
        actual=set(x.legal_moves(b,side))
        assert actual==expected and b==original
        assert set(x.legal_moves(b,side,captures_only=True))=={m for m in expected if b[m[2]][m[3]]}
        if not actual:
            break
        b=x.moved(b,*rng.choice(sorted(actual)))
        side=x.enemy(side)


@pytest.mark.parametrize("bad",[None,True,4,{},[],"expert"])
def test_invalid_difficulty(bad):
    with pytest.raises(x.GameError,match="难度"):
        x.start_game(["a","b"],"a",{"aiLevel":bad},bot_ids=["b"])


def test_difficulty_defaults_changes_and_is_preserved():
    bot=["b"]
    a=x.start_game(["a","b"],"a",bot_ids=bot)
    assert a["aiLevel"]=="normal"
    b=x.start_game(["a","b"],"a",{"aiLevel":"hard"},previous=a,bot_ids=bot)
    assert b["aiLevel"]=="hard"
    c=x.start_game(["a","b"],"a",previous=b,bot_ids=bot)
    assert c["aiLevel"]=="hard"
    assert x.public_snapshot(c,"playing","a")["aiLevel"]=="hard"
    assert x.public_snapshot(x.start_game(["a","b"],"a"),"playing","a")["aiLevel"] is None
    d=x.start_game(["a","b"],"a",{"aiLevel":"inferno"},previous=c,bot_ids=bot)
    e=x.start_game(["a","b"],"a",previous=d,bot_ids=bot)
    assert e["aiLevel"]=="inferno"
    assert x.public_snapshot(e,"playing","a")["aiLevel"]=="inferno"
    assert LIMITS["easy"][0]<LIMITS["normal"][0]<LIMITS["hard"][0]<LIMITS["inferno"][0]
    assert LIMITS["easy"][1]<LIMITS["normal"][1]<LIMITS["hard"][1]<LIMITS["inferno"][1]


def test_ai_search_off_lock_and_stale_result_discarded(client,monkeypatch):
    tick=[1000]
    monkeypatch.setattr(common,"now_ms",lambda:tick[0])
    monkeypatch.setattr(rm,"TIMER_POLL_SECONDS",.005)
    entered,release=threading.Event(),threading.Event()
    searches=[]
    def think(snapshot):
        searches.append(snapshot)
        if len(searches)==1:
            entered.set()
            assert release.wait(5)
        return next(x.legal_moves(snapshot["board"],snapshot["currentSide"]))
    monkeypatch.setattr(x,"choose_move",think)
    try:
        with client.websocket_connect("/ws") as solo, client.websocket_connect("/ws") as other:
            initial=create(solo,"xiangqi")
            send(solo,"game.start",fillBots=True,aiLevel="hard")
            a=state(solo)
            assert a["game"]["aiLevel"]=="hard"
            mv=a["game"]["legalMoves"][0]
            send(solo,"game.action",action="move",turnId=a["game"]["turnId"],**mv);a=state(solo)
            tick[0]=a["game"]["deadlineAt"]
            assert entered.wait(3)
            # An unrelated room can be created while the search thread is held.
            unrelated=create(other,"bomb")
            assert unrelated["gameType"]=="bomb"
            # Resign during AI thinking and start another round with new settings.
            send(solo,"game.action",action="resign",turnId=a["game"]["turnId"])
            end=state(solo)
            assert end["phase"]=="finished" and end["game"]["moveCount"]==1
            send(solo,"game.start",aiLevel="easy")
            b=state(solo)
            assert b["phase"]=="playing" and b["game"]["round"]==2
            assert b["game"]["aiLevel"]=="easy" and b["game"]["moveCount"]==0
            release.set()
            tick[0]=b["game"]["deadlineAt"]
            c=state(solo)
            assert c["game"]["round"]==2 and c["game"]["moveCount"]==1
            assert len(searches)==2 and searches[0]["aiLevel"]=="hard" and searches[1]["aiLevel"]=="easy"
            targeted_leave(solo,initial["roomId"],initial["you"]["token"])
    finally:
        release.set()
