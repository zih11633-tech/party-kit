"""狼人杀主持人助手玩法纯逻辑单元测试。"""

from __future__ import annotations

import pytest

from server.games import werewolf


def make_players(role_count: int) -> tuple[list[str], str]:
    """返回 (全部玩家列表, 主持人 id)：主持人 + role_count 名玩家。"""
    return ["host"] + [f"p{i}" for i in range(1, role_count + 1)], "host"


def make_game(role_count: int = 6) -> dict:
    players, host = make_players(role_count)
    return werewolf.start_game(players, host, {})


def advance_to_voting(game: dict) -> None:
    werewolf.apply_action(game, [], game["hostId"], "phase.next", {})
    werewolf.apply_action(game, [], game["hostId"], "phase.next", {})


def test_start_assigns_roles_excluding_host() -> None:
    game = make_game(6)
    assert game["phase"] == "night"
    assert game["boardSize"] == 6
    assert "host" not in game["roles"]
    assert len(game["roles"]) == 6
    values = list(game["roles"].values())
    assert values.count("werewolf") == 2
    assert values.count("seer") == 1
    assert values.count("witch") == 1
    assert values.count("villager") == 2


def test_start_requires_enough_players() -> None:
    players, host = make_players(5)
    with pytest.raises(werewolf.GameError) as exc_info:
        werewolf.start_game(players, host, {})
    assert exc_info.value.code == "NEED_MORE_PLAYERS"


def test_start_board_validation() -> None:
    players, host = make_players(7)
    with pytest.raises(werewolf.GameError) as exc_info:
        werewolf.start_game(players, host, {"boardSize": 6})
    assert exc_info.value.code == "BOARD_SIZE_MISMATCH"

    players6, host6 = make_players(6)
    with pytest.raises(werewolf.GameError) as exc_info:
        werewolf.start_game(players6, host6, {"boardSize": 5})
    assert exc_info.value.code == "BOARD_UNAVAILABLE"

    game = werewolf.start_game(players, host, {"boardSize": 7})
    assert game["boardSize"] == 7


def test_snapshot_hides_other_roles_from_players() -> None:
    game = make_game(6)
    host_snap = werewolf.public_snapshot(game, "night", viewer_id="host", is_host=True)
    assert len(host_snap["roles"]) == 6
    assert host_snap["roleCounts"]["werewolf"] == 2
    assert host_snap["yourRole"] is None
    assert host_snap["phaseName"] == "夜晚"

    player_snap = werewolf.public_snapshot(game, "night", viewer_id="p1", is_host=False)
    assert "roles" not in player_snap
    assert "roleCounts" not in player_snap
    assert player_snap["yourRole"] == game["roles"]["p1"]
    assert player_snap["yourRoleName"] == werewolf.ROLE_NAMES[game["roles"]["p1"]]
    assert player_snap["yourRoleHint"]


def test_timer_lifecycle(monkeypatch) -> None:
    clock = [1_000_000]
    monkeypatch.setattr(werewolf, "now_ms", lambda: clock[0])
    game = make_game(6)
    host = game["hostId"]

    assert werewolf.public_snapshot(game, "night")["timer"] is None

    werewolf.apply_action(game, [], host, "timer.start", {"seconds": 60})
    snap = werewolf.public_snapshot(game, "night")["timer"]
    assert snap["running"] is True
    assert snap["totalSeconds"] == 60
    assert snap["remainingMs"] == 60000
    assert snap["endsAt"] == 1_060_000

    clock[0] += 15_000
    snap = werewolf.public_snapshot(game, "night")["timer"]
    assert snap["remainingMs"] == 45000

    werewolf.apply_action(game, [], host, "timer.pause", {})
    snap = werewolf.public_snapshot(game, "night")["timer"]
    assert snap["running"] is False
    assert snap["endsAt"] is None
    assert snap["remainingMs"] == 45000

    clock[0] += 5000
    snap = werewolf.public_snapshot(game, "night")["timer"]
    assert snap["remainingMs"] == 45000, "暂停期间剩余时间不应减少"

    werewolf.apply_action(game, [], host, "timer.resume", {})
    snap = werewolf.public_snapshot(game, "night")["timer"]
    assert snap["running"] is True
    assert snap["endsAt"] == clock[0] + 45000

    werewolf.apply_action(game, [], host, "timer.clear", {})
    assert werewolf.public_snapshot(game, "night")["timer"] is None


def test_timer_validation(monkeypatch) -> None:
    monkeypatch.setattr(werewolf, "now_ms", lambda: 1000)
    game = make_game(6)
    host = game["hostId"]

    with pytest.raises(werewolf.GameError) as exc_info:
        werewolf.apply_action(game, [], host, "timer.start", {"seconds": 5})
    assert exc_info.value.code == "INVALID_SECONDS"

    with pytest.raises(werewolf.GameError) as exc_info:
        werewolf.apply_action(game, [], host, "timer.start", {"seconds": "60"})
    assert exc_info.value.code == "INVALID_SECONDS"

    with pytest.raises(werewolf.GameError) as exc_info:
        werewolf.apply_action(game, [], host, "timer.pause", {})
    assert exc_info.value.code == "NO_TIMER"


def test_phase_flow_and_wolves_win() -> None:
    game = make_game(6)
    host = game["hostId"]

    assert werewolf.apply_action(game, [], host, "phase.next", {}) == "day"
    assert werewolf.apply_action(game, [], host, "phase.next", {}) == "voting"

    with pytest.raises(werewolf.GameError) as exc_info:
        werewolf.apply_action(game, [], host, "phase.next", {})
    assert exc_info.value.code == "NEED_VOTE_RESULT"

    good = [pid for pid, role in game["roles"].items() if role != "werewolf"]
    # 第一轮放逐一名好人：2 狼 vs 3 好人，未结束
    assert werewolf.apply_action(game, [], host, "vote.result", {"targetId": good[0]}) == "night"
    assert game["round"] == 2
    assert game["winner"] is None

    advance_to_voting(game)
    # 第二轮再放逐一名好人：2 狼 vs 2 好人，狼人阵营获胜
    assert werewolf.apply_action(game, [], host, "vote.result", {"targetId": good[1]}) == "finished"
    assert game["winner"] == "werewolf"
    snap = werewolf.public_snapshot(game, "finished", viewer_id=host, is_host=True)
    assert snap["winnerName"] == "狼人阵营获胜"
    assert good[0] in snap["eliminated"] and good[1] in snap["eliminated"]


def test_good_team_wins_when_all_wolves_eliminated() -> None:
    game = make_game(6)
    host = game["hostId"]
    wolves = [pid for pid, role in game["roles"].items() if role == "werewolf"]

    advance_to_voting(game)
    werewolf.apply_action(game, [], host, "vote.result", {"targetId": wolves[0]})
    assert game["winner"] is None

    advance_to_voting(game)
    phase = werewolf.apply_action(game, [], host, "vote.result", {"targetId": wolves[1]})
    assert phase == "finished"
    assert game["winner"] == "villager"


def test_vote_no_one_advances_round() -> None:
    game = make_game(6)
    host = game["hostId"]
    advance_to_voting(game)
    phase = werewolf.apply_action(game, [], host, "vote.result", {"targetId": None})
    assert phase == "night"
    assert game["round"] == 2
    assert game["lastEliminated"] is None
    assert game["eliminated"] == []


def test_vote_validation() -> None:
    game = make_game(6)
    host = game["hostId"]

    with pytest.raises(werewolf.GameError) as exc_info:
        werewolf.apply_action(game, [], host, "vote.result", {"targetId": "p1"})
    assert exc_info.value.code == "NOT_VOTING"

    advance_to_voting(game)
    with pytest.raises(werewolf.GameError) as exc_info:
        werewolf.apply_action(game, [], host, "vote.result", {"targetId": "nobody"})
    assert exc_info.value.code == "INVALID_TARGET"

    werewolf.apply_action(game, [], host, "vote.result", {"targetId": "p1"})
    advance_to_voting(game)
    with pytest.raises(werewolf.GameError) as exc_info:
        werewolf.apply_action(game, [], host, "vote.result", {"targetId": "p1"})
    assert exc_info.value.code == "TARGET_ELIMINATED"


def test_only_host_can_operate() -> None:
    game = make_game(6)
    with pytest.raises(werewolf.GameError) as exc_info:
        werewolf.apply_action(game, [], "p1", "phase.next", {})
    assert exc_info.value.code == "NOT_HOST"

    with pytest.raises(werewolf.GameError) as exc_info:
        werewolf.apply_action(game, [], "p1", "timer.start", {"seconds": 60})
    assert exc_info.value.code == "NOT_HOST"


def test_finished_game_rejects_further_actions() -> None:
    game = make_game(6)
    host = game["hostId"]
    advance_to_voting(game)
    werewolf.apply_action(game, [], host, "vote.result", {"targetId": None})
    game["winner"] = "villager"
    game["phase"] = "finished"

    with pytest.raises(werewolf.GameError) as exc_info:
        werewolf.apply_action(game, [], host, "timer.start", {"seconds": 60})
    assert exc_info.value.code == "GAME_FINISHED"


def test_unknown_action_rejected() -> None:
    game = make_game(6)
    with pytest.raises(werewolf.GameError) as exc_info:
        werewolf.apply_action(game, [], game["hostId"], "dance", {})
    assert exc_info.value.code == "UNKNOWN_ACTION"


def test_roster_sync_withdraws_new_host_and_departed_players(monkeypatch):
    monkeypatch.setattr(werewolf.random, "shuffle", lambda roles: None)
    ids = ["host", "p1", "p2", "p3", "p4", "p5", "p6"]
    game = werewolf.start_game(ids, "host")
    # p1/p2 是狼人，p3 是预言家；升任主持人不能继续参与对局。
    assert werewolf.sync_roster(game, ["p1", "p2", "p3", "p4", "p5", "p6"], "p1") == "night"
    snap = werewolf.public_snapshot(game, "night", viewer_id="p1", is_host=True)
    assert snap["yourRole"] is None and len(snap["roles"]) == 6
    assert "p1" in snap["eliminated"] and "p1" not in snap["aliveIds"]
    assert werewolf.apply_action(game, ids, "p1", "phase.next", {}) == "day"
    assert werewolf.sync_roster(game, ["p1", "p3", "p4", "p5", "p6"], "p1") == "finished"
    assert game["winner"] == "villager"
    assert {"p1", "p2"}.issubset(game["eliminated"])


def test_custom_board_assigns_exact_quantities_without_fixed_player_count():
    from collections import Counter
    players, host = make_players(11)
    game = werewolf.start_game(players, host, {"roleConfig": [
        {"name": "猎人", "count": 3},
        {"name": "守卫", "count": 2},
        {"name": "村民", "count": 6},
    ]})
    snapshot = werewolf.public_snapshot(game, "night", host, True)
    assert game["mode"] == "custom" and game["boardSize"] == 11
    assert Counter(r["roleName"] for r in snapshot["roles"]) == {"猎人": 3, "守卫": 2, "村民": 6}
    assert snapshot["yourRole"] is None
    for pid in players[1:]:
        own = werewolf.public_snapshot(game, "night", pid)
        assert own["yourRoleName"] in {"猎人", "守卫", "村民"}
        assert "roles" not in own and "roleCounts" not in own and "setup" not in own


@pytest.mark.parametrize(("config", "code"), [
    ({"roleConfig": []}, "INVALID_ROLE_CONFIG"),
    ({"roleConfig": "猎人"}, "INVALID_ROLE_CONFIG"),
    ({"roleConfig": [{"name": " ", "count": 1}]}, "INVALID_ROLE_NAME"),
    ({"roleConfig": [{"name": "身份" * 9, "count": 1}]}, "INVALID_ROLE_NAME"),
    ({"roleConfig": [{"name": "猎人", "count": True}]}, "INVALID_ROLE_COUNT"),
    ({"roleConfig": [{"name": "猎人", "count": 0}]}, "INVALID_ROLE_COUNT"),
    ({"roleConfig": [{"name": "猎人", "count": 1.5}]}, "INVALID_ROLE_COUNT"),
    ({"roleConfig": [{"name": "猎人", "count": 2}]}, "ROLE_COUNT_MISMATCH"),
    ({"roleConfig": [{"name": "A", "count": 1}, {"name": " a ", "count": 1}]}, "DUPLICATE_ROLE"),
    ({"roleConfig": [{"name": "猎人", "count": 1}], "hostParticipates": "false"}, "INVALID_HOST_MODE"),
])
def test_custom_board_validation(config, code):
    players, host = make_players(1)
    with pytest.raises(werewolf.GameError) as exc:
        werewolf.start_game(players, host, config)
    assert exc.value.code == code


def test_custom_board_host_participates_and_has_no_identity_overview():
    players, host = make_players(2)
    game = werewolf.start_game(players, host, {"hostParticipates": True, "roleConfig": [
        {"name": "狼人", "count": 1}, {"name": "村民", "count": 2},
    ]})
    snap = werewolf.public_snapshot(game, "night", host, True)
    assert snap["hostParticipates"] and not snap["canSeeAll"]
    assert snap["yourRoleName"] in {"狼人", "村民"}
    assert "roles" not in snap and "roleCounts" not in snap
    assert host in snap["aliveIds"]
    # 房主退出后，接任房主仍然是参与者，不获得其他人的身份。
    assert werewolf.sync_roster(game, players[1:], "p1") == "night"
    promoted = werewolf.public_snapshot(game, "night", "p1", True)
    assert "p1" in promoted["aliveIds"] and "host" not in promoted["aliveIds"]
    assert "roles" not in promoted and promoted["yourRoleName"]


def test_custom_board_has_no_automatic_winner_and_can_finish_manually():
    players, host = make_players(1)
    game = werewolf.start_game(players, host, {"roleConfig": [{"name": "狼人", "count": 1}]})
    advance_to_voting(game)
    assert werewolf.apply_action(game, players, host, "vote.result", {"targetId": "p1"}) == "night"
    assert game["winner"] is None
    assert werewolf.apply_action(game, players, host, "round.finish", {}) == "finished"
    assert game["winner"] is None
    with pytest.raises(werewolf.GameError) as exc:
        werewolf.apply_action(game, players, host, "timer.start", {"seconds": 60})
    assert exc.value.code == "GAME_FINISHED"
