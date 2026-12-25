# 宗师模式（Pikafish）本地配置

## 四档难度

- 普通、困难、炼狱：原自研 Python 引擎，不需要额外程序，搜索预算保持 2/5/10 秒。
- 宗师：可选 Pikafish 专业引擎，由后端启动独立 UCI 进程，默认每步 5 秒搜索。简单档已从界面移除；旧 `easy` 请求映射普通。

未配置专业引擎时，宗师显示为不可用，其他三档完全可玩。已找到指定文件也不代表引擎已实际启动成功；第一次 AI 走棋验证。

## Windows（项目根目录 PowerShell）

1. 在 [Pikafish 官方 Releases](https://github.com/official-pikafish/Pikafish/releases) 下载适合服务器 CPU 的 Windows 发行包并解压。阅读 [程序许可](https://github.com/official-pikafish/Pikafish/blob/master/README.md#terms-of-use) 和 [NNUE 权重许可](https://github.com/official-pikafish/Networks)。
2. 建议把完整发行包放在项目外纯英文路径（如 `E:\Pikafish`），或项目的 `engines/pikafish/` 目录。若引擎无法加载中文路径的模型，优先使用纯英文路径。不要把可执行文件、模型权重加入 Git；本补丁没有附带它们。确认所选 exe 与本机 CPU 兼容。
3. 在启动后端的同一个 PowerShell 中配置实际路径（示例占位符需要换成解压所得真实文件名）：

```powershell
cd "E:\小程序工作目录"
conda activate zyj_DL_gpu
$env:PARTY_KIT_PIKAFISH_PATH = "E:\Pikafish\实际引擎文件名.exe"
# 若发行包提供独立 NNUE，且不在 exe 默认搜索目录，显式指定实际权重：
$env:PARTY_KIT_PIKAFISH_NNUE = "E:\Pikafish\pikafish.nnue"
# 若发行包不需要指定外部权重，移除上方设置：
# Remove-Item Env:PARTY_KIT_PIKAFISH_NNUE -ErrorAction SilentlyContinue
python -m scripts.check_pikafish
```

当检查打印 `PIKAFISH CHECK OK` 后，在同一终端启动后端：

```powershell
python -m uvicorn server.main:app --host 0.0.0.0 --port 8000
```

如果后端正在运行，先停止旧进程。环境变量只在设置它的终端及子进程中生效；换终端启动需要重新配置。Linux 部署时将变量 export 为实际 Linux 可执行文件路径（需可执行权限），同样运行检查。

打开微信开发者工具重新编译、创建象棋房间、开启单人 AI 对战并选择「宗师」。首步成功后棋局显示 “Pikafish 专业引擎”；结算可继续宗师或切换自研难度。

## 协议和故障处理

- 适配层从服务端棋盘生成 Xiangqi FEN（红方 `w`，黑方 `b`，UCI 坐标 a0..i9），握手核对引擎身份及支持选项，设单线程、64MB Hash（如果支持），发送 `go movetime 5000 searchmoves ...`。只接受服务端认可的合法着法。
- 每次搜索在后台线程创建独立进程；每个后端进程仍最多两项棋类搜索并发。进程在返回、异常、认输、退出、失效回合和关机时被回收。若引擎启动/搜索失败，宗师该局明确标记回退自研炼狱；下一局可以重试。没有安装程序时直接拒绝宗师开局。
- 服务端仍按聚会工具箱自己的休闲规则判胜/判和。引擎接收当前 FEN 与合法着法集合，不传入完整历史棋谱，正式长将/长捉规则不是本项目裁判规则；可能因此出现引擎与服务端对重复局面的评价差异。
- 官方程序 GPL v3；官方独立 NNUE 权重另有非商业许可，商业用途须先获得许可。项目不分发程序或权重，发布或商用前需核对对应版本许可。参考上述官方链接。

## 测试

`python -m pytest server/tests/test_pikafish.py -q` 使用真实子进程运行原创 UCI 协议测试替身（不需要引擎），验证握手、坐标、超时、非法返回、回收、回退及联机状态。不能代替真实 Pikafish 测试。
`python -m scripts.check_pikafish` 必须在配置好的实际机器执行；`python scripts/smoke_board_games.py ws://127.0.0.1:8000/ws` 额外验证单人宗师真实服务端走棋（未配置则跳过，已配置但退回自研会报错）。
