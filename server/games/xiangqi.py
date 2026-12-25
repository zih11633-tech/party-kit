"""中国象棋休闲规则：红先，双方须应将，困毙判负，三次重复局面和棋。"""
from __future__ import annotations

import random

from . import board_common as common
from .board_common import GameError

ROWS, COLS = 10, 9
TIMED_ACTIONS = {"move", "resign"}
PREFIX = {"red": "r", "black": "b"}
VALUES = {"K": 10000, "R": 90, "N": 40, "C": 45, "A": 20, "B": 20, "P": 10}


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
    game = common.start(player_ids, host_id, ("red", "black"), initial_board(), previous, bot_ids)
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
    king = PREFIX[side]+"K"
    for r, row in enumerate(board):
        for c, p in enumerate(row):
            if p == king:
                return attacked(board,r,c,enemy(side))
    return True


def legal_move(board, side, r, c, tr, tc):
    if not common.valid_pos(r,c,ROWS,COLS) or not common.valid_pos(tr,tc,ROWS,COLS):
        return False
    piece, target = board[r][c], board[tr][tc]
    if not piece or piece[0] != PREFIX[side] or (target and target[1]=="K"):
        return False
    return pseudo_legal(board,r,c,tr,tc) and not in_check(moved(board,r,c,tr,tc),side)


def legal_moves(board, side):
    for r,row in enumerate(board):
        for c,piece in enumerate(row):
            if piece and piece[0]==PREFIX[side]:
                for tr in range(ROWS):
                    for tc in range(COLS):
                        if legal_move(board,side,r,c,tr,tc):
                            yield (r,c,tr,tc)


def encode(move):
    r,c,tr,tc = move
    return {"fromRow":r,"fromCol":c,"toRow":tr,"toCol":tc}


def apply_action(game, player_ids, player_id, action, payload):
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
    board, side = game["board"], game["currentSide"]
    best, candidates = float("-inf"), []
    for move in legal_moves(board,side):
        r,c,tr,tc = move
        piece, captured = board[r][c], board[tr][tc]
        nxt = moved(board,*move)
        score = 3*VALUES[captured[1]] if captured else 0
        # 评价吃子、受攻击的落点、将军与推进；只从合法着法中选取。
        if attacked(nxt,tr,tc,enemy(side)):
            score -= VALUES[piece[1]]
        if in_check(nxt,enemy(side)):
            if next(legal_moves(nxt,enemy(side)),None) is None:
                return move
            score += 15
        if piece[1] == "P":
            score += 2
        score += (abs(c-4)-abs(tc-4))*0.5
        if score>best:
            best,candidates = score,[move]
        elif score==best:
            candidates.append(move)
    return random.choice(candidates)


def expire_turn(game, player_ids, now=None):
    if not common.ai_due(game,now):
        return None
    move = choose_move(game)
    return apply_action(game,player_ids,game["currentPlayerId"],"move",encode(move))


def public_snapshot(game, phase, viewer_id=None, is_host=False):
    available = [encode(m) for m in legal_moves(game["board"],game["currentSide"])] if (
        phase=="playing" and game["currentPlayerId"]==viewer_id) else []
    return {**common.public(game),"checkSide":game["checkSide"],"legalMoves":available}
