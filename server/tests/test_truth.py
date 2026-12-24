"""真心话大冒险玩法纯逻辑单元测试。"""

from __future__ import annotations

import pytest

from server.games import truth


def make_questions() -> list[dict[str, str]]:
    return [
        {"kind": "truth", "text": "真心话一"},
        {"kind": "truth", "text": "真心话二"},
        {"kind": "dare", "text": "大冒险一"},
    ]


def make_game(questions: list[dict[str, str]] | None = None) -> dict:
    return truth.start_game(
        ["p1", "p2"], "p1", {"questions": questions if questions is not None else make_questions()}
    )


def test_start_requires_two_players() -> None:
    with pytest.raises(truth.GameError) as exc_info:
        truth.start_game(["p1"], "p1", {"questions": make_questions()})
    assert exc_info.value.code == "NEED_MORE_PLAYERS"


def test_start_rejects_empty_deck() -> None:
    with pytest.raises(truth.GameError) as exc_info:
        truth.start_game(["p1", "p2"], "p1", {"questions": []})
    assert exc_info.value.code == "NO_QUESTIONS"


def test_draw_does_not_repeat_until_exhausted() -> None:
    game = make_game()
    first = truth.apply_action(game, ["p1", "p2"], "p1", "draw", {"kind": "truth"})
    assert first == "playing"
    text1 = game["current"]["text"]
    assert game["current"]["kind"] == "truth"
    assert game["current"]["kindName"] == "真心话"
    assert game["current"]["byPlayerId"] == "p1"

    truth.apply_action(game, ["p1", "p2"], "p2", "draw", {"kind": "truth"})
    text2 = game["current"]["text"]
    assert text2 != text1, "同一类型题目在抽完前不应重复"

    # 第三次抽真心话：该类已抽完，重置后重新从两条里抽
    truth.apply_action(game, ["p1", "p2"], "p1", "draw", {"kind": "truth"})
    assert game["current"]["text"] in {text1, text2}
    assert len(game["usedIds"]) == 1


def test_draw_respects_kind_and_any() -> None:
    game = make_game()
    truth.apply_action(game, ["p1", "p2"], "p1", "draw", {"kind": "dare"})
    assert game["current"]["kind"] == "dare"
    assert game["current"]["text"] == "大冒险一"

    # any：三类剩余都能抽；此处只剩两条真心话未用
    truth.apply_action(game, ["p1", "p2"], "p2", "draw", {"kind": "any"})
    assert game["current"]["kind"] == "truth"


def test_draw_invalid_kind() -> None:
    game = make_game()
    with pytest.raises(truth.GameError) as exc_info:
        truth.apply_action(game, ["p1", "p2"], "p1", "draw", {"kind": "sing"})
    assert exc_info.value.code == "INVALID_KIND"


def test_add_custom_question_can_be_drawn() -> None:
    game = make_game()
    phase = truth.apply_action(
        game, ["p1", "p2"], "p1", "add", {"kind": "dare", "text": "  对镜头笑一个  "}
    )
    assert phase == "playing"
    custom = [q for q in game["deck"] if q["custom"]]
    assert len(custom) == 1
    assert custom[0]["text"] == "对镜头笑一个"

    drawn_texts = set()
    for _ in range(3):
        truth.apply_action(game, ["p1", "p2"], "p1", "draw", {"kind": "dare"})
        drawn_texts.add(game["current"]["text"])
    assert "对镜头笑一个" in drawn_texts


def test_add_validates_kind_and_text() -> None:
    game = make_game()
    with pytest.raises(truth.GameError) as exc_info:
        truth.apply_action(game, ["p1", "p2"], "p1", "add", {"kind": "x", "text": "有效题目"})
    assert exc_info.value.code == "INVALID_KIND"

    with pytest.raises(truth.GameError) as exc_info:
        truth.apply_action(game, ["p1", "p2"], "p1", "add", {"kind": "truth", "text": "短"})
    assert exc_info.value.code == "INVALID_QUESTION"

    with pytest.raises(truth.GameError) as exc_info:
        truth.apply_action(game, ["p1", "p2"], "p1", "add", {"kind": "truth", "text": "字" * 61})
    assert exc_info.value.code == "INVALID_QUESTION"


def test_snapshot_counts_and_does_not_expose_deck() -> None:
    game = make_game()
    snap = truth.public_snapshot(game, "playing", viewer_id="p1", is_host=True)
    assert "deck" not in snap
    assert snap["counts"]["truth"] == {"kind": "truth", "kindName": "真心话", "total": 2, "remaining": 2}
    assert snap["counts"]["dare"]["total"] == 1
    assert snap["current"] is None

    truth.apply_action(game, ["p1", "p2"], "p2", "draw", {"kind": "truth"})
    snap = truth.public_snapshot(game, "playing")
    assert snap["counts"]["truth"]["remaining"] == 1
    assert snap["current"]["text"] in {"真心话一", "真心话二"}
    assert snap["historyCount"] == 1
    assert snap["customCount"] == 0


def test_unknown_action_rejected() -> None:
    game = make_game()
    with pytest.raises(truth.GameError) as exc_info:
        truth.apply_action(game, ["p1", "p2"], "p1", "reset", {})
    assert exc_info.value.code == "UNKNOWN_ACTION"


def test_builtin_questions_file_is_healthy() -> None:
    """内置题库：结构合法、分类齐全、每类题量足够、无重复。"""
    questions = truth.load_questions()
    assert len(questions) == 820
    kinds = {q["kind"] for q in questions}
    assert kinds == {"truth", "dare"}
    assert all(2 <= len(q["text"]) <= 60 for q in questions)
    assert all(q["category"] in truth.CATEGORIES for q in questions)
    keys = [(q["kind"], q["text"]) for q in questions]
    assert len(keys) == len(set(keys)), "内置题库不应有重复题目"
    for category in truth.CATEGORIES:
        for kind in truth.KINDS:
            count = sum(1 for q in questions if q["category"] == category and q["kind"] == kind)
            expected = 25 if category in ("couple", "holiday") else 60
            assert count == expected, f"{category}/{kind} 应为 {expected} 道"


def test_category_pack_filters_questions() -> None:
    questions = [
        {"kind": "truth", "category": "family", "text": "家庭真心话"},
        {"kind": "truth", "category": "friends", "text": "好友真心话"},
        {"kind": "dare", "category": "family", "text": "家庭大冒险"},
        {"kind": "dare", "category": "crush", "text": "暧昧大冒险"},
        {"kind": "truth", "text": "无分类题目"},
    ]
    game = truth.start_game(["p1", "p2"], "p1", {"questions": questions, "category": "family"})
    assert game["category"] == "family"
    assert game["categoryName"] == "家庭类"
    assert {q["text"] for q in game["deck"]} == {"家庭真心话", "家庭大冒险", "无分类题目"}

    snap = truth.public_snapshot(game, "playing")
    assert snap["pack"] == "family"
    assert snap["packName"] == "家庭类"
    packs = {p["key"]: p for p in snap["packs"]}
    assert packs["family"] == {"key": "family", "name": "家庭类", "truth": 1, "dare": 1, "total": 2}
    assert packs["friends"]["total"] == 1
    assert packs["mixed"]["total"] == 5

    mixed = truth.start_game(["p1", "p2"], "p1", {"questions": questions})
    assert mixed["category"] == "mixed"
    assert mixed["categoryName"] == "混合类"
    assert len(mixed["deck"]) == 5


def test_invalid_category_rejected() -> None:
    with pytest.raises(truth.GameError) as exc_info:
        truth.start_game(["p1", "p2"], "p1", {"questions": make_questions(), "category": "adult"})
    assert exc_info.value.code == "INVALID_CATEGORY"


def test_custom_question_drawable_in_specific_pack() -> None:
    questions = [{"kind": "truth", "category": "family", "text": "家庭真心话"}]
    game = truth.start_game(["p1", "p2"], "p1", {"questions": questions, "category": "family"})
    truth.apply_action(game, ["p1", "p2"], "p1", "add", {"kind": "dare", "text": "给家人一个微笑"})
    for _ in range(2):
        truth.apply_action(game, ["p1", "p2"], "p1", "draw", {"kind": "dare"})
        assert game["current"]["text"] == "给家人一个微笑"
        assert game["current"]["custom"] is True
        assert game["current"]["categoryName"] is None
    assert truth.public_snapshot(game, "playing")["customCount"] == 1


def test_duplicate_question_cannot_enter_deck():
    game = make_game(make_questions() + [{"kind": "truth", "text": " 真心话一 "}])
    assert len(game["deck"]) == 3
    with pytest.raises(truth.GameError) as error:
        truth.apply_action(game, ["p1", "p2"], "p2", "add", {"kind": "truth", "text": "真心话一"})
    assert error.value.code == "DUPLICATE_QUESTION"
    assert len(game["deck"]) == 3

@pytest.mark.parametrize("pack", truth.PACKS)
def test_expanded_question_pack_exhaustion(pack):
    """九个入口逐类抽完所有真心话、大冒险，不重复且正确重置。"""
    game = truth.start_game(["p1", "p2"], "p1", {"category": pack})
    total = 410 if pack == truth.MIXED else (25 if pack in ("couple", "holiday") else 60)
    for kind in truth.KINDS:
        seen = set()
        for _ in range(total):
            truth.apply_action(game, ["p1", "p2"], "p1", "draw", {"kind": kind})
            current = game["current"]
            assert current["kind"] == kind
            assert current["text"] not in seen
            if pack != truth.MIXED:
                assert current["category"] == pack
            seen.add(current["text"])
        assert len(seen) == total
        assert truth.public_snapshot(game, "playing")["counts"][kind]["remaining"] == 0
        truth.apply_action(game, ["p1", "p2"], "p2", "draw", {"kind": kind})
        assert game["current"]["text"] in seen
        assert truth.public_snapshot(game, "playing")["counts"][kind]["remaining"] == total - 1
