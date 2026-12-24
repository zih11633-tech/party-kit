"""M2 端到端冒烟：真实 uvicorn 进程 + 真实 WebSocket 客户端。

用法：
  1. 终端 A：python -m uvicorn server.main:app --port 8010
  2. 终端 B：python scripts/smoke_m2.py [ws://127.0.0.1:8010/ws]

覆盖：真心话大冒险（抽题不重复 + 自定义题）与狼人杀助手（经典/自由发牌、参与房主视角隔离、阶段/计时/放逐与重置）。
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

    async def recv_error(self) -> dict:
        while True:
            raw = await asyncio.wait_for(self.ws.recv(), timeout=5)
            msg = json.loads(raw)
            if msg["type"] == "error":
                return msg["payload"]
            if msg["type"] == "state":
                continue


async def drain(clients: list[Client]) -> dict[str, dict]:
    """读取每个客户端一条 state，返回 {name: state}。"""
    result = {}
    for client in clients:
        result[client.name] = await client.recv_state()
    return result


async def smoke_truth() -> None:
    host_ws = await websockets.connect(URL)
    guest_ws = await websockets.connect(URL)
    host = Client(host_ws, "host")
    guest = Client(guest_ws, "guest")
    both = [host, guest]

    await host.send("room.create", {"nickname": "房主", "gameType": "truth"})
    host_state = await host.recv_state()
    room_id = host_state["roomId"]

    await guest.send("room.join", {"roomId": room_id, "nickname": "小明"})
    await drain(both)
    await guest.send("player.ready", {"ready": True})
    await drain(both)
    await host.send("game.start", {})
    states = await drain(both)
    game = states["host"]["game"]
    truth_total = game["counts"]["truth"]["total"]
    dare_total = game["counts"]["dare"]["total"]
    assert game["pack"] == "mixed"
    assert truth_total == dare_total == 410
    assert {p["key"] for p in game["packs"]} == {"mixed", "family", "classmate", "friends", "crush", "icebreaker", "workplace", "couple", "holiday"}
    print(f"[truth 1] 开局成功，混合类题库 {truth_total} 真心话 + {dare_total} 大冒险，共 9 个分类")

    texts = set()
    for _ in range(3):
        await guest.send("game.action", {"action": "draw", "kind": "truth"})
        states = await drain(both)
        current = states["host"]["game"]["current"]
        assert states["guest"]["game"]["current"]["text"] == current["text"]
        texts.add(current["text"])
    assert len(texts) == 3, "三次抽题不应重复"
    assert states["host"]["game"]["counts"]["truth"]["remaining"] == truth_total - 3
    print(f"[truth 2] 连抽 3 张真心话不重复：{sorted(texts)}")

    await guest.send(
        "game.action", {"action": "add", "kind": "dare", "text": "学猫叫三声"}
    )
    states = await drain(both)
    assert states["host"]["game"]["customCount"] == 1
    assert states["host"]["game"]["counts"]["dare"]["total"] == dare_total + 1
    print("[truth 3] 房间内自定义题生效")

    # 房主切换到「家庭类」：重新洗牌、清空自定义题，题库只剩家庭类 60+60
    await host.send("game.start", {"category": "family"})
    states = await drain(both)
    family = states["host"]["game"]
    assert family["pack"] == "family"
    assert family["counts"]["truth"]["total"] == 60
    assert family["counts"]["dare"]["total"] == 60
    assert family["customCount"] == 0
    await guest.send("game.action", {"action": "draw", "kind": "truth"})
    states = await drain(both)
    assert states["guest"]["game"]["current"]["categoryName"] == "家庭类"
    print("[truth 4] 房主切换家庭类题库成功，抽到题目均属家庭类")

    for category, label, expected in (("icebreaker", "破冰新人类", 60), ("workplace", "职场同事类", 60), ("couple", "情侣类", 25), ("holiday", "节日聚会类", 25)):
        await host.send("game.start", {"category": category})
        states = await drain(both)
        game = states["host"]["game"]
        assert game["pack"] == category
        assert game["counts"]["truth"]["total"] == game["counts"]["dare"]["total"] == expected
        await guest.send("game.action", {"action": "draw", "kind": "dare"})
        states = await drain(both)
        assert states["host"]["game"]["current"]["categoryName"] == label
        assert states["host"]["game"]["current"] == states["guest"]["game"]["current"]
    print("[truth 5] 破冰、职场、情侣及节日题库切换、抽题及双端同步成功")

    # 非房主切换题库被拒绝
    await guest.send("game.start", {"category": "crush"})
    error = await guest.recv_error()
    assert error["code"] == "NOT_HOST"

    await host_ws.close()
    await guest_ws.close()


async def smoke_werewolf() -> None:
    sockets = [await websockets.connect(URL) for _ in range(7)]
    host = Client(sockets[0], "host")
    guests = [Client(sockets[i], "p%d" % i) for i in range(1, 7)]
    joined = [host]

    await host.send("room.create", {"nickname": "主持人", "gameType": "werewolf"})
    host_state = await host.recv_state()
    room_id = host_state["roomId"]

    for guest in guests:
        await guest.send("room.join", {"roomId": room_id, "nickname": guest.name})
        await drain(joined)
        await guest.recv_state()
        joined.append(guest)

    for guest in guests:
        await guest.send("player.ready", {"ready": True})
        await drain(joined)

    await host.send("game.start", {})
    states = await drain(joined)
    host_game = states["host"]["game"]
    assert states["host"]["phase"] == "night"
    assert len(host_game["roles"]) == 6
    assert host_game["roleCounts"] == {
        "werewolf": 2,
        "seer": 1,
        "witch": 1,
        "villager": 2,
    }
    print("[wolf 1] 6 人局发身份完成：2 狼 1 预言家 1 女巫 2 平民")

    roles_seen = []
    for guest in guests:
        game = states[guest.name]["game"]
        assert "roles" not in game, "玩家视角不能拿到全场身份"
        assert "roleCounts" not in game
        assert game["yourRoleName"]
        roles_seen.append(game["yourRole"])
    assert sorted(roles_seen) == sorted(
        ["werewolf", "werewolf", "seer", "witch", "villager", "villager"]
    )
    print("[wolf 2] 玩家视角只含自己身份，6 人身份分布正确")

    # 非主持人操作被拒
    await guests[0].send("game.action", {"action": "phase.next"})
    error = await guests[0].recv_error()
    assert error["code"] == "NOT_HOST"
    print("[wolf 3] 非主持人操作被拒：NOT_HOST")

    # 主持人推进到白天并开 60 秒倒计时
    await host.send("game.action", {"action": "phase.next"})
    states = await drain(joined)
    assert states["host"]["phase"] == "day"
    await host.send("game.action", {"action": "timer.start", "seconds": 60})
    states = await drain(joined)
    timer = states["p1"]["game"]["timer"]
    assert timer["running"] is True and timer["totalSeconds"] == 60
    print("[wolf 4] 白天倒计时已同步到所有客户端")

    # 进入投票并放逐 p1
    await host.send("game.action", {"action": "phase.next"})
    states = await drain(joined)
    assert states["host"]["phase"] == "voting"
    p1_id = states["p1"]["you"]["playerId"]
    await host.send("game.action", {"action": "vote.result", "targetId": p1_id})
    states = await drain(joined)
    host_state = states["host"]
    assert p1_id in host_state["game"]["eliminated"]
    assert host_state["phase"] in {"night", "finished"}
    assert host_state["game"]["round"] == 2
    assert p1_id not in states["p1"]["game"]["aliveIds"]
    print(f"[wolf 5] 放逐成功，进入第 2 轮，phase={host_state['phase']}")

    for ws in sockets:
        await ws.close()


async def smoke_custom_roles() -> None:
    async with websockets.connect(URL) as host_ws, websockets.connect(URL) as guest_ws:
        host, guest = Client(host_ws, "host"), Client(guest_ws, "guest")
        clients = [host, guest]
        await host.send("room.create", {"nickname": "房主", "gameType": "werewolf"})
        state = await host.recv_state()
        await guest.send("room.join", {"roomId": state["roomId"], "nickname": "玩家"})
        await drain(clients)
        await guest.send("player.ready", {"ready": True})
        await drain(clients)
        await host.send("game.start", {"hostParticipates": True, "roleConfig": [
            {"name": "猎人", "count": 1}, {"name": "守卫", "count": 1},
        ]})
        states = await drain(clients)
        assert {s["game"]["yourRoleName"] for s in states.values()} == {"猎人", "守卫"}
        assert all("roles" not in s["game"] for s in states.values())
        print("[custom 1] 两人自由发牌成功，参与房主也不知道其他身份")
        await host.send("game.action", {"action": "round.finish"})
        states = await drain(clients)
        assert all(s["phase"] == "finished" and s["game"]["winner"] is None for s in states.values())
        await host.send("game.start", {})
        states = await drain(clients)
        assert {s["game"]["yourRoleName"] for s in states.values()} == {"猎人", "守卫"}
        print("[custom 2] 手动结束后按原配置再次发牌成功")
        await host.send("game.action", {"action": "round.reset"})
        states = await drain(clients)
        assert all(s["phase"] == "waiting" and s["game"] is None for s in states.values())
        print("[custom 3] 收回身份、返回房间、重新配置成功")


async def main() -> None:
    await smoke_truth()
    await smoke_werewolf()
    await smoke_custom_roles()
    print("SMOKE M2 OK")


if __name__ == "__main__":
    asyncio.run(main())
