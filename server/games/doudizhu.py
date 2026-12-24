"""三人好友房斗地主（休闲玩法，无货币或积分投注）。"""
from __future__ import annotations

from collections import Counter
import random
from typing import Any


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


def start_game(player_ids, host_id, config=None):
    if len(player_ids) != 3:
        raise GameError("NEED_THREE_PLAYERS", "斗地主需要正好三名玩家")
    deck = list(range(54))
    random.shuffle(deck)
    return {
        "order": list(player_ids), "hands": {p: sorted(deck[i*17:(i+1)*17]) for i, p in enumerate(player_ids)},
        "bottom": deck[51:], "stage": "bidding", "currentPlayerId": random.choice(player_ids),
        "bids": [], "landlordId": None, "lastPlay": None, "passes": 0,
        "winnerIds": [], "winnerSide": None,
    }


def advance(game, player):
    order = game["order"]
    game["currentPlayerId"] = order[(order.index(player) + 1) % 3]


def apply_action(game, player_ids, player_id, action, payload):
    if player_id != game["currentPlayerId"]:
        raise GameError("NOT_YOUR_TURN", "还没轮到你操作")
    if game["stage"] == "bidding":
        value = payload.get("bid")
        high = max((b["bid"] for b in game["bids"]), default=0)
        if action != "bid" or type(value) is not int or value not in (0, 1, 2, 3) or (value and value <= high):
            raise GameError("INVALID_BID", "请选择不叫或高于当前叫分的分值")
        game["bids"].append({"playerId": player_id, "bid": value})
        if value == 3 or len(game["bids"]) == 3:
            best = max(game["bids"], key=lambda b: b["bid"])
            if best["bid"] == 0:
                # 全员不叫重新发牌。
                replacement = start_game(player_ids, player_id)
                game.clear()
                game.update(replacement)
                return "playing"
            landlord = best["playerId"]
            game["landlordId"] = landlord
            game["hands"][landlord] = sorted(game["hands"][landlord] + game["bottom"])
            game["stage"] = "cards"
            game["currentPlayerId"] = landlord
        else:
            advance(game, player_id)
        return "playing"
    if game["stage"] != "cards":
        raise GameError("GAME_NOT_PLAYING", "本局已结束")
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
    if not game["hands"][player_id]:
        landlord_won = player_id == game["landlordId"]
        game["winnerSide"] = "landlord" if landlord_won else "farmers"
        game["winnerIds"] = [p for p in player_ids if (p == game["landlordId"]) == landlord_won]
        game["stage"] = "finished"
        game["currentPlayerId"] = None
        return "finished"
    advance(game, player_id)
    return "playing"


def public_snapshot(game, phase, viewer_id=None, is_host=False):
    # 房主同样不能看到其他玩家手牌；底牌仅在地主确定后公开。
    return {
        "stage": game["stage"], "currentPlayerId": game["currentPlayerId"],
        "landlordId": game["landlordId"], "bids": game["bids"],
        "myHand": game["hands"].get(viewer_id, []),
        "handCounts": {p: len(cards) for p, cards in game["hands"].items()},
        "bottom": game["bottom"] if game["landlordId"] else [],
        "lastPlay": game["lastPlay"], "winnerIds": game["winnerIds"], "winnerSide": game["winnerSide"],
    }
