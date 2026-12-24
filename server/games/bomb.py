"""数字炸弹玩法：纯逻辑，不依赖 WebSocket。

规则：
- 在 [low, high] 区间内隐藏一个炸弹数字，玩家轮流猜数。
- 猜中炸弹者输，其余玩家获胜；未猜中则区间收缩并轮到下一位玩家。
- 服务端权威：所有校验在 apply_action 中完成。
"""

from __future__ import annotations

import random

from . import truth
from typing import Any

DEFAULT_LOW = 1
DEFAULT_HIGH = 100
MIN_NUMBER = -9999
MAX_NUMBER = 9999


class GameError(Exception):
    """玩法错误：由上层转成 error 消息返回给客户端。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def validate_range(low: Any, high: Any) -> tuple[int, int]:
    """校验并返回合法的数字范围。"""
    if (
        isinstance(low, bool)
        or isinstance(high, bool)
        or not isinstance(low, int)
        or not isinstance(high, int)
    ):
        raise GameError("INVALID_RANGE", "数字范围必须是整数")
    if not MIN_NUMBER <= low <= MAX_NUMBER or not MIN_NUMBER <= high <= MAX_NUMBER:
        raise GameError("INVALID_RANGE", f"数字范围必须在 {MIN_NUMBER} 到 {MAX_NUMBER} 之间")
    if low >= high:
        raise GameError("INVALID_RANGE", "下限必须小于上限")
    return low, high


def start_game(
    player_ids: list[str],
    host_id: str,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """初始化一局数字炸弹，返回玩法状态。config 可传 low / high。"""
    if len(player_ids) < 2:
        raise GameError("NEED_MORE_PLAYERS", "至少需要 2 名玩家才能开始")
    config = config or {}
    low = config.get("low", DEFAULT_LOW)
    high = config.get("high", DEFAULT_HIGH)
    low, high = validate_range(low, high)
    linked = config.get("truthDare", False)
    if type(linked) is not bool:
        raise GameError("INVALID_CONFIG", "联动开关必须为布尔值")
    bomb = random.randint(low, high)
    current = host_id if host_id in player_ids else player_ids[0]
    return {
        "low": low,
        "high": high,
        "truthDare": linked,
        "challenge": None,
        "initialLow": low,
        "initialHigh": high,
        "bomb": bomb,
        "currentPlayerId": current,
        "turnCount": 0,
        "lastGuess": None,
        "loserId": None,
        "winnerIds": [],
        "history": [],
    }


def apply_action(
    game: dict[str, Any],
    player_ids: list[str],
    player_id: str,
    action: Any,
    payload: dict[str, Any],
) -> str:
    """执行一次玩法动作，修改 game 并返回新的阶段（playing / finished）。"""
    if action != "guess":
        raise GameError("UNKNOWN_ACTION", f"不支持的玩法动作：{action}")
    if player_id != game["currentPlayerId"]:
        raise GameError("NOT_YOUR_TURN", "还没轮到你猜")
    if not player_ids:
        raise GameError("NEED_MORE_PLAYERS", "房间内没有玩家")

    number = payload.get("number")
    if isinstance(number, bool) or not isinstance(number, int):
        raise GameError("INVALID_NUMBER", "猜的数字必须是整数")
    if number < game["low"] or number > game["high"]:
        raise GameError(
            "OUT_OF_RANGE",
            f"请输入 {game['low']} 到 {game['high']} 之间的数字",
        )

    game["turnCount"] += 1
    game["history"].append({"playerId": player_id, "number": number})

    if number == game["bomb"]:
        game["lastGuess"] = {"playerId": player_id, "number": number, "result": "boom"}
        game["loserId"] = player_id
        if game["truthDare"]:
            game["challenge"] = {"status": "pending", "playerId": player_id}
        game["winnerIds"] = [pid for pid in player_ids if pid != player_id]
        return "finished"

    if number < game["bomb"]:
        game["low"] = number + 1
    else:
        game["high"] = number - 1
    game["lastGuess"] = {"playerId": player_id, "number": number, "result": "safe"}

    if player_id in player_ids:
        index = player_ids.index(player_id)
        game["currentPlayerId"] = player_ids[(index + 1) % len(player_ids)]
    else:
        game["currentPlayerId"] = player_ids[0]
    return "playing"


def public_snapshot(
    game: dict[str, Any],
    phase: str,
    viewer_id: str | None = None,
    is_host: bool = False,
) -> dict[str, Any]:
    """生成可广播的玩法快照：进行中隐藏炸弹，结束后才揭示。"""
    snapshot = {key: value for key, value in game.items() if key != "bomb"}
    snapshot["bomb"] = game.get("bomb") if phase == "finished" else None
    snapshot["history"] = list(game.get("history", []))
    return snapshot


def choose_challenge(game, player_id, payload):
    challenge = game.get("challenge")
    if not challenge or challenge["status"] != "pending":
        raise GameError("CHALLENGE_UNAVAILABLE", "本局没有待选挑战")
    if challenge["playerId"] != player_id:
        raise GameError("NOT_LOSER", "只有猜中炸弹的人可以选择")
    kind = payload.get("kind")
    if kind == "skip":
        challenge["status"] = "skipped"
        return
    if kind not in ("truth", "dare"):
        raise GameError("INVALID_KIND", "请选择真心话、大冒险或跳过")
    questions = [q for q in truth.load_questions() if q["kind"] == kind]
    if not questions:
        raise GameError("NO_QUESTIONS", "该类型暂无题目，可以跳过")
    challenge.update(status="drawn", kind=kind, text=random.choice(questions)["text"])
