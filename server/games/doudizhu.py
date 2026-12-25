"""三人好友房斗地主（休闲玩法，仅好友房虚拟积分，无货币或投注）。"""
from __future__ import annotations

from collections import Counter
import random
import time
import uuid
from . import linkage

BID_MS = 10_000
ROB_MS = 10_000
DOUBLE_MS = 10_000
PLAY_MS = 20_000
AUTO_MS = 1_500
TIMED_ACTIONS = {"bid", "rob", "reveal", "double", "play", "pass"}


def now_ms():
    return int(time.time() * 1000)


class GameError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def rank(card: int) -> int:
    # 0..51: 3 到 2，每个点数 4 种花色；52/53 小王/大王。
    return card // 4 + 3 if card < 52 else card - 36


def consecutive(ranks):
    return ranks[-1] <= 14 and ranks == list(range(ranks[0], ranks[-1] + 1))


def classify(cards):
    """返回 (类型, 比较点数, 张数)。非法牌型返回 None。"""
    if not cards or len(set(cards)) != len(cards):
        return None
    counts = Counter(map(rank, cards))
    rs = sorted(counts)
    n = len(cards)
    groups = {k: sorted(r for r in rs if counts[r] == k) for k in range(1, 5)}
    if rs == [16, 17]:
        return ("rocket", 17, n)
    if len(rs) == 1:
        return ({1: "single", 2: "pair", 3: "triple", 4: "bomb"}[n], rs[0], n)
    if groups[3] and len(groups[3]) == 1 and n in (4, 5) and (
        (n == 4 and len(groups[1]) == 1) or (n == 5 and len(groups[2]) == 1)
    ):
        return ("triple_single" if n == 4 else "triple_pair", groups[3][0], n)
    for unit, minimum, name in [(1, 5, "straight"), (2, 3, "pairs"), (3, 2, "plane")]:
        if n == unit * len(rs) and len(rs) >= minimum and len(groups[unit]) == len(rs) and consecutive(rs):
            return (name, rs[-1], n)
    # 飞机带单/对：主体必须为连续三张，且翅膀不能再用主体点数。
    for width, name in [(4, "plane_single"), (5, "plane_pair")]:
        if n % width or n // width < 2:
            continue
        k = n // width
        for end in range(14, 3 + k - 2, -1):
            core = list(range(end - k + 1, end + 1))
            if core[0] < 3 or not all(counts[r] == 3 for r in core):
                continue
            rest = [v for r, v in counts.items() if r not in core]
            if (width == 4 and sum(rest) == k and all(v < 4 for v in rest)) or (
                width == 5 and len(rest) == k and all(v == 2 for v in rest)
            ):
                return (name, end, n)
    if len(groups[4]) == 1:
        core = groups[4][0]
        rest = [v for r, v in counts.items() if r != core]
        if n == 6 and sum(rest) == 2:
            return ("four_two", core, n)
        if n == 8 and rest == [2, 2]:
            return ("four_pairs", core, n)
    return None


def beats(new, old):
    if old is None:
        return True
    if old[0] == "rocket":
        return False
    if new[0] == "rocket":
        return True
    if new[0] == "bomb" and old[0] != "bomb":
        return True
    return new[0] == old[0] and new[2] == old[2] and new[1] > old[1]


def start_game(player_ids, host_id, config=None, previous=None, bot_ids=None):
    if len(player_ids) != 3:
        raise GameError("NEED_THREE_PLAYERS", "斗地主需要正好三名玩家")
    config = config or {}
    previous = previous or {}
    enabled = linkage.validate_enabled(config.get("truthDare", previous.get("truthDare", False)))
    level = config.get("aiLevel", previous.get("aiLevel", "hard"))
    if level not in ("normal", "hard", "inferno"):
        raise GameError("INVALID_CONFIG", "请选择普通、困难或炼狱")
    scores = previous.get("scores", {})
    bots = list(previous.get("botIds", []) if bot_ids is None else bot_ids)
    deck = list(range(54))
    random.shuffle(deck)
    game = {
        "order": list(player_ids), "hands": {p: sorted(deck[i*17:(i+1)*17]) for i, p in enumerate(player_ids)},
        "bottom": deck[51:], "stage": "bidding", "currentPlayerId": random.choice(player_ids),
        "bids": [], "landlordId": None, "lastPlay": None, "passes": 0,
        "winnerIds": [], "winnerSide": None,
        "scores": {p: scores.get(p, 0) for p in player_ids},
        "round": previous.get("round", 0) + 1,
        "baseScore": 1, "multiplier": 1, "multipliers": [],
        "doubles": {}, "playCounts": {p: 0 for p in player_ids},
        "roundScores": {}, "spring": None, "revealedId": None,
        "candidateId": None, "callerId": None, "robQueue": [], "robs": [],
        "truthDare": enabled, "aiLevel": level, "challenges": {},
        "autoPlayers": bots.copy(), "botIds": bots, "offlineAutoIds": [], "lastAutoAction": None,
    }
    reset_timer(game)
    return game


def reset_timer(game, now=None):
    """只在新回合/阶段或当前玩家取消托管时重新计时。"""
    stage = game["stage"]
    duration = {"bidding": BID_MS, "robbing": ROB_MS, "doubling": DOUBLE_MS, "cards": PLAY_MS}.get(stage, 0)
    if (stage == "cards" and game["currentPlayerId"] in [*game["autoPlayers"], *game.get("offlineAutoIds", [])]) or (stage in ("bidding","robbing") and game["currentPlayerId"] in [*game["botIds"], *game.get("offlineAutoIds", [])]):
        duration = AUTO_MS
    game["turnId"] = uuid.uuid4().hex if duration else None
    game["deadlineAt"] = (now_ms() if now is None else now) + duration if duration else None
    game["durationMs"] = duration


def expired(game, now=None):
    deadline = game.get("deadlineAt")
    return deadline is not None and (now_ms() if now is None else now) >= deadline


def cancel_auto(game, player_id):
    if game["stage"] != "cards" or player_id in game["botIds"] or player_id not in game["autoPlayers"]:
        raise GameError("NOT_AUTO", "当前没有托管可取消")
    game["autoPlayers"].remove(player_id)
    if game["currentPlayerId"] == player_id:
        reset_timer(game)


def expire_turn(game, player_ids, now=None):
    """服务端超时动作，复用实际出牌校验与结算逻辑。"""
    now = now_ms() if now is None else now
    stage = game["stage"]
    due = expired(game, now)
    offline_pending = [p for p in game.get("offlineAutoIds", []) if p not in game["doubles"]] if stage == "doubling" else []
    if not due and not offline_pending:
        return None
    actor = game["currentPlayerId"]
    before_turn = game["turnId"]
    if stage == "doubling":
        actors = [p for p in player_ids if p not in game["doubles"]] if due else offline_pending
        phase = "playing"
        for p in actors:
            phase = _apply_action(game, player_ids, p, "double", {"factor": 1})
        action = "double"
    else:
        actors = [actor]
        if stage == "bidding":
            from .doudizhu_ai import choose_bid
            bid = choose_bid(game["hands"][actor], len(game["bids"]) == 2, game.get("aiLevel", "hard")) if actor in [*game["botIds"], *game.get("offlineAutoIds", [])] else 0
            action, payload = "bid", {"bid": bid}
        elif stage == "robbing":
            from .doudizhu_ai import choose_rob
            rob = choose_rob(game["hands"][actor], game.get("aiLevel", "hard")) if actor in [*game["botIds"], *game.get("offlineAutoIds", [])] else False
            action, payload = "rob", {"rob": rob}
        elif stage == "cards":
            from .doudizhu_ai import choose_action
            if actor not in game["autoPlayers"] and actor not in game.get("offlineAutoIds", []):
                game["autoPlayers"].append(actor)
            action, payload = choose_action(game["hands"][actor], game["lastPlay"], actor, game["landlordId"],
                                            level=game.get("aiLevel", "hard"), counts={p: len(h) for p,h in game["hands"].items()})
        else:
            return None
        phase = _apply_action(game, player_ids, actor, action, payload)
    if stage != "doubling" or game["stage"] != "doubling":
        reset_timer(game, now)
    game["lastAutoAction"] = {"playerIds": actors, "action": action, "turnId": before_turn}
    if actor in [*game["botIds"], *game.get("offlineAutoIds", [])] and stage in ("bidding","robbing"):
        game["lastAutoAction"].update(payload)
    return phase


def advance(game, player):
    order = game["order"]
    game["currentPlayerId"] = order[(order.index(player) + 1) % 3]


def multiply(game, reason):
    game["multiplier"] *= 2
    game["multipliers"].append({"reason": reason, "factor": 2})


def assign_landlord(game, player):
    game["landlordId"] = player
    game["hands"][player] = sorted(game["hands"][player] + game["bottom"])
    game["stage"] = "doubling"
    game["doubles"] = {p:1 for p in game["botIds"]}
    game["currentPlayerId"] = None
    game["robQueue"] = []


def finish(game, player_ids, player_id):
    if game["stage"] == "finished":
        return "finished"
    landlord = game["landlordId"]
    landlord_won = player_id == landlord
    game["winnerSide"] = "landlord" if landlord_won else "farmers"
    game["winnerIds"] = [p for p in player_ids if (p == landlord) == landlord_won]
    farmers = [p for p in player_ids if p != landlord]
    if landlord_won and all(game["playCounts"][p] == 0 for p in farmers):
        game["spring"] = "spring"
        multiply(game, "spring")
    elif not landlord_won and game["playCounts"][landlord] == 1:
        game["spring"] = "anti_spring"
        multiply(game, "anti_spring")
    # 每位农民独立与地主结算，确保总分守恒。
    unit = game["baseScore"] * game["multiplier"] * game["doubles"].get(landlord, 1)
    deltas = {}
    for p in farmers:
        deltas[p] = (-1 if landlord_won else 1) * unit * game["doubles"].get(p, 1)
    deltas[landlord] = -sum(deltas.values())
    game["roundScores"] = deltas
    for p, delta in deltas.items():
        game["scores"][p] += delta
    game["stage"] = "finished"
    game["currentPlayerId"] = None
    linkage.prepare(game, [p for p in player_ids if p not in game["winnerIds"] and p not in game["botIds"]])
    return "finished"


def set_linkage(game, enabled):
    losers = [p for p in game["order"] if p not in game["winnerIds"] and p not in game["botIds"]] if game["stage"] == "finished" else []
    linkage.set_enabled(game, enabled, losers)


def choose_challenge(game, player_id, payload):
    linkage.choose(game, player_id, payload)


def apply_action(game, player_ids, player_id, action, payload):
    stage = game["stage"]
    if action == "auto.cancel":
        cancel_auto(game, player_id)
        return "playing"
    if stage == "cards" and player_id in game["autoPlayers"]:
        raise GameError("AUTO_ACTIVE", "请先取消托管再手动出牌")
    phase = _apply_action(game, player_ids, player_id, action, payload)
    # 加倍是全员同时选择，部分玩家选择后不得刷新全场截止时间。
    if stage != "doubling" or game["stage"] != "doubling":
        reset_timer(game)
    game["lastAutoAction"] = None
    return phase


def _apply_action(game, player_ids, player_id, action, payload):
    stage = game["stage"]
    if stage == "finished":
        raise GameError("GAME_NOT_PLAYING", "本局已结束")
    if action == "reveal":
        if stage != "bidding" or game["landlordId"] is not None:
            raise GameError("INVALID_STAGE", "只能在叫地主阶段明牌")
        game["revealedId"] = player_id
        game["baseScore"] = 1
        multiply(game, "reveal")
        assign_landlord(game, player_id)
        return "playing"
    if stage == "doubling":
        factor = payload.get("factor")
        if action != "double" or type(factor) is not int or factor not in (1, 2, 4):
            raise GameError("INVALID_DOUBLE", "请选择不加倍、加倍或超级加倍")
        if player_id in game["doubles"]:
            raise GameError("ALREADY_DOUBLED", "本局已选择加倍方式")
        game["doubles"][player_id] = factor
        if len(game["doubles"]) == len(player_ids):
            game["stage"] = "cards"
            game["currentPlayerId"] = game["landlordId"]
        return "playing"
    if player_id != game["currentPlayerId"]:
        raise GameError("NOT_YOUR_TURN", "还没轮到你操作")
    if stage == "bidding":
        value = payload.get("bid")
        if action != "bid" or type(value) is not int or value not in (0, 1, 2, 3):
            raise GameError("INVALID_BID", "请选择不叫或叫分")
        game["bids"].append({"playerId": player_id, "bid": value})
        if value:
            game["baseScore"] = value
            if value == 3:
                assign_landlord(game, player_id)
            else:
                # 首位叫地主后，另外两人依座次抢；被抢过，首叫者有一次最终反抢机会。
                game["candidateId"] = game["callerId"] = player_id
                game["stage"] = "robbing"
                order = game["order"]
                index = order.index(player_id)
                game["robQueue"] = [order[(index+i) % 3] for i in (1, 2)]
                game["currentPlayerId"] = game["robQueue"][0]
        elif len(game["bids"]) == 3:
            replacement = start_game(player_ids, player_id, previous=game)
            replacement["round"] = game["round"]
            replacement["offlineAutoIds"] = list(game.get("offlineAutoIds", []))
            game.clear()
            game.update(replacement)
        else:
            advance(game, player_id)
        return "playing"
    if stage == "robbing":
        rob = payload.get("rob")
        if action != "rob" or type(rob) is not bool:
            raise GameError("INVALID_ROB", "请选择抢地主或不抢")
        game["robs"].append({"playerId": player_id, "rob": rob})
        if rob:
            game["candidateId"] = player_id
            multiply(game, "rob")
        game["robQueue"].pop(0)
        if not game["robQueue"] and player_id != game["callerId"] and game["candidateId"] != game["callerId"]:
            game["robQueue"].append(game["callerId"])
        if game["robQueue"]:
            game["currentPlayerId"] = game["robQueue"][0]
        else:
            assign_landlord(game, game["candidateId"])
        return "playing"
    if stage != "cards":
        raise GameError("INVALID_STAGE", "当前不能出牌")
    if action == "pass":
        if game["lastPlay"] is None:
            raise GameError("CANNOT_PASS", "首出必须出牌")
        game["passes"] += 1
        advance(game, player_id)
        if game["passes"] == 2:
            game["lastPlay"] = None
            game["passes"] = 0
        return "playing"
    if action != "play":
        raise GameError("UNKNOWN_ACTION", "请选择出牌或不出")
    cards = payload.get("cards")
    hand = game["hands"][player_id]
    if not isinstance(cards, list) or not cards or len(cards) > len(hand) or any(type(c) is not int or c not in hand for c in cards) or len(set(cards)) != len(cards):
        raise GameError("INVALID_CARDS", "请选择自己手中不重复的牌")
    shape = classify(cards)
    if shape is None:
        raise GameError("INVALID_COMBINATION", "这不是合法牌型")
    if not beats(shape, game["lastPlay"]["shape"] if game["lastPlay"] else None):
        raise GameError("CANNOT_BEAT", "所选牌无法压过上家")
    game["hands"][player_id] = [c for c in hand if c not in cards]
    game["lastPlay"] = {"playerId": player_id, "cards": sorted(cards), "shape": shape}
    game["passes"] = 0
    game["playCounts"][player_id] += 1
    if shape[0] in ("bomb", "rocket"):
        multiply(game, shape[0])
    if not game["hands"][player_id]:
        return finish(game, player_ids, player_id)
    advance(game, player_id)
    return "playing"


def public_snapshot(game, phase, viewer_id=None, is_host=False):
    # 房主同样不能看到其他玩家手牌；底牌仅在地主确定后公开。
    return {
        "stage": game["stage"], "currentPlayerId": game["currentPlayerId"], "aiLevel": game.get("aiLevel", "hard"),
        "landlordId": game["landlordId"], "bids": game["bids"],
        "myHand": game["hands"].get(viewer_id, []),
        "handCounts": {p: len(cards) for p, cards in game["hands"].items()},
        "bottom": game["bottom"] if game["landlordId"] else [],
        "lastPlay": game["lastPlay"], "winnerIds": game["winnerIds"], "winnerSide": game["winnerSide"],
        "round": game["round"], "scores": game["scores"], "roundScores": game["roundScores"],
        "baseScore": game["baseScore"], "multiplier": game["multiplier"], "multipliers": game["multipliers"],
        "doubles": game["doubles"], "spring": game["spring"],
        "candidateId": game["candidateId"], "robs": game["robs"], "revealedId": game["revealedId"],
        "revealedHand": game["hands"][game["revealedId"]] if game["revealedId"] else [],
        "truthDare": game["truthDare"], "challenges": list(game["challenges"].values()),
        "turnId": game["turnId"], "deadlineAt": game["deadlineAt"], "durationMs": game["durationMs"],
        "serverNow": now_ms(), "autoPlayers": game["autoPlayers"], "botIds": game["botIds"], "offlineAutoIds": game.get("offlineAutoIds", []), "lastAutoAction": game["lastAutoAction"],
    }
