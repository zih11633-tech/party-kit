"""虚实牌局：目标点数、暗出牌与揭穿。所有牌与随机结果由服务器管理。"""
from __future__ import annotations

import random
from math import comb
import time
import uuid

from . import linkage

MAX_PLAYERS = 6
HAND_SIZE = 6
PATTERNS = ("A", "J", "Q", "K")
SUITS = ("spades", "hearts", "clubs", "diamonds")
WILD = "wild"
MODES = ("reputation", "heartbeat", "points")
LEVELS = ("normal", "hard", "inferno")
TIMED_ACTIONS = {"play", "challenge", "accept"}
POINT_HANDS = 5
RESULT_MS = 4500
AUTO_MS = 900


class GameError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def now_ms():
    return int(time.monotonic() * 1000)


def validate_config(config, previous=None):
    previous = previous or {}
    mode = config.get("mode", previous.get("mode", "reputation"))
    level = config.get("aiLevel", previous.get("aiLevel", "hard"))
    seconds = config.get("turnSeconds", previous.get("turnSeconds", 20))
    if mode not in MODES or level not in LEVELS:
        raise GameError("INVALID_CONFIG", "请选择有效玩法及 AI 难度")
    if type(seconds) is not int or not 10 <= seconds <= 60:
        raise GameError("INVALID_CONFIG", "倒计时必须是 10～60 秒的整数")
    return mode, level, seconds


def start_game(player_ids, host_id, config=None, previous=None, bot_ids=None):
    config, previous = config or {}, previous or {}
    if not 2 <= len(player_ids) <= MAX_PLAYERS or len(set(player_ids)) != len(player_ids):
        raise GameError("NEED_PLAYERS", "虚实牌局需要 2～6 名玩家")
    mode, level, seconds = validate_config(config, previous)
    enabled = linkage.validate_enabled(config.get("truthDare", previous.get("truthDare", False)))
    bots = list(bot_ids or [])
    scores = previous.get("scores", {})
    game = {
        "phase": "playing", "stage": "cards", "order": list(player_ids),
        "mode": mode, "aiLevel": level, "turnSeconds": seconds, "round": previous.get("round", 0) + 1,
        "handNumber": 0, "scores": {p: scores.get(p, 0) for p in player_ids},
        "roundScores": {p: 0 for p in player_ids},
        "reputation": {p: (5 if mode == "heartbeat" else 3) for p in player_ids},
        "losses": {p: 0 for p in player_ids}, "outIds": [],
        "botIds": bots, "autoPlayers": bots.copy(), "offlineAutoIds": [], "truthDare": enabled, "challenges": {},
        "winnerIds": [], "lastResult": None, "history": [],
        "stats": {p: {"revealed": 0, "bluffs": 0} for p in player_ids},
    }
    _deal(game)
    return game


def active_ids(game):
    return [p for p in game["order"] if p not in game["outIds"]]


def _reset_timer(game, now=None):
    stage = game["stage"]
    duration = (RESULT_MS if stage == "between" else
                AUTO_MS if game["currentPlayerId"] in [*game["autoPlayers"], *game.get("offlineAutoIds", [])] else
                game["turnSeconds"] * 1000) if stage != "finished" else 0
    game["turnId"] = uuid.uuid4().hex if duration else None
    game["deadlineAt"] = (now_ms() if now is None else now) + duration if duration else None


def _deal(game, now=None):
    active = active_ids(game)
    # 两副扑克牌中抽取 A/J/Q/K 及大小王，各保留完整花色。
    # 36 张最多供六人每人六张；重复牌面仍有不同的手牌 ID。
    deck = [{"pattern": rank, "suit": suit} for _ in range(2)
            for rank in PATTERNS for suit in SUITS]
    deck += [{"pattern": WILD, "joker": joker} for _ in range(2) for joker in ("small", "big")]
    random.shuffle(deck)
    game["hands"] = {
        p: [{"id": i * HAND_SIZE + j, **deck[i * HAND_SIZE + j]}
            for j in range(HAND_SIZE)] for i, p in enumerate(active)
    }
    game["target"] = random.choice(PATTERNS)
    game["handNumber"] += 1
    game["stage"] = "cards"
    game["lastPlay"] = None
    game["lastResult"] = None
    game["currentPlayerId"] = random.choice(active)
    _reset_timer(game, now)


def _next_player(game, actor):
    active = active_ids(game)
    return active[(active.index(actor) + 1) % len(active)]


def _settle_hand(game, winner, losers, result, now=None):
    penalties = {}
    for p in losers:
        game["roundScores"][p] -= 1
        game["roundScores"][winner] += 1
        if game["mode"] != "points":
            # 心跳：失败越多，抽到双倍信誉损失的概率越高，最多 75%。
            risk = min(0.75, 0.25 + 0.15 * game["losses"][p])
            penalty = (2 if game["mode"] == "heartbeat" and random.random() < risk else 1)
            game["reputation"][p] = max(0, game["reputation"][p] - penalty)
            penalties[p] = penalty
            if game["reputation"][p] == 0:
                game["outIds"].append(p)
        game["losses"][p] += 1
    result.update(winnerId=winner, loserIds=list(losers), penalties=penalties, handNumber=game["handNumber"])
    game["lastResult"] = result
    game["history"].append(result)
    active = active_ids(game)
    end = (len(active) == 1 if game["mode"] != "points" else game["handNumber"] >= POINT_HANDS)
    game["currentPlayerId"] = None
    if end:
        game["phase"] = game["stage"] = "finished"
        if game["mode"] == "points":
            best = max(game["roundScores"].values())
            game["winnerIds"] = [p for p in game["order"] if game["roundScores"][p] == best]
        else:
            game["winnerIds"] = active
        for p, delta in game["roundScores"].items():
            game["scores"][p] += delta
        linkage.prepare(game, _match_losers(game))
    else:
        game["stage"] = "between"
    _reset_timer(game, now)
    return game["phase"]


def _match_losers(game):
    return [p for p in game["order"] if p not in game["winnerIds"] and p not in game["botIds"]]


def set_linkage(game, enabled):
    linkage.set_enabled(game, enabled, _match_losers(game) if game["phase"] == "finished" else [])


def choose_challenge(game, player_id, payload):
    linkage.choose(game, player_id, payload)


def _act(game, actor, action, payload, now=None):
    if game["stage"] != "cards":
        raise GameError("NOT_PLAYING", "正在结算，请等待下一小轮")
    if actor != game["currentPlayerId"]:
        raise GameError("NOT_YOUR_TURN", "还没有轮到你")
    last = game["lastPlay"]
    if action == "challenge":
        if last is None:
            raise GameError("NO_PLAY", "还没有可质疑的出牌")
        truthful = all(c["pattern"] in (game["target"], WILD) for c in last["cards"])
        liar = last["playerId"]
        stats = game["stats"][liar]
        stats["revealed"] += 1
        stats["bluffs"] += int(not truthful)
        winner, loser = (liar, actor) if truthful else (actor, liar)
        return _settle_hand(game, winner, [loser], {
            "kind": "challenge", "challengerId": actor, "claimantId": liar,
            "truthful": truthful, "revealed": [c["pattern"] for c in last["cards"]],
            # 只揭示被质疑的那一手牌的点数、花色/大小王，不公开其他暗牌。
            "revealedCards": [{k: c[k] for k in ("pattern", "suit", "joker") if k in c}
                              for c in last["cards"]],
            "target": game["target"],
        }, now)
    if action == "accept":
        if last is None or game["hands"][last["playerId"]]:
            raise GameError("INVALID_ACTION", "仅最后一手牌可以直接放行")
        winner = last["playerId"]
        return _settle_hand(game, winner, [p for p in active_ids(game) if p != winner],
                            {"kind": "empty", "target": game["target"]}, now)
    if action != "play":
        raise GameError("UNKNOWN_ACTION", "不支持该操作")
    if last and not game["hands"][last["playerId"]]:
        raise GameError("FINAL_CHOICE", "请先质疑或放行最后一手牌")
    ids = payload.get("cards")
    if not isinstance(ids, list) or not 1 <= len(ids) <= 3 or any(type(i) is not int for i in ids) or len(set(ids)) != len(ids):
        raise GameError("INVALID_CARDS", "请选择 1～3 张不同手牌")
    hand = game["hands"][actor]
    chosen = [c for c in hand if c["id"] in ids]
    if len(chosen) != len(ids):
        raise GameError("INVALID_CARDS", "只能出自己的手牌")
    game["hands"][actor] = [c for c in hand if c["id"] not in ids]
    game["lastPlay"] = {"playerId": actor, "cards": chosen}
    game["currentPlayerId"] = _next_player(game, actor)
    _reset_timer(game, now)
    return "playing"


def apply_action(game, player_ids, player_id, action, payload):
    if action == "auto.cancel":
        if player_id in game["botIds"] or player_id not in game["autoPlayers"]:
            raise GameError("NOT_AUTO", "当前没有可取消的托管")
        game["autoPlayers"].remove(player_id)
        if game["stage"] == "cards" and game["currentPlayerId"] == player_id:
            _reset_timer(game)
        return "playing"
    if player_id in game["autoPlayers"]:
        raise GameError("AUTO_ACTIVE", "请先取消托管")
    return _act(game, player_id, action, payload)


def _ai_choice(view, actor, level):
    """只接收该玩家自己的手牌以及公开信息，不接触其他玩家的牌。"""
    hand = view["myHand"]
    last = view["lastPlay"]
    target = view["target"]
    legal = [c for c in hand if c["pattern"] in (target, WILD)]
    other = [c for c in hand if c not in legal]
    if last:
        stat = view["stats"][last["playerId"]]
        bluff_rate = (stat["bluffs"] + 1) / (stat["revealed"] + 2)
        if level == "normal":
            pressure = 0.4 if view["finalChoice"] else 0.25
        else:
            # 两副精选牌中共 12 张目标/百搭牌。只扣除自己的已知牌，
            # 结合声称数量与公开翻牌统计估计可信度，不查看对方暗牌。
            unknown = max(1, 36 - len(hand))
            plausible = max(0, min(unknown, 12 - len(legal)))
            n = last["count"]
            random_truth = comb(plausible, n) / comb(unknown, n) if plausible >= n and unknown >= n else 0
            pressure = 0.12 + 0.48 * (1 - random_truth)
            if level == "inferno":
                pressure += 0.38 * (bluff_rate - 0.5)
                if plausible < n: pressure = 1.0
            if view["finalChoice"]:
                pressure = max(pressure, 0.70 if level == "inferno" else 0.62)
        if random.random() < max(0, min(1, pressure)):
            return "challenge", {}
        if view["finalChoice"]:
            return "accept", {}
    n = min(3, len(hand))
    if level == "normal":
        if legal and (not other or random.random() < 0.55):
            chosen = random.sample(legal, random.randint(1, min(3, len(legal))))
        else:
            chosen = random.sample(hand, random.randint(1, n))
    elif len(legal) == len(hand) and len(hand) <= 3:
        chosen = hand
    elif legal and random.random() < (0.8 if level == "inferno" else 0.70):
        # 保留百搭牌应对后续压力，优先出真实目标牌，能安全多出则减少手牌。
        chosen = sorted(legal, key=lambda c: (c["pattern"] == WILD, c["id"]))[:min(3, len(legal))]
    else:
        # 没有真牌时，声称较少张数更可信；偶尔混合出牌，避免固定模式被识破。
        chosen = random.sample(other or hand, min(len(other or hand), 1 if level == "inferno" else random.randint(1, n)))
    return "play", {"cards": [c["id"] for c in chosen]}


def expire_turn(game, player_ids, now=None):
    now = now_ms() if now is None else now
    if game["deadlineAt"] is None or now < game["deadlineAt"]:
        return None
    if game["stage"] == "between":
        _deal(game, now)
        return "playing"
    if game["stage"] != "cards":
        return None
    player = game["currentPlayerId"]
    if player not in game["autoPlayers"] and player not in game.get("offlineAutoIds", []):
        game["autoPlayers"].append(player)
    action, payload = _ai_choice(public_snapshot(game, "playing", player), player, game["aiLevel"])
    return _act(game, player, action, payload, now)


def public_snapshot(game, phase, viewer_id=None, is_host=False):
    last = game["lastPlay"]
    return {
        **{k: game[k] for k in ("stage", "mode", "aiLevel", "turnSeconds", "round", "handNumber",
            "target", "scores", "roundScores", "reputation", "outIds", "botIds", "autoPlayers",
            "truthDare", "winnerIds", "lastResult", "stats", "currentPlayerId", "turnId", "deadlineAt", "offlineAutoIds")},
        "serverNow": now_ms(),
        "myHand": list(game["hands"].get(viewer_id, [])),
        "handCounts": {p: len(game["hands"].get(p, [])) for p in game["order"]},
        "lastPlay": {"playerId": last["playerId"], "count": len(last["cards"])} if last else None,
        "finalChoice": bool(last and not game["hands"][last["playerId"]]) if game["stage"] == "cards" else False,
        "challenges": list(game["challenges"].values()),
    }
