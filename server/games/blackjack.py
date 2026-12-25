"""聚会 21 点：服务端发牌、固定娱乐积分、可选轮值庄家。无下注或真钱。"""
from __future__ import annotations

import random
import time
import uuid

from . import linkage

MAX_PLAYERS = 12
DEFAULT_CAPACITY = 6
PLAYER_MS = 20_000
AI_MS = 1_500
AI_DEALER = "ai_dealer"
TIMED_ACTIONS = {"hit", "stand", "split", "double", "surrender"}


class GameError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def now_ms():
    return int(time.time() * 1000)


def rank(card):
    return card % 13 + 1


def points(cards):
    ranks = [rank(c) for c in cards]
    total = sum(min(r, 10) for r in ranks)
    if 1 in ranks and total + 10 <= 21:
        total += 10
    return total


def natural(hand):
    return not hand.get("split", False) and len(hand["cards"]) == 2 and points(hand["cards"]) == 21


def make_hand(cards, split=False):
    hand = {"cards": cards, "split": split, "factor": 1, "status": "playing", "delta": None, "result": None}
    if points(cards) == 21:
        hand["status"] = "stood"
    return hand


def draw(game):
    return game["shoe"].pop()


def reset_timer(game, now=None):
    duration = 0 if game["stage"] == "finished" else (
        AI_MS if game["currentPlayerId"] in [AI_DEALER, *game.get("botIds", []), *game.get("offlineAutoIds", [])] else PLAYER_MS
    )
    game["durationMs"] = duration
    game["deadlineAt"] = (now_ms() if now is None else now) + duration if duration else None
    game["turnId"] = uuid.uuid4().hex if duration else None


def advance(game):
    for p in game["order"]:
        for i, hand in enumerate(game["hands"][p]):
            if hand["status"] == "playing":
                game.update(stage="players",currentPlayerId=p,currentHandIndex=i)
                return
    game.update(stage="dealer",currentPlayerId=game["dealerId"],currentHandIndex=None)


def start_game(player_ids, host_id, config=None, previous=None, bot_ids=None):
    config, previous = config or {}, previous or {}
    if not 1 <= len(player_ids) <= MAX_PLAYERS:
        raise GameError("INVALID_PLAYERS", "21 点支持 1～12 个牌桌座位")
    mode = config.get("dealerMode", previous.get("dealerMode", "ai" if len(player_ids) == 1 else "random"))
    if mode not in ("ai", "random", "rotate"):
        raise GameError("INVALID_CONFIG", "请选择 AI 庄家、随机庄家或真人轮庄")
    if mode != "ai" and len(player_ids) < 2:
        raise GameError("NEED_MORE_PLAYERS", "随机或轮流坐庄至少需要两个牌桌座位")
    enabled = linkage.validate_enabled(config.get("truthDare", previous.get("truthDare", False)))
    bots = list(bot_ids or [])
    humans = [p for p in player_ids if p not in bots]
    if not humans or len(set(bots)) != len(bots) or any(p not in player_ids for p in bots):
        raise GameError("INVALID_PLAYERS", "牌桌必须包含真人，AI 座位必须有效")
    dealer = AI_DEALER
    if mode == "random":
        dealer = random.choice(player_ids)
    elif mode == "rotate":
        prior = previous.get("dealerId")
        dealer = humans[(humans.index(prior)+1) % len(humans)] if prior in humans else humans[0]
    order = [p for p in player_ids if p != dealer]
    # 四副牌，每局重新洗牌；牌 ID 唯一，避免人数/分牌导致牌堆不足。
    shoe = list(range(52*4))
    random.shuffle(shoe)
    game = {"shoe": shoe, "dealerMode":mode, "dealerId":dealer, "order":order,
            "hands":{}, "dealerCards":[], "stage":"players", "currentPlayerId":None,
            "currentHandIndex":None, "scores":{p:previous.get("scores",{}).get(p,0) for p in [*player_ids,AI_DEALER]},
            "round":previous.get("round",0)+1,"roundScores":{},"truthDare":enabled,
            "challenges":{}, "lastAutoAction":None, "phase":"playing", "botIds":bots, "offlineAutoIds":[]}
    dealt = {p:[] for p in order}
    for _ in range(2):
        for p in order:
            dealt[p].append(draw(game))
        game["dealerCards"].append(draw(game))
    game["hands"] = {p:[make_hand(cs)] for p,cs in dealt.items()}
    if points(game["dealerCards"]) == 21:
        # 先进入庄家阶段再结算，让所有客户端收到正常开局状态。
        game.update(stage="dealer",currentPlayerId=dealer)
    else:
        advance(game)
    reset_timer(game)
    return game


def hand_actions(game, hand):
    if hand["status"] != "playing":
        return []
    cards = hand["cards"]
    actions = ["hit","stand"]
    if len(cards) == 2:
        actions.append("double")
        if not hand["split"]:
            actions.append("surrender")
            if rank(cards[0]) == rank(cards[1]):
                actions.append("split")
    return actions


def dealer_action(game):
    # 没有有效待比较手牌（全部爆牌、投降或天然21点）时庄家无需再摸牌。
    active = any(h["status"] not in ("bust","surrendered") and not natural(h)
                 for hs in game["hands"].values() for h in hs)
    return "hit" if active and points(game["dealerCards"]) < 17 else "stand"


def settle(game):
    if game["stage"] == "finished":
        return
    dealer_cards = game["dealerCards"]
    dealer_value = points(dealer_cards)
    dealer_natural = len(dealer_cards) == 2 and dealer_value == 21
    deltas = {}
    for p, hands in game["hands"].items():
        delta = 0
        for hand in hands:
            value = points(hand["cards"])
            unit = 2 * hand["factor"]
            if hand["status"] == "surrendered":
                result, change = "surrender", -1
            elif value > 21:
                result, change = "bust", -unit
            elif dealer_natural:
                result, change = ("push",0) if natural(hand) else ("loss",-unit)
            elif natural(hand):
                result, change = "blackjack", 3
            elif dealer_value > 21 or value > dealer_value:
                result, change = "win", unit
            elif value == dealer_value:
                result, change = "push", 0
            else:
                result, change = "loss", -unit
            hand["result"], hand["delta"] = result, change
            delta += change
        deltas[p] = delta
    dealer = game["dealerId"]
    deltas[dealer] = -sum(deltas.values())
    for p, delta in deltas.items():
        game["scores"][p] += delta
    game.update(stage="finished",phase="finished",currentPlayerId=None,currentHandIndex=None,roundScores=deltas)
    linkage.prepare(game, [p for p,d in deltas.items() if p != AI_DEALER and p not in game.get("botIds", []) and d < 0])


def _apply_action(game, player_id, action):
    if player_id != game["currentPlayerId"]:
        raise GameError("NOT_YOUR_TURN", "还没轮到你操作")
    if game["stage"] == "dealer":
        required = dealer_action(game)
        if action != required:
            raise GameError("INVALID_DEALER_ACTION", "庄家必须按规则要牌或停牌")
        if action == "hit":
            game["dealerCards"].append(draw(game))
            if points(game["dealerCards"]) >= 17:
                settle(game)
        else:
            settle(game)
        return
    if game["stage"] != "players":
        raise GameError("GAME_NOT_PLAYING", "本局已结束")
    i = game["currentHandIndex"]
    hands = game["hands"][player_id]
    hand = hands[i]
    if action not in hand_actions(game, hand):
        raise GameError("INVALID_ACTION", "当前手牌不允许该操作")
    if action == "split":
        a,b = hand["cards"]
        hands[i:i+1] = [make_hand([a,draw(game)],True),make_hand([b,draw(game)],True)]
        if rank(a) == 1:
            for h in hands:
                h["status"] = "stood"
    elif action == "stand":
        hand["status"] = "stood"
    elif action == "surrender":
        hand["status"] = "surrendered"
    else: # hit / double
        if action == "double":
            hand["factor"] = 2
        hand["cards"].append(draw(game))
        value = points(hand["cards"])
        if value > 21:
            hand["status"] = "bust"
        elif value == 21 or action == "double":
            hand["status"] = "stood"
    advance(game)


def apply_action(game, player_ids, player_id, action, payload):
    if game["stage"] == "finished":
        raise GameError("GAME_NOT_PLAYING", "本局已结束")
    _apply_action(game, player_id, action)
    game["lastAutoAction"] = None
    reset_timer(game)
    return game["phase"]


def ai_player_action(hand, dealer_up):
    """基于公开明牌与自身牌组的休闲启发式策略。仅在规则允许时分牌/加倍。"""
    cards = hand["cards"]
    rs = [rank(c) for c in cards]
    value = points(cards)
    hard_total = sum(min(r, 10) for r in rs)
    soft = value != hard_total
    up = min(rank(dealer_up), 10)
    if up == 1: up = 11
    allowed = hand_actions({}, hand)
    if "split" in allowed and (rs[0] in (1, 8) or
                                (rs[0] in (2,3,7) and 2 <= up <= 7) or
                                (rs[0] == 6 and 2 <= up <= 6) or
                                (rs[0] == 9 and up in (2,3,4,5,6,8,9))):
        return "split"
    if soft:
        if "double" in allowed and ((value in (13,14) and up in (5,6)) or
                                    (value in (15,16) and 4 <= up <= 6) or
                                    (value in (17,18) and 3 <= up <= 6)):
            return "double"
        return "stand" if value >= 19 or (value == 18 and up <= 8) else "hit"
    if "double" in allowed and ((value == 9 and 3 <= up <= 6) or
                                (value == 10 and up <= 9) or (value == 11 and up <= 10)):
        return "double"
    if "surrender" in allowed and (value == 16 and up in (9,10,11) or value == 15 and up == 10):
        return "surrender"
    if value >= 17 or 13 <= value <= 16 and up <= 6 or value == 12 and 4 <= up <= 6:
        return "stand"
    return "hit"


def expire_turn(game, player_ids, now=None):
    now = now_ms() if now is None else now
    if game["deadlineAt"] is None or now < game["deadlineAt"]:
        return None
    p = game["currentPlayerId"]
    if game["stage"] == "dealer":
        action = dealer_action(game)
    elif p in game.get("botIds", []) or p in game.get("offlineAutoIds", []):
        # 闲家只使用自己的当前手牌和公开的庄家明牌，不读取庄家暗牌或牌堆。
        hand = game["hands"][p][game["currentHandIndex"]]
        action = ai_player_action(hand, game["dealerCards"][0])
    else:
        action = "stand"
    turn = game["turnId"]
    _apply_action(game,p,action)
    game["lastAutoAction"] = {"playerIds":[p],"action":action,"turnId":turn}
    reset_timer(game,now)
    return game["phase"]


def set_linkage(game, enabled):
    linkage.set_enabled(game,enabled,[p for p,d in game["roundScores"].items() if p != AI_DEALER and p not in game.get("botIds", []) and d < 0])


def choose_challenge(game, player_id, payload):
    linkage.choose(game,player_id,payload)


def public_snapshot(game, phase, viewer_id=None, is_host=False):
    # 仅庄家本人可看暗牌，进入庄家阶段或结算时全桌揭示。
    show = game["stage"] != "players" or game["dealerId"] == viewer_id
    dealer_cards = game["dealerCards"] if show else [game["dealerCards"][0],None]
    actions = []
    if game["currentPlayerId"] == viewer_id and game["stage"] != "finished":
        actions = [dealer_action(game)] if game["stage"] == "dealer" else hand_actions(
            game,game["hands"][viewer_id][game["currentHandIndex"]])
    return {"stage":game["stage"],"dealerMode":game["dealerMode"],"dealerId":game["dealerId"],
            "dealerCards":dealer_cards,"dealerPoints":points(game["dealerCards"]) if show else None,
            "hands":{p:[{**h,"points":points(h["cards"]),"natural":natural(h)} for h in hs] for p,hs in game["hands"].items()},
            "currentPlayerId":game["currentPlayerId"],"currentHandIndex":game["currentHandIndex"],
            "availableActions":actions,"round":game["round"],"scores":game["scores"],"roundScores":game["roundScores"],
            "truthDare":game["truthDare"], "challenges":list(game["challenges"].values()),"turnId":game["turnId"],
            "botIds":game.get("botIds", []), "offlineAutoIds":game.get("offlineAutoIds", []),
            "deadlineAt":game["deadlineAt"],"durationMs":game["durationMs"],"serverNow":now_ms(),"lastAutoAction":game["lastAutoAction"]}
