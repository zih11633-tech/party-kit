"""狼人杀身份分发助手：自由角色牌堆、可选经典规则、主持辅助。

定位是线下面对面游玩的辅助工具：
- 房主可选参与发牌；参与时与其他玩家一样只看到自己的身份。
- 独立主持人才可看到全场身份。自由牌堆不自动判断胜负。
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
MAX_ROLE_PLAYERS = 24
MAX_ROLE_NAME_LENGTH = 16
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


def _custom_deck(raw: Any, count: int) -> tuple[list[str], dict[str, str], list[dict[str, Any]]]:
    """只接受名称、正整数数量。返回牌堆、独立身份字典和规范化配置。"""
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_ROLE_PLAYERS:
        raise GameError("INVALID_ROLE_CONFIG", "请至少配置一种身份，最多 24 种")
    roles: list[str] = []
    names: dict[str, str] = {}
    cleaned: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            raise GameError("INVALID_ROLE_CONFIG", "身份配置格式有误")
        name = item.get("name")
        amount = item.get("count")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= MAX_ROLE_NAME_LENGTH:
            raise GameError("INVALID_ROLE_NAME", "身份名称需要 1~16 个字")
        name = name.strip()
        if name.casefold() in seen:
            raise GameError("DUPLICATE_ROLE", "相同身份请合并数量，不要重复添加")
        if isinstance(amount, bool) or not isinstance(amount, int) or not 1 <= amount <= MAX_ROLE_PLAYERS:
            raise GameError("INVALID_ROLE_COUNT", "身份数量需要是 1~24 的整数")
        if len(roles) + amount > MAX_ROLE_PLAYERS:
            raise GameError("ROLE_COUNT_MISMATCH", "身份总数不能超过 24")
        seen.add(name.casefold())
        key = f"custom_{len(names) + 1}"
        names[key] = name
        roles.extend([key] * amount)
        cleaned.append({"name": name, "count": amount})
    if len(roles) != count:
        raise GameError("ROLE_COUNT_MISMATCH", f"已配置 {len(roles)} 张身份牌，需要 {count} 张")
    return roles, names, cleaned


def start_game(
    player_ids: list[str],
    host_id: str,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """随机发牌；自由模式仅校验牌数，不限制角色阵营。"""
    config = config or {}
    host_participates = config.get("hostParticipates", False)
    if not isinstance(host_participates, bool):
        raise GameError("INVALID_HOST_MODE", "房主参与选项必须为布尔值")
    role_players = [pid for pid in player_ids if host_participates or pid != host_id]
    count = len(role_players)
    if not 1 <= count <= MAX_ROLE_PLAYERS:
        raise GameError("NEED_MORE_PLAYERS", "身份发牌支持 1~24 名参与者")
    custom = "roleConfig" in config
    if custom:
        roles, role_names, clean_config = _custom_deck(config["roleConfig"], count)
        setup = {"roleConfig": clean_config, "hostParticipates": host_participates}
    else:
        if count < BOARD_MIN:
            raise GameError(
                "NEED_MORE_PLAYERS",
                f"经典狼人杀需要 {BOARD_MIN}~{BOARD_MAX} 名参与者，当前 {count} 名",
            )
        board_size = config.get("boardSize", count)
        if isinstance(board_size, bool) or not isinstance(board_size, int) or board_size not in BOARDS:
            raise GameError("BOARD_UNAVAILABLE", f"经典牌型支持 {BOARD_MIN}~{BOARD_MAX} 人局")
        if count != board_size:
            raise GameError("BOARD_SIZE_MISMATCH", f"{board_size} 人局需要 {board_size} 名参与者，当前 {count} 名")
        roles = list(BOARDS[board_size])
        role_names = dict(ROLE_NAMES)
        setup = {"hostParticipates": host_participates}
    if custom:
        random.SystemRandom().shuffle(roles)
    else:
        random.shuffle(roles)
    return {
        "hostId": host_id,
        "hostParticipates": host_participates,
        "mode": "custom" if custom else "classic",
        "roleNames": role_names,
        "setup": setup,
        "phase": "night",
        "boardSize": count,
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
    if game.get("mode") == "custom":
        return None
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
        if (pid not in present or (pid == host_id and not game.get("hostParticipates"))) and pid not in game["eliminated"]:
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
    if game["phase"] == "finished":
        raise GameError("GAME_FINISHED", "本局已结束，请重新开始")
    phase = game["phase"]

    if action == "round.finish":
        _set_phase(game, "finished")
        return "finished"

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
    host_participates = bool(game.get("hostParticipates"))
    can_see_all = is_host and not host_participates
    custom = game.get("mode") == "custom"
    role_names = game.get("roleNames", ROLE_NAMES)
    role = roles.get(viewer_id) if viewer_id and not can_see_all else None
    snapshot: dict[str, Any] = {
        "boardSize": game["boardSize"],
        "mode": "custom" if custom else "classic",
        "hostParticipates": host_participates,
        "canSeeAll": can_see_all,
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
        "yourRoleName": role_names.get(role) if role else None,
        "yourRoleHint": ("请按本桌约定的身份规则进行" if custom else ROLE_HINTS.get(role)) if role else None,
    }
    if can_see_all:
        snapshot["roles"] = [
            {
                "playerId": pid,
                "role": roles[pid],
                "roleName": role_names[roles[pid]],
            }
            for pid in game.get("rolePlayers", [])
        ]
        counts: dict[str, int] = {}
        for role_key in game.get("roles", {}).values():
            counts[role_key] = counts.get(role_key, 0) + 1
        snapshot["roleCounts"] = counts
    return snapshot
