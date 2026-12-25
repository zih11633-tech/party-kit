"""Check an operator-installed Pikafish before restarting the backend.

From the repository root: python -m scripts.check_pikafish
"""
from server.games import pikafish, xiangqi


def main():
    if not pikafish.available():
        print("未找到有效的 PARTY_KIT_PIKAFISH_PATH（或指定 NNUE 文件不存在）。")
        return 1
    game=xiangqi.start_game(["red","black"],"red")
    try:
        for side in ("red","black"):
            assert game["currentSide"]==side
            move=pikafish.choose_move(game,movetime_ms=800)
            if move is None:
                print("引擎未返回走棋结果。")
                return 1
            print(f"{side}: {pikafish.encode_move(move)}，合法着法")
            xiangqi.apply_action(game,["red","black"],game["currentPlayerId"],"move",xiangqi.encode(move))
    except pikafish.EngineError as exc:
        print(f"引擎检查失败：{exc}。请检查 CPU 版本、NNUE 文件与路径。")
        return 1
    print("PIKAFISH CHECK OK：红/黑走棋与 UCI 通信正常。")
    return 0


if __name__=="__main__":
    raise SystemExit(main())
