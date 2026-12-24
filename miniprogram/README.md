# 原生微信小程序

M1 版本：已实现大厅、房间、数字炸弹三个页面，通过 WebSocket 与后端实时同步。

## 导入

在微信开发者工具中选择「导入项目」，项目目录选择本文件所在的 `miniprogram/` 目录。

当前 `project.config.json` 中的 `appid` 是占位值 `touristappid`。取得自己的 AppID 后，需要替换为真实 AppID；不要把 AppSecret 写入小程序前端或提交到 Git。

开发阶段 `urlCheck` 关闭，供本机联调使用。上线前必须开启域名校验，并在微信后台配置已备案的 HTTPS / WSS 合法域名。

## 页面

- `pages/lobby/lobby`：输入昵称、选择玩法、创建房间、输入房间号加入。
- `pages/room/room`：展示房间号、成员列表、准备 / 开始、邀请好友（分享卡片）、离开房间。
- `pages/bomb/bomb`：数字炸弹玩法页，显示当前区间、回合、猜测记录与结算结果。

## 联调步骤

1. 在项目根目录启动后端：`python -m uvicorn server.main:app --reload --host 0.0.0.0 --port 8000`。
2. 开发者工具编译后，在大厅输入昵称并点「创建房间」。
3. 另一个账号通过分享卡片或 6 位房间号加入，点「准备」。
4. 房主点「开始游戏」，进入数字炸弹页轮流猜数。

## 配置

- WebSocket 地址在 `utils/config.js`，默认 `ws://127.0.0.1:8000/ws`。
- 真机调试请改成电脑局域网 IP（如 `ws://192.168.1.100:8000/ws`），并确保手机与电脑在同一 WiFi。
- 断线后 `utils/ws.js` 会自动重连，并用本地保存的 `token` 恢复房间座位。
