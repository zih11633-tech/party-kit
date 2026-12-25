"""15×15 自由五子棋：黑先，五连及以上胜，无禁手。"""
from __future__ import annotations

import random

from . import board_common as common
from .board_common import GameError

SIZE = 15
TIMED_ACTIONS = {"place", "resign"} | common.AGREEMENT_ACTIONS
DIRECTIONS = ((0, 1), (1, 0), (1, 1), (1, -1))


def start_game(player_ids, host_id, config=None, previous=None, bot_ids=None):
    game = common.start(player_ids, host_id, ("black", "white"),
                        [[None] * SIZE for _ in range(SIZE)], previous, bot_ids)
    game["winningLine"] = []
    return game


def line(board, row, col, side, dr, dc):
    points = [[row, col]]
    for sign in (-1, 1):
        r, c = row + dr * sign, col + dc * sign
        while common.valid_pos(r, c, SIZE, SIZE) and board[r][c] == side:
            if sign < 0:
                points.insert(0, [r, c])
            else:
                points.append([r, c])
            r += dr * sign
            c += dc * sign
    return points


def win_line(board, row, col, side):
    for dr, dc in DIRECTIONS:
        points = line(board, row, col, side, dr, dc)
        if len(points) >= 5:
            return points
    return []


def apply_action(game, player_ids, player_id, action, payload):
    if action in common.AGREEMENT_ACTIONS:
        return common.negotiate(game, player_id, action, payload)
    if action == "resign":
        return common.resign(game, player_id)
    if action != "place":
        raise GameError("UNKNOWN_ACTION", "请选择落子或认输")
    common.require_turn(game, player_id)
    row, col = payload.get("row"), payload.get("col")
    if not common.valid_pos(row, col, SIZE, SIZE):
        raise GameError("INVALID_POSITION", "落子坐标超出棋盘")
    board = game["board"]
    if board[row][col] is not None:
        raise GameError("OCCUPIED", "此处已有棋子")
    side = game["currentSide"]
    common.before_move(game)
    board[row][col] = side
    game["lastMove"] = {"row": row, "col": col}
    game["moveCount"] += 1
    winning = win_line(board, row, col, side)
    if winning:
        game["winningLine"] = winning
        common.finish(game, side, "five")
    elif game["moveCount"] == SIZE * SIZE:
        common.finish(game, None, "board_full")
    else:
        common.advance(game)
    return game["phase"]


def potential(board, row, col, side):
    score = 0
    for dr, dc in DIRECTIONS:
        cells = line(board, row, col, side, dr, dc)
        if len(cells) >= 5:
            return 1_000_000
        a, b = cells[0], cells[-1]
        ends = [(a[0]-dr, a[1]-dc), (b[0]+dr, b[1]+dc)]
        opened = sum(common.valid_pos(r,c,SIZE,SIZE) and board[r][c] is None for r,c in ends)
        score += ((1, 4, 20, 120, 1500)[len(cells)] * opened * opened)
    return score


def choose_move(game):
    board, side = game["board"], game["currentSide"]
    enemy = common.opposite(game, side)
    best, candidates = float("-inf"), []
    for r in range(SIZE):
        for c in range(SIZE):
            if board[r][c] is not None:
                continue
            own = potential(board, r, c, side)
            threat = potential(board, r, c, enemy)
            # 优先直接获胜，其次堵住对手立即五连；其他情况按活线及中心位置评价。
            score = 10_000_000 if own >= 1_000_000 else (5_000_000 if threat >= 1_000_000 else own + 1.1 * threat - 0.1*(abs(r-7)+abs(c-7)))
            if score > best:
                best, candidates = score, [(r, c)]
            elif score == best:
                candidates.append((r, c))
    return random.choice(candidates)


def expire_turn(game, player_ids, now=None):
    if not common.ai_due(game, now):
        return None
    row, col = choose_move(game)
    return apply_action(game, player_ids, game["currentPlayerId"], "place", {"row": row, "col": col})


def public_snapshot(game, phase, viewer_id=None, is_host=False):
    return {**common.public(game), "winningLine": game["winningLine"]}
