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
