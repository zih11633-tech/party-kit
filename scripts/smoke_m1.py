"""M1 端到端冒烟：真实 uvicorn 进程 + 真实 WebSocket 客户端（非 TestClient）。

用法：
  1. 终端 A：python -m uvicorn server.main:app --port 8010
  2. 终端 B：python scripts/smoke_m1.py [ws://127.0.0.1:8010/ws]

验证：建房 → 加入 → 准备 → 开始 → 猜数 → 掉线 → 带 token 重连恢复座位 → 继续游戏。
"""

from __future__ import annotations

import asyncio
import json
import sys

import websockets

URL = sys.argv[1] if len(sys.argv) > 1 else "ws://127.0.0.1:8010/ws"


class Client:
    def __init__(self, ws, name: str) -> None:
        self.ws = ws
        self.name = name
        self.seq = 0

    async def send(self, msg_type: str, payload: dict) -> None:
        self.seq += 1
        await self.ws.send(
            json.dumps({"type": msg_type, "seq": self.seq, "payload": payload, "ts": 0})
        )

    async def recv_state(self) -> dict:
        while True:
            raw = await asyncio.wait_for(self.ws.recv(), timeout=5)
            msg = json.loads(raw)
            if msg["type"] == "state":
                return msg["payload"]
            if msg["type"] == "error":
                raise AssertionError(f"{self.name} 收到 error：{msg['payload']}")


async def main() -> None:
    host_ws = await websockets.connect(URL)
    host = Client(host_ws, "host")
    guest_ws = await websockets.connect(URL)
    guest = Client(guest_ws, "guest")

    await host.send("room.create", {"nickname": "房主", "gameType": "bomb"})
    host_state = await host.recv_state()
    room_id = host_state["roomId"]
    assert host_state["you"]["isHost"] is True
    print(f"[1] 建房成功 roomId={room_id}")

    await guest.send("room.join", {"roomId": room_id, "nickname": "小明"})
    await host.recv_state()
    guest_state = await guest.recv_state()
    guest_id = guest_state["you"]["playerId"]
    guest_token = guest_state["you"]["token"]
    assert len(guest_state["players"]) == 2
    print(f"[2] 加入成功 players={[p['nickname'] for p in guest_state['players']]}")

    await guest.send("player.ready", {"ready": True})
    await host.recv_state()
    await guest.recv_state()
    print("[3] 准备成功")

    await host.send("game.start", {})
    host_state = await host.recv_state()
    guest_state = await guest.recv_state()
    assert host_state["phase"] == "playing"
    assert host_state["game"]["bomb"] is None, "进行中不能泄漏炸弹"
    current_id = host_state["game"]["currentPlayerId"]
    print(f"[4] 开始成功 phase={host_state['phase']} 当前回合={current_id}")

    # 当前回合玩家猜一个必不命中的边界数：若 low=1 猜 1（除非炸弹就是 1）
    actor = host if current_id == host_state["you"]["playerId"] else guest
    await actor.send("game.action", {"action": "guess", "number": 1})
    host_state = await host.recv_state()
    guest_state = await guest.recv_state()
    phase_after_guess = host_state["phase"]
    print(f"[5] 猜数后 low={host_state['game']['low']} turnCount={host_state['game']['turnCount']}")

    # 客机掉线，房主应看到 online=False
    await guest_ws.close()
    offline = await host.recv_state()
    assert offline["players"][1]["online"] is False
    print("[6] 掉线广播 online=False 成功")

    # 新连接带 token 重连，应恢复原 playerId 且可继续游戏
    guest_ws2 = await websockets.connect(URL)
    guest2 = Client(guest_ws2, "guest2")
    await guest2.send("room.join", {"roomId": room_id, "token": guest_token, "nickname": ""})
    host_state = await host.recv_state()
    rejoined = await guest2.recv_state()
    assert rejoined["you"]["playerId"] == guest_id, "重连后 playerId 必须不变"
    assert rejoined["players"][1]["nickname"] == "小明", "空昵称重连应保留原昵称"
    assert rejoined["players"][1]["online"] is True
    assert rejoined["phase"] == phase_after_guess
    print(f"[7] 重连成功 playerId={guest_id} 昵称={rejoined['players'][1]['nickname']} phase={rejoined['phase']}")

    # 重连后重复 join（幂等）：仍只有一个座位
    await guest2.send("room.join", {"roomId": room_id, "token": guest_token, "nickname": ""})
    host_state = await host.recv_state()
    again = await guest2.recv_state()
    assert len(again["players"]) == 2
    assert again["you"]["playerId"] == guest_id
    print("[8] 重复 join 幂等成功，座位未丢失")

    # 正常猜到结算，再验证房主修改区间（含负数和 0）及空配置重开。
    host_state = await finish_round(host, guest2, host_state, again)
    await host.send("game.start", {"low": -20, "high": 20})
    host_state = await host.recv_state()
    guest_state = await guest2.recv_state()
    for state in (host_state, guest_state):
        assert state["phase"] == "playing"
        assert (state["game"]["low"], state["game"]["high"]) == (-20, 20)
        assert state["game"]["bomb"] is None
    print("[9] 自定义区间 -20~20 同步成功")
    host_state = await finish_round(host, guest2, host_state, guest_state)
    await host.send("game.start", {})
    host_state = await host.recv_state()
    guest_state = await guest2.recv_state()
    for state in (host_state, guest_state):
        assert state["phase"] == "playing"
        assert (state["game"]["low"], state["game"]["high"]) == (-20, 20)
        assert state["game"]["turnCount"] == 0
        assert state["game"]["bomb"] is None
    print("[10] 结算后复用原始区间成功")

    await host_ws.close()
    await guest_ws2.close()
    print("SMOKE OK")


async def finish_round(host: Client, guest: Client, host_state: dict, guest_state: dict) -> dict:
    # 二分当前区间，保证在有限轮次内命中，不读取隐藏炸弹。
    for _ in range(20):
        if host_state["phase"] == "finished":
            return host_state
        game = host_state["game"]
        assert game["bomb"] is None
        actor = host if game["currentPlayerId"] == host_state["you"]["playerId"] else guest
        await actor.send("game.action", {"action": "guess", "number": (game["low"] + game["high"]) // 2})
        host_state = await host.recv_state()
        guest_state = await guest.recv_state()
        assert host_state["game"] == guest_state["game"]
    raise AssertionError("二分猜数未能结束本局")


if __name__ == "__main__":
    asyncio.run(main())
