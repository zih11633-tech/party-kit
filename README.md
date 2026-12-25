# party-kit

面向线下朋友 / 家庭聚会的微信小程序工具合集，提供建房、邀请、发身份、抽题、计时与单人随机选择等辅助能力。产品定位是「聚会辅助工具 / 主持人助手」，不是线上联机对战产品。

完整规划见 [`docs/PROJECT_PLAN.md`](docs/PROJECT_PLAN.md)。

## 当前进度（2026-12-24）

- [x] 项目规划、基础目录、`.gitignore` 与环境变量模板
- [x] FastAPI 最小服务：`GET /health`
- [x] WebSocket `/ws`：JSON 信封检查、心跳应答与错误响应
- [x] 原生小程序最小骨架：`app.js`、`app.json`、`app.wxss`、大厅占位页
- [x] WebSocket M0 协议说明：`docs/WS_PROTOCOL.md`
- [x] 当前工作环境自动化测试：4 项通过（Python 3.13.5）
- [x] **本机验证**：已在 conda `zyj_DL_gpu`（Python 3.10.21）复跑测试通过
- [x] **Git 仓库**：已初始化并完成 M0 提交
- [ ] **待用户操作**：注册个人主体小程序并将真实 AppID 写入 `miniprogram/project.config.json`
- [x] 房间功能收尾：同房间号切换联机玩法、房主管理、牌类独立娱乐积分、最近 30 局记录、各玩法常用设置；斗地主三档 AI 与出牌提示、棋类真人协商悔棋/求和。见 [功能验收](docs/ROOM_HUB_ACCEPTANCE.md)。
- [x] 联机稳定性审查：跨局操作隔离、异常/超时重连、慢连接保护、离场顺序和防重复结算。详见 [稳定性审查](docs/STABILITY_AUDIT.md)。
- [x] M1：房间创建、加入、离开、准备与断线重连
- [x] M1：数字炸弹服务端状态机
- [x] M1：小程序大厅业务、房间页、数字炸弹页与分享邀请
- [x] M1：后端自动化测试 18 项通过
- [x] M1 稳定性修复（分支 `fix/m1-reconnect-stability`）：重复 join 丢座位/房主、空昵称重连、state 校验 roomId、错误提示去重、`wx:key`、输入校验、`finished` 文案
- [x] 自动化测试 39 项通过：后端 pytest 26 项 + 小程序端 Node 测试 13 项
- [x] 已连接 GitHub：https://github.com/zih11633-tech/party-kit
- [x] M1 端到端冒烟：真实 uvicorn + 真实 WebSocket 双客户端跑通建房→加入→准备→开始→猜数→掉线→重连（`scripts/smoke_m1.py`）
- [x] M2：真心话大冒险（内置 820 题、9 类题库：混合/家庭/同学聚会/好友爽玩/暧昧/破冰新人类/职场同事/情侣/节日聚会，不重复抽题，对局内房主选择/切换分类，房间内自定义题）
- [x] M2：狼人杀助手（主持人发身份、玩家只看自己身份、阶段推进、发言/投票倒计时）
- [x] M2：小程序大厅开放两个新玩法，房间页按玩法动态进入对应对局页
- [x] M2 狼人杀自由发牌：身份名称与数量自定义，房主可参与，最多 24 名房间成员，保留经典模式与辅助计时。
- [x] 数字炸弹：房主自定义整数区间，结算后可沿用原区间或调整再玩。
- [x] 单人工具：幸运轮盘，自定义等概率选项，独立于房间和服务端，选项保存在本机。
- [x] 21 点：1～12 个座位（人数上限可配置，支持真人与 AI 混合）、随机庄家（真人或 AI） / 固定 AI 庄家 / 真人轮庄、要牌/停牌/分牌/加倍/投降、回合计时、固定积分、可选挑战联动。
- [x] 斗地主：三人好友房或 AI 补位（单人/双人也可开局）、随机发牌、叫抢地主、明牌、加倍/超级加倍、牌型校验、春天与反春天、跨局积分结算、服务端回合倒计时与超时托管。
- [x] 五子棋：中国式自由五连（15×15、无禁手）、双人好友房/单人 AI、胜负、认输、交换先手。
- [x] 中国象棋：9×10、标准棋子走法及将军/将死/困毙检查、休闲判和、双人好友房/单人 AI（普通/困难/炼狱自研 AI，宗师可选 Pikafish 专业引擎）。
- [x] 虚实牌局：2～6 人暗牌质疑、信誉/心跳/积分三模式、三个启发式 AI 难度、超时托管及可选真心话大冒险联动；[验收清单](docs/BLUFF_ACCEPTANCE.md)。
- [x] 数字炸弹/斗地主联动：房主开局前、对局中或结算后均可开启/关闭，败方自愿选真心话、大冒险或跳过。
- [x] 自动化测试 176 项通过：后端 pytest 129 项 + 小程序端 Node 测试 47 项
- [ ] **待人工确认**：微信开发者工具 / 真机联调（M1 见 `docs/M1_ACCEPTANCE.md`，M2 见 `docs/M2_ACCEPTANCE.md`）
- [ ] **待用户操作**：注册个人主体小程序并将真实 AppID 写入 `miniprogram/project.config.json`

> 当前状态：8 个联机玩法与 1 个本地单人工具已实现，房间管理、AI 补位、玩法切换、独立积分及战绩已进入稳定性验收阶段；已完成本地并发压测与 SQLite 房间恢复；正式上线、美术及真实设备弱网验收仍待后续推进。

## 技术栈

- 小程序端：原生微信小程序（JavaScript）
- 后端：Python 3.10 + FastAPI + uvicorn
- 实时通信：原生 WebSocket，自定义 JSON 协议（不使用 socket.io）
- 状态与持久化：内存对局状态机＋每房独立锁；SQLite（标准库 sqlite3、WAL、单写线程）保存房间配置、座位与已结算积分。

## 房间数据与压力测试

正常启动默认创建 `server/data/rooms.sqlite3`，不需要另外安装数据库。仅运行一个 uvicorn worker；数据库与重连 token 不可提交到 GitHub。服务端重启后恢复原房号、成员、配置和已结算积分/战绩，未结算局安全取消并返回等待状态；恢复座位保留 15 分钟。

详见 [并发与持久化验收](docs/CONCURRENCY_PERSISTENCE.md)，包括独立的真实 WebSocket 压测、强制终止恢复测试及数据库备份注意事项。

## 本地启动后端（Windows PowerShell）

在项目根目录执行：

```powershell
conda activate zyj_DL_gpu
python --version
pip install -r server/requirements.txt
python -m uvicorn server.main:app --reload --host 0.0.0.0 --port 8000
```

浏览器访问 `http://127.0.0.1:8000/health`，预期返回：

```json
{"status":"ok"}
```

WebSocket 地址：`ws://127.0.0.1:8000/ws`。发送以下 JSON 可验证心跳：

```json
{"type":"heartbeat","seq":1,"payload":{},"ts":1766563200000}
```

预期收到 `type` 为 `heartbeat.ack`、`seq` 为 `1` 的响应。已支持 `room.create`、`room.join`、`room.leave`、`player.ready`、`game.start`、`game.action` 等消息；`gameType` 取 `bomb` / `truth` / `werewolf` / `doudizhu` / `blackjack` / `gomoku` / `xiangqi`，协议详见 [`docs/WS_PROTOCOL.md`](docs/WS_PROTOCOL.md)。

## 运行测试

后端（Python，129 项）：

```powershell
conda activate zyj_DL_gpu
pip install -r server/requirements-dev.txt
python -m pytest server/tests -q
```

小程序端逻辑（Node.js 18+，47 项，使用模拟的微信环境）：

```powershell
node --test tests/miniprogram/*.test.js
```

真实进程冒烟（先启动后端，再另开终端）：

```powershell
python scripts/smoke_m1.py ws://127.0.0.1:8000/ws   # 房间/数字炸弹/重连
python scripts/smoke_m2.py ws://127.0.0.1:8000/ws   # 真心话大冒险/狼人杀
python scripts/smoke_doudizhu.py ws://127.0.0.1:8000/ws # 三人斗地主
python scripts/smoke_doudizhu_timer.py ws://127.0.0.1:8000/ws # 倒计时/托管（默认约1分钟）
python scripts/smoke_blackjack.py ws://127.0.0.1:8000/ws # 单人21点、真人轮庄、斗地主补位
python scripts/smoke_room_presence.py ws://127.0.0.1:8000/ws # 随机庄家、人数上限、退出与断线回收（约60秒）
python scripts/smoke_card_scores.py ws://127.0.0.1:8000/ws # 斗地主/21点真实结算、取消对局及积分继承
python scripts/smoke_board_games.py ws://127.0.0.1:8000/ws # 五子棋、象棋双人联机及单人AI
```

> Node 测试只验证 `utils/ws.js` 与页面逻辑（消息匹配、重连载荷、输入校验、状态计算），不能代替微信开发者工具与真机验证。

## 目录结构

```text
party-kit/
├── docs/                 # 项目规划、协议、验收清单与交接文档
├── server/
│   ├── main.py           # FastAPI 入口、REST 与 WebSocket 路由
│   ├── ws_manager.py     # WebSocket 连接管理
│   ├── room_manager.py   # 房间/成员/重连/广播与玩法分发
│   ├── games/            # 可插拔玩法：bomb.py / truth.py / werewolf.py / doudizhu.py / blackjack.py
│   ├── data/             # 题库数据（questions.json）
│   ├── tests/            # 后端测试
│   └── requirements*.txt
├── miniprogram/           # 原生微信小程序（大厅、房间、数字炸弹、真心话大冒险、狼人杀助手、幸运轮盘、斗地主、21 点、五子棋、中国象棋）
├── scripts/               # 真实进程冒烟脚本
├── tests/miniprogram/     # 小程序端 Node 测试（模拟 wx 环境）
├── README.md
└── .gitignore
```

## 本地联调

1. 启动后端（见上）。
2. 微信开发者工具导入 `miniprogram/`，编译后在模拟器输入昵称，选择玩法后点「创建房间」。
3. 点「邀请好友」把卡片发给另一个微信账号，或在大厅输入 6 位房间号加入；也可点工具栏「预览」用手机扫码加入。
4. 成员点「准备」后，房主点「开始游戏」，自动进入对应对局页：
   - 数字炸弹：房主在房间设置区间（默认 1～100，支持 -9999～9999 内的整数），轮流猜数，猜中炸弹者输；结算后可修改或沿用原区间；
   - 真心话大冒险：进入对局后房主可选 9 类题库（混合/家庭/同学聚会/好友爽玩/暧昧/破冰新人类/职场同事/情侣/节日聚会），任意玩家抽真心话/大冒险/随机，房主可随时切换题库，可加房间内自定义题；
   - 斗地主：三名真人或房主在等待房间添加 AI 凑满三名玩家，随机发牌，叫抢地主或明牌、选择加倍、轮流出牌，结算积分并保留至下一局；
   - 斗地主及 21 点房间：成员退出只取消未结算对局，均保留其余成员的已结算积分和已完成局数；新玩家从 0 分开始，房间关闭后清除。
   - 五子棋 / 中国象棋：两名好友准备后开始，单人可开启 AI 对手；五子棋自由五连，象棋服务端校验合法着法，单人可选四档 AI 难度（普通/困难/炼狱为原自研引擎，宗师可选配置 Pikafish），结算后可更改下一局难度，双方可认输，房主重开交换先手。见 [`docs/BOARD_GAMES_ACCEPTANCE.md`](docs/BOARD_GAMES_ACCEPTANCE.md)；宗师配置见 [`docs/PIKAFISH_SETUP.md`](docs/PIKAFISH_SETUP.md)。
   - 21 点：房主可设置 1～12 人的房间上限，实际人数不必满员；一人选择固定 AI 庄家，多座位默认每局随机庄家（真人或 AI），也可选择 AI 或轮庄；支持要牌、停牌、分牌、加倍、投降，按固定娱乐积分结算；
   - 狼人杀助手：房主配置任意身份及数量（房间最多 24 人），可选择自己也参与发牌，随机私密发放；自由模式不限制阵营/胜负，经典规则和辅助计时可选。
5. 真机调试时把 `miniprogram/utils/config.js` 的 `WS_URL` 改成电脑局域网 IP（`ws://192.168.x.x:8000/ws`），手机与电脑连同一 WiFi。
6. 主动离开（包括房间页原生返回）立即释放座位；返回房间或切后台不等于离开。临时断线显示离线，60 秒以内可恢复，超时自动清理并转移房主；斗地主、21点、虚实牌局和棋类断线时暂由 AI 接管，重连恢复手动。房主可在牌局开始前增减 AI，好友可在等待或结算后替换 AI；数字炸弹仍为纯真人玩法。见 [AI 座位验收](docs/AI_SEATS_ACCEPTANCE.md)。关停后端不保留房间。逐项验收清单见 [`docs/M1_ACCEPTANCE.md`](docs/M1_ACCEPTANCE.md) 与 [`docs/M2_ACCEPTANCE.md`](docs/M2_ACCEPTANCE.md)，退出专项见 [`docs/ROOM_PRESENCE_ACCEPTANCE.md`](docs/ROOM_PRESENCE_ACCEPTANCE.md)。
7. 幸运轮盘：在大厅「单人工具」打开，不需要昵称、房间或后端。添加 2～50 个互不重复的选项，点击旋转，每项概率相同；见 [`docs/WHEEL_ACCEPTANCE.md`](docs/WHEEL_ACCEPTANCE.md)。

## 导入微信开发者工具

选择「导入项目」，目录指向 `miniprogram/`。`project.config.json` 当前使用占位 AppID `touristappid`，取得真实 AppID 后再替换。开发期关闭了 `urlCheck`，正式上线前必须恢复域名校验并配置合法域名。

## 安全提醒

不要提交 AppSecret、服务器密码、`.env` 或真实用户数据。第一版不开放公共题目投稿；题库上线前需逐条人工审核。

新增玩法验收见 [`docs/DOUDIZHU_ACCEPTANCE.md`](docs/DOUDIZHU_ACCEPTANCE.md)；斗地主仅好友间休闲游玩，仅使用从 0 开始的好友房虚拟积分，不提供金币、真钱、投注或公共排行。
