"""数字炸弹玩法纯逻辑单元测试。"""

from __future__ import annotations

import pytest

from server.games import bomb


def test_start_game_requires_two_players() -> None:
    with pytest.raises(bomb.GameError) as exc_info:
        bomb.start_game(["p1"], "p1")
    assert exc_info.value.code == "NEED_MORE_PLAYERS"


def test_start_game_validates_range() -> None:
    with pytest.raises(bomb.GameError) as exc_info:
        bomb.start_game(["p1", "p2"], "p1", {"low": 50, "high": 10})
    assert exc_info.value.code == "INVALID_RANGE"

    with pytest.raises(bomb.GameError) as exc_info:
        bomb.start_game(["p1", "p2"], "p1", {"low": 1, "high": 10000})
    assert exc_info.value.code == "INVALID_RANGE"


def test_apply_action_shrinks_range_and_switches_turn() -> None:
    game = bomb.start_game(["p1", "p2"], "p1", {"low": 1, "high": 100})
    game["bomb"] = 50

    phase = bomb.apply_action(game, ["p1", "p2"], "p1", "guess", {"number": 25})
    assert phase == "playing"
    assert game["low"] == 26
    assert game["high"] == 100
    assert game["currentPlayerId"] == "p2"

    phase = bomb.apply_action(game, ["p1", "p2"], "p2", "guess", {"number": 75})
    assert phase == "playing"
    assert game["low"] == 26
    assert game["high"] == 74
    assert game["currentPlayerId"] == "p1"


def test_apply_action_rejects_invalid_inputs() -> None:
    game = bomb.start_game(["p1", "p2"], "p1", {"low": 1, "high": 100})
    game["bomb"] = 50

    with pytest.raises(bomb.GameError) as exc_info:
        bomb.apply_action(game, ["p1", "p2"], "p2", "guess", {"number": 30})
    assert exc_info.value.code == "NOT_YOUR_TURN"

    with pytest.raises(bomb.GameError) as exc_info:
        bomb.apply_action(game, ["p1", "p2"], "p1", "guess", {"number": 0})
    assert exc_info.value.code == "OUT_OF_RANGE"

    with pytest.raises(bomb.GameError) as exc_info:
        bomb.apply_action(game, ["p1", "p2"], "p1", "guess", {"number": True})
    assert exc_info.value.code == "INVALID_NUMBER"

    with pytest.raises(bomb.GameError) as exc_info:
        bomb.apply_action(game, ["p1", "p2"], "p1", "pass", {})
    assert exc_info.value.code == "UNKNOWN_ACTION"


def test_public_snapshot_hides_bomb_until_finished() -> None:
    game = bomb.start_game(["p1", "p2"], "p1", {"low": 1, "high": 100})
    game["bomb"] = 50

    playing_snapshot = bomb.public_snapshot(game, "playing")
    assert playing_snapshot["bomb"] is None

    finished_snapshot = bomb.public_snapshot(game, "finished")
    assert finished_snapshot["bomb"] == 50


@pytest.mark.parametrize(("low", "high"), [(-9999, 9999), (-20, -1), (0, 1000), (1, 9999)])
def test_custom_bomb_range_with_zero_negative_and_large_values(low, high, monkeypatch):
    monkeypatch.setattr(bomb.random, "randint", lambda a, b: a)
    game = bomb.start_game(["p1", "p2"], "p1", {"low": low, "high": high})
    assert (game["low"], game["high"]) == (low, high)
    snapshot = bomb.public_snapshot(game, "playing")
    assert (snapshot["initialLow"], snapshot["initialHigh"]) == (low, high)
    assert snapshot["bomb"] is None
    assert bomb.apply_action(game, ["p1", "p2"], "p1", "guess", {"number": low}) == "finished"


@pytest.mark.parametrize(("low", "high"), [(-10000, 20), (1, 10000), (2, 2), (1.5, 10), (True, 10), ("1", 5)])
def test_bomb_invalid_custom_bounds_rejected(low, high):
    with pytest.raises(bomb.GameError) as error:
        bomb.start_game(["p1", "p2"], "p1", {"low": low, "high": high})
    assert error.value.code == "INVALID_RANGE"


def test_bomb_original_bounds_are_not_changed_by_guesses(monkeypatch):
    monkeypatch.setattr(bomb.random, "randint", lambda a, b: 0)
    game = bomb.start_game(["p1", "p2"], "p1", {"low": -30, "high": 50})
    bomb.apply_action(game, ["p1", "p2"], "p1", "guess", {"number": -10})
    assert game["low"] == -9
    assert game["initialLow"] == -30 and game["initialHigh"] == 50


def test_optional_challenge_and_permissions(monkeypatch):
    players = ["a", "b"]
    monkeypatch.setattr(bomb.random, "randint", lambda a,b: a)
    game = bomb.start_game(players, "a")
    bomb.apply_action(game, players, "a", "guess", {"number":1})
    assert game["challenge"] is None
    game = bomb.start_game(players, "a", {"truthDare":True})
    bomb.apply_action(game, players, "a", "guess", {"number":1})
    assert game["challenge"]["status"] == "pending"
    with pytest.raises(bomb.GameError):
        bomb.choose_challenge(game,"b",{"kind":"truth"})
    # 联动沿用扩容后的混合题库，不修改独立分类牌堆。
    def choose_from_expanded_bank(questions):
        all_truth = [q for q in bomb.truth.load_questions() if q["kind"] == "truth"]
        assert len(questions) == len(all_truth) == 410
        assert {q["category"] for q in questions} == set(bomb.truth.CATEGORIES)
        assert all(q["kind"] == "truth" for q in questions)
        return questions[0]

    monkeypatch.setattr(bomb.random, "choice", choose_from_expanded_bank)
    bomb.choose_challenge(game,"a",{"kind":"truth"})
    assert game["challenge"]["status"]=="drawn" and game["challenge"]["text"]
    with pytest.raises(bomb.GameError):
        bomb.choose_challenge(game,"a",{"kind":"dare"})
    game = bomb.start_game(players,"a",{"truthDare":True})
    bomb.apply_action(game,players,"a","guess",{"number":1})
    bomb.choose_challenge(game,"a",{"kind":"skip"})
    assert game["challenge"]["status"]=="skipped"
    with pytest.raises(bomb.GameError):
        bomb.start_game(players,"a",{"truthDare":"true"})

def test_expanded_bomb_dare_uses_all_eight_categories(monkeypatch):
    monkeypatch.setattr(bomb.random, "randint", lambda low, high: low)
    def choose_dare(questions):
        assert len(questions) == 410
        assert all(q["kind"] == "dare" for q in questions)
        assert {q["category"] for q in questions} == set(bomb.truth.CATEGORIES)
        return next(q for q in questions if q["category"] == "holiday")

    monkeypatch.setattr(bomb.random, "choice", choose_dare)
    game = bomb.start_game(["a", "b"], "a", {"truthDare": True})
    assert bomb.apply_action(game, ["a", "b"], "a", "guess", {"number": 1}) == "finished"
    bomb.choose_challenge(game, "a", {"kind": "dare"})
    assert game["challenge"]["status"] == "drawn"
    assert game["challenge"]["kind"] == "dare"
    assert game["challenge"]["text"] in {
        q["text"] for q in bomb.truth.load_questions()
        if q["category"] == "holiday" and q["kind"] == "dare"
    }
