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
        bomb.start_game(["p1", "p2"], "p1", {"low": 1, "high": 5000})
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
