# 聚会桌游小程序 · 项目骨架

> 面向**线下朋友 / 家庭聚会**的微信小程序工具合集：建房、邀请好友、发身份、抽题、计时。
> 定位是「聚会辅助工具 / 主持人助手」，不是线上联机游戏。

## 当前状态

- 阶段：**M0 环境与骨架**（规划已完成，代码待开工）
- 完整规划与交接文档：[`docs/PROJECT_PLAN.md`](docs/PROJECT_PLAN.md)
- 首批玩法：数字炸弹、真心话大冒险
- 后续玩法：狼人杀（发身份 + 倒计时）、谁是卧底、你画我猜、海龟汤等

## 技术栈

- 小程序端：原生微信小程序（JS）
- 后端：Python FastAPI + 原生 WebSocket + SQLite
- 开发环境：conda 环境 `zyj_DL_gpu`（Python 3.10）

## 目录结构

```
├── docs/           # 规划文档、协议、截图
├── server/         # FastAPI 后端
└── miniprogram/    # 原生微信小程序
```

## 本地启动后端

```bash
conda activate zyj_DL_gpu
pip install -r server/requirements.txt
cd server
python -m uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

打开 <http://127.0.0.1:8000/health> 应返回 `{"status": "ok"}`。

## 许可证

[MIT](LICENSE)
