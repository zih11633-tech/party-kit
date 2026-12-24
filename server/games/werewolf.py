"""狼人杀主持人助手：发身份 + 阶段切换 + 发言/投票倒计时。

定位是线下面对面游玩的辅助工具：
- 房主担任主持人（上帝），不参与身份分配；其余玩家随机分配身份。
- 每名玩家只能看到自己的身份；主持人可看到全场身份。
- 流程由主持人推进：夜晚 → 白天发言 → 投票 → （淘汰结算）→ 下一轮夜晚 / 结算。
- 倒计时由服务端记录截止时间，客户端按剩余毫秒渲染，暂停/继续状态全员同步。
- 不做聊天、语音与线上投票，投票结果由主持人现场收集后录入。
"""

from __future__ import annotations

import random
import time
from typing import Any

ROLE_NAMES = {
    "werewolf": "狼人",
    "seer": "预言家",
    "witch": "女巫",
    "villager": "平民",
}
ROLE_HINTS = {
    "werewolf": "夜晚与狼队友一起选择目标，白天隐藏好自己的身份",
    "seer": "每晚可以查验一名玩家的身份",
    "witch": "拥有一瓶解药和一瓶毒药，各只能使用一次",
    "villager": "没有特殊能力，靠发言和推理找出狼人",
}
# 板子：人数（不含主持人）→ 身份列表
BOARDS: dict[int, list[str]] = {
    6: ["werewolf", "werewolf", "seer", "witch", "villager", "villager"],
    7: ["werewolf", "werewolf", "seer", "witch", "villager", "villager", "villager"],
    8: [
        "werewolf",
        "werewolf",
        "werewolf",
        "seer",
        "witch",
        "villager",
        "villager",
        "villager",
    ],
}
BOARD_MIN = min(BOARDS)
BOARD_MAX = max(BOARDS)
PHASE_NAMES = {
    "night": "夜晚",
    "day": "白天发言",
    "voting": "投票",
    "finished": "结算",
}
WINNER_NAMES = {"werewolf": "狼人阵营获胜", "villager": "好人阵营获胜"}
MIN_TIMER_SECONDS = 10
MAX_TIMER_SECONDS = 600


class GameError(Exception):
    """玩法错误：由上层转成 error 消息返回给客户端。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def now_ms() -> int:
    """当前毫秒时间戳；测试中可 monkeypatch。"""
    return int(time.time() * 1000)


def _set_phase(game: dict[str, Any], phase: str) -> None:
    game["phase"] = phase
    # 阶段切换时清掉上一阶段的倒计时，避免误用
    game["timer"] = None


def start_game(
    player_ids: list[str],
    host_id: str,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """发身份并进入夜晚。房主是主持人，不分配身份。"""
    config = config or {}
    role_players = [pid for pid in player_ids if pid != host_id]
    count = len(role_players)
    if count < BOARD_MIN:
        raise GameError(
            "NEED_MORE_PLAYERS",
            f"狼人杀需要 {BOARD_MIN}~{BOARD_MAX} 名玩家（不含主持人），当前 {count} 名",
        )
    board_size = config.get("boardSize")
    if board_size is None:
        board_size = count
    if (
        isinstance(board_size, bool)
        or not isinstance(board_size, int)
        or board_size not in BOARDS
    ):
        raise GameError(
            "BOARD_UNAVAILABLE",
            f"支持 {BOARD_MIN}~{BOARD_MAX} 人局（不含主持人），当前 {count} 名玩家",
        )
    if count != board_size:
        raise GameError(
            "BOARD_SIZE_MISMATCH",
            f"{board_size} 人局需要 {board_size} 名玩家（不含主持人），当前 {count} 名",
        )
    roles = list(BOARDS[board_size])
    random.shuffle(roles)
    return {
        "hostId": host_id,
        "phase": "night",
        "boardSize": board_size,
        "rolePlayers": role_players,
        "roles": dict(zip(role_players, roles)),
        "eliminated": [],
        "lastEliminated": None,
        "round": 1,
        "winner": None,
        "timer": None,
    }


def _alive_ids(game: dict[str, Any]) -> list[str]:
    eliminated = set(game["eliminated"])
    return [pid for pid in game["rolePlayers"] if pid not in eliminated]


def _check_winner(game: dict[str, Any]) -> str | None:
    alive = _alive_ids(game)
    wolves = sum(1 for pid in alive if game["roles"][pid] == "werewolf")
    good = len(alive) - wolves
    if wolves == 0:
        return "villager"
    if wolves >= good:
        return "werewolf"
    return None


def sync_roster(game: dict[str, Any], player_ids: list[str], host_id: str) -> str:
    """主动退出/接任主持人的身份保留在记录中，但不再参与胜负或投票。"""
    game["hostId"] = host_id
    present = set(player_ids)
    for pid in game["rolePlayers"]:
        if (pid not in present or pid == host_id) and pid not in game["eliminated"]:
            game["eliminated"].append(pid)
    winner = _check_winner(game)
    if winner:
        game["winner"] = winner
        _set_phase(game, "finished")
    return game["phase"]


def _require_host(game: dict[str, Any], player_id: str) -> None:
    if player_id != game["hostId"]:
        raise GameError("NOT_HOST", "只有主持人（房主）可以操作狼人杀流程")


def _timer_view(timer: dict[str, Any] | None) -> dict[str, Any] | None:
    if not timer:
        return None
    now = now_ms()
    if timer["running"] and timer.get("endsAt") is not None:
        remaining = max(0, timer["endsAt"] - now)
    else:
        remaining = max(0, int(timer.get("remainingMs", 0)))
    return {
        "running": bool(timer["running"]),
        "totalSeconds": timer["totalSeconds"],
        "remainingMs": remaining,
        "endsAt": timer["endsAt"] if timer["running"] else None,
        "serverNow": now,
    }


def apply_action(
    game: dict[str, Any],
    player_ids: list[str],
    player_id: str,
    action: Any,
    payload: dict[str, Any],
) -> str:
    """主持人动作：阶段推进、计时器、投票结果。返回新的阶段。"""
    _require_host(game, player_id)
    if game.get("winner"):
        raise GameError("GAME_FINISHED", "本局已结束，请重新开始")
    phase = game["phase"]

    if action == "phase.next":
        if phase == "night":
            _set_phase(game, "day")
        elif phase == "day":
            _set_phase(game, "voting")
        elif phase == "voting":
            raise GameError("NEED_VOTE_RESULT", "请先选择投票出局的玩家，或宣布无人出局")
        else:
            raise GameError("GAME_FINISHED", "本局已结束，请重新开始")
        return game["phase"]

    if action == "vote.result":
        if phase != "voting":
            raise GameError("NOT_VOTING", "当前不在投票阶段")
        target = payload.get("targetId")
        if target is None:
            game["lastEliminated"] = None
            game["round"] += 1
            _set_phase(game, "night")
            return game["phase"]
        if not isinstance(target, str) or target not in game["roles"]:
            raise GameError("INVALID_TARGET", "请选择一名在场玩家")
        if target in game["eliminated"]:
            raise GameError("TARGET_ELIMINATED", "该玩家已经出局")
        game["eliminated"].append(target)
        game["lastEliminated"] = target
        winner = _check_winner(game)
        if winner:
            game["winner"] = winner
            _set_phase(game, "finished")
        else:
            game["round"] += 1
            _set_phase(game, "night")
        return game["phase"]

    if action == "timer.start":
        seconds = payload.get("seconds")
        if (
            isinstance(seconds, bool)
            or not isinstance(seconds, int)
            or not (MIN_TIMER_SECONDS <= seconds <= MAX_TIMER_SECONDS)
        ):
            raise GameError(
                "INVALID_SECONDS",
                f"倒计时需要在 {MIN_TIMER_SECONDS}~{MAX_TIMER_SECONDS} 秒之间",
            )
        if phase == "finished":
            raise GameError("GAME_FINISHED", "本局已结束，请重新开始")
        game["timer"] = {
            "running": True,
            "totalSeconds": seconds,
            "endsAt": now_ms() + seconds * 1000,
            "remainingMs": seconds * 1000,
        }
        return phase

    if action == "timer.pause":
        timer = game.get("timer")
        if not timer or not timer["running"]:
            raise GameError("NO_TIMER", "当前没有运行中的倒计时")
        timer["remainingMs"] = max(0, timer["endsAt"] - now_ms())
        timer["running"] = False
        timer["endsAt"] = None
        return phase

    if action == "timer.resume":
        timer = game.get("timer")
        if not timer or timer["running"] or timer.get("remainingMs", 0) <= 0:
            raise GameError("NO_TIMER", "没有可以继续的倒计时")
        timer["running"] = True
        timer["endsAt"] = now_ms() + timer["remainingMs"]
        return phase

    if action == "timer.clear":
        game["timer"] = None
        return phase

    raise GameError("UNKNOWN_ACTION", f"不支持的玩法动作：{action}")


def public_snapshot(
    game: dict[str, Any],
    phase: str,
    viewer_id: str | None = None,
    is_host: bool = False,
) -> dict[str, Any]:
    """按视角生成快照：玩家只看到自己的身份，主持人看到全场身份。"""
    roles: dict[str, str] = game.get("roles", {})
    alive = _alive_ids(game)
    role = roles.get(viewer_id) if viewer_id and not is_host else None
    snapshot: dict[str, Any] = {
        "boardSize": game["boardSize"],
        "phase": game["phase"],
        "phaseName": PHASE_NAMES.get(game["phase"], game["phase"]),
        "round": game["round"],
        "winner": game.get("winner"),
        "winnerName": WINNER_NAMES.get(game["winner"]) if game.get("winner") else None,
        "eliminated": list(game.get("eliminated", [])),
        "lastEliminated": game.get("lastEliminated"),
        "rolePlayers": list(game.get("rolePlayers", [])),
        "aliveIds": alive,
        "timer": _timer_view(game.get("timer")),
        "yourRole": role,
        "yourRoleName": ROLE_NAMES.get(role) if role else None,
        "yourRoleHint": ROLE_HINTS.get(role) if role else None,
    }
    if is_host:
        snapshot["roles"] = [
            {
                "playerId": pid,
                "role": roles[pid],
                "roleName": ROLE_NAMES[roles[pid]],
            }
            for pid in game.get("rolePlayers", [])
        ]
        counts: dict[str, int] = {}
        for role_key in game.get("roles", {}).values():
            counts[role_key] = counts.get(role_key, 0) + 1
        snapshot["roleCounts"] = counts
    return snapshot
