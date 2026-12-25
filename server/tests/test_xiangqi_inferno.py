"""Compact search correctness, history-aware caching and Inferno lifecycle."""
import copy
import random
import threading

from server import room_manager as rm
from server.games import board_common as common, xiangqi as x
from server.games.xiangqi_ai import Engine, Entry, EXACT, MATE, INF, search, store_score, load_score
from server.games.xiangqi_search_position import Position, decode, encode
from test_room_presence import create, send, state, targeted_leave


def fingerprint(pos):
    return (pos.b[:],pos.kings[:],pos.masks[:],pos.piece_masks[:],pos.mg,pos.eg,pos.phase,
            pos.key,pos.signature,dict(pos.counts))


def test_compact_board_matches_authoritative_moves_and_restores_all_state():
    rng=random.Random(125)
    checked=0
    captures=0
    for _ in range(3):
        game=x.start_game(["a","b"],"a")
        for i in range(50):
            pos=Position(game)
            moves=set(x.legal_moves(game["board"],game["currentSide"]))
            assert {decode(m) for m in pos.legal_moves(pos.side)}==moves
            assert {decode(m) for m in pos.legal_moves(pos.side,True)}=={m for m in moves if game["board"][m[2]][m[3]]}
            for name,color in (("red",0),("black",8)):
                assert pos.checked(color)==x.in_check(game["board"],name)
            checked+=pos.checked(pos.side)
            if not moves:
                break
            # Bias towards legal captures and checks to exercise both paths.
            tactical=[m for m in moves if game["board"][m[2]][m[3]] or x.in_check(x.moved(game["board"],*m),x.enemy(game["currentSide"]))]
            move=rng.choice(sorted(tactical or moves)) if i%3==0 else rng.choice(sorted(moves))
            before=fingerprint(pos)
            undo=pos.push(encode(move),pos.side,game["quietMoves"])
            assert undo is not None
            captures+=bool(undo[1])
            child=copy.deepcopy(game)
            x.apply_action(child,["a","b"],child["currentPlayerId"],"move",x.encode(move))
            if child["phase"]=="playing":
                child_pos=Position(child)
                assert fingerprint(pos)==fingerprint(child_pos)
                assert undo[-1]==child["quietMoves"]
                assert pos.evaluate(pos.side^8)==child_pos.evaluate(child_pos.side)
            pos.pop(encode(move),undo)
            assert fingerprint(pos)==before
            game=child
            if game["phase"]!="playing":
                break
    assert checked>0 and captures>0


def test_repetition_hash_and_quiet_threshold_use_server_history():
    game=x.start_game(["a","b"],"a")
    moves=[(9,1,7,2),(0,1,2,2),(7,2,9,1),(2,2,0,1)]
    for move in moves:
        x.apply_action(game,["a","b"],game["currentPlayerId"],"move",x.encode(move))
    pos=Position(game)
    assert pos.counts[pos.key]==2
    base=fingerprint(pos)
    quiet=game["quietMoves"]
    undos=[]
    side=pos.side
    for move in moves:
        undo=pos.push(encode(move),side,quiet)
        assert undo is not None
        undos.append(undo)
        quiet=undo[-1]
        side^=8
    assert pos.counts[pos.key]==3 and pos.key==base[7]
    for move,undo in reversed(list(zip(moves,undos))):
        pos.pop(encode(move),undo)
    assert fingerprint(pos)==base
    engine=Engine(game,2)
    assert engine.terminal_draw(pos.side,120,0)==0
    assert engine.terminal_draw(pos.side,119,0) is None


def test_tt_scores_do_not_cross_repetition_or_clock_context():
    g=x.start_game(["a","b"],"a")
    engine=Engine(g,2)
    pos=engine.pos
    # A mate score from an unrelated history/quiet clock cannot be returned.
    engine.tt[pos.key]=Entry(5,MATE-1,EXACT,None,1,pos.signature)
    score=engine.node(pos.side,1,-INF,INF,0,0)
    assert abs(score)<MATE-1000
    engine.tt[pos.key]=Entry(5,MATE-1,EXACT,None,0,pos.signature^1)
    score=engine.node(pos.side,1,-INF,INF,0,0)
    assert abs(score)<MATE-1000
    assert load_score(store_score(MATE-5,3),1)==MATE-3
    assert load_score(store_score(-MATE+5,3),1)==-MATE+3


def test_cancelled_search_returns_a_legal_fallback_and_keeps_game():
    game=x.start_game(["a","b"],"a",{"aiLevel":"inferno"})
    stop=threading.Event()
    stop.set()
    original=copy.deepcopy(game)
    result=search({**game,"_cancelSearch":stop})
    assert result.depth==0 and x.legal_move(game["board"],"red",*result.move)
    assert game==original


def test_inferno_worker_is_cooperatively_cancelled_after_resign(client,monkeypatch):
    tick=[1000]
    monkeypatch.setattr(common,"now_ms",lambda:tick[0])
    monkeypatch.setattr(rm,"TIMER_POLL_SECONDS",.005)
    started,stopped=threading.Event(),threading.Event()
    def think(snapshot):
        if snapshot["aiLevel"]=="inferno":
            started.set()
            assert snapshot["_cancelSearch"].wait(4)
            stopped.set()
        return next(x.legal_moves(snapshot["board"],snapshot["currentSide"]))
    monkeypatch.setattr(x,"choose_move",think)
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as other:
        initial=create(host,"xiangqi")
        send(host,"game.start",fillBots=True,aiLevel="inferno")
        playing=state(host)
        assert playing["game"]["aiLevel"]=="inferno"
        mv=playing["game"]["legalMoves"][0]
        send(host,"game.action",action="move",turnId=playing["game"]["turnId"],**mv)
        ai=state(host)
        tick[0]=ai["game"]["deadlineAt"]
        assert started.wait(2)
        assert create(other,"bomb")["gameType"]=="bomb"
        send(host,"game.action",action="resign",turnId=ai["game"]["turnId"])
        end=state(host)
        assert end["phase"]=="finished" and end["game"]["moveCount"]==1
        assert stopped.wait(2)
        send(host,"game.start",aiLevel="hard")
        restart=state(host)
        assert restart["game"]["round"]==2 and restart["game"]["aiLevel"]=="hard"
        tick[0]=restart["game"]["deadlineAt"]
        moved=state(host)
        assert moved["game"]["round"]==2 and moved["game"]["moveCount"]==1
        targeted_leave(host,initial["roomId"],initial["you"]["token"])
