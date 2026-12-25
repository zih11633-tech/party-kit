import pytest

from server.games import doudizhu as dd


def cards(*ranks):
    counts = {}
    result = []
    for rank in ranks:
        if rank in (16, 17):
            result.append(rank + 36)
            continue
        idx = counts.get(rank, 0)
        counts[rank] = idx + 1
        result.append((rank - 3) * 4 + idx)
    return result


@pytest.mark.parametrize("ranks,kind",[
    ((3,), "single"), ((6,6), "pair"), ((7,7,7), "triple"),
    ((7,7,7,8), "triple_single"), ((7,7,7,8,8), "triple_pair"),
    ((3,4,5,6,7), "straight"), ((3,3,4,4,5,5), "pairs"),
    ((3,3,3,4,4,4), "plane"), ((3,3,3,4,4,4,8,9), "plane_single"),
    ((3,3,3,4,4,4,8,8,9,9), "plane_pair"),
    ((3,3,3,3,4,5), "four_two"), ((3,3,3,3,4,4,5,5), "four_pairs"),
    ((15,15,15,15), "bomb"), ((16,17), "rocket"),
])
def test_combinations(ranks,kind):
    assert dd.classify(cards(*ranks))[0] == kind


@pytest.mark.parametrize("ranks",[(3,4,5,6), (11,12,13,14,15), (3,3,4,4), (3,4), (3,3,3,4,5), (3,3,3,5,5,5)])
def test_invalid_combinations(ranks):
    assert dd.classify(cards(*ranks)) is None


def test_comparison():
    c=lambda *rs: dd.classify(cards(*rs))
    assert dd.beats(c(4,4),c(3,3))
    assert not dd.beats(c(5,5,5),c(3,3))
    assert dd.beats(c(3,3,3,3),c(17))
    assert dd.beats(c(16,17),c(15,15,15,15))
    assert not dd.beats(c(16,17),c(16,17))
    assert not dd.beats(c(4,5,6,7,8,9),c(3,4,5,6,7))


def test_deal_bid_privacy_and_restart():
    players=["a","b","c"]
    game=dd.start_game(players,"a")
    assert len(set(sum(game["hands"].values(),[]) + game["bottom"]))==54
    for p in players:
        snap=dd.public_snapshot(game,"playing",p,p=="a")
        assert len(snap["myHand"])==17 and not snap["bottom"] and "hands" not in snap
    actor=game["currentPlayerId"]
    dd.apply_action(game,players,actor,"bid",{"bid":3})
    assert game["landlordId"]==actor and len(game["hands"][actor])==20
    assert dd.public_snapshot(game,"playing",actor)["bottom"]==game["bottom"]
    assert dd.public_snapshot(game,"playing",next(p for p in players if p!=actor))["handCounts"][actor]==20


def test_pass_and_validation_and_win():
    players=["a","b","c"]
    game=dd.start_game(players,"a")
    game.update(stage="cards",landlordId="a",currentPlayerId="a",hands={"a":cards(3,7),"b":cards(4),"c":cards(5)})
    with pytest.raises(dd.GameError): dd.apply_action(game,players,"b","play",{"cards":cards(4)})
    with pytest.raises(dd.GameError): dd.apply_action(game,players,"a","pass",{})
    with pytest.raises(dd.GameError): dd.apply_action(game,players,"a","play",{"cards":cards(9)})
    with pytest.raises(dd.GameError): dd.apply_action(game,players,"a","play",{"cards":[0,0]})
    dd.apply_action(game,players,"a","play",{"cards":cards(3)})
    dd.apply_action(game,players,"b","pass",{})
    dd.apply_action(game,players,"c","pass",{})
    assert game["currentPlayerId"]=="a" and game["lastPlay"] is None
    assert dd.apply_action(game,players,"a","play",{"cards":cards(7)})=="finished"
    assert game["winnerIds"]==["a"] and game["winnerSide"]=="landlord"


def test_all_pass_redeal_and_farmers_win():
    players=["a","b","c"]
    game=dd.start_game(players,"a")
    for _ in range(3): dd.apply_action(game,players,game["currentPlayerId"],"bid",{"bid":0})
    assert game["stage"]=="bidding" and game["bids"]==[] and game["landlordId"] is None
    game.update(stage="cards",landlordId="a",currentPlayerId="b",hands={"a":cards(3),"b":cards(4),"c":cards(5)})
    assert dd.apply_action(game,players,"b","play",{"cards":cards(4)})=="finished"
    assert game["winnerIds"]==["b","c"]


PLAYERS = ["a", "b", "c"]


def act(game, player, action, **payload):
    return dd.apply_action(game, PLAYERS, player, action, payload)


def deal(**config):
    game = dd.start_game(PLAYERS, "a", config)
    game["currentPlayerId"] = "a"
    return game


def choose_doubles(game, factors=(1, 1, 1)):
    assert game["stage"] == "doubling"
    for p, f in zip(PLAYERS, factors):
        act(game, p, "double", factor=f)
    assert game["stage"] == "cards"


def test_rob_sequence_with_final_counter_rob():
    g = deal()
    assert g["scores"] == dict.fromkeys(PLAYERS, 0)
    act(g, "a", "bid", bid=1)
    assert g["stage"] == "robbing" and g["candidateId"] == "a"
    assert g["currentPlayerId"] == "b" and not dd.public_snapshot(g, "playing", "b")["bottom"]
    with pytest.raises(dd.GameError): act(g, "c", "rob", rob=True)
    with pytest.raises(dd.GameError): act(g, "b", "rob", rob=1)
    act(g, "b", "rob", rob=True)
    act(g, "c", "rob", rob=True)
    assert g["currentPlayerId"] == "a" and g["multiplier"] == 4
    act(g, "a", "rob", rob=True)
    assert g["landlordId"] == "a" and g["multiplier"] == 8
    assert len(g["hands"]["a"]) == 20
    choose_doubles(g)
    assert g["currentPlayerId"] == "a"


def test_rob_pass_and_candidate_wins():
    g = deal()
    act(g, "a", "bid", bid=2)
    act(g, "b", "rob", rob=True)
    act(g, "c", "rob", rob=False)
    act(g, "a", "rob", rob=False)
    assert g["landlordId"] == "b" and g["baseScore"] == 2 and g["multiplier"] == 2
    assert g["stage"] == "doubling"


def test_reveal_outside_turn_landlord_privacy_and_double_validation():
    g = deal()
    original = list(g["hands"]["c"])
    act(g, "c", "reveal")
    assert g["landlordId"] == "c" and g["multiplier"] == 2
    assert g["revealedId"] == "c" and set(original) <= set(g["hands"]["c"])
    for p in PLAYERS:
        snap = dd.public_snapshot(g, "playing", p)
        assert snap["revealedHand"] == g["hands"]["c"]
        assert snap["myHand"] == g["hands"][p] and "hands" not in snap
    with pytest.raises(dd.GameError): act(g, "a", "reveal")
    with pytest.raises(dd.GameError): act(g, "a", "double", factor=True)
    with pytest.raises(dd.GameError): act(g, "a", "double", factor=8)
    with pytest.raises(dd.GameError): act(g, "a", "play", cards=g["hands"]["a"][:1])
    act(g, "b", "double", factor=4)
    with pytest.raises(dd.GameError): act(g, "b", "double", factor=2)
    act(g, "c", "double", factor=2)
    act(g, "a", "double", factor=1)
    assert g["currentPlayerId"] == "c" and g["stage"] == "cards"


def test_bomb_rocket_spring_and_zero_sum_accumulated_scores():
    g = deal(truthDare=True)
    act(g, "a", "reveal")
    choose_doubles(g, (2, 4, 1))
    # 地主明牌、出炸弹、王炸、春天：公共倍率 2*2*2*2=16。
    g["hands"] = {"a": cards(3,3,3,3,16,17), "b": cards(4), "c": cards(5)}
    act(g, "a", "play", cards=cards(3,3,3,3))
    assert g["multiplier"] == 4
    act(g, "b", "pass")
    act(g, "c", "pass")
    assert act(g, "a", "play", cards=cards(16,17)) == "finished"
    assert g["spring"] == "spring" and g["multiplier"] == 16
    assert g["roundScores"] == {"a":160,"b":-128,"c":-32}
    assert sum(g["scores"].values()) == 0 and g["scores"] == g["roundScores"]
    assert set(g["challenges"]) == {"b","c"}
    with pytest.raises(dd.linkage.truth.GameError): dd.choose_challenge(g, "a", {"kind":"truth"})
    dd.choose_challenge(g, "b", {"kind":"dare"})
    dd.choose_challenge(g, "c", {"kind":"skip"})
    assert g["challenges"]["b"]["status"] == "drawn"
    assert g["challenges"]["c"]["status"] == "skipped"
    with pytest.raises(dd.GameError): act(g, "a", "play", cards=[])
    old_scores = g["scores"].copy()
    g2 = dd.start_game(PLAYERS, "a", previous=g)
    assert g2["scores"] == old_scores and g2["round"] == 2 and g2["truthDare"]
    assert g2["roundScores"] == {} and g2["multiplier"] == 1 and not g2["challenges"]
    for _ in range(3): act(g2, g2["currentPlayerId"], "bid", bid=0)
    assert g2["round"] == 2 and g2["scores"] == old_scores and g2["truthDare"]


def test_anti_spring_and_late_enable_no_duplicate_challenge():
    g = deal()
    act(g, "a", "bid", bid=2)
    act(g, "b", "rob", rob=False)
    act(g, "c", "rob", rob=False)
    choose_doubles(g, (4, 2, 1))
    g["hands"] = {"a": cards(3,7), "b": cards(4), "c": cards(5)}
    act(g, "a", "play", cards=cards(3))
    assert act(g, "b", "play", cards=cards(4)) == "finished"
    assert g["spring"] == "anti_spring" and g["scores"] == {"a":-48,"b":32,"c":16}
    assert not g["challenges"]
    dd.set_linkage(g, True)
    assert g["challenges"]["a"]["status"] == "pending"
    dd.choose_challenge(g, "a", {"kind":"truth"})
    dd.set_linkage(g, False)
    dd.set_linkage(g, True)
    assert g["challenges"]["a"]["status"] == "drawn"
    with pytest.raises(dd.linkage.truth.GameError): dd.choose_challenge(g, "a", {"kind":"skip"})
    assert sum(g["scores"].values()) == 0


def test_no_spring_when_farmer_plays_and_landlord_wins():
    g = deal()
    act(g, "a", "bid", bid=3)
    choose_doubles(g)
    g["hands"] = {"a": cards(3,7), "b": cards(4,8), "c": cards(5)}
    act(g, "a", "play", cards=cards(3))
    act(g, "b", "play", cards=cards(4))
    act(g, "c", "pass")
    assert act(g, "a", "play", cards=cards(7)) == "finished"
    assert g["spring"] is None and g["multiplier"] == 1
    assert g["scores"] == {"a":6,"b":-3,"c":-3}
