"""UCI process adapter, professional mode routing and room lifecycle.

No real engine binary or weights are included: the protocol process below is
an original deterministic test double, launched through actual OS subprocesses.
"""
import copy
import sys
import threading
import time
from types import SimpleNamespace
from pathlib import Path

import pytest

from server import room_manager as rm
from server.games import board_common as common, pikafish as p, xiangqi as x, xiangqi_ai
from test_room_presence import create, receive, send, state, targeted_leave


FAKE = r'''
import sys,time
mode,log=sys.argv[1:3]
for raw in sys.stdin:
    cmd=raw.strip()
    with open(log,"a",encoding="utf-8") as f:
        f.write(cmd+"\n")
    if cmd=="uci":
        if mode=="hang_uci":
            time.sleep(60)
        name="Other engine" if mode=="wrong_id" else "Pikafish protocol test double"
        print("id name "+name,flush=True)
        print("option name Threads type spin default 1 min 1 max 128",flush=True)
        print("option name Hash type spin default 16 min 1 max 1024",flush=True)
        print("option name EvalFile type string default pikafish.nnue",flush=True)
        print("option name UCI_LimitStrength type check default false",flush=True)
        print("uciok",flush=True)
    elif cmd=="isready":
        print("readyok",flush=True)
    elif cmd.startswith("go "):
        if mode=="hang":
            time.sleep(60)
        if mode=="exit":
            sys.exit(2)
        if mode=="illegal":
            print("bestmove a0a9",flush=True)
        elif mode=="empty":
            print("bestmove (none)",flush=True)
        else:
            moves=cmd.split(" searchmoves ",1)[1].split()
            print("info depth 5 nodes 100",flush=True)
            print("bestmove "+("b2e2" if "b2e2" in moves else moves[0])+" ponder h9g7",flush=True)
'''


@pytest.fixture
def fake_engine(tmp_path, monkeypatch):
    script=tmp_path/"uci test double.py"
    script.write_text(FAKE,encoding="utf-8")
    log=tmp_path/"commands.txt"
    weights=tmp_path/"test weights.nnue"
    weights.write_text("not a real network",encoding="utf-8")
    mode={"value":"ok"}
    procs=[]
    executable=Path(sys.executable).resolve()
    monkeypatch.setenv("PARTY_KIT_PIKAFISH_PATH",str(executable))
    monkeypatch.setenv("PARTY_KIT_PIKAFISH_NNUE",str(weights))
    monkeypatch.setattr(p.Config,"command",lambda self:[str(executable),"-u",str(script),mode["value"],str(log)])
    launch=p.subprocess.Popen

    def record(*args,**kwargs):
        proc=launch(*args,**kwargs)
        procs.append(proc)
        return proc

    monkeypatch.setattr(p.subprocess,"Popen",record)
    return SimpleNamespace(mode=mode,log=log,procs=procs,weights=weights)


def fresh():
    return x.start_game(["a","b"],"a")


def test_fen_and_uci_roundtrip_for_both_sides():
    game=fresh()
    expected="rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1"
    assert p.to_fen(game["board"],"red")==expected
    assert p.to_fen(game["board"],"black",4,9).endswith(" b - - 4 5")
    for side in ("red","black"):
        for move in x.legal_moves(game["board"],side):
            assert p.decode_move(p.encode_move(move))==move
    assert p.decode_move("b2e2")== (7,1,7,4)
    for bad in ("0000","(none)","a10a2","j0a1","a0-a1","a0a1q"):
        with pytest.raises(p.EngineError):
            p.decode_move(bad)


def test_real_process_handshake_legal_move_and_cleanup(fake_engine):
    game=fresh()
    original=copy.deepcopy(game)
    chosen=p.choose_move(game,movetime_ms=20)
    assert chosen==(7,1,7,4)
    assert game==original
    lines=fake_engine.log.read_text(encoding="utf-8").splitlines()
    assert lines[0]=="uci" and "isready" in lines
    assert "setoption name Threads value 1" in lines
    assert "setoption name Hash value 64" in lines
    assert "setoption name EvalFile value "+str(fake_engine.weights.resolve()) in lines
    assert "position fen "+p.to_fen(game["board"],"red") in lines
    go=next(line for line in lines if line.startswith("go "))
    assert go.startswith("go movetime 20 searchmoves ")
    assert set(go.split(" searchmoves ",1)[1].split())=={p.encode_move(m) for m in x.legal_moves(game["board"],"red")}
    assert fake_engine.procs[0].poll() is not None
    x.apply_action(game,["a","b"],"a","move",x.encode(chosen))
    reply=p.choose_move(game,movetime_ms=20)
    assert x.legal_move(game["board"],"black",*reply)
    assert fake_engine.procs[-1].poll() is not None


@pytest.mark.parametrize("mode",["illegal","empty","exit","wrong_id","hang","hang_uci"])
def test_bad_engine_responses_are_bounded_and_reaped(fake_engine,monkeypatch,mode):
    fake_engine.mode["value"]=mode
    monkeypatch.setattr(p,"STARTUP_SECONDS",.6)
    monkeypatch.setattr(p,"SEARCH_GRACE_SECONDS",.15)
    start=time.monotonic()
    with pytest.raises(p.EngineError):
        p.choose_move(fresh(),movetime_ms=20)
    assert time.monotonic()-start<4
    assert fake_engine.procs and all(proc.poll() is not None for proc in fake_engine.procs)


def test_cancellation_reaps_active_process(fake_engine):
    fake_engine.mode["value"]="hang"
    cancel=threading.Event()
    def stop_on_go():
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            if fake_engine.log.exists() and "go movetime" in fake_engine.log.read_text(encoding="utf-8"):
                break
            time.sleep(.01)
        cancel.set()
    thread=threading.Thread(target=stop_on_go)
    thread.start()
    try:
        with pytest.raises(p.SearchCancelled):
            p.choose_move({**fresh(),"_cancelSearch":cancel},movetime_ms=5000)
    finally:
        cancel.set()
        thread.join(timeout=4)
    assert fake_engine.procs and all(proc.poll() is not None for proc in fake_engine.procs)


def test_missing_invalid_configuration_and_legacy_easy(monkeypatch,tmp_path):
    monkeypatch.delenv("PARTY_KIT_PIKAFISH_PATH",raising=False)
    monkeypatch.delenv("PARTY_KIT_PIKAFISH_NNUE",raising=False)
    assert not p.available()
    assert x.start_game(["a","b"],"a",{"aiLevel":"easy"},bot_ids=["b"])["aiLevel"]=="normal"
    with pytest.raises(x.GameError) as err:
        x.start_game(["a","b"],"a",{"aiLevel":"master"},bot_ids=["b"])
    assert err.value.code=="AI_ENGINE_UNAVAILABLE"
    monkeypatch.setenv("PARTY_KIT_PIKAFISH_PATH",str(tmp_path/"missing"))
    assert not p.available()
    monkeypatch.setenv("PARTY_KIT_PIKAFISH_PATH",sys.executable)
    monkeypatch.setenv("PARTY_KIT_PIKAFISH_NNUE",str(tmp_path/"missing.nnue"))
    assert not p.available()


def test_only_master_uses_external_engine_and_failure_sticks_to_inferno(fake_engine,monkeypatch):
    called=[]
    def builtin(game,**kw):
        called.append(game["aiLevel"])
        return SimpleNamespace(move=next(x.legal_moves(game["board"],game["currentSide"])))
    monkeypatch.setattr(xiangqi_ai,"search",builtin)
    for level in ("normal","hard","inferno"):
        game=x.start_game(["a","b"],"a",{"aiLevel":level},bot_ids=["b"])
        assert x.choose_move(game)
        assert game["aiEngine"]=="builtin"
    assert not fake_engine.procs
    game=x.start_game(["a","b"],"a",{"aiLevel":"master"},bot_ids=["b"])
    assert game["aiEngine"]=="pending"
    assert x.choose_move(game)==(7,1,7,4) and game["aiEngine"]=="pikafish"
    fake_engine.mode["value"]="illegal"
    assert x.choose_move(game) and game["aiEngine"]=="fallback"
    launches=len(fake_engine.procs)
    assert x.choose_move(game) and len(fake_engine.procs)==launches
    assert called==["normal","hard","inferno","inferno","inferno"]
    new=x.start_game(["a","b"],"a",previous=game,bot_ids=["b"])
    assert new["aiLevel"]=="master" and new["aiEngine"]=="pending"


def test_master_unconfigured_rejection_does_not_add_bot(client,monkeypatch):
    monkeypatch.delenv("PARTY_KIT_PIKAFISH_PATH",raising=False)
    with client.websocket_connect("/ws") as host:
        initial=create(host,"xiangqi")
        assert initial["xiangqiMasterAvailable"] is False
        send(host,"game.start",fillBots=True,aiLevel="master")
        assert receive(host,"error")["payload"]["code"]=="AI_ENGINE_UNAVAILABLE"
        send(host,"game.start",fillBots=True,aiLevel="normal")
        playing=state(host)
        assert playing["game"]["aiLevel"]=="normal" and len(playing["players"])==2
        assert playing["game"]["aiEngine"]=="builtin"
        targeted_leave(host,initial["roomId"],initial["you"]["token"])


def test_master_websocket_success_fallback_and_restart(client,monkeypatch,fake_engine):
    tick=[1000]
    monkeypatch.setattr(common,"now_ms",lambda:tick[0])
    monkeypatch.setattr(rm,"TIMER_POLL_SECONDS",.005)
    monkeypatch.setattr(xiangqi_ai,"search",lambda game,**kw:SimpleNamespace(
        move=next(x.legal_moves(game["board"],game["currentSide"]))))
    with client.websocket_connect("/ws") as host:
        initial=create(host,"xiangqi")
        assert initial["xiangqiMasterAvailable"] is True
        send(host,"game.start",fillBots=True,aiLevel="master")
        a=state(host)
        assert a["game"]["aiLevel"]=="master" and a["game"]["aiEngine"]=="pending"
        send(host,"game.action",action="move",turnId=a["game"]["turnId"],**a["game"]["legalMoves"][0])
        a=state(host)
        tick[0]=a["game"]["deadlineAt"]
        a=state(host)
        assert a["game"]["moveCount"]==2 and a["game"]["aiEngine"]=="pikafish"
        fake_engine.mode["value"]="illegal"
        send(host,"game.action",action="move",turnId=a["game"]["turnId"],**a["game"]["legalMoves"][0])
        a=state(host)
        tick[0]=a["game"]["deadlineAt"]
        a=state(host)
        assert a["game"]["moveCount"]==4 and a["game"]["aiEngine"]=="fallback"
        assert a["game"]["aiLevel"]=="master"
        send(host,"game.action",action="resign",turnId=a["game"]["turnId"])
        assert state(host)["phase"]=="finished"
        send(host,"game.start",aiLevel="hard")
        a=state(host)
        assert a["game"]["round"]==2 and a["game"]["aiLevel"]=="hard" and a["game"]["aiEngine"]=="builtin"
        assert str(fake_engine.weights) not in str(a)
        targeted_leave(host,initial["roomId"],initial["you"]["token"])


def test_master_ws_cancel_reaps_process_and_does_not_block_other_room(client,monkeypatch,fake_engine):
    tick=[1000]
    monkeypatch.setattr(common,"now_ms",lambda:tick[0])
    monkeypatch.setattr(rm,"TIMER_POLL_SECONDS",.005)
    fake_engine.mode["value"]="hang"
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as other:
        initial=create(host,"xiangqi")
        send(host,"game.start",fillBots=True,aiLevel="master")
        a=state(host)
        send(host,"game.action",action="move",turnId=a["game"]["turnId"],**a["game"]["legalMoves"][0])
        a=state(host)
        tick[0]=a["game"]["deadlineAt"]
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            if fake_engine.log.exists() and "go movetime" in fake_engine.log.read_text(encoding="utf-8"):
                break
            time.sleep(.01)
        assert fake_engine.log.exists() and "go movetime" in fake_engine.log.read_text(encoding="utf-8")
        assert create(other,"bomb")["gameType"]=="bomb"
        send(host,"game.action",action="resign",turnId=a["game"]["turnId"])
        end=state(host)
        assert end["phase"]=="finished" and end["game"]["moveCount"]==1
        deadline=time.monotonic()+2
        while time.monotonic()<deadline and fake_engine.procs[0].poll() is None:
            time.sleep(.01)
        assert fake_engine.procs[0].poll() is not None
        targeted_leave(host,initial["roomId"],initial["you"]["token"])
