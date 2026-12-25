"""房间管理：建房、加入、离开、准备、开始与数字炸弹动作。

所有修改房间状态的方法都在 self._lock 内执行，并在变更后广播个性化 state 快照。
"""

from __future__ import annotations

import asyncio
import copy
import logging
import secrets
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

from .games import bomb, truth, werewolf, doudizhu, blackjack, gomoku, xiangqi, bluff

logger = logging.getLogger(__name__)
TIMER_POLL_SECONDS = 0.2
STATE_SEND_TIMEOUT = 1.5
SOCKET_CLOSE_TIMEOUT = 0.25
OFFLINE_GRACE_SECONDS = 60

MAX_PLAYERS = 9
WEREWOLF_MAX_ROOM_PLAYERS = werewolf.MAX_ROLE_PLAYERS
ROOM_ID_LENGTH = 6
ROOM_TTL_SECONDS = 2 * 3600
NICKNAME_MAX_LENGTH = 12
SUPPORTED_GAMES = {
    "bomb": "数字炸弹",
    "truth": "真心话大冒险",
    "werewolf": "狼人杀",
    "doudizhu": "斗地主",
    "blackjack": "21 点",
    "gomoku": "五子棋",
    "xiangqi": "中国象棋",
    "bluff": "虚实牌局",
}
GAME_MODULES = {"bomb": bomb, "truth": truth, "werewolf": werewolf, "doudizhu": doudizhu, "blackjack": blackjack, "gomoku": gomoku, "xiangqi": xiangqi, "bluff": bluff}
# 各玩法进入对局后的阶段名（用于判断是否“游戏进行中”）
IN_GAME_PHASES = {"playing", "night", "day", "voting"}
FINISHED_PHASE = "finished"
CARD_GAMES = {"doudizhu", "blackjack", "bluff"}
BOARD_GAMES = {"gomoku", "xiangqi"}
TIMED_GAMES = CARD_GAMES | BOARD_GAMES


class RoomError(Exception):
    """业务错误：由 main.py 转成 error 消息返回给客户端。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Player:
    player_id: str
    nickname: str
    token: str
    ready: bool = False
    online: bool = True
    websocket: WebSocket | None = None
    bot: bool = False
    offline_since: float | None = None


@dataclass
class Room:
    room_id: str
    game_type: str
    host_id: str
    players: list[Player] = field(default_factory=list)
    phase: str = "waiting"
    game: dict[str, Any] = field(default_factory=dict)
    werewolf_setup: dict[str, Any] | None = None
    blackjack_capacity: int = blackjack.DEFAULT_CAPACITY
    # 已结算的牌桌积分与当前手牌独立。成员变动只清空 game，不丢失剩余座位的积分。
    card_scores: dict[str, int] = field(default_factory=dict)
    completed_card_rounds: int = 0
    card_config: dict[str, Any] = field(default_factory=dict)
    last_card_dealer_id: str | None = None
    # 只保存已结算状态；换玩法不会保留旧手牌、身份或在途 AI 搜索。
    card_archive: dict[str, dict] = field(default_factory=dict)
    game_configs: dict[str, dict] = field(default_factory=dict)
    round_history: list[dict] = field(default_factory=list)
    game_rounds: dict[str, int] = field(default_factory=dict)
    player_stats: dict[str, dict] = field(default_factory=dict)
    result_recorded: bool = False
    game_epoch: int = 0
    # 唯一局代号也覆盖等待状态；每次重开/回房/切换均更新。
    game_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    # 真心话大冒险的题库分类（mixed/family/classmate/friends/crush）
    category: str = truth.MIXED
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def find_player(self, player_id: str) -> Player | None:
        for player in self.players:
            if player.player_id == player_id:
                return player
        return None

    def player_ids(self) -> list[str]:
        return [player.player_id for player in self.players]


class RoomManager:
    def __init__(self) -> None:
        self._rooms: dict[str, Room] = {}
        self._sessions: dict[WebSocket, tuple[str, str]] = {}
        self._lock = asyncio.Lock()
        self._xiangqi_tasks: dict[str, asyncio.Task] = {}
        self._xiangqi_searches: dict[str, tuple[Room, dict, str, threading.Event]] = {}
        # Prevent a busy server from spawning an unbounded number of search threads.
        self._xiangqi_slots = asyncio.Semaphore(2)

    # ---------- 工具方法 ----------

    def _new_room_id(self) -> str:
        for _ in range(100):
            room_id = "".join(
                secrets.choice("0123456789") for _ in range(ROOM_ID_LENGTH)
            )
            if room_id not in self._rooms:
                return room_id
        raise RoomError("ROOM_ID_EXHAUSTED", "房间号生成失败，请稍后再试")

    @staticmethod
    def _new_player(nickname: str, ready: bool) -> Player:
        return Player(
            player_id="p_" + uuid.uuid4().hex[:10],
            nickname=nickname,
            token=secrets.token_urlsafe(18),
            ready=ready,
        )

    @staticmethod
    def _clean_nickname(nickname: Any) -> str:
        if not isinstance(nickname, str):
            raise RoomError("INVALID_NICKNAME", "昵称不能为空")
        cleaned = nickname.strip()
        if not cleaned:
            raise RoomError("INVALID_NICKNAME", "昵称不能为空")
        if len(cleaned) > NICKNAME_MAX_LENGTH:
            raise RoomError("INVALID_NICKNAME", f"昵称不能超过 {NICKNAME_MAX_LENGTH} 个字")
        return cleaned

    @staticmethod
    def _clean_optional_nickname(nickname: Any) -> str | None:
        """可选昵称：重连时允许缺省或空串（保留原昵称），非空则按普通昵称校验。"""
        if nickname is None:
            return None
        if not isinstance(nickname, str):
            raise RoomError("INVALID_NICKNAME", "昵称不能为空")
        if not nickname.strip():
            return None
        return RoomManager._clean_nickname(nickname)

    def _bind(self, websocket: WebSocket, room_id: str, player_id: str) -> None:
        self._sessions[websocket] = (room_id, player_id)

    def _session(self, websocket: WebSocket) -> tuple[Room, Player]:
        binding = self._sessions.get(websocket)
        if binding is None:
            raise RoomError("NOT_IN_ROOM", "你还没有加入任何房间")
        room = self._rooms.get(binding[0])
        player = room.find_player(binding[1]) if room is not None else None
        if room is None or player is None or player.websocket is not websocket:
            self._sessions.pop(websocket, None)
            raise RoomError("NOT_IN_ROOM", "你还没有加入任何房间")
        return room, player

    @staticmethod
    def _guard_context(room: Room, player: Player, payload: dict) -> None:
        """逐条校验发出操作时的座位和局代号；兼容旧客户端未携带字段。"""
        if ("roomId" in payload and payload["roomId"] != room.room_id or
                "actorId" in payload and payload["actorId"] != player.player_id):
            raise RoomError("STALE_ROOM", "房间或座位已变化，请刷新页面")
        if ("gameEpoch" in payload and payload["gameEpoch"] != room.game_epoch or
                "gameId" in payload and payload["gameId"] != room.game_id):
            raise RoomError("STALE_GAME", "对局已变化，请操作最新页面")

    @staticmethod
    def _back_to_waiting(room: Room) -> None:
        room.phase = "waiting"
        room.game = {}
        room.game_id = uuid.uuid4().hex
        for member in room.players:
            member.ready = member.bot or member.player_id == room.host_id

    def _state_for(self, room: Room, player: Player) -> dict[str, Any]:
        return {
            "roomId": room.room_id,
            "gameType": room.game_type,
            "phase": room.phase,
            "hostId": room.host_id,
            "gameEpoch": room.game_epoch,
            "gameId": room.game_id,
            "gameConfig": copy.deepcopy(room.game_configs.get(room.game_type, {})) if room.game_type != "werewolf" or player.player_id == room.host_id else {},
            "roomRounds": dict(room.game_rounds),
            "roundHistory": copy.deepcopy(room.round_history),
            "playerStats": {kind: {p.player_id: dict(stats.get(p.player_id, {"played":0,"wins":0}))
                                   for p in room.players if not p.bot}
                            for kind, stats in room.player_stats.items()},
            "scoresByGame": {
                kind: {p.player_id: self._scores_for(room, kind).get(p.player_id, 0)
                       for p in room.players}
                for kind in sorted(CARD_GAMES)
            },
            "players": [
                {
                    "playerId": p.player_id,
                    "nickname": p.nickname,
                    "ready": p.ready,
                    "online": p.online,
                    "isHost": p.player_id == room.host_id,
                    **({"bot": True} if p.bot else {}),
                }
                for p in room.players
            ],
            **({"roleSetup": room.werewolf_setup, "maxPlayers": WEREWOLF_MAX_ROOM_PLAYERS} if
               room.game_type == "werewolf" and player.player_id == room.host_id else {}),
            **({"maxPlayers": self._capacity(room)} if room.game_type in CARD_GAMES else {}),
            **({"category": room.category} if room.game_type == "truth" else {}),
            **({"xiangqiMasterAvailable": xiangqi.pikafish.available()} if room.game_type == "xiangqi" else {}),
            **({
                "cardScores": {p.player_id: room.card_scores.get(p.player_id, 0) for p in room.players},
                "completedRounds": room.completed_card_rounds,
                "cardConfig": dict(room.card_config),
            } if room.game_type in CARD_GAMES else {}),
            "game": (
                GAME_MODULES[room.game_type].public_snapshot(
                    room.game,
                    room.phase,
                    viewer_id=player.player_id,
                    is_host=player.player_id == room.host_id,
                )
                if room.game
                else None
            ),
            "you": {
                "playerId": player.player_id,
                "isHost": player.player_id == room.host_id,
                "token": player.token,
            },
        }

    @staticmethod
    def _scores_for(room: Room, kind: str) -> dict:
        return room.card_scores if room.game_type == kind else room.card_archive.get(kind, {}).get("scores", {})

    @staticmethod
    def _save_config(room: Room) -> None:
        g, kind = room.game, room.game_type
        if not g:
            return
        if kind in CARD_GAMES:
            config = dict(room.card_config)
        elif kind == "bomb":
            config = {"low": g["initialLow"], "high": g["initialHigh"], "truthDare": g["truthDare"]}
        elif kind == "werewolf":
            config = copy.deepcopy(room.werewolf_setup or {})
        elif kind == "truth":
            config = {"category": g.get("category", room.category)}
        elif kind in BOARD_GAMES:
            config = {"fillBots": bool(g.get("botIds"))}
            if kind == "xiangqi":
                config["aiLevel"] = g.get("aiLevel") or "normal"
        else:
            return
        room.game_configs[kind] = config

    @staticmethod
    def _record_result(room: Room) -> None:
        if room.phase != FINISHED_PHASE or not room.game or room.result_recorded:
            return
        g, kind = room.game, room.game_type
        room.result_recorded = True
        room.game_rounds[kind] = room.game_rounds.get(kind, 0) + 1
        winners = set(g.get("winnerIds") or [])
        if g.get("winnerId"):
            winners.add(g["winnerId"])
        if kind == "blackjack":
            winners = {p for p, n in g.get("roundScores", {}).items() if n > 0}
        # 不根据狼人身份推断胜者个人，避免历史记录泄露隐藏身份。
        if kind in CARD_GAMES | BOARD_GAMES | {"bomb"}:
            stats = room.player_stats.setdefault(kind, {})
            for p in room.players:
                if p.bot:
                    continue
                stat = stats.setdefault(p.player_id, {"played": 0, "wins": 0})
                stat["played"] += 1
                stat["wins"] += int(p.player_id in winners)
        record = {
            "id": uuid.uuid4().hex, "gameType": kind, "round": room.game_rounds[kind],
            "finishedAt": int(time.time() * 1000),
            "players": [{"playerId": p.player_id, "nickname": p.nickname, "bot": p.bot,
                         "won": p.player_id in winners,
                         **({"delta": g.get("roundScores", {}).get(p.player_id, 0)} if kind in CARD_GAMES else {})}
                        for p in room.players],
            "result": g.get("winnerSide") or g.get("winner") or g.get("resultReason") or "",
        }
        room.round_history.append(record)
        del room.round_history[:-30]

    @staticmethod
    def _card_previous(room: Room) -> dict[str, Any]:
        """下局只继承已结算积分与局数；取消的局不会推进局号。"""
        return {
            **room.card_config,
            **room.game,
            "scores": room.card_scores,
            "round": room.completed_card_rounds,
            "dealerId": room.last_card_dealer_id,
        }

    @staticmethod
    def _record_card_settlement(room: Room) -> None:
        """在房间锁内提交完成的局；手动及超时结算共用，重复调用不累加。"""
        RoomManager._record_result(room)
        if room.game_type not in CARD_GAMES or room.phase != FINISHED_PHASE or not room.game:
            return
        completed = room.game["round"]
        if completed <= room.completed_card_rounds:
            return
        room.card_scores = dict(room.game["scores"])
        room.completed_card_rounds = completed
        if room.game_type == "blackjack":
            room.last_card_dealer_id = room.game["dealerId"]

    @staticmethod
    def _prune_card_scores(room: Room) -> None:
        # 退出者和被撤掉的补位机器人不再占用积分记录；AI 庄家是独立虚拟席位。
        keep = set(room.player_ids())
        if room.game_type == "blackjack":
            keep.add(blackjack.AI_DEALER)
        room.card_scores = {p: score for p, score in room.card_scores.items() if p in keep}

    @staticmethod
    def _capacity(room: Room) -> int:
        if room.game_type == "blackjack":
            return room.blackjack_capacity
        if room.game_type == "doudizhu":
            return 3
        if room.game_type == "bluff":
            return bluff.MAX_PLAYERS
        if room.game_type in BOARD_GAMES:
            return 2
        return WEREWOLF_MAX_ROOM_PLAYERS if room.game_type == "werewolf" else MAX_PLAYERS

    def _new_bot(self, roster: list[Player]) -> Player:
        existing = {p.nickname for p in roster}
        n = next(i for i in range(1, blackjack.MAX_PLAYERS + 2) if f"AI {i}" not in existing)
        player = self._new_player(f"AI {n}", ready=True)
        player.bot = True
        return player

    @staticmethod
    def _reset_actor_timer(room: Room, player_id: str) -> None:
        game = room.game
        if game.get("currentPlayerId") != player_id:
            return
        if room.game_type in BOARD_GAMES:
            xiangqi.common.reset_turn(game)
        elif room.game_type == "bluff":
            bluff._reset_timer(game)
        else:
            GAME_MODULES[room.game_type].reset_timer(game)

    @staticmethod
    def _waiting_after_finished(room: Room) -> None:
        if room.phase == FINISHED_PHASE:
            RoomManager._back_to_waiting(room)

    def _mark_offline(self, room: Room, player: Player) -> None:
        if player.websocket is not None:
            self._sessions.pop(player.websocket, None)
        player.online = False
        player.websocket = None
        if player.offline_since is None:
            player.offline_since = time.monotonic()
        if room.game_type in TIMED_GAMES and room.phase == "playing" and room.game and not player.bot:
            if room.game_type in BOARD_GAMES:
                room.game["agreement"] = None
                room.game["_undo"] = None
            auto = room.game.setdefault("offlineAutoIds", [])
            if player.player_id not in auto:
                auto.append(player.player_id)
                self._reset_actor_timer(room, player.player_id)

    @staticmethod
    async def _try_send(websocket: WebSocket, message: dict) -> bool:
        try:
            await asyncio.wait_for(websocket.send_json(message), STATE_SEND_TIMEOUT)
            return True
        except Exception:
            return False

    @staticmethod
    async def _close_stalled(websocket: WebSocket) -> None:
        try:
            await asyncio.wait_for(websocket.close(code=1011), SOCKET_CLOSE_TIMEOUT)
        except Exception:
            pass

    def _packet(self, room: Room, player: Player, seq: int | None = None) -> dict:
        return {"type": "state", "seq": seq, "payload": self._state_for(room, player),
                "ts": int(time.time() * 1000)}

    async def _send_state(self, room: Room, player: Player, seq: int | None = None) -> bool:
        websocket = player.websocket
        if websocket is None or not player.online:
            return False
        if not await self._try_send(websocket, self._packet(room, player, seq)):
            self._mark_offline(room, player)
            await self._close_stalled(websocket)
            return True
        return False

    async def _broadcast_state(
        self, room: Room, requester: WebSocket | None = None, seq: int | None = None
    ) -> None:
        # 同一张状态先按各人视角构造，再并行发送。慢座位有确定的超时，
        # 不能让所有其他座位依次等待一个网络 I/O。失败标记后再同步名单。
        while True:
            peers = [(p, p.websocket) for p in room.players if p.websocket is not None and p.online]
            packets = [self._packet(room, p, seq if requester is ws else None) for p, ws in peers]
            outcomes = await asyncio.gather(*(self._try_send(ws, msg) for (_, ws), msg in zip(peers, packets)))
            failed = [(p, ws) for (p, ws), ok in zip(peers, outcomes) if not ok]
            if not failed:
                return
            for player, _ in failed:
                self._mark_offline(room, player)
            await asyncio.gather(*(self._close_stalled(ws) for _, ws in failed))
            seq = None

    async def _expire_offline_locked(self, room: Room) -> None:
        now = time.monotonic()
        for player in list(room.players):
            if (not player.bot and not player.online and player.offline_since is not None
                    and now - player.offline_since >= OFFLINE_GRACE_SECONDS):
                await self._remove_player_locked(room, player)

    def _cleanup_idle_rooms(self) -> None:
        now = time.time()
        stale = [
            room_id
            for room_id, room in self._rooms.items()
            if now - room.updated_at > ROOM_TTL_SECONDS
            and not any(player.online and not player.bot for player in room.players)
        ]
        for room_id in stale:
            self._rooms.pop(room_id, None)

    def _xiangqi_ai_current(self, room: Room, game: dict, turn_id: str) -> bool:
        return (self._rooms.get(room.room_id) is room and room.game_type == "xiangqi"
                and room.game is game and room.phase == "playing"
                and game.get("turnId") == turn_id and xiangqi.common.ai_due(game)
                and any(p.online and not p.bot for p in room.players))

    async def _run_xiangqi_ai(self, room: Room, game: dict, turn_id: str, cancel: threading.Event) -> None:
        """Search a private position off the event loop and outside the room lock."""
        try:
            async with self._xiangqi_slots:
                async with self._lock:
                    if cancel.is_set() or not self._xiangqi_ai_current(room, game, turn_id):
                        return
                    snapshot = {
                        "board": [row[:] for row in game["board"]],
                        "currentSide": game["currentSide"],
                        "positions": dict(game["positions"]),
                        "quietMoves": game["quietMoves"],
                        "moveCount": game["moveCount"],
                        "aiEngine": game.get("aiEngine", "builtin"),
                        "aiLevel": game.get("aiLevel", xiangqi.DEFAULT_AI_LEVEL),
                        "_cancelSearch": cancel,
                    }
                try:
                    move = await asyncio.to_thread(xiangqi.choose_move, snapshot)
                except Exception:
                    logger.exception("象棋 AI 搜索异常，使用合法着法兜底")
                    if snapshot["aiLevel"] == "master":
                        snapshot["aiEngine"] = "fallback"
                    move = None
                async with self._lock:
                    # A resignation, departure, restart, or disconnect might have
                    # changed the room while this worker was thinking.
                    if cancel.is_set() or not self._xiangqi_ai_current(room, game, turn_id):
                        return
                    side = game["currentSide"]
                    if game["aiLevel"] == "master":
                        game["aiEngine"] = snapshot["aiEngine"]
                    if move is None or not xiangqi.legal_move(game["board"], side, *move):
                        if game["aiLevel"] == "master":
                            game["aiEngine"] = "fallback"
                        move = next(xiangqi.legal_moves(game["board"], side), None)
                    if move is None:
                        xiangqi.common.finish(game, xiangqi.enemy(side),
                            "checkmate" if xiangqi.in_check(game["board"], side) else "stalemate")
                        room.phase = game["phase"]
                    else:
                        room.phase = xiangqi.apply_action(game, room.player_ids(), game["currentPlayerId"],
                                                          "move", xiangqi.encode(move))
                    self._record_card_settlement(room)
                    room.updated_at = time.time()
                    await self._broadcast_state(room)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("象棋房间 %s AI 落子异常", room.room_id)
        finally:
            if self._xiangqi_tasks.get(room.room_id) is asyncio.current_task():
                self._xiangqi_tasks.pop(room.room_id, None)
                self._xiangqi_searches.pop(room.room_id, None)

    async def stop_xiangqi_tasks(self) -> None:
        for _, _, _, cancel in self._xiangqi_searches.values():
            cancel.set()
        tasks = list(self._xiangqi_tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._xiangqi_tasks.clear()
        self._xiangqi_searches.clear()

    async def _expire_timed_locked(self, room: Room) -> bool:
        if room.game_type not in TIMED_GAMES or room.phase != "playing" or not room.game:
            return False
        # 没有任何在线真人时暂停，保留座位等待重连/超时释放。
        if not any(p.online and not p.bot for p in room.players):
            return False
        if room.game_type == "xiangqi":
            # Do not await expensive search under the global room lock.
            if xiangqi.common.ai_due(room.game) and room.room_id not in self._xiangqi_tasks:
                cancel = threading.Event()
                turn = room.game["turnId"]
                self._xiangqi_searches[room.room_id] = (room, room.game, turn, cancel)
                self._xiangqi_tasks[room.room_id] = asyncio.create_task(
                    self._run_xiangqi_ai(room, room.game, turn, cancel))
            return False
        phase = GAME_MODULES[room.game_type].expire_turn(room.game, room.player_ids())
        if phase is None:
            return False
        room.phase = phase
        self._record_card_settlement(room)
        if any(p.online and not p.bot for p in room.players):
            room.updated_at = time.time()
        await self._broadcast_state(room)
        return True

    async def tick_timers(self) -> None:
        """每间房仍线性化清理及超时动作，但不把所有房间的广播串进同一次锁。"""
        async with self._lock:
            self._cleanup_idle_rooms()
            for room, game, turn, cancel in self._xiangqi_searches.values():
                if not self._xiangqi_ai_current(room, game, turn):
                    cancel.set()
            rooms = list(self._rooms.values())
        for room in rooms:
            async with self._lock:
                if self._rooms.get(room.room_id) is not room:
                    continue
                try:
                    await self._expire_offline_locked(room)
                    if self._rooms.get(room.room_id) is room:
                        await self._expire_timed_locked(room)
                except Exception:
                    logger.exception("牌桌房间 %s 超时动作异常", room.room_id)

    async def run_timers(self) -> None:
        while True:
            await asyncio.sleep(TIMER_POLL_SECONDS)
            await self.tick_timers()

    # ---------- 房间操作 ----------

    async def create_room(
        self,
        websocket: WebSocket,
        nickname: Any,
        game_type: Any = "bomb",
        seq: int | None = None,
        category: Any = None,
    ) -> None:
        clean_nickname = self._clean_nickname(nickname)
        if not isinstance(game_type, str) or game_type not in SUPPORTED_GAMES:
            raise RoomError("UNSUPPORTED_GAME", "暂不支持该玩法")
        # 真心话题库分类：缺省混合类，非法值直接拒绝（不影响其他玩法）
        room_category = truth.normalize_category(category) if game_type == "truth" else truth.MIXED
        async with self._lock:
            self._cleanup_idle_rooms()
            if websocket in self._sessions:
                await self._leave_locked(websocket)
            room = Room(
                room_id=self._new_room_id(),
                game_type=game_type,
                host_id="",
                category=room_category,
            )
            host = self._new_player(clean_nickname, ready=True)
            room.host_id = host.player_id
            room.players.append(host)
            host.websocket = websocket
            self._rooms[room.room_id] = room
            self._bind(websocket, room.room_id, host.player_id)
            await self._send_state(room, host, seq)

    async def join_room(
        self,
        websocket: WebSocket,
        room_id: Any,
        nickname: Any,
        token: Any = None,
        seq: int | None = None,
    ) -> None:
        if not isinstance(room_id, str) or not room_id.strip():
            raise RoomError("INVALID_ROOM_ID", "房间号不能为空")
        room_id = room_id.strip()
        clean_nickname = self._clean_optional_nickname(nickname)
        async with self._lock:
            self._cleanup_idle_rooms()
            room = self._rooms.get(room_id)
            if room is None:
                raise RoomError("ROOM_NOT_FOUND", "房间不存在或已关闭")

            await self._expire_offline_locked(room)
            if room_id not in self._rooms:
                raise RoomError("ROOM_NOT_FOUND", "房间不存在或已关闭")
            # 1) 重连优先：token 命中已有玩家则恢复原座位（不能先离开再查 token）
            if token is not None:
                if not isinstance(token, str) or not token:
                    raise RoomError("INVALID_TOKEN", "房间凭证无效，请重新加入")
                existing = next((p for p in room.players if not p.bot and p.token == token), None)
                if existing is not None:
                    await self._restore_seat(websocket, room, existing, clean_nickname, seq)
                    return
                raise RoomError("INVALID_TOKEN", "座位已释放，请重新加入房间")

            # 同一已绑定连接无 token 重复加入也不应删除原座位。
            binding = self._sessions.get(websocket)
            if not token and binding and binding[0] == room_id:
                existing = room.find_player(binding[1])
                if existing is not None and existing.websocket is websocket:
                    await self._restore_seat(websocket, room, existing, clean_nickname, seq)
                    return

            # 2) 先验证目标房间，失败不能影响原有座位。
            if room.phase in IN_GAME_PHASES:
                raise RoomError("ROOM_PLAYING", "房间正在游戏中，暂时无法加入")
            # 好友可在等候或结算后替换机器人，但绝不能加入正在打的牌局。
            replace_bot = next((p for p in reversed(room.players) if p.bot), None) if room.game_type in TIMED_GAMES else None
            if room.phase == FINISHED_PHASE and replace_bot is None:
                raise RoomError("ROOM_FINISHED", "本局已结束，请等待房主开始新一局")
            if len(room.players) >= self._capacity(room) and replace_bot is None:
                raise RoomError("ROOM_FULL", "房间人数已满")
            if clean_nickname is None:
                raise RoomError("INVALID_NICKNAME", "昵称不能为空")
            if binding and binding[0] == room_id:
                raise RoomError("INVALID_TOKEN", "房间凭证无效，请恢复原座位")
            if binding:
                await self._leave_locked(websocket)
            if replace_bot is not None:
                self._waiting_after_finished(room)
                room.players.remove(replace_bot)
                if room.game_type in CARD_GAMES:
                    self._prune_card_scores(room)
            player = self._new_player(clean_nickname, ready=False)
            player.websocket = websocket
            room.players.append(player)
            room.updated_at = time.time()
            self._bind(websocket, room.room_id, player.player_id)
            await self._broadcast_state(room, websocket, seq)

    async def _restore_seat(
        self,
        websocket: WebSocket,
        room: Room,
        player: Player,
        clean_nickname: str | None,
        seq: int | None = None,
    ) -> None:
        """把 websocket 绑定到已有玩家（重连/幂等重复 join），保留 playerId 与 token。"""
        binding = self._sessions.get(websocket)
        if binding is not None and binding != (room.room_id, player.player_id):
            # 同一连接原本在别的房间或别的座位：先正常离开，避免一个连接占两个座位
            await self._leave_locked(websocket)
        old_websocket = player.websocket
        if old_websocket is not None and old_websocket is not websocket:
            # 同一 token 在新连接恢复：解绑旧连接，旧连接后续消息会得到 NOT_IN_ROOM
            self._sessions.pop(old_websocket, None)
        was_offline = not player.online
        player.websocket = websocket
        player.online = True
        player.offline_since = None
        if was_offline and room.game and room.game_type in TIMED_GAMES:
            for key in ("offlineAutoIds", "autoPlayers"):
                controlled = room.game.get(key, [])
                if player.player_id in controlled:
                    controlled.remove(player.player_id)
            # 新回合标识使断线前的旧按钮和后台棋类搜索结果失效。
            if room.phase == "playing":
                self._reset_actor_timer(room, player.player_id)
        if clean_nickname:
            player.nickname = clean_nickname
        room.updated_at = time.time()
        self._bind(websocket, room.room_id, player.player_id)
        await self._broadcast_state(room, websocket, seq)

    async def leave_room(self, websocket: WebSocket, room_id: Any = None, token: Any = None) -> None:
        async with self._lock:
            if room_id is None and token is None:
                await self._leave_locked(websocket)
                return
            # 定向退出可从新连接恢复发送，不需要先重连入座；重试幂等。
            if not isinstance(room_id, str) or not room_id or not isinstance(token, str) or not token:
                raise RoomError("INVALID_TOKEN", "退出需要房间号和有效凭证")
            room = self._rooms.get(room_id)
            if room is not None:
                player = next((p for p in room.players if not p.bot and p.token == token), None)
                if player is not None:
                    await self._remove_player_locked(room, player)

    async def _leave_locked(self, websocket: WebSocket) -> None:
        binding = self._sessions.pop(websocket, None)
        if binding is None:
            return
        room = self._rooms.get(binding[0])
        if room is None:
            return
        player = room.find_player(binding[1])
        if player is None or player.websocket is not websocket:
            return
        await self._remove_player_locked(room, player)

    async def _remove_player_locked(self, room: Room, player: Player, requester=None, seq=None) -> None:
        if player not in room.players:
            return
        if player.websocket is not None:
            self._sessions.pop(player.websocket, None)
        departing_index = room.players.index(player)
        room.players.remove(player)
        for archive in room.card_archive.values():
            archive["scores"].pop(player.player_id, None)
        for stats in room.player_stats.values():
            stats.pop(player.player_id, None)
        if room.game_type in TIMED_GAMES:
            room.players[:] = [p for p in room.players if not p.bot]
        if room.game_type in CARD_GAMES:
            self._prune_card_scores(room)
        if not room.players:
            self._rooms.pop(room.room_id, None)
            return
        if room.host_id == player.player_id:
            # 优先转移给在线玩家，避免立即交给一个断线座位。
            new_host = next((p for p in room.players if p.online), room.players[0])
            room.host_id = new_host.player_id
            new_host.ready = True
            # 房主离开即主持人更换：同步给玩法状态（狼人杀主持人操作权限）
            if room.game.get("hostId") == player.player_id:
                room.game["hostId"] = new_host.player_id
        if room.game_type in TIMED_GAMES and room.phase != "waiting":
            self._back_to_waiting(room)
        if room.game_type == "werewolf" and room.phase in IN_GAME_PHASES and room.game:
            room.phase = werewolf.sync_roster(room.game, room.player_ids(), room.host_id)
            self._record_card_settlement(room)
        if room.game_type == "bomb" and room.phase in IN_GAME_PHASES:
            if len(room.players) < 2:
                self._back_to_waiting(room)
            elif room.game.get("currentPlayerId") == player.player_id:
                room.game["currentPlayerId"] = room.players[departing_index % len(room.players)].player_id
        room.updated_at = time.time()
        await self._broadcast_state(room, requester, seq)

    async def disconnect(self, websocket: WebSocket) -> None:
        """连接断开：保留座位并标记离线，等待重连。"""
        async with self._lock:
            binding = self._sessions.pop(websocket, None)
            if binding is None:
                return
            room = self._rooms.get(binding[0])
            if room is None:
                return
            player = room.find_player(binding[1])
            if player is None or player.websocket is not websocket:
                return
            self._mark_offline(room, player)
            room.updated_at = time.time()
            await self._broadcast_state(room)

    async def switch_game(self, websocket: WebSocket, payload: dict, seq=None) -> None:
        async with self._lock:
            room, player = self._session(websocket)
            self._guard_context(room, player, payload)
            if player.player_id != room.host_id:
                raise RoomError("NOT_HOST", "只有房主可以切换玩法")
            kind = payload.get("gameType")
            if not isinstance(kind, str) or kind not in SUPPORTED_GAMES:
                raise RoomError("UNSUPPORTED_GAME", "暂不支持该玩法")
            if kind == room.game_type:
                if await self._send_state(room, player, seq):
                    await self._broadcast_state(room)
                return
            if room.phase in IN_GAME_PHASES and payload.get("cancelCurrent") is not True:
                raise RoomError("GAME_RUNNING", "请先结束当前对局，或确认取消未完成的对局")
            humans = [p for p in room.players if not p.bot]
            capacity = {"blackjack": blackjack.MAX_PLAYERS, "doudizhu": 3, "bluff": bluff.MAX_PLAYERS,
                        "gomoku": 2, "xiangqi": 2, "werewolf": WEREWOLF_MAX_ROOM_PLAYERS}.get(kind, MAX_PLAYERS)
            if len(humans) > capacity:
                raise RoomError("ROOM_FULL", f"目标玩法最多支持 {capacity} 人，请先减少成员")
            self._record_card_settlement(room)
            self._save_config(room)
            if room.game_type in CARD_GAMES:
                self._prune_card_scores(room)
                keep = {p.player_id for p in humans} | ({blackjack.AI_DEALER} if room.game_type == "blackjack" else set())
                room.card_archive[room.game_type] = {
                    "scores": {p: n for p, n in room.card_scores.items() if p in keep},
                    "rounds": room.completed_card_rounds, "config": dict(room.card_config),
                    "dealerId": room.last_card_dealer_id,
                }
            search = self._xiangqi_searches.get(room.room_id)
            if search:
                search[3].set()
            room.game_type = kind
            if kind == "blackjack":
                room.blackjack_capacity = max(room.blackjack_capacity, len(humans))
            room.game = {}
            room.phase = "waiting"
            room.game_id = uuid.uuid4().hex
            room.game_epoch += 1
            room.result_recorded = False
            room.players = humans
            saved = room.card_archive.pop(kind, {})
            room.card_scores = dict(saved.get("scores", {}))
            room.completed_card_rounds = saved.get("rounds", 0)
            room.card_config = dict(saved.get("config", {}))
            room.last_card_dealer_id = saved.get("dealerId")
            room.werewolf_setup = copy.deepcopy(room.game_configs.get("werewolf")) if kind == "werewolf" else None
            if kind == "truth":
                room.category = room.game_configs.get("truth", {}).get("category", truth.MIXED)
            for member in humans:
                member.ready = member.player_id == room.host_id
            room.updated_at = time.time()
            await self._broadcast_state(room, websocket, seq)

    async def manage_player(self, websocket: WebSocket, payload: dict, seq=None, *, transfer=False) -> None:
        async with self._lock:
            room, actor = self._session(websocket)
            self._guard_context(room, actor, payload)
            if actor.player_id != room.host_id:
                raise RoomError("NOT_HOST", "只有房主可以管理成员")
            if room.phase in IN_GAME_PHASES:
                raise RoomError("GAME_RUNNING", "请在等待或结算时管理成员")
            target = room.find_player(payload.get("playerId"))
            if target is None or target.bot or target is actor:
                raise RoomError("INVALID_PLAYER", "请选择其他真人成员")
            if transfer:
                if not target.online:
                    raise RoomError("PLAYER_OFFLINE", "不能转让给离线成员")
                room.host_id = target.player_id
                target.ready = True
                if room.game.get("hostId") == actor.player_id:
                    room.game["hostId"] = target.player_id
                room.updated_at = time.time()
                await self._broadcast_state(room, websocket, seq)
                return
            removed_ws = target.websocket
            await self._remove_player_locked(room, target, websocket, seq)
            if removed_ws is not None:
                if not await self._try_send(removed_ws, {"type": "room.removed", "seq": None, "ts": int(time.time()*1000),
                                                "payload": {"roomId": room.room_id, "playerId": target.player_id}}):
                    await self._close_stalled(removed_ws)

    async def configure_room(self, websocket: WebSocket, payload: dict[str, Any], seq: int | None = None) -> None:
        async with self._lock:
            room, player = self._session(websocket)
            self._guard_context(room, player, payload)
            if player.player_id != room.host_id:
                raise RoomError("NOT_HOST", "只有房主可以修改房间人数")
            if room.game_type not in CARD_GAMES or room.phase not in ("waiting", FINISHED_PHASE):
                raise RoomError("INVALID_CONFIG", "仅等待或结算后的牌桌可修改 AI 座位")
            if "botCount" not in payload and "maxPlayers" not in payload:
                raise RoomError("INVALID_CONFIG", "缺少人数设置")
            capacity = self._capacity(room)
            if "maxPlayers" in payload:
                if room.game_type != "blackjack":
                    raise RoomError("INVALID_CONFIG", "只有 21 点支持修改人数上限")
                capacity = payload["maxPlayers"]
                if type(capacity) is not int or not 1 <= capacity <= blackjack.MAX_PLAYERS:
                    raise RoomError("INVALID_CONFIG", "人数上限必须是 1～12 的整数")
            humans = [p for p in room.players if not p.bot]
            bots = [p for p in room.players if p.bot]
            count = payload.get("botCount", len(bots))
            if type(count) is not int or not 0 <= count <= capacity - len(humans):
                raise RoomError("INVALID_CONFIG", "AI 数量超出剩余座位")
            if len(bots) != count:
                self._waiting_after_finished(room)
                roster = humans + bots[:count]
                while len(roster) < len(humans) + count:
                    roster.append(self._new_bot(roster))
                room.players = roster
                self._prune_card_scores(room)
            if room.game_type == "blackjack":
                room.blackjack_capacity = capacity
            room.updated_at = time.time()
            await self._broadcast_state(room, websocket, seq)

    async def set_ready(self, websocket: WebSocket, ready: Any, seq: int | None = None, *, context=None) -> None:
        if not isinstance(ready, bool):
            raise RoomError("INVALID_MESSAGE", "ready 必须是布尔值")
        async with self._lock:
            room, player = self._session(websocket)
            self._guard_context(room, player, context or {})
            if room.phase != "waiting":
                raise RoomError("ROOM_PLAYING", "游戏进行中不能修改准备状态")
            if player.player_id == room.host_id:
                raise RoomError("HOST_ALWAYS_READY", "房主无需准备")
            player.ready = ready
            room.updated_at = time.time()
            await self._broadcast_state(room, websocket, seq)

    async def start_game(self, websocket: WebSocket, payload: dict[str, Any], seq: int | None = None) -> None:
        async with self._lock:
            room, player = self._session(websocket)
            self._guard_context(room, player, payload)
            if player.player_id != room.host_id:
                raise RoomError("NOT_HOST", "只有房主可以开始游戏")
            if room.phase in IN_GAME_PHASES and room.game_type != "truth":
                raise RoomError("GAME_RUNNING", "游戏正在进行中")
            if len(room.players) < 2 and room.game_type not in TIMED_GAMES:
                raise RoomError("NEED_MORE_PLAYERS", "至少需要 2 名玩家才能开始")
            if any(not p.online for p in room.players if not p.bot):
                raise RoomError("PLAYER_OFFLINE", "还有玩家离线，请等待重连或座位释放")
            if any(
                not p.ready for p in room.players if p.player_id != room.host_id
            ):
                raise RoomError("NOT_READY", "还有玩家未准备")
            payload = {k: v for k, v in payload.items() if k not in ("gameEpoch","gameId","roomId","actorId")}
            module = GAME_MODULES[room.game_type]
            # 真心话的公开协议只接受题库分类参数；不能通过客户端替换题库。
            if room.game_type == "truth":
                requested = payload.get("category") if isinstance(payload, dict) else None
                if requested is None and room.game:
                    requested = room.game.get("category")
                if requested is None:
                    requested = room.category
                config = {"category": requested}
            else:
                config = {**(room.game_configs.get(room.game_type, {}) if not room.game else {}), **payload}
            if room.game_type == "werewolf" and not config and room.werewolf_setup is not None:
                config = room.werewolf_setup
            if room.game_type == "bomb" and room.game:
                # 重开沿用上局起始区间，不使用已经收缩后的 low/high。
                config = {
                    "low": room.game.get("initialLow", bomb.DEFAULT_LOW),
                    "high": room.game.get("initialHigh", bomb.DEFAULT_HIGH),
                    "truthDare": room.game.get("truthDare", False),
                    **config,
                }
            if room.game_type == "doudizhu":
                fill = config.get("fillBots", bool(room.game.get("botIds")))
                if type(fill) is not bool:
                    raise RoomError("INVALID_CONFIG", "AI 补位开关必须为布尔值")
                # 在合法发牌完成后才将新机器人座位加入房间，失败不改变成员。
                roster = list(room.players)
                if fill:
                    while len(roster) < 3:
                        bot = self._new_player(f"AI {len(roster)+1}", ready=True)
                        bot.bot = True
                        roster.append(bot)
                if len(roster) == 1:
                    raise RoomError("NEED_MORE_PLAYERS", "请选择 AI 补位或邀请好友")
                ids = [p.player_id for p in roster]
                room.game = doudizhu.start_game(ids, room.host_id, config, previous=self._card_previous(room),
                                               bot_ids=[p.player_id for p in roster if p.bot])
                room.players = roster
            elif room.game_type == "bluff":
                old_bots = [p for p in room.players if p.bot]
                roster = [p for p in room.players if not p.bot]
                fill = config.get("fillBots", bool(old_bots))
                target = config.get("tableSize", max(2, len(room.players)))
                if type(fill) is not bool or type(target) is not int or not 2 <= target <= bluff.MAX_PLAYERS:
                    raise RoomError("INVALID_CONFIG", "AI 补位和牌桌人数设置无效")
                if fill:
                    if target < len(roster):
                        raise RoomError("INVALID_CONFIG", "人数不能少于当前真人")
                    while len(roster) < target:
                        bot = old_bots.pop(0) if old_bots else self._new_player(f"AI {len(roster)+1}", ready=True)
                        bot.bot = True
                        roster.append(bot)
                room.game = bluff.start_game([p.player_id for p in roster], room.host_id, config,
                                             previous=self._card_previous(room), bot_ids=[p.player_id for p in roster if p.bot])
                room.players = roster
                self._prune_card_scores(room)
            elif room.game_type in BOARD_GAMES:
                fill = config.get("fillBots", bool(room.game.get("botIds")))
                if type(fill) is not bool:
                    raise RoomError("INVALID_CONFIG", "AI 开关必须是布尔值")
                roster = list(room.players)
                if len(roster) == 1 and fill:
                    bot = self._new_player("AI 对手", ready=True)
                    bot.bot = True
                    roster.append(bot)
                room.game = module.start_game([p.player_id for p in roster], room.host_id, config,
                                              previous=room.game, bot_ids=[p.player_id for p in roster if p.bot])
                room.players = roster
            elif room.game_type == "blackjack":
                room.game = blackjack.start_game(room.player_ids(),room.host_id,config,previous=self._card_previous(room),
                                                bot_ids=[p.player_id for p in room.players if p.bot])
            else:
                room.game = module.start_game(room.player_ids(), room.host_id, config)
            room.result_recorded = False
            room.game_id = uuid.uuid4().hex
            if room.game_type in CARD_GAMES:
                room.card_config = {k: room.game[k] for k in ("truthDare", "mode", "aiLevel", "turnSeconds", "dealerMode") if k in room.game}
            if room.game_type == "werewolf":
                room.werewolf_setup = room.game["setup"]
            if room.game_type == "truth":
                room.category = room.game["category"]
            # 各玩法可自定义初始阶段（狼人杀为 night），其余默认 playing
            room.phase = room.game.get("phase") or "playing"
            self._record_card_settlement(room)
            self._save_config(room)
            room.updated_at = time.time()
            await self._broadcast_state(room, websocket, seq)

    async def game_hint(self, websocket: WebSocket, payload: dict, seq=None) -> None:
        from .games.doudizhu_ai import choose_action
        async with self._lock:
            room, player = self._session(websocket)
            self._guard_context(room, player, payload)
            g = room.game
            if room.game_type != "doudizhu" or room.phase != "playing" or g.get("stage") != "cards":
                raise RoomError("GAME_NOT_PLAYING", "当前没有斗地主出牌回合")
            if payload.get("turnId") != g["turnId"] or doudizhu.expired(g):
                raise RoomError("STALE_TURN", "本回合已经结束")
            if g["currentPlayerId"] != player.player_id or player.player_id in g["autoPlayers"]:
                raise RoomError("NOT_YOUR_TURN", "只有当前手动出牌者可以获取提示")
            action, data = choose_action(g["hands"][player.player_id], g["lastPlay"], player.player_id,
                                         g["landlordId"], level="hard", counts={p: len(h) for p,h in g["hands"].items()})
            if not await self._try_send(websocket, {"type": "game.hint", "seq": seq, "ts": int(time.time()*1000),
                                       "payload": {"roomId": room.room_id, "turnId": g["turnId"],
                                                   "action": action, **data}}):
                self._mark_offline(room, player)
                await self._close_stalled(websocket)
                await self._broadcast_state(room)

    async def game_action(
        self, websocket: WebSocket, action: Any, payload: dict[str, Any], seq: int | None = None
    ) -> None:
        async with self._lock:
            room, player = self._session(websocket)
            self._guard_context(room, player, payload)
            if room.game_type in TIMED_GAMES and room.phase == "playing":
                advanced = await self._expire_timed_locked(room)
                if advanced:
                    # 超时广播可能发现当前请求者的连接已经失效，不能继续替离线座位操作。
                    self._session(websocket)
                if isinstance(action, str) and action in GAME_MODULES[room.game_type].TIMED_ACTIONS:
                    explicit_turn = room.game_type != "doudizhu" or "turnId" in payload
                    # 部分离线玩家自动不加倍不会结束共享加倍回合；
                    # 带同一有效 turnId 的其他人仍可选择加倍。
                    if (advanced and not explicit_turn) or (explicit_turn and payload.get("turnId") != room.game.get("turnId")):
                        raise RoomError("STALE_TURN", "本回合已结束，请操作最新回合")
            if room.game_type == "werewolf" and action == "round.reset":
                if player.player_id != room.host_id:
                    raise RoomError("NOT_HOST", "只有房主可以重新配置身份")
                if not room.game:
                    raise RoomError("GAME_NOT_PLAYING", "尚未发牌")
                self._back_to_waiting(room)
                room.updated_at = time.time()
                await self._broadcast_state(room, websocket, seq)
                return
            if room.game_type in ("bomb", "doudizhu", "blackjack", "bluff") and action == "challenge.toggle":
                if player.player_id != room.host_id:
                    raise RoomError("NOT_HOST", "只有房主可以调整联动")
                if room.phase not in ("playing", "finished") or not room.game:
                    raise RoomError("GAME_NOT_PLAYING", "尚未开始对局")
                GAME_MODULES[room.game_type].set_linkage(room.game, payload.get("enabled"))
                if room.game_type in CARD_GAMES:
                    room.card_config["truthDare"] = room.game["truthDare"]
                self._save_config(room)
                room.updated_at = time.time()
                await self._broadcast_state(room, websocket, seq)
                return
            if room.game_type in ("bomb", "doudizhu", "blackjack", "bluff") and room.phase == "finished" and action == "challenge.choose":
                GAME_MODULES[room.game_type].choose_challenge(room.game, player.player_id, payload)
                room.updated_at = time.time()
                await self._broadcast_state(room, websocket, seq)
                return
            if room.phase not in IN_GAME_PHASES or not room.game:
                raise RoomError("GAME_NOT_PLAYING", "当前没有进行中的游戏")
            if not isinstance(action, str):
                raise RoomError("UNKNOWN_ACTION", "缺少有效的 action")
            if room.game_type == "bomb" and action == "guess" and "turnCount" in payload and payload["turnCount"] != room.game["turnCount"]:
                raise RoomError("STALE_TURN", "猜数回合已变化，请重新输入")
            module = GAME_MODULES[room.game_type]
            room.phase = module.apply_action(
                room.game,
                room.player_ids(),
                player.player_id,
                action,
                payload,
            )
            self._record_card_settlement(room)
            self._save_config(room)
            room.updated_at = time.time()
            await self._broadcast_state(room, websocket, seq)
