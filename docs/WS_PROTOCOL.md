# WebSocket 协议（M1）

连接地址：`ws://127.0.0.1:8000/ws`（开发期）。正式环境使用 `wss://`。

## 消息信封

客户端与服务端消息统一使用 JSON 对象：

```json
{
  "type": "room.create",
  "seq": 1,
  "payload": {},
  "ts": 1766563200000
}
```

字段约定：

- `type`：消息类型，必填字符串。
- `seq`：客户端消息序号，选填整数；服务端响应错误时原样带回。
- `payload`：业务数据对象，选填；缺省按空对象处理。
- `ts`：客户端发送时间，毫秒时间戳。服务端暂不校验该字段。

## 客户端 → 服务端

| type | payload | 说明 |
|---|---|---|
| `room.create` | `{ "nickname": "小明", "gameType": "bomb" }` | 建房；房主自动准备 |
| `room.join` | `{ "roomId": "482913", "nickname": "小红" }` | 加入房间（仅 `waiting` 阶段可加入） |
| `room.join`（重连） | `{ "roomId": "482913", "token": "..." }` | 带 `token` 恢复座位；`nickname` 可省略或传空串（保留原昵称），传非空则更新昵称 |
| `room.leave` | `{}` | 主动离开房间；房主离开时自动转移房主，房间无人则关闭 |
| `player.ready` | `{ "ready": true }` | 非房主设置准备状态（仅 `waiting` 阶段） |
| `game.start` | `{}` 或 `{ "low": 1, "high": 100 }` | 房主开始游戏；`waiting` 或 `finished` 阶段均可调用（即“再来一局”） |
| `game.action` | `{ "action": "guess", "number": 42 }` | 数字炸弹猜数 |
| `heartbeat` | `{}` | 心跳，服务端返回 `heartbeat.ack` |

### 房间号与人数

- 房间号为 6 位数字，由服务端生成。
- 单房间最多 8 名玩家。
- 至少 2 名玩家、且所有非房主玩家都已准备，房主才能开始游戏。

## 服务端 → 客户端

### `state`：全量房间状态快照

每次房间或游戏状态变更后，服务端向房间内所有在线玩家广播 `state`。每名玩家收到的 `players`、`game` 相同，`you` 为本人视角（含本人 `token`，不会发给其他人）。

```json
{
  "type": "state",
  "seq": null,
  "payload": {
    "roomId": "482913",
    "gameType": "bomb",
    "phase": "playing",
    "hostId": "p_ab12cd34ef",
    "players": [
      { "playerId": "p_ab12cd34ef", "nickname": "小明", "ready": true, "online": true, "isHost": true },
      { "playerId": "p_9988776655", "nickname": "小红", "ready": true, "online": true, "isHost": false }
    ],
    "game": {
      "low": 26,
      "high": 100,
      "bomb": null,
      "currentPlayerId": "p_9988776655",
      "turnCount": 1,
      "lastGuess": { "playerId": "p_ab12cd34ef", "number": 25, "result": "safe" },
      "loserId": null,
      "winnerIds": [],
      "history": [{ "playerId": "p_ab12cd34ef", "number": 25 }]
    },
    "you": { "playerId": "p_9988776655", "isHost": false, "token": "..." }
  },
  "ts": 1766563200001
}
```

`phase` 取值：`waiting`（等待开始）、`playing`（游戏中）、`finished`（本局结束）。

### `error`：错误响应

```json
{
  "type": "error",
  "seq": 3,
  "payload": { "code": "NOT_YOUR_TURN", "message": "还没轮到你猜" },
  "ts": 1766563200001
}
```

### `heartbeat.ack`

```json
{ "type": "heartbeat.ack", "seq": 1, "payload": { "ok": true }, "ts": 1766563200001 }
```

## 数字炸弹规则（服务端权威）

- 默认范围 `[1, 100]`，房主可在 `game.start` 中传入 `low` / `high`（1–999，且 `low < high`）。
- 开始时服务端随机生成炸弹数字；**进行中 `game.bomb` 恒为 `null`**，仅 `finished` 阶段揭示。
- 按房间成员顺序轮流猜数，首回合为房主。
- 猜测必须为整数且落在当前 `[low, high]` 内：
  - 猜中炸弹：`phase` 变为 `finished`，该玩家为 `loserId`，其余玩家进入 `winnerIds`。
  - 猜数小于炸弹：`low = number + 1`；大于炸弹：`high = number - 1`；然后轮到下一位玩家。
- `finished` 阶段房主再次发送 `game.start` 即可开始新一局（区间重置、炸弹重新随机）。

## 错误码

| code | 含义 |
|---|---|
| `INVALID_JSON` / `INVALID_MESSAGE` | 消息不是合法 JSON 或信封字段不合法 |
| `UNSUPPORTED_MESSAGE` | 未知消息类型 |
| `UNSUPPORTED_GAME` | 不支持的玩法类型 |
| `INVALID_NICKNAME` | 昵称为空或超过 12 个字 |
| `INVALID_ROOM_ID` | 房间号为空 |
| `ROOM_NOT_FOUND` | 房间不存在或已关闭 |
| `ROOM_FULL` | 房间人数已满（8 人） |
| `ROOM_PLAYING` | 游戏进行中，不能加入 / 修改准备状态 |
| `ROOM_FINISHED` | 本局已结束，新玩家需等房主开始新一局后再加入 |
| `NOT_IN_ROOM` | 尚未加入任何房间 |
| `NOT_HOST` | 仅房主可执行 |
| `HOST_ALWAYS_READY` | 房主无需设置准备状态 |
| `NEED_MORE_PLAYERS` | 人数不足 2 人 |
| `NOT_READY` | 仍有玩家未准备 |
| `GAME_RUNNING` | 游戏已在进行中 |
| `GAME_NOT_PLAYING` | 当前没有进行中的游戏 |
| `NOT_YOUR_TURN` | 未轮到该玩家 |
| `INVALID_NUMBER` | 猜测不是整数 |
| `OUT_OF_RANGE` | 猜测超出当前区间 |
| `INVALID_RANGE` | 区间参数不合法 |
| `UNKNOWN_ACTION` | 不支持的玩法动作 |
| `INTERNAL_ERROR` | 服务器内部错误 |

## 断线重连

1. 连接断开后服务端保留玩家座位，并将该玩家标记为 `online: false` 广播给房间成员。
2. 客户端重新连接后发送 `room.join { roomId, token, nickname? }`；服务端校验 `token` 命中后恢复座位并广播 `online: true`。
3. 客户端把 `roomId + token + nickname` 存在本地（`party_session`），断线自动重连成功后会自动发送上述消息。

### `room.join` 处理顺序（服务端权威）

1. 先按 `roomId` 查房间，房间不存在直接返回 `ROOM_NOT_FOUND`（不会影响当前连接已有座位）。
2. **token 优先**：带 `token` 且命中房间内某玩家 → 恢复该玩家座位（保留原 `playerId`、`token`、房主身份与昵称），**不会先移除旧座位**。
   - 同一连接重复带 token join 是幂等的：座位、房主身份、游戏局面都不变。
   - 新连接用同一 token 恢复时，旧连接被解绑（旧连接后续消息返回 `NOT_IN_ROOM`），不会产生重复玩家。
   - 重连可发生在任意阶段（`waiting` / `playing` / `finished`）。
3. 只有 token 未命中（或未带 token）时，才把当前连接视为新玩家：先离开原房间，再按 `waiting` 阶段规则加入；昵称此时严格校验，空昵称返回 `INVALID_NICKNAME`。
4. 新玩家在 `playing` 阶段加入返回 `ROOM_PLAYING`，在 `finished` 阶段加入返回 `ROOM_FINISHED`。

### 客户端请求匹配（`utils/ws.js`）

- `request(type, payload, { timeout, expectRoomId })`：`expectRoomId` 非空时，只有 `payload.roomId` 相同的 `state` 才会被当作本次请求的结果；`room.create` 不需要传。
- `error` 只按 `seq` 匹配到对应请求；页面通过 `onMessage` 统一 toast 服务端业务错误，请求 `catch` 里只提示连接/超时等本地错误，避免重复弹窗。

## 后续计划（M2）

`truth`（真心话大冒险）、`werewolf`（狼人杀发身份 + 倒计时）等玩法将复用同一套房间与 `state` 广播机制，新增玩法只需在 `server/games/` 下实现对应状态机并在 `RoomManager` 中注册。
