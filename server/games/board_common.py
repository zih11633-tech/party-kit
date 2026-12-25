"""两人棋类通用对局生命周期。服务端裁决，真人不限时，AI 独立计时。"""
from __future__ import annotations

import copy
import time
import uuid


AI_MS = 1_200


class GameError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def now_ms():
    return int(time.time() * 1000)


def start(player_ids, host_id, colors, board, previous=None, bot_ids=None):
    if len(player_ids) != 2 or len(set(player_ids)) != 2:
        raise GameError("NEED_TWO_PLAYERS", "棋类对局需要两名玩家，可开启 AI 补位")
    previous = previous or {}
    first = host_id if host_id in player_ids else player_ids[0]
    prior_first = previous.get("sides", {}).get(colors[0])
    if prior_first in player_ids and set(previous.get("sides", {}).values()) == set(player_ids):
        first = next(p for p in player_ids if p != prior_first)
    other = next(p for p in player_ids if p != first)
    game = {
        "phase": "playing", "stage": "playing",
        "board": board, "sides": dict(zip(colors, (first, other))),
        "currentSide": colors[0], "currentPlayerId": first,
        "botIds": list(bot_ids or []), "offlineAutoIds": [],
        "turnId": None, "deadlineAt": None,
        "lastMove": None, "moveCount": 0,
        "round": previous.get("round", 0) + 1,
        "winnerId": None, "winnerSide": None, "resultReason": None,
        "agreement": None, "_undo": None,
    }
    reset_turn(game)
    return game


def reset_turn(game, now=None):
    if game["phase"] == "finished":
        game["turnId"] = None
        game["deadlineAt"] = None
    else:
        game["turnId"] = uuid.uuid4().hex
        game["deadlineAt"] = (now_ms() if now is None else now) + AI_MS if game["currentPlayerId"] in [*game["botIds"], *game.get("offlineAutoIds", [])] else None


def opposite(game, side):
    return next(s for s in game["sides"] if s != side)


def require_playing(game, player):
    if game["phase"] != "playing":
        raise GameError("GAME_NOT_PLAYING", "本局已经结束")
    if player not in game["sides"].values():
        raise GameError("NOT_IN_GAME", "你不在本局棋桌")


def require_turn(game, player):
    require_playing(game, player)
    if game["currentPlayerId"] != player:
        raise GameError("NOT_YOUR_TURN", "还没轮到你落子")


def finish(game, side, reason):
    game["agreement"] = None
    game.update(phase="finished", stage="finished", winnerSide=side,
                winnerId=game["sides"].get(side), resultReason=reason,
                currentSide=None, currentPlayerId=None)
    reset_turn(game)


def resign(game, player):
    require_playing(game, player)
    side = next(s for s, p in game["sides"].items() if p == player)
    finish(game, opposite(game, side), "resign")
    return game["phase"]


def advance(game):
    side = opposite(game, game["currentSide"])
    game.update(currentSide=side, currentPlayerId=game["sides"][side])
    reset_turn(game)


AGREEMENT_ACTIONS = {"chess.undo", "chess.draw", "chess.reply"}


def before_move(game):
    game["agreement"] = None
    if game.get("botIds") or game.get("offlineAutoIds"):
        game["_undo"] = None
        return
    keys = ("board", "currentSide", "currentPlayerId", "lastMove", "moveCount",
            "positions", "quietMoves", "checkSide", "winningLine")
    game["_undo"] = {k: copy.deepcopy(game[k]) for k in keys if k in game}


def negotiate(game, player, action, payload):
    require_playing(game, player)
    if payload.get("turnId") != game["turnId"]:
        raise GameError("STALE_TURN", "棋局已经变化")
    if game.get("botIds") or game.get("offlineAutoIds"):
        raise GameError("HUMANS_ONLY", "悔棋及求和需双方真人在线同意")
    offer = game.get("agreement")
    if action == "chess.reply":
        if not offer or payload.get("offerId") != offer["id"] or offer["from"] == player:
            raise GameError("INVALID_OFFER", "没有可回应的对方请求")
        if type(payload.get("accept")) is not bool:
            raise GameError("INVALID_OFFER", "请选择同意或拒绝")
        game["agreement"] = None
        if payload["accept"]:
            if offer["kind"] == "draw":
                finish(game, None, "agreement")
            elif game.get("_undo"):
                saved = game.pop("_undo")
                game.update(saved)
                game["_undo"] = None
                reset_turn(game)
        return game["phase"]
    if offer:
        raise GameError("OFFER_PENDING", "请先处理当前请求")
    if action == "chess.undo" and not game.get("_undo"):
        raise GameError("NO_UNDO", "当前没有可撤回的一步棋")
    game["agreement"] = {"id": uuid.uuid4().hex, "kind": "undo" if action == "chess.undo" else "draw",
                         "from": player}
    return game["phase"]


def valid_pos(row, col, rows, cols):
    return type(row) is int and type(col) is int and 0 <= row < rows and 0 <= col < cols


def ai_due(game, now=None):
    now = now_ms() if now is None else now
    return (game["phase"] == "playing" and game["currentPlayerId"] in [*game["botIds"], *game.get("offlineAutoIds", [])]
            and game["deadlineAt"] is not None and now >= game["deadlineAt"])


def public(game):
    return {**{key: game[key] for key in (
        "board", "sides", "currentSide", "currentPlayerId", "botIds", "offlineAutoIds", "turnId",
        "deadlineAt", "lastMove", "moveCount", "round", "winnerId", "winnerSide", "resultReason"
    )}, "agreement": game.get("agreement"), "canUndo": bool(game.get("_undo"))}
