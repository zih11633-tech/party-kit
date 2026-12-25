"""轻量规则托管：只用自己的手牌、公开的上一手牌及身份，不读取对手手牌。"""
from collections import defaultdict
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


def choose_action(hand, last_play, player_id, landlord_id):
    """能一次出完优先；跟牌尽量少拆牌、少用炸弹；队友领先优先让牌。"""
    old = last_play["shape"] if last_play else None
    entire = dd.classify(hand)
    if entire and dd.beats(entire, old):
        return "play", {"cards": list(hand)}
    if last_play and player_id != landlord_id and last_play["playerId"] != landlord_id:
        return "pass", {}
    groups = defaultdict(int)
    for c in hand:
        groups[dd.rank(c)] += 1
    best = None
    best_key = None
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
        if best_key is None or key < best_key:
            best, best_key = cards, key
    if best is not None:
        return "play", {"cards": best}
    if last_play:
        return "pass", {}
    # 首出绝不可不出；单张必为合法牌型。
    return "play", {"cards": [min(hand)]}


def strength(hand):
    counts = defaultdict(int)
    for c in hand:
        counts[dd.rank(c)] += 1
    return 3*counts[17] + 2*counts[16] + counts[15] + 3*sum(n == 4 for n in counts.values())


def choose_bid(hand, last_chance=False):
    return 1 if last_chance or strength(hand) >= 4 else 0


def choose_rob(hand):
    return strength(hand) >= 6
