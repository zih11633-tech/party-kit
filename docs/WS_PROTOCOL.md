# WebSocket 协议（M0 基础版）

连接地址：`ws://127.0.0.1:8000/ws`（开发期）。正式环境使用 `wss://`。

## 消息信封

客户端与服务端消息统一使用 JSON 对象：

```json
{
  "type": "heartbeat",
  "seq": 1,
  "payload": {},
  "ts": 1766563200000
}
```

字段约定：

- `type`：消息类型，必填字符串。
- `seq`：客户端消息序号，选填整数；服务端响应时原样带回。
- `payload`：业务数据对象，选填；缺省按空对象处理。
- `ts`：客户端发送时间，毫秒时间戳。M0 服务端暂不校验该字段。

## M0 已支持消息

### 心跳

客户端发送：

```json
{"type":"heartbeat","seq":1,"payload":{},"ts":1766563200000}
```

服务端响应：

```json
{"type":"heartbeat.ack","seq":1,"payload":{"ok":true},"ts":1766563200001}
```

响应中的 `ts` 由服务端生成，示例值仅用于说明格式。

### 错误

服务端错误统一使用：

```json
{
  "type": "error",
  "seq": 1,
  "payload": {
    "code": "UNSUPPORTED_MESSAGE",
    "message": "M0 暂不支持消息类型：room.create"
  },
  "ts": 1766563200001
}
```

当前错误码：`INVALID_JSON`、`INVALID_MESSAGE`、`UNSUPPORTED_MESSAGE`。

## M1 计划支持

`room.create`、`room.join`、`room.leave`、`player.ready`、`game.start`、`game.action`，以及服务端广播的 `state`、`room.closed`。这些消息尚未实现，不能视为当前可用功能。
