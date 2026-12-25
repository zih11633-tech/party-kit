"""中国象棋休闲规则：红先，双方须应将，困毙判负，三次重复局面和棋。"""
from __future__ import annotations

import logging
from time import monotonic

from . import board_common as common, pikafish
from .board_common import GameError

ROWS, COLS = 10, 9
TIMED_ACTIONS = {"move", "resign"} | common.AGREEMENT_ACTIONS
PREFIX = {"red": "r", "black": "b"}
AI_LEVELS = ("normal", "hard", "inferno", "master")
DEFAULT_AI_LEVEL = "normal"
logger = logging.getLogger(__name__)
STRAIGHT = ((-1,0),(1,0),(0,-1),(0,1))
DIAGONAL = ((-1,-1),(-1,1),(1,-1),(1,1))
HORSE = ((-2,-1),(-2,1),(2,-1),(2,1),(-1,-2),(-1,2),(1,-2),(1,2))
ELEPHANT = tuple((dr*2,dc*2) for dr,dc in DIAGONAL)


def initial_board():
    board = [[None] * COLS for _ in range(ROWS)]
    for side, home, cannon, soldier in (("b",0,2,3), ("r",9,7,6)):
        board[home] = [side + k for k in "RNBAKABNR"]
        for c in (1,7):
            board[cannon][c] = side + "C"
        for c in range(0,COLS,2):
            board[soldier][c] = side + "P"
    return board


def position_key(board, side):
    return side + ":" + ",".join(p or "." for row in board for p in row)


def start_game(player_ids, host_id, config=None, previous=None, bot_ids=None):
    level = (config or {}).get("aiLevel", (previous or {}).get("aiLevel", DEFAULT_AI_LEVEL))
    if level == "easy":
        level = DEFAULT_AI_LEVEL  # compatibility with older clients/saved setup
    if not isinstance(level,str) or level not in AI_LEVELS:
        raise GameError("INVALID_CONFIG", "象棋 AI 难度必须是 normal、hard、inferno 或 master")
    if level == "master" and bot_ids and not pikafish.available():
        raise GameError("AI_ENGINE_UNAVAILABLE", "宗师模式需要服务器配置 Pikafish，请选择其他难度")
    game = common.start(player_ids, host_id, ("red", "black"), initial_board(), previous, bot_ids)
    game["aiLevel"] = level
    game["aiEngine"] = "pending" if level == "master" and bot_ids else "builtin"
    game["checkSide"] = None
    game["positions"] = {position_key(game["board"], "red"): 1}
    game["quietMoves"] = 0
    return game


def enemy(side):
    return "black" if side == "red" else "red"


def palace(prefix, row, col):
    return 3 <= col <= 5 and (7 <= row <= 9 if prefix == "r" else 0 <= row <= 2)


def screens(board, r, c, tr, tc):
    if r == tr:
        return sum(board[r][i] is not None for i in range(min(c,tc)+1,max(c,tc)))
    if c == tc:
        return sum(board[i][c] is not None for i in range(min(r,tr)+1,max(r,tr)))
    return -1


def pseudo_legal(board, r, c, tr, tc):
    if not common.valid_pos(r,c,ROWS,COLS) or not common.valid_pos(tr,tc,ROWS,COLS) or (r,c)==(tr,tc):
        return False
    piece, target = board[r][c], board[tr][tc]
    if piece is None or (target and target[0] == piece[0]):
        return False
    color, kind = piece
    dr, dc = tr-r, tc-c
    ar, ac = abs(dr), abs(dc)
    if kind == "K":
        # 飞将：只用于检测两将直接面对面的攻击。
        return (target is not None and target[1] == "K" and c == tc and screens(board,r,c,tr,tc)==0) or (
            ar+ac==1 and palace(color,tr,tc))
    if kind == "A":
        return ar==ac==1 and palace(color,tr,tc)
    if kind == "B":
        return ar==ac==2 and (tr>=5 if color=="r" else tr<=4) and board[r+dr//2][c+dc//2] is None
    if kind == "N":
        if ar==2 and ac==1:
            return board[r+dr//2][c] is None
        if ar==1 and ac==2:
            return board[r][c+dc//2] is None
        return False
    if kind == "R":
        return screens(board,r,c,tr,tc)==0
    if kind == "C":
        return screens(board,r,c,tr,tc)==(1 if target else 0)
    if kind == "P":
        forward = -1 if color=="r" else 1
        crossed = r<=4 if color=="r" else r>=5
        return (dr==forward and dc==0) or (crossed and dr==0 and ac==1)
    return False


def moved(board, r, c, tr, tc):
    copy = [row[:] for row in board]
    copy[tr][tc], copy[r][c] = copy[r][c], None
    return copy


def attacked(board, row, col, by):
    prefix = PREFIX[by]
    return any(piece and piece[0]==prefix and pseudo_legal(board,r,c,row,col)
               for r, cells in enumerate(board) for c,piece in enumerate(cells))


def in_check(board, side):
    # 只从将帅位置查找可能攻击的棋子，不遍历所有敌方棋子的所有落点。
    color = PREFIX[side]
    king = color+"K"
    other = PREFIX[enemy(side)]
    for r, row in enumerate(board):
        if king in row:
            c = row.index(king)
            break
    else:
        return True
    for dr,dc in STRAIGHT:
        tr,tc = r+dr,c+dc
        screen = False
        while 0<=tr<ROWS and 0<=tc<COLS:
            p = board[tr][tc]
            if p:
                if screen:
                    if p == other+"C":
                        return True
                    break
                if p == other+"R" or (dc==0 and p==other+"K"):
                    return True
                if abs(tr-r)+abs(tc-c)==1 and p[0]==other and p[1] in "KP" and pseudo_legal(board,tr,tc,r,c):
                    return True
                screen = True
            tr,tc = tr+dr,tc+dc
    for offsets,kind in ((HORSE,"N"),(DIAGONAL,"A"),(ELEPHANT,"B")):
        target = other+kind
        for dr,dc in offsets:
            tr,tc = r+dr,c+dc
            if 0<=tr<ROWS and 0<=tc<COLS and board[tr][tc]==target and pseudo_legal(board,tr,tc,r,c):
                return True
    return False


def legal_move(board, side, r, c, tr, tc):
    if not common.valid_pos(r,c,ROWS,COLS) or not common.valid_pos(tr,tc,ROWS,COLS):
        return False
    piece, target = board[r][c], board[tr][tc]
    if not piece or piece[0] != PREFIX[side] or (target and target[1]=="K"):
        return False
    return pseudo_legal(board,r,c,tr,tc) and not in_check(moved(board,r,c,tr,tc),side)


def destinations(board, r, c, captures_only=False):
    """只枚举与棋子几何走法相符的位置，车炮遇阻停止。"""
    piece = board[r][c]
    color,kind = piece
    if kind in "RC":
        for dr,dc in STRAIGHT:
            tr,tc = r+dr,c+dc
            screen = False
            while 0<=tr<ROWS and 0<=tc<COLS:
                target = board[tr][tc]
                if kind=="R":
                    if (not target and not captures_only) or (target and target[0]!=color):
                        yield tr,tc
                    if target:
                        break
                elif not screen:
                    if target:
                        screen = True
                    elif not captures_only:
                        yield tr,tc
                elif target:
                    if target[0]!=color:
                        yield tr,tc
                    break
                tr,tc = tr+dr,tc+dc
        return
    if kind=="P":
        offsets = ((-1 if color=="r" else 1,0),(0,-1),(0,1))
    else:
        offsets = {"K":STRAIGHT,"A":DIAGONAL,"B":ELEPHANT,"N":HORSE}[kind]
    for dr,dc in offsets:
        tr,tc = r+dr,c+dc
        if 0<=tr<ROWS and 0<=tc<COLS and (not captures_only or board[tr][tc]) and pseudo_legal(board,r,c,tr,tc):
            yield tr,tc


def legal_moves(board, side, captures_only=False):
    color = PREFIX[side]
    for r,row in enumerate(board):
        for c,piece in enumerate(row):
            if not piece or piece[0]!=color:
                continue
            for tr,tc in destinations(board,r,c,captures_only):
                target = board[tr][tc]
                if (target and target[1]=="K") or (captures_only and not target):
                    continue
                board[tr][tc],board[r][c] = piece,None
                try:
                    safe = not in_check(board,side)
                finally:
                    board[r][c],board[tr][tc] = piece,target
                if safe:
                    yield (r,c,tr,tc)


def encode(move):
    r,c,tr,tc = move
    return {"fromRow":r,"fromCol":c,"toRow":tr,"toCol":tc}


def apply_action(game, player_ids, player_id, action, payload):
    if action in common.AGREEMENT_ACTIONS:
        return common.negotiate(game, player_id, action, payload)
    if action == "resign":
        return common.resign(game, player_id)
    if action != "move":
        raise GameError("UNKNOWN_ACTION", "请选择移动棋子或认输")
    common.require_turn(game, player_id)
    r,c,tr,tc = (payload.get(k) for k in ("fromRow","fromCol","toRow","toCol"))
    if not common.valid_pos(r,c,ROWS,COLS) or not common.valid_pos(tr,tc,ROWS,COLS):
        raise GameError("INVALID_POSITION", "棋子坐标超出棋盘")
    board, side = game["board"], game["currentSide"]
    if not legal_move(board,side,r,c,tr,tc):
        raise GameError("ILLEGAL_MOVE", "不符合走棋规则，或走后己方将帅被将军")
    common.before_move(game)
    piece, captured = board[r][c], board[tr][tc]
    game["board"] = moved(board,r,c,tr,tc)
    game["lastMove"] = {**encode((r,c,tr,tc)), "piece":piece,"captured":captured}
    game["moveCount"] += 1
    next_side = enemy(side)
    checked = in_check(game["board"], next_side)
    game["checkSide"] = next_side if checked else None
    if next(legal_moves(game["board"],next_side),None) is None:
        common.finish(game,side,"checkmate" if checked else "stalemate")
    else:
        # 休闲判和：完全相同棋面及轮到的颜色三次，或双方120步无吃子/兵卒移动。
        key = position_key(game["board"],next_side)
        game["positions"][key] = game["positions"].get(key,0)+1
        game["quietMoves"] = 0 if captured or piece[1]=="P" else game["quietMoves"]+1
        if game["positions"][key]>=3:
            common.finish(game,None,"repetition")
        elif game["quietMoves"]>=120:
            common.finish(game,None,"no_progress")
        else:
            common.advance(game)
    return game["phase"]


def choose_move(game):
    # Self-developed normal/hard/inferno never invoke the external engine.
    from .xiangqi_ai import search
    level = game.get("aiLevel", DEFAULT_AI_LEVEL)
    if level != "master":
        return search({**game, "aiLevel": DEFAULT_AI_LEVEL if level == "easy" else level}).move
    cancel = game.get("_cancelSearch")
    if cancel is not None and cancel.is_set():
        return None
    start = monotonic()
    if game.get("aiEngine") != "fallback":
        try:
            move = pikafish.choose_move(game)
            game["aiEngine"] = "pikafish"
            return move
        except pikafish.SearchCancelled:
            return None
        except pikafish.EngineError as error:
            logger.warning("Pikafish search failed, use self-developed inferno: %s", error)
            game["aiEngine"] = "fallback"
    if cancel is not None and cancel.is_set():
        return None
    # Bound first-failure latency; the following moves use the full inferno
    # budget. Retrying the faulty executable is deferred to the next round.
    remaining = max(2.0, 10.0-(monotonic()-start))
    return search({**game, "aiLevel": "inferno"}, seconds=remaining).move


def expire_turn(game, player_ids, now=None):
    if not common.ai_due(game,now):
        return None
    move = choose_move(game)
    if move is None:
        common.finish(game,enemy(game["currentSide"]),"checkmate" if in_check(game["board"],game["currentSide"]) else "stalemate")
        return game["phase"]
    return apply_action(game,player_ids,game["currentPlayerId"],"move",encode(move))


def public_snapshot(game, phase, viewer_id=None, is_host=False):
    available = [encode(m) for m in legal_moves(game["board"],game["currentSide"])] if (
        phase=="playing" and game["currentPlayerId"]==viewer_id) else []
    level = game.get("aiLevel", DEFAULT_AI_LEVEL)
    return {**common.public(game), "checkSide":game["checkSide"], "legalMoves":available,
            "aiLevel":(DEFAULT_AI_LEVEL if level == "easy" else level) if game["botIds"] else None,
            "aiEngine":game.get("aiEngine","builtin") if game["botIds"] else None}
