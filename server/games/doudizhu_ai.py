"""轻量规则托管：只用自己的手牌、公开的上一手牌及身份，不读取对手手牌。"""
from collections import defaultdict, Counter
from itertools import combinations

from . import doudizhu as dd


def candidate_plays(hand):
    """按点数组合生成牌型候选，避免遍历 20 张手牌的所有子集。"""
    groups = defaultdict(list)
    for card in sorted(hand):
        groups[dd.rank(card)].append(card)
    ranks = sorted(groups)
    for r in ranks:
        for count in range(1, min(4, len(groups[r])) + 1):
            yield groups[r][:count]
        if len(groups[r]) >= 3:
            core = groups[r][:3]
            for other in ranks:
                if other == r:
                    continue
                yield core + groups[other][:1]
                if len(groups[other]) >= 2:
                    yield core + groups[other][:2]
        if len(groups[r]) == 4:
            core = groups[r]
            rest = [c for s in ranks if s != r for c in groups[s]]
            for wings in combinations(rest, 2):
                yield core + list(wings)
            for pair_ranks in combinations([s for s in ranks if s != r and len(groups[s]) >= 2], 2):
                yield core + [c for s in pair_ranks for c in groups[s][:2]]
    if 16 in groups and 17 in groups:
        yield groups[16] + groups[17]
    # 顺子、连对、飞机及飞机带翅膀。
    for unit, minimum in ((1, 5), (2, 3), (3, 2)):
        for low in range(3, 15):
            for high in range(low, 15):
                if len(groups.get(high, [])) < unit:
                    break
                n = high - low + 1
                if n < minimum:
                    continue
                core = [c for r in range(low, high + 1) for c in groups[r][:unit]]
                yield core
                if unit != 3:
                    continue
                rest = [c for r in ranks if not low <= r <= high for c in groups[r]]
                for wings in combinations(rest, n):
                    yield core + list(wings)
                pair_ranks = [r for r in ranks if not low <= r <= high and len(groups[r]) >= 2]
                for wings in combinations(pair_ranks, n):
                    yield core + [c for r in wings for c in groups[r][:2]]


def choose_action(hand, last_play, player_id, landlord_id, level="normal", counts=None):
    """能一次出完优先；跟牌尽量少拆牌、少用炸弹；队友领先优先让牌。"""
    old = last_play["shape"] if last_play else None
    entire = dd.classify(hand)
    if entire and dd.beats(entire, old):
        return "play", {"cards": list(hand)}
    counts = counts or {}
    enemies = [p for p in counts if p != player_id and (player_id == landlord_id or p == landlord_id)]
    danger = min((counts[p] for p in enemies), default=20)
    if last_play and player_id != landlord_id and last_play["playerId"] != landlord_id:
        if level != "inferno" or danger > 1 or counts.get(last_play["playerId"], 20) <= 2:
            return "pass", {}
    groups = defaultdict(int)
    for c in hand:
        groups[dd.rank(c)] += 1
    best = None
    best_key = None
    ranked = {}
    for cards in candidate_plays(hand):
        shape = dd.classify(cards)
        if not shape or not dd.beats(shape, old):
            continue
        # 保留炸弹、王炸，尽量不拆已有组合。领出时优先多张牌。
        used = defaultdict(int)
        for c in cards:
            used[dd.rank(c)] += 1
        split = sum(groups[r] > n for r, n in used.items())
        special = int(shape[0] in ("bomb", "rocket"))
        key = (special, -len(cards) if old is None else 0, split, shape[1], tuple(sorted(cards)))
        if level != "normal":
            pattern = tuple(sorted(used.items()))
            if pattern in ranked:
                continue
            remain = list((Counter(hand) - Counter(cards)).elements())
            # 优先保留完整的组牌、控制牌以及更少的剩余出牌次数。
            estimate = _estimate(remain)
            urgency = danger <= (2 if level == "inferno" else 1)
            block = -shape[1] if urgency and shape[0] in ("single", "pair") else shape[1]
            key = (estimate + (0.8 if special and not urgency else 0),
                   int(special and not urgency), block, split, -len(cards), tuple(sorted(cards)))
            ranked[pattern] = (key, cards, remain)
        if best_key is None or key < best_key:
            best, best_key = cards, key
    if level == "inferno" and ranked:
        # 固定宽度的二步拆牌评估；不需要也不读取其他玩家手牌。
        candidates = sorted(ranked.values(), key=lambda x: x[0])[:12]
        def future(entry):
            key, cards, rest = entry
            cost = _estimate(rest)
            seen = set()
            for next_cards in candidate_plays(rest):
                pattern = tuple(sorted(Counter(map(dd.rank,next_cards)).items()))
                if pattern in seen: continue
                seen.add(pattern)
                if dd.classify(next_cards):
                    after = list((Counter(rest) - Counter(next_cards)).elements())
                    cost = min(cost, 1 + _estimate(after))
                if len(seen) >= 100: break
            return (cost + (0.8 if dd.classify(cards)[0] in ("bomb","rocket") and danger > 2 else 0), key)
        best = min(candidates, key=future)[1]
    if best is not None:
        return "play", {"cards": best}
    if last_play:
        return "pass", {}
    # 首出绝不可不出；单张必为合法牌型。
    return "play", {"cards": [min(hand)]}


def _estimate(hand):
    if not hand:
        return 0
    if dd.classify(hand):
        return 1
    group = Counter(map(dd.rank, hand))
    # Greedy rank-level packing, longest consecutive runs first.
    turns = 0
    for unit, minimum in ((3, 2), (2, 3), (1, 5)):
        start = 3
        while start <= 14:
            end = start
            while end <= 14 and group[end] >= unit: end += 1
            if end - start >= minimum:
                for r in range(start, end): group[r] -= unit
                turns += 1
            start = end + 1
    triples = sum(n == 3 for n in group.values())
    wings = sum(n in (1,2) for n in group.values())
    turns += sum(n > 0 for n in group.values()) - min(triples,wings)
    if group[16] and group[17]: turns -= 1
    return max(1, turns)


def strength(hand):
    counts = defaultdict(int)
    for c in hand:
        counts[dd.rank(c)] += 1
    return 3*counts[17] + 2*counts[16] + counts[15] + 3*sum(n == 4 for n in counts.values())


def choose_bid(hand, last_chance=False, level="normal"):
    power = strength(hand)
    if level != "normal" and power >= (9 if level == "hard" else 8) and _estimate(hand) <= 7:
        return 3
    if level != "normal" and power >= 6:
        return 2
    return 1 if last_chance or power >= 4 else 0


def choose_rob(hand, level="normal"):
    return strength(hand) >= (5 if level == "inferno" and _estimate(hand) <= 7 else 6)
