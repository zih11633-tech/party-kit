"""可选的败方挑战：每个玩家每局只能抽取一次，允许跳过。"""
import random

from . import truth


def validate_enabled(value):
    if type(value) is not bool:
        raise truth.GameError("INVALID_CONFIG", "联动开关必须为布尔值")
    return value


def prepare(game, player_ids):
    if game["truthDare"]:
        for player_id in player_ids:
            game["challenges"].setdefault(player_id, {"playerId": player_id, "status": "pending"})


def set_enabled(game, value, loser_ids):
    game["truthDare"] = validate_enabled(value)
    prepare(game, loser_ids)


def choose(game, player_id, payload):
    if not game["truthDare"] or not game["challenges"]:
        raise truth.GameError("CHALLENGE_UNAVAILABLE", "当前未启用联动或没有待选挑战")
    challenge = game["challenges"].get(player_id)
    if challenge is None:
        raise truth.GameError("NOT_LOSER", "只有本局失败的玩家可以选择")
    if challenge["status"] != "pending":
        raise truth.GameError("CHALLENGE_UNAVAILABLE", "本局已经选择过挑战")
    kind = payload.get("kind")
    if kind == "skip":
        challenge["status"] = "skipped"
        return
    if kind not in ("truth", "dare"):
        raise truth.GameError("INVALID_KIND", "请选择真心话、大冒险或跳过")
    questions = [q for q in truth.load_questions() if q["kind"] == kind]
    if not questions:
        raise truth.GameError("NO_QUESTIONS", "该类型暂无题目，可以跳过")
    challenge.update(status="drawn", kind=kind, text=random.choice(questions)["text"])
