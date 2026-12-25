# WebSocket 协议（M1 房间/数字炸弹 + M2 真心话大冒险/狼人杀）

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
- `seq`：客户端消息序号，选填整数；服务端向本次请求发起者返回的 state/error/heartbeat.ack/room.leave.ack 原样带回；其他玩家收到的广播 state 的 seq 为 null。
- `payload`：业务数据对象，选填；缺省按空对象处理。
- `ts`：客户端发送时间，毫秒时间戳。服务端暂不校验该字段。

## 客户端 → 服务端

| type | payload | 说明 |
|---|---|---|
| `room.create` | `{ "nickname": "小明", "gameType": "bomb" }`；真心话可带 `"category": "family"` | 建房；`gameType` 取 `bomb` / `truth` / `werewolf` / `doudizhu` / `blackjack` / `gomoku` / `xiangqi`；真心话 `category` 取 `mixed`（缺省）/ `family` / `classmate` / `friends` / `crush` / `icebreaker` / `workplace` / `couple` / `holiday`；房主自动准备 |
| `room.join` | `{ "roomId": "482913", "nickname": "小红" }` | 加入等待房间；牌类/棋类在 `finished` 且有 AI 座位时也可加入并替换 AI |
| `room.join`（重连） | `{ "roomId": "482913", "token": "..." }` | 带 `token` 恢复座位；`nickname` 可省略或传空串（保留原昵称），传非空则更新昵称 |
| `room.leave` | `{"roomId":"482913","token":"..."}`（旧客户端 `{}` 仍可用） | 定向主动退出；广播最新成员并返回 `room.leave.ack`（同 seq）；幂等，凭证已失效时不修改其他座位。房主转移，无人关闭。旧空 payload 仅广播，如需确认可传 `{"ack":true}` |
| `room.switch` | `{"gameType":"doudizhu","cancelCurrent":false}` | 房主切换玩法；当前局未结束须明确 `cancelCurrent:true`；保留房号、真人及 token，撤掉 AI 并重新准备。人数不符时拒绝且不改变原房间 |
| `room.transfer` | `{"playerId":"p_..."}` | 等待/结算时房主转让给其他在线真人 |
| `room.kick` | `{"playerId":"p_..."}` | 等待/结算时移出其他真人（含离线席位）；目标收到定向 `room.removed`（房号与玩家 ID），原 token 失效 |
| `game.hint` | `{"turnId":"..."}` | 斗地主手动出牌者请求建议，私发同 seq 的 `game.hint`（房号、回合 ID、action/cards）；不广播、不自动出牌 |
| `room.configure` | `{"maxPlayers":8}` 或 `{"botCount":2}` | 等待/结算阶段，21 点房主可调整 1～12 座上限（含真人与 AI）；斗地主、21 点、虚实牌局房主可设置 AI 座位数。成功广播 state，禁止游戏中更改 |
| `player.ready` | `{ "ready": true }` | 非房主设置准备状态（仅 `waiting` 阶段） |
| `game.start` | `{}` 或 `{ "low": 1, "high": 100 }` / `{ "boardSize": 6 }` / `{ "category": "family" }` | 房主开始游戏；`waiting` 或 `finished` 阶段可调用（即“再来一局”）；真心话可传 `category` 切换题库分类；各玩法参数见下文 |
| `game.action` | `{ "action": "guess", "number": 42 }` | 玩法动作，具体 `action` 见各玩法章节 |
| `heartbeat` | `{}` | 心跳，服务端返回 `heartbeat.ack` |

### 房间号与人数

- 房间号为 6 位数字，由服务端生成。
- 数字炸弹、真心话大冒险单房间最多 9 名成员；狼人杀身份分发房间最多 24 名成员（含房主）；斗地主牌桌正好 3 个座位，允许 AI 补位；21 点房间上限可配置（默认 6，1～12 个座位（真人与 AI）），实际人数不要求满员；随机庄家或真人轮庄至少两个座位（轮庄只选真人）；五子棋和中国象棋最多两个座位，可开启单人 AI 补位。
- 除 21 点 AI 庄家单人、斗地主及棋类 AI 补位外至少 2 名玩家。所有真人必须在线，且非房主玩家已准备，房主才能开始游戏；离线返回 `PLAYER_OFFLINE`。狼人杀自由发牌要求身份牌总数等于参与人数；仅选择经典规则时限制 6~8 名参与者。

## 服务端 → 客户端

### `state`：全量房间状态快照

每次房间或游戏状态变更后，服务端向房间内所有在线玩家广播 `state`。每名玩家的 `players` 相同；`game` 按玩法和身份生成视角快照，`you` 为本人视角（含本人 `token`，不会发给其他人）。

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

`phase` 取值：`waiting`（等待开始）、`playing`（数字炸弹/真心话进行中）、`night` / `day` / `voting`（狼人杀进行中）、`finished`（本局结束）。房间处于对局中的判断：`playing` / `night` / `day` / `voting` 均视为“进行中”。

真心话房间的顶层快照额外带 `category`（当前题库分类，如 `"family"`），用于房间页展示与重连恢复。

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

- 默认范围 `[1, 100]`，房主可在 `game.start` 中传入 `low` / `high`（-9999～9999 内的整数，且 `low < high`）。
- 快照中 `initialLow` / `initialHigh` 保存本局初始区间；`low` / `high` 表示当前收缩后的区间。
- 开始时服务端随机生成炸弹数字；**进行中 `game.bomb` 恒为 `null`**，仅 `finished` 阶段揭示。
- 按房间成员顺序轮流猜数，首回合为房主。
- 猜测必须为整数且落在当前 `[low, high]` 内：
  - 猜中炸弹：`phase` 变为 `finished`，该玩家为 `loserId`，其余玩家进入 `winnerIds`。
  - 猜数小于炸弹：`low = number + 1`；大于炸弹：`high = number - 1`；然后轮到下一位玩家。
- `finished` 阶段房主再次发送 `game.start` 即可开始新一局（区间重置、炸弹重新随机）。不传区间参数时，复用上一局的初始区间；显式传入 `low` / `high` 时使用新配置。

### 数字炸弹与斗地主可选真心话大冒险联动

- `game.start` 可传布尔值 `truthDare`，首次默认 false，后续重开未显式传入时沿用上局。
- 房主可在 playing / finished 阶段发送 `game.action {action: "challenge.toggle", enabled: true|false}`，即时影响本局和后续对局。关闭时暂停待选挑战；重新开启不重置已抽取/已跳过的记录。结算后首次开启也会给败方生成待选挑战。
- 数字炸弹快照为单个 `challenge`；斗地主为 `challenges` 列表。每个败方有独立的 `{status: "pending", playerId}`。
- 仅败方本人可在 finished 且联动开启时调用 `game.action {action: "challenge.choose", kind: "truth" | "dare" | "skip"}`。题目从 820 道内置题库混合类按类型随机抽取，结果广播；status 为 drawn 或 skipped，同一局每人仅可选择一次。参与自愿，可以跳过，不验证是否实际完成；跨局可能抽到相同题。重开清空本局挑战，保留开关配置。
- 联动不影响积分、胜负，不更改独立真心话大冒险房间的牌堆。

## 斗地主（`gameType: "doudizhu"`）

房间阶段 playing，玩法快照 `stage` 依次为 bidding / robbing（可选） / doubling / cards / finished。叫分期间每人 17 张，底牌隐藏；确定地主后将底牌加入地主手牌，公开三张底牌。每个客户端只收到自己的 `myHand`、他人剩余张数；若有玩家自愿明牌，另公开该地主的当前剩余手牌 `revealedHand`，其余手牌仍保密。

- `game.action {action: "bid", bid: 0|1|2|3}`：轮流不叫或叫分。叫 3 分直接定地主；首次叫 1 或 2 分进入抢地主阶段，另外两位玩家依次选择，若候选地主被抢走，首叫者有最后一次反抢机会。三人都不叫则重发（局数、累计积分和联动设置不变）。
- `game.action {action: "rob", rob: true|false}`：仅 robbing 阶段轮到本人时可用。每次抢成功成为候选地主，公共倍率 ×2；最后候选成为地主。
- `game.action {action: "reveal"}`：仅 bidding 阶段任何玩家可主动明牌，不受叫分回合限制；第一个成功明牌者立即成为地主，底分为 1、公共倍率 ×2，后续公开其剩余手牌。
- `game.action {action: "double", factor: 1|2|4}`：地主确定后每人各选一次不加倍、加倍或超级加倍（无先后顺序），全员选择完再由地主首出。个人倍率不能重复修改。
- `game.action {action: "play", cards: [0,1,...]}`：唯一牌 ID（0~51 为 3 到 2、每点四花色；52/53 为小王/大王），服务端验证回合、所有权、牌型与大小。炸弹或王炸每成功出一次公共倍率 ×2。
- `game.action {action: "pass"}`：非首出可选择不出，两人连续不出，上一位出牌者重新首出。
- 任一玩家出完，地主或农民阵营获胜。地主赢且两农民都未成功出牌为春天；农民赢且地主仅成功出过一次为反春天；两种情况均使公共倍率 ×2。

### 服务端倒计时与托管

| 阶段 | 默认时长 | 超时动作 |
|---|---:|---|
| bidding | 10 秒（每个叫地主回合） | 不叫（bid=0） |
| robbing | 10 秒（每个抢地主回合） | 不抢（rob=false） |
| doubling | 10 秒（全员共享截止时间） | 未选择者自动不加倍（factor=1） |
| cards | 20 秒（每个出牌回合） | 本玩家进入 AI 托管并自动合法出牌/不出 |
| cards（已托管玩家） | 1.5 秒 | 继续自动操作，其他人仍使用正常倒计时 |

- 快照新增 `turnId`（当前回合/阶段唯一标识）、`deadlineAt`（截止 Unix 毫秒，结束后为 null）、`durationMs`、`serverNow`（服务端 Unix 毫秒）、`autoPlayers`（当前托管玩家 ID）、`lastAutoAction`（自动操作的 playerIds/action/turnId）。
- 后端生命周期内每 200ms 检查到期动作，与手动操作共用房间锁、合法性校验与计分逻辑。无需客户端主动报告超时，也不依赖任一客户端前台运行。新回合重新计时；未选完加倍时其他人的选择、其他玩家重连、联动开关及非法操作不会重新计时。
- 新客户端的 bid/rob/reveal/double/play/pass 消息带当前 `turnId`；过期或不匹配返回 `STALE_TURN`。为兼容旧协议仍接受未提供标识的动作，但到期动作在同一房间锁内优先处理。
- 托管采用本地规则算法，仅根据自身手牌、公开牌型与身份选择合法出牌或不出，首出必须出牌；不是外部模型。持续至本人发送 `game.action {action:"auto.cancel"}` 或本局结束。若取消的是当前回合托管，重新给本人 20 秒；其他回合取消不影响对手倒计时。托管中手动出牌返回 `AUTO_ACTIVE`。新一局重置托管。
- 断线保留座位及手牌，临时 AI 接管（当前操作者切换到短倒计时与新回合编号）；重连自动恢复手动。全员离线暂停推进，防止无人空桌自动游戏。主动退出房间或结算后不再推进旧局。

### 好友房虚拟积分

- 首局三人均 0 分。`baseScore` 为首叫分（明牌为 1 分），`multiplier` 为公共倍率（抢地主、明牌、炸弹、王炸、春天/反春天乘积），`doubles` 为每位玩家个人倍率。
- 每名农民与地主独立结算：分值 = 底分 × 公共倍率 × 地主个人倍率 × 本农民个人倍率。地主胜时各农民扣对应分、地主加两者之和；农民胜时反之。每局分数之和为 0，允许负分。
- 快照 `roundScores` 是本局增减分，`scores` 是累计积分，`round` 为局数，`multipliers` 列出每次公共倍增原因，`spring` 标识春天类型。仅服务端结算一次，不接受客户端上传积分。
- 房主重开保留积分，重置本局角色、牌、倍数、挑战；断线重连保留积分和当前牌局。任一成员主动离开或离线超时则整桌回到 waiting，仅取消未结算的当前局；已结算积分独立保存在原房间，保留给剩余座位，其他成员重新准备。虚拟积分无货币价值，不提供投注。

### 斗地主 AI 补位

等待/结算房间由房主通过 `room.configure {botCount:n}` 增减 AI（兼容旧 `game.start {fillBots:true}` 自动补满），开局须满三席（1～3 真人，其余为 AI）；机器人自动准备、按手牌强度叫抢地主、默认不加倍、托管出牌，无客户端 token 或手牌泄漏。玩家列表 `bot:true`、玩法快照 `botIds` 区分机器人与真人超时托管。机器人纳入虚拟积分结算，但不生成真心话大冒险挑战。连续重开保留同桌机器人及积分；真人主动退出则清除机器人与旧局，新人可重新加入。无人在线时叫地主暂停，机器人不计作在线真人或候选房主。

## 21 点（`gameType: "blackjack"`）

- 房间 1～12 个座位（真人与 AI），上限由房主通过 `room.configure` 设置（默认 6），`state.maxPlayers` 对所有成员公开。房主 `game.start {dealerMode:"ai"|"random"|"rotate",truthDare:false}`；单人默认 AI 庄家；多人默认每局由服务端从所有真人和补位 AI 中等概率独立抽取庄家（允许连续抽中同一人）。真人轮庄按房间顺序循环；随机庄家和真人轮庄至少两个座位（轮庄只选真人）。连续重开保留累计积分及配置。
- 每局重新洗四副牌（0～207 唯一牌 ID，`id%13+1` 是 A～K），闲家及庄家各两张，闲家牌公开，庄家暗牌仅庄家本人可见，进入庄家阶段揭晓。A 自动按 1 或 11，J/Q/K 为 10。仅初始两张非分牌手牌的 21 为天然21点。庄家天然21点直接进入揭晓结算阶段。
- `stage` 为 players / dealer / finished；`currentPlayerId`、`currentHandIndex`、`availableActions` 指定当前操作。每次动作带当前 `turnId`，拒绝非本人或旧回合动作。
- `game.action {action:"hit"|"stand"|"split"|"double"|"surrender",turnId:"..."}`：要牌、停牌；同点数牌面（同 rank）初始两张可分两手（仅一次，不再分牌；分 A 每手只补一张即停）；初始两张可加倍，分牌后非分 A 两张也可加倍，摸一张后自动停牌；非分牌初始两张允许投降。21 或爆牌自动结束当前手。
- 庄家固定规则：小于 17 必须要牌，17 及以上停牌（软17停），若无需要继续比较的手牌则直接结算。AI 庄家每步 1.5 秒自动操作；真人庄家必须执行同一规则，20 秒超时自动按规则操作。在线手动闲家每步 20 秒，超时停牌；补位与断线临时托管 AI 闲家按自身手牌及庄家明牌决策。
- 固定娱乐积分：普通胜负 ±2，天然21点胜 ±3（对庄家天然21点平局），平局 0，加倍手 ±4，投降 -1；分牌每手独立结算。庄家分数为所有闲家反向之和，AI 庄家也记录虚拟分（`ai_dealer`）。无选择分值、筹码下注或货币系统。
- 快照包括 `dealerId/dealerMode/dealerCards/dealerPoints/hands/availableActions/roundScores/scores/round`；`dealerCards` 的暗牌为 null，`hands` 的每手含 `cards/points/natural/status/factor/result/delta`，不公开剩余牌堆。倒计时字段与斗地主相同。
- 使用通用 `challenge.toggle` 与 `challenge.choose`：结算净积分为负的真人每局可抽一次或跳过（庄家为真人也适用），机器人或 AI 庄家不触发。断线恢复原座位、手牌与积分，当前操作者恢复正常操作时间，主动退出或离线超时则回等待、清空旧牌局，但剩余玩家已结算积分不变。

## 五子棋、中国象棋（`gameType: "gomoku" | "xiangqi"`）

- 固定两个座位，房主 `game.start {fillBots: true}` 可单人开局，服务端创建 AI 对手。双人房须另一真人在线、准备；同一棋桌重开交换先手（五子棋黑先、象棋红先）。真人不限时；五子棋 AI 回合约 1.2 秒自动走棋，象棋在约 1.2 秒后启动后台搜索。
- 象棋 `game.start {fillBots:true,aiLevel:"hard"}` 支持 `normal`（默认）/ `hard` / `inferno`（炼狱）/ `master`（宗师）；旧 `easy` 请求兼容映射为 `normal`，新界面不提供简单档。省略沿用上局，非法值返回 `INVALID_CONFIG`。自研三档最大搜索深度 5/8/12 半回合、单次时间预算 2/5/10 秒；宗师仅调用后端已配置的 Pikafish（单次约 5 秒搜索，另有启动与异常处理时间）。服务端象棋房顶层 `xiangqiMasterAvailable` 表示本机找到了经配置的执行文件（和显式指定的 NNUE），尚不保证运行成功；未配置时选择宗师开始 AI 对局返回 `AI_ENGINE_UNAVAILABLE`，不创建机器人。
- AI 局公开快照 `game.aiLevel`、`game.aiEngine`（`builtin` 自研、`pending` 宗师等待首次走棋、`pikafish` 宗师最近一次专业引擎成功、`fallback` 本局宗师回退自研炼狱）；真人局两字段为 null。若宗师启动失败、超时或返回非法着法，本局明确标记 `fallback` 并走自研炼狱，重开宗师重新尝试。结算后房主可通过 `game.start {aiLevel:"master"}` 更改下一局难度。搜索在后台执行，使用独立局面副本，房间、对局、回合及在线状态均匹配才落子；失效搜索协作取消，专业引擎子进程同时回收。忙碌服务器可能排队，`deadlineAt` 为开始计算的最早时间而非强制落子时间。详见 [Pikafish 配置](PIKAFISH_SETUP.md)。
- 公开 `game.board` 二维数组，空交叉点为 null；`sides` 为颜色到 playerId 的映射，`currentSide/currentPlayerId`、`turnId` 标记回合；`botIds`、`deadlineAt`（仅 AI 回合有截止时间）、`moveCount`、`round`、`lastMove`、`winnerId/winnerSide/resultReason` 同步给双方。所有操作携带当前 `turnId`，拒绝旧回合或非法走法。
- 五子棋 15×15，坐标 `row,col` 为 0~14；棋子 black/white；`game.action {action:"place",row:7,col:7,turnId:"..."}`，空位才可落子，无禁手、五连及以上获胜。棋盘满且未五连则和棋。胜利时 `winningLine` 包含连线交叉点。
- 象棋 10 行×9 列，服务端固定红方底部，`row:0~9,col:0~8`；棋子编码 r/b + K（将帅）、A（士仕）、B（象相）、N（马）、R（车）、C（炮）、P（兵卒）。`game.action {action:"move",fromRow:6,fromCol:0,toRow:5,toCol:0,turnId:"..."}`；当前玩家独享 `legalMoves` 列表用于合法落点标记，`checkSide` 标记被将军一方。规则检查九宫、炮架、马腿、象眼、过河、将帅对面、自陷被将等；将死或困毙判负。
- 象棋暂采用休闲判和：相同局面和走棋方三次重复或连续 120 个半回合无吃子/兵卒移动判和，并非正式赛事长将、长捉裁决。
- 双方均可在进行中发送 `game.action {action:"resign",turnId:"..."}` 认输，结算后房主可 `game.start {}` 重开。短时断线保留棋盘与座位，离线方轮到时由 AI 临时走棋，重连恢复手动（当前回合更新编号）；显式退出或离线超时剩余玩家返回等待房间，旧棋局取消、机器人撤掉。棋类不涉及筹码、投注或持久战绩。

## 真心话大冒险（`gameType: "truth"`）

- 内置题库共 820 道题，分为 8 个场景：`family`（家庭类，60+60）、`classmate`（同学聚会类，60+60）、`friends`（好友爽玩类，60+60）、`crush`（暧昧类，60+60）、`icebreaker`（破冰新人类，60+60）、`workplace`（职场同事类，60+60）、`couple`（情侣类，25+25）、`holiday`（节日聚会类，25+25）；`mixed`（混合类）把 8 类题目全部混在一起抽（410+410）。
- 大厅仅选择玩法，建房默认 `mixed`，进入对局后由房主选择题库；旧协议仍接受 `room.create` 的 `category`（合法值 `mixed` / `family` / `classmate` / `friends` / `crush` / `icebreaker` / `workplace` / `couple` / `holiday`，非法值返回 `INVALID_CATEGORY`）；房间快照顶层会带 `category`。
- 房主 `game.start {}` 开始：按当前分类筛题、洗牌并清空使用记录；`phase` 始终为 `playing`。`finished` 阶段或游戏中房主再次 `game.start` 即“重新洗牌”，清除抽卡历史和本局自定义题；`game.start { "category": "crush" }` 可切换到其他分类（重新洗牌并清空记录）。客户端不能通过 `questions` 覆盖内置题库。
- 抽到的题只会来自当前分类（无分类的旧题与自定义题归入混合类，任何分类下都可抽到）；抽过的题不会重复，某类题抽完后自动重置该类的使用记录再抽。
- 任意玩家可添加自定义题目，只加入**当前房间**的牌堆，不写回题库文件；自定义题跟随当前房间分类，同类型同文本的题目（去除首尾空格后）不可重复添加。

| `game.action` 的 `action` | payload | 说明 |
|---|---|---|
| `draw` | `{ "kind": "truth" \| "dare" \| "any" }` | 抽一张题，写入 `game.current` |
| `add` | `{ "kind": "truth" \| "dare", "text": "2~60 字" }` | 添加一道房间内自定义题 |

`game` 快照（所有玩家相同）：

```json
{
  "pack": "family",
  "packName": "家庭类",
  "packs": [
    { "key": "mixed", "name": "混合类", "truth": 410, "dare": 410, "total": 820 },
    { "key": "family", "name": "家庭类", "truth": 60, "dare": 60, "total": 120 },
    { "key": "classmate", "name": "同学聚会类", "truth": 60, "dare": 60, "total": 120 },
    { "key": "friends", "name": "好友爽玩类", "truth": 60, "dare": 60, "total": 120 },
    { "key": "crush", "name": "暧昧类", "truth": 60, "dare": 60, "total": 120 },
    { "key": "icebreaker", "name": "破冰新人类", "truth": 60, "dare": 60, "total": 120 },
    { "key": "workplace", "name": "职场同事类", "truth": 60, "dare": 60, "total": 120 },
    { "key": "couple", "name": "情侣类", "truth": 25, "dare": 25, "total": 50 },
    { "key": "holiday", "name": "节日聚会类", "truth": 25, "dare": 25, "total": 50 }
  ],
  "counts": {
    "truth": { "kind": "truth", "kindName": "真心话", "total": 60, "remaining": 59 },
    "dare": { "kind": "dare", "kindName": "大冒险", "total": 60, "remaining": 60 }
  },
  "current": { "id": "q5", "kind": "dare", "kindName": "大冒险", "category": "family", "categoryName": "家庭类", "text": "给身边的一位家人一个拥抱，并说一句感谢的话。", "custom": false, "byPlayerId": "p_9988776655" },
  "history": [{ "kind": "dare", "text": "给身边的一位家人一个拥抱，并说一句感谢的话。", "byPlayerId": "p_9988776655" }],
  "historyCount": 1,
  "customCount": 0
}
```

- `pack` / `packName`：当前题库分类；`packs`：可切换的分类及各类题量（只统计内置/来源题库，不含房间内自定义题）。
- `current.categoryName`：题目所属分类，自定义题为 `null`（前端用「自定义」标签展示）。
- `history` 只返回最近 10 条；整副牌堆（`deck`）不会下发。

## 狼人杀助手（`gameType: "werewolf"`）

定位为**自由身份分发**，默认不绑定传统狼人杀阵营与胜负规则；阶段、计时、放逐是可选辅助。

- 房主自由配置牌堆，例如两人都参与：
  `game.start { "hostParticipates": true, "roleConfig": [{"name":"猎人","count":1},{"name":"守卫","count":1}] }`。
  每种身份名 1~16 字（首尾空格去除，重复名称拒绝），数量 1~24 的整数；总牌数必须等于参与人数。服务端洗牌，按每位参与者随机发一张，配置仅在本房间内有效。
- `hostParticipates` 缺省为 false（房主是独立主持人，不领牌，可查看全场身份）；true 时房主也领一张，和其他玩家一样只看到自己的身份。
- 不传 `roleConfig` 进入经典规则（旧客户端兼容），例如 `game.start {"hostParticipates":false,"boardSize":6}`；`boardSize` 缺省取实际参与人数。经典 6 人 = 2 狼人 + 预言家 + 女巫 + 2 平民；7 人 = 2 狼人 + 预言家 + 女巫 + 3 平民；8 人 = 3 狼人 + 预言家 + 女巫 + 3 平民。
- 阶段（写入房间 `phase` 与 `game.phase`）：`night`（夜晚）→ `day`（白天发言）→ `voting`（投票）→ 淘汰结算 → 下一轮 `night`，或 `finished`。阶段切换清空倒计时。自由发牌可以忽略阶段，直接线下游玩。
- 仅经典规则自动判断胜负：存活狼人 = 0 → 好人胜；存活狼人 ≥ 存活好人 → 狼人胜。自由发牌不推断自定义身份所属阵营，由房主手动结束。
- 结算后 `game.start {}` 使用本房间上次已验证的配置重新发牌；人数不符则报错，房主可通过 `round.reset` 返回等待阶段、修改配置并允许新玩家加入。

| `game.action` 的 `action` | payload | 说明 |
|---|---|---|
| `phase.next` | `{}` | 主持人：`night → day`、`day → voting`；`voting` 阶段需用 `vote.result` |
| `vote.result` | `{ "targetId": "p_xxx" }` 或 `{ "targetId": null }` | 主持人：放逐一名存活玩家或宣布本轮无人出局；随后进入下一夜或结算 |
| `timer.start` | `{ "seconds": 60 }` | 主持人：开始倒计时（10~600 秒） |
| `timer.pause` / `timer.resume` / `timer.clear` | `{}` | 房主：暂停 / 继续 / 清除倒计时 |
| `round.finish` | `{}` | 房主：手动结算，不强制指定胜负 |
| `round.reset` | `{}` | 房主：收回全部身份，清空本局状态并返回 waiting，非房主重新准备；进行中或结算均可调用 |

`game` 快照（**按视角不同**）：

```json
{
  "boardSize": 6,
  "mode": "classic",
  "hostParticipates": false,
  "canSeeAll": false,
  "phase": "day",
  "phaseName": "白天发言",
  "round": 1,
  "winner": null,
  "winnerName": null,
  "eliminated": [],
  "lastEliminated": null,
  "rolePlayers": ["p1", "p2", "p3", "p4", "p5", "p6"],
  "aliveIds": ["p1", "p2", "p3", "p4", "p5", "p6"],
  "timer": { "running": true, "totalSeconds": 60, "remainingMs": 45000, "endsAt": 1766563260000, "serverNow": 1766563215000 },
  "yourRole": "seer",
  "yourRoleName": "预言家",
  "yourRoleHint": "每晚可以查验一名玩家的身份"
}
```

- `yourRole` / `yourRoleName` / `yourRoleHint`：参与者视角为自己的身份；只有不参与发牌的独立主持人恒为 `null`。自由身份的内部 ID 为 custom_1 等，展示使用 yourRoleName。
- `roles` / `roleCounts`：**只发给不参与发牌的独立主持人**，其他视角（含参与发牌的房主）不会出现这两个字段。房间快照的 roleSetup 只发给房主，是上次牌堆配置，不含具体身份与玩家对应关系。
- `timer`：`remainingMs` 为服务端计算的剩余毫秒；运行时客户端用 `endsAt - (本地时间 + (serverNow - 收到时本地时间))` 每秒刷新，暂停时 `endsAt` 为 `null`、`remainingMs` 为冻结值。
- 已出局玩家仍能看到自己的身份牌，但不在 `aliveIds` 中。
- 中途离开的玩家：其身份保留在 `roles` 记录中（主持人视角昵称显示为“已离开”）；主持人主动离开时优先转移给首位在线玩家，并同步更新 `game.hostId`；主动离场者退出存活名单；独立主持人模式中接任主持人者也退出存活名单，参与发牌模式下接任房主仍保持自身身份与隐私。只有经典规则触发胜负条件时自动结算。普通断线在 60 秒宽限期内保留座位和身份；到期按主动离场处理。

## 错误码

| code | 含义 |
|---|---|
| `INVALID_JSON` / `INVALID_MESSAGE` | 消息不是合法 JSON 或信封字段不合法 |
| `UNSUPPORTED_MESSAGE` | 未知消息类型 |
| `UNSUPPORTED_GAME` | 不支持的玩法类型 |
| `INVALID_NICKNAME` | 昵称为空或超过 12 个字 |
| `INVALID_ROOM_ID` | 房间号为空 |
| `ROOM_NOT_FOUND` | 房间不存在或已关闭 |
| `ROOM_FULL` | 房间人数已满（9 人） |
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
| `INVALID_KIND` | 真心话大冒险：题型不是 truth / dare / any |
| `INVALID_CATEGORY` | 真心话大冒险：题库分类不是 mixed / family / classmate / friends / crush / icebreaker / workplace |
| `INVALID_QUESTION` | 真心话大冒险：自定义题目长度不在 2~60 字 |
| `DUPLICATE_QUESTION` | 真心话大冒险：同类型同文本题目已存在 |
| `INVALID_TOKEN` | 当前连接已在目标房间，但提供的 token 无效 |
| `NO_QUESTIONS` | 真心话大冒险：该范围没有可抽的题目 / 题库为空 |
| `NEED_VOTE_RESULT` | 狼人杀：投票阶段需先录入投票结果 |
| `NOT_VOTING` | 狼人杀：当前不在投票阶段 |
| `INVALID_TARGET` | 狼人杀：放逐目标不是在场玩家 |
| `TARGET_ELIMINATED` | 狼人杀：该玩家已经出局 |
| `NO_TIMER` | 狼人杀：没有可暂停/继续的倒计时 |
| `INVALID_SECONDS` | 狼人杀：倒计时不在 10~600 秒 |
| `INVALID_ROLE_CONFIG` | 自由发牌：牌堆配置为空或格式非法 |
| `INVALID_ROLE_NAME` | 自由发牌：身份名称长度非法 |
| `INVALID_ROLE_COUNT` | 自由发牌：身份数量不是 1~24 整数 |
| `DUPLICATE_ROLE` | 自由发牌：身份名称重复 |
| `ROLE_COUNT_MISMATCH` | 自由发牌：牌数与参与人数不符或超过 24 |
| `INVALID_HOST_MODE` | 房主参与选项不是布尔值 |
| `BOARD_UNAVAILABLE` | 狼人杀：不支持该人数/板子 |
| `BOARD_SIZE_MISMATCH` | 狼人杀：指定板子人数与实际玩家数不符 |
| `GAME_FINISHED` | 狼人杀：本局已结束，需重新开始 |
| `INTERNAL_ERROR` | 服务器内部错误 |

## 牌桌房间累计积分（斗地主、21 点）

- `state.payload.cardScores`：房间当前成员的 `playerId -> 累计娱乐积分`（等待、新局、结算、断线均包含），只统计已经完成结算的对局。`completedRounds` 为该房间完成结算的局数，初始 0。旧局取消后 `game` 为 null，不影响上述两个字段。
- `game.scores` 与房间账本同步；真正结算时（包括服务端倒计时结算）一次性提交积分。结算前退出不增减分、不产生本局挑战，不推进局号；下一次发牌沿用未完成局号。已结算后退出则保留该局结果对应的积分与完成局数，清除旧手牌详情。
- 积分按座位身份而非昵称记录。真正退出（或超时回收）后删除该离场座位及撤掉的补位机器人积分；新加入者、新 AI 补位从 0 分开始，不调整其他玩家分数。短时断线用原 token 重连保持原座位与分数。21 点固定 AI 庄家分数在房间生命周期内保留（在 `game.scores.ai_dealer` 中），不占真人名单。
- 因离场删除座位，当前成员的累计分之和不一定为 0；每一局结算本身仍是零和。房间的已结算账本默认保存在 SQLite 中，服务重启后可恢复；房间明确关闭或离线回收后删除。不是跨房间、跨设备的个人战绩。

## 统一 AI 座位与临时托管

- 斗地主（总座位 3）、21 点（房间上限 1～12）、虚实牌局（总座位 2～6）房主可用 `room.configure {botCount:n}` 在 waiting 或 finished 增减 AI。AI 立即出现在玩家列表中，`bot:true`、自动准备；至少保留一名真人。改变结算后的座位会返回 waiting，保留已结算积分及上局配置（`state.cardConfig`）。
- 等待或结算后，新好友加入有 AI 的牌桌/棋桌时自动替换一个 AI（即使所有座位已满）；新玩家使用新 ID，从 0 分开始，其他座位分数不变。playing 阶段不允许加入或替换；应先完成或跳过待处理的挑战再换人。
- 21 点固定 AI 庄家仍是独立虚拟庄家（不占座）；随机庄家从实际座位等概率选择，包括补位 AI。真人轮庄只选择真人。
- 斗地主、21 点、虚实牌局、五子棋、中国象棋进行中，断开的真人进入 `game.offlineAutoIds`，临时 AI 可完成当前或后续回合；重连自动清除此标志（若当前为本人回合则换新 turnId，重新计时，棋类恢复不限时）。与在线超时持续托管 `autoPlayers` 独立；重连也解除该玩家的持续托管。非当前操作者重连不会延长其他人的回合。全员离线暂停推进。
- 60 秒超时或显式退出仍走实际离场流程，取消尚未结算的对局、保留剩余玩家已结算积分；现有补位 AI 清除，可再次添加。AI 不参与真心话大冒险惩罚。数字炸弹、真心话大冒险与狼人杀不提供 AI 座位或临时托管。

## 断线重连

1. 连接断开或广播发送失败后，服务端将真人玩家标记为 `online: false` 并广播给全体，最多保留座位 60 秒。小程序每 20 秒发送心跳；客户端无消息达 70 秒的半开连接由服务端主动断开，随后开始宽限期。
2. 客户端重新连接后发送 `room.join { roomId, token, nickname? }`；服务端校验 `token` 命中后恢复座位并广播 `online: true`。
3. 客户端把 `roomId + token + nickname` 存在本地（`party_session`），断线自动重连成功后会自动发送上述消息。超时或主动离开后旧 token 返回 `INVALID_TOKEN`（房间已关闭返回 `ROOM_NOT_FOUND`），客户端清除凭证返回大厅，绝不自动创建新座位。
4. 房间页原生返回（卸载）或任意游戏内显式「离开房间」均先清除本地重连凭证，发送带房间号及 token 的定向退出、等待同 seq 的 `room.leave.ack` 后返回大厅；失败则关闭旧连接以便服务端回收。游戏页「返回房间」与切后台只取消页面监听，不退出。
5. 主动离开立即从名单移除；断线满 60 秒由同一退出流程回收，房主优先转移给在线成员，无真人则关闭房间。斗地主/21 点/虚实牌局成员离场时旧牌桌回等待，其他玩家重新准备（仅取消未结算的局，已结算积分与局数保留）；棋类同样回等待并撤掉 AI 对手；狼人杀按现有角色离场规则，数字炸弹同步轮到的玩家，真心话保留题目历史。

### `room.join` 处理顺序（服务端权威）

1. 先按 `roomId` 查房间，房间不存在直接返回 `ROOM_NOT_FOUND`（不会影响当前连接已有座位）。
2. **token 优先**：带 `token` 且命中房间内某玩家 → 恢复该玩家座位（保留原 `playerId`、`token`、房主身份与昵称），**不会先移除旧座位**。
   - 同一连接重复带 token join 是幂等的：座位、房主身份、游戏局面都不变。
   - 新连接用同一 token 恢复时，旧连接被解绑（旧连接后续消息返回 `NOT_IN_ROOM`），不会产生重复玩家。
   - 重连可发生在任意阶段（`waiting` / `playing` / `finished`）。
3. 带 token 但未命中直接返回 `INVALID_TOKEN`；同一已绑定连接未带 token 重复加入自己的房间时，也恢复原座位。跨房间的新加入先完整校验目标房间，再离开原房间；失败不影响旧座位。新玩家昵称严格校验，空昵称返回 `INVALID_NICKNAME`。
4. 新玩家在 `playing` 阶段加入返回 `ROOM_PLAYING`，在 `finished` 阶段加入返回 `ROOM_FINISHED`。

### 客户端请求匹配（`utils/ws.js`）

- `request(type, payload, { timeout, expectRoomId, responseType })`：只接受与本次请求 `seq` 相同的 `state` 或指定的确认类型（例如 `room.leave.ack`）；若指定 `expectRoomId`，还须匹配 `payload.roomId`。建房不需要指定房间号；普通广播不能完成请求。断线后清除内存快照并拒绝未完成的请求。
- `error` 只按 `seq` 匹配到对应请求；页面通过 `onMessage` 统一 toast 服务端业务错误，请求 `catch` 里只提示连接/超时等本地错误，避免重复弹窗。

## 单人工具：幸运轮盘

轮盘在小程序本地执行等概率抽取，选项以本机存储保存，不创建房间、不新增 `gameType`，不向 WebSocket 发送任何消息。

## 后续计划（M3）

`werewolf` 目前只做发身份、阶段推进与计时；线上投票统计、谁是卧底、你画我猜、海龟汤等玩法将复用同一套房间与 `state` 广播机制：新增玩法只需在 `server/games/` 下实现 `start_game / apply_action / public_snapshot` 并在 `room_manager.GAME_MODULES` 中注册。

## 虚实牌局（`gameType: "bluff"`）

- 2～6 人；房主 `game.start {mode:"reputation"|"heartbeat"|"points",fillBots:true,tableSize:4,aiLevel:"normal"|"hard"|"inferno",turnSeconds:20,truthDare:false}`。房主可在等待/结算房间设置实际 AI 座位数；不开 AI 时按实际真人数（至少 2 人）。兼容旧 fillBots/tableSize 参数。倒计时允许 10～60 秒。重开缺省沿用上一局配置及已结算的虚拟积分。
- 每小轮洗牌，由两副牌的 A/J/Q/K 各 8 张及 4 张大小王（两大两小，均百搭）组成，每位尚未淘汰玩家 6 张，随机选择目标点数及首位。个人快照 `myHand:[{id,pattern,suit? ,joker?}]`；别人仅有 `handCounts`，`lastPlay:{playerId,count}`，不公开未被质疑的暗牌。房主也不可看别人牌面。
- 当前玩家 `game.action {action:"play",cards:[id,...],turnId}` 暗出 1～3 张不同的自己手牌，默认声称均为目标点数（花色不参与真假判定）。下一位继续暗出（放弃质疑上一手），或 `{action:"challenge",turnId}` 翻上一手；全为目标或百搭则质疑方输，否则出牌方输。最后一手出完必须在质疑与 `{action:"accept",turnId}` 放行之间选择；放行则清空者赢，其他尚未淘汰玩家输。
- `stage:cards|between|finished`。每小轮获胜者得 +败方人数，败方各扣 1 分。信誉模式初始 3 信誉，败方扣 1，归零淘汰；心跳模式初始 5 信誉，每次失败扣 1 或 2，双倍概率由 25% 起随玩家此前失败次数增加 15 个百分点，最高 75%；最后剩一人结束。积分模式固定五小轮、最高分获胜（允许并列）。小轮间展示结算约 4.5 秒后重发；`lastResult` 仅公开质疑涉及的牌及结果（revealedCards 带点数、花色/大小王）。
- `deadlineAt/serverNow` 是同一服务端单调时钟毫秒值，客户端按差值展示；`turnId` 校验过期操作。超时服务端自动托管并按照公开信息与自身手牌决策，机器人约 0.9 秒操作；`{action:"auto.cancel"}` 恢复真人控制。三个 AI 档位为逐渐增强的启发式策略，不使用其他玩家暗牌。
- 房主可在 playing/finished 随时 `{action:"challenge.toggle",enabled:true|false}`；整局最终败方真人可在 finished 启用时 `{action:"challenge.choose",kind:"truth"|"dare"|"skip"}`，复用内置题库，禁止重复抽题，AI 不抽题，联动不改变积分。中途退出取消未结束局，保留已结算积分，机器人移除；意外断线座位与手牌保留 60 秒，临时 AI 接管，token 重连恢复手动。


## 同房切换和战绩

- `gameEpoch` 每次切换玩法加一；`gameId` 是当前房间阶段/对局的唯一代号，在创建、切换、开局/重开、退回等待阶段时刷新。新客户端对 `game.start`、`game.action`、`game.hint`、`player.ready`、`room.switch/configure/kick/transfer` 携带页面所见的 `roomId、actorId、gameEpoch、gameId`，异步确认框保留打开时的代号，而不是发送时全局缓存的代号。服务端在房间锁内校验，房间/座位不符返回 `STALE_ROOM`，玩法/对局代号不符返回 `STALE_GAME`。字段可选以兼容旧客户端；代号不是身份凭证，权限仍以连接绑定的座位为准。
- 数字炸弹猜数额外携带页面看到的 `turnCount`；回合不符返回 `STALE_TURN`。当前玩家主动离场按原顺序传给下一位；未完成局只剩一名真人则取消并退回等待区，不新增胜负记录。
- 网络保护：小程序连接 8 秒未打开、连接错误或长时间没有服务端消息时废弃旧 SocketTask 并自动重连；心跳每 20 秒检查，50 秒未收到消息则在下一次心跳检查时重连。服务端按每人视角并行发送 state，单次发送最多等待 1.5 秒；失败座位标记离线并重新同步在线名单，保留正常重连宽限。每个房间独立串行处理；涉及跨房间的入座按房号顺序获取两间房的锁，同房慢连接不会持有其他无关房间的锁。
- 房主切换前确认是否取消未完成局；无论是否结算均保留原房号、真人、token、各玩法已结算历史；所有机器人移除，剩余真人重新准备。目标玩法容量不够时拒绝，不踢人。21 点上限自动扩至所需真人数（最多12），幸运轮盘是本地单人工具，不属于联机房间。
- `scoresByGame` 包含斗地主、21 点、虚实牌局各自娱乐积分；切回原玩法加载独立积分和局数。退出或被踢的玩家积分和当前成员统计不转给新人。历史快照保留当时的昵称及已结算分差。
- `roomRounds` 为按玩法统计的已完成局数；`playerStats`（按玩法/玩家）提供参与局数、胜局数，适用于数字炸弹、棋类和牌类，21 点净分为正计作胜局。狼人只记录场次和公开阵营结果，不通过战绩暴露玩家身份。真心话大冒险无胜负，不计入已完成比赛；不记录答题内容。最近 30 局结算摘要为 `roundHistory`，不含暗牌、隐藏身份或私密挑战。
- 房间配置 `gameConfig` 保留各玩法上次有效开局配置（狼人配置只发房主）；牌类同时使用 `cardConfig`。常用设置亦可于客户端主动保存到本机/读取，不自动改变 AI 座位数。服务端重启后恢复原房号、座位、配置、已结算积分和最近 30 局摘要；未结算局安全取消，所有真人重新准备，刷新 gameId 和 gameEpoch。原 token 可在启动后 15 分钟恢复座位。房间关闭或离线回收后删除该房战绩。
- 斗地主 `game.start {aiLevel:"normal"|"hard"|"inferno"}`，默认 hard，重开继承。策略在自身手牌、公开身份/牌数/上手基础上按难度启发式选牌（炼狱增加有限二步评估）。提示不提交出牌。
- 棋类真人在线的进行中对局支持 `game.action {action:"chess.undo"|"chess.draw",turnId}` 申请；另一方用 `{action:"chess.reply",turnId,offerId,accept:true|false}` 回应。悔棋仅撤销上一手，恢复旧棋面及走棋方并刷新 turnId，同时恢复象棋重复局面计数。落子、断线、结算会使未回应申请失效；AI 对战暂不开放协商。游戏快照 `agreement` 公开申请，`canUndo` 表示有可撤销的上一步，不暴露内部备份。

- 持久化失败时不发送成功 state/确认，返回 `STORAGE_UNAVAILABLE`；停止进一步游戏修改，`/health` 返回 503。默认数据库必须由单个服务进程使用；恢复到最后成功提交的快照后重新启动。
