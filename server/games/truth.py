"""真心话大冒险玩法：纯逻辑，不依赖 WebSocket。

规则：
- 内置题库按场景分为 家庭 / 同学聚会 / 好友爽玩 / 暧昧 / 破冰新人类 / 职场同事 / 情侣 / 节日聚会 八类，另提供“混合类”把全部题目混在一起抽。
- 服务端持有题目牌堆（内置题库 + 房间内自定义题目），抽过的题不会重复抽到。
- 任意玩家都可以抽卡；某类题目抽完后自动重置该类题目的使用记录并重新洗牌。
- 自定义题目只在当前房间生效，不写回题库文件，且在任何题库分类下都能抽到。
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

KINDS = ("truth", "dare")
KIND_NAMES = {"truth": "真心话", "dare": "大冒险"}

# 题目所属场景分类（写入 questions.json 的 category 字段）
CATEGORIES = ("family", "classmate", "friends", "crush", "icebreaker", "workplace", "couple", "holiday")
CATEGORY_NAMES = {
    "family": "家庭类",
    "classmate": "同学聚会类",
    "friends": "好友爽玩类",
    "crush": "暧昧类",
    "icebreaker": "破冰新人类",
    "workplace": "职场同事类",
    "couple": "情侣类",
    "holiday": "节日聚会类",
}
# 混合类不是一个题目标签，而是“全部分类混抽”的牌堆选项
MIXED = "mixed"
MIXED_NAME = "混合类"
PACKS = (MIXED, *CATEGORIES)
PACK_NAMES = {MIXED: MIXED_NAME, **CATEGORY_NAMES}

MIN_PLAYERS = 2
MIN_QUESTION_LENGTH = 2
MAX_QUESTION_LENGTH = 60
HISTORY_LIMIT = 10

_QUESTION_PATH = Path(__file__).resolve().parent.parent / "data" / "questions.json"


class GameError(Exception):
    """玩法错误：由上层转成 error 消息返回给客户端。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def normalize_category(category: Any) -> str:
    """校验题库分类；缺省视为混合类，非法值抛 INVALID_CATEGORY。"""
    if category is None:
        return MIXED
    if not isinstance(category, str) or category not in PACKS:
        raise GameError("INVALID_CATEGORY", "请选择有效的题库分类")
    return category


def normalize_question(item: Any) -> dict[str, str] | None:
    """校验一条题目；非法返回 None。缺少 category 的旧题目归入混合类（任意分类都可抽到）。"""
    if not isinstance(item, dict):
        return None
    kind = item.get("kind")
    text = item.get("text")
    if kind not in KINDS or not isinstance(text, str):
        return None
    cleaned = text.strip()
    if not (MIN_QUESTION_LENGTH <= len(cleaned) <= MAX_QUESTION_LENGTH):
        return None
    raw_category = item.get("category")
    category = raw_category if raw_category in CATEGORIES else MIXED
    return {"kind": kind, "text": cleaned, "category": category}


def load_questions() -> list[dict[str, str]]:
    """读取内置题库；文件缺失或格式错误时返回空列表（不抛异常）。"""
    try:
        raw = json.loads(_QUESTION_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(raw, list):
        return []
    result: list[dict[str, str]] = []
    for item in raw:
        question = normalize_question(item)
        if question is not None:
            result.append(question)
    return result


def _pack_stats(questions: list[dict[str, str]]) -> dict[str, dict[str, int]]:
    """统计每个题库分类下真心话/大冒险的题量，供前端展示分类选择。"""
    stats: dict[str, dict[str, int]] = {
        pack: {"truth": 0, "dare": 0, "total": 0} for pack in PACKS
    }
    for question in questions:
        kind = question["kind"]
        category = question["category"]
        stats[MIXED][kind] += 1
        stats[MIXED]["total"] += 1
        if category in CATEGORIES:
            stats[category][kind] += 1
            stats[category]["total"] += 1
    return stats


def start_game(
    player_ids: list[str],
    host_id: str,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """初始化一局真心话大冒险：按分类筛选题库、洗牌并清空使用记录。"""
    if len(player_ids) < MIN_PLAYERS:
        raise GameError("NEED_MORE_PLAYERS", "至少需要 2 名玩家才能开始")
    config = config or {}
    category = normalize_category(config.get("category", MIXED))
    source = config.get("questions")
    if source is None:
        source = load_questions()
    if not isinstance(source, list):
        source = []

    normalized: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in source:
        question = normalize_question(item)
        if question is None:
            continue
        key = (question["kind"], question["text"])
        if key in seen:
            continue
        seen.add(key)
        normalized.append(question)

    pack_stats = _pack_stats(normalized)

    deck: list[dict[str, Any]] = []
    for question in normalized:
        # 指定分类时只抽该分类 + 混合类（含旧题目与自定义题）；混合类包含全部
        if category != MIXED and question["category"] not in (category, MIXED):
            continue
        deck.append(
            {
                "id": f"q{len(deck) + 1}",
                "kind": question["kind"],
                "category": question["category"],
                "text": question["text"],
                "custom": False,
            }
        )
    if not deck:
        raise GameError("NO_QUESTIONS", "题库为空，请先添加题目")
    random.shuffle(deck)
    return {
        "hostId": host_id,
        "category": category,
        "categoryName": PACK_NAMES[category],
        "packStats": pack_stats,
        "deck": deck,
        "usedIds": [],
        "current": None,
        "history": [],
        "customSeq": 0,
    }


def _pick(game: dict[str, Any], kind: str) -> dict[str, Any] | None:
    used = set(game["usedIds"])
    candidates = [
        q
        for q in game["deck"]
        if q["id"] not in used and (kind == "any" or q["kind"] == kind)
    ]
    if not candidates:
        # 该范围已抽完：重置该范围的使用记录后重新抽
        reset_ids = {
            q["id"] for q in game["deck"] if kind == "any" or q["kind"] == kind
        }
        game["usedIds"] = [i for i in game["usedIds"] if i not in reset_ids]
        used = set(game["usedIds"])
        candidates = [
            q
            for q in game["deck"]
            if q["id"] not in used and (kind == "any" or q["kind"] == kind)
        ]
    if not candidates:
        return None
    return random.choice(candidates)


def apply_action(
    game: dict[str, Any],
    player_ids: list[str],
    player_id: str,
    action: Any,
    payload: dict[str, Any],
) -> str:
    """执行抽卡/添加题目，返回阶段（始终为 playing）。"""
    if action == "draw":
        kind = payload.get("kind", "any")
        if kind not in (*KINDS, "any"):
            raise GameError("INVALID_KIND", "请选择真心话或大冒险")
        question = _pick(game, kind)
        if question is None:
            raise GameError("NO_QUESTIONS", "该类型暂无可抽的题目")
        game["usedIds"].append(question["id"])
        game["current"] = {
            "id": question["id"],
            "kind": question["kind"],
            "kindName": KIND_NAMES[question["kind"]],
            "category": question["category"],
            "categoryName": None
            if question["custom"]
            else PACK_NAMES.get(question["category"], MIXED_NAME),
            "text": question["text"],
            "custom": question["custom"],
            "byPlayerId": player_id,
        }
        game["history"].append(
            {
                "kind": question["kind"],
                "text": question["text"],
                "byPlayerId": player_id,
            }
        )
        return "playing"

    if action == "add":
        kind = payload.get("kind")
        if kind not in KINDS:
            raise GameError("INVALID_KIND", "请选择真心话或大冒险")
        text = payload.get("text")
        cleaned = text.strip() if isinstance(text, str) else ""
        if not (MIN_QUESTION_LENGTH <= len(cleaned) <= MAX_QUESTION_LENGTH):
            raise GameError(
                "INVALID_QUESTION",
                f"题目需要 {MIN_QUESTION_LENGTH}~{MAX_QUESTION_LENGTH} 个字",
            )
        if any(q["kind"] == kind and q["text"] == cleaned for q in game["deck"]):
            raise GameError("DUPLICATE_QUESTION", "该题目已在当前房间题库中")
        game["customSeq"] += 1
        game["deck"].append(
            {
                "id": f"c{game['customSeq']}",
                "kind": kind,
                # 自定义题跟随当前房间题库分类，保证在任何分类下都能抽到
                "category": game.get("category", MIXED),
                "text": cleaned,
                "custom": True,
            }
        )
        return "playing"

    raise GameError("UNKNOWN_ACTION", f"不支持的玩法动作：{action}")


def public_snapshot(
    game: dict[str, Any],
    phase: str,
    viewer_id: str | None = None,
    is_host: bool = False,
) -> dict[str, Any]:
    """可广播的快照：只给剩余数量、当前题库与最近记录，不暴露整副牌堆。"""
    used = set(game.get("usedIds", []))
    deck = game.get("deck", [])
    counts: dict[str, dict[str, Any]] = {}
    for kind in KINDS:
        items = [q for q in deck if q["kind"] == kind]
        counts[kind] = {
            "kind": kind,
            "kindName": KIND_NAMES[kind],
            "total": len(items),
            "remaining": sum(1 for q in items if q["id"] not in used),
        }
    history = game.get("history", [])
    pack = game.get("category", MIXED)
    pack_stats = game.get("packStats", {})
    packs = [
        {
            "key": key,
            "name": PACK_NAMES[key],
            "truth": pack_stats.get(key, {}).get("truth", 0),
            "dare": pack_stats.get(key, {}).get("dare", 0),
            "total": pack_stats.get(key, {}).get("total", 0),
        }
        for key in PACKS
    ]
    return {
        "pack": pack,
        "packName": PACK_NAMES.get(pack, MIXED_NAME),
        "packs": packs,
        "counts": counts,
        "current": game.get("current"),
        "history": history[-HISTORY_LIMIT:],
        "historyCount": len(history),
        "customCount": sum(1 for q in deck if q.get("custom")),
    }
