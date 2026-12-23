# Smart Gloves · 左手运动采集与无声沟通板

这副手套用五路应变片测量手指弯曲。STM32H750 同时采集手掌惯性和三轴磁场数据，通过 RS485 发送到香橙派。仓库提供采集电路图、固件和独立的串口接收程序。无声沟通板仍使用模拟手势，可单独运行。

## 硬件与固件

| 要做的事 | 从这里开始 |
| --- | --- |
| 接线和检查五指信号 | [模拟前端](hardware/analog-front-end/) · [五路桥路原理图](hardware/analog-front-end/ads131m08-bridges.png) · [扩展板布局](hardware/analog-front-end/expansion-pcb.png) |
| 编译采集程序 | [STM32H750 工程说明](firmware/stm32h750/) · [Keil 工程](firmware/stm32h750/MDK-ARM/magnetic.uvprojx) · [主循环](firmware/stm32h750/Core/Src/main.c) |
| 在香橙派检查数据 | [S1 帧与串口联调](firmware/stm32h750/README.md#串口联调) · [Python 接收程序](firmware/stm32h750/rk3588_receiver.py) |

S1 帧的五路读数依次来自 ADS131M08 的 AIN1、AIN2、AIN3、AIN6、AIN7，对应扩展板 **H2、H3、H4、H5、H1**。固件以 20 ms 为目标组帧周期，通过 1 Mbps 串口发送最近的样本。五指读数是带符号的原始计数，使用前需逐指标定。

## 无声沟通板

用两个手势组句、回答临时问题，并确认对方是否看到了消息。食指轻弯切换选项，大拇指轻弯选中。表达者在草稿页再次确认后，接收者才能看到回答。

沟通板可以在 Windows 上本地体验，也已部署到香橙派 5。

### 本机体验

使用 Python 3.10 或更新版本。网页服务只依赖 Python 标准库。打开仓库根目录下的终端，运行以下命令启动服务。

```sh
python glove-ui/board/server.py
```

在同一台电脑上并排打开[表达页](http://127.0.0.1:8765/)和[接收页](http://127.0.0.1:8765/receive)。保持终端运行，按 Ctrl+C 停止服务。

1. 在表达页连续点三次“选中”，依次选取“递给我”“书”“靠窗那本”。此时只有表达者能看到草稿。
2. 再点一次“选中”确认发送。接收页会出现“请把靠窗那本书递给我”。
3. 接收者点“看到了”，表达页的同一条消息会显示“对方已查看”。
4. 展开“模拟手势回放”，用食指和大拇指片段代替按钮操作。曲线和表格可以逐帧核对弯曲过程。

### 双向问答

在接收页输入问题，表达者可以选择回答、请对方换个问法，或继续主动组句。取消勾选“用 DeepSeek 生成回答”即可完全使用本地选项。

如需 AI 候选，在 Windows 的仓库根目录运行以下命令，通过隐藏输入将自己的密钥保存到 Windows 凭据管理器。

```powershell
python glove-ui/board/server.py --set-deepseek-key
```

Linux 服务从环境变量 `DEEPSEEK_API_KEY` 读取密钥。启用多轮记忆后，模型会收到当前问题和最近至多 6 轮已确认的问答。点击“新对话”可停止引用前文。本地消息库、录制数据和密钥不随仓库分发。

## 测试与部署

在仓库根目录执行以下命令，验证手势识别、AI 请求、对话记忆、重复发送与重启恢复。测试使用临时数据库和模拟 AI 响应。

```sh
python -B -m unittest discover -s glove-ui/board -v
```

| 入口 | 内容 |
| --- | --- |
| [沟通板使用说明](glove-ui/board/README.md) | 两页操作、模拟手势、候选短句和记忆设置 |
| [香橙派部署与恢复](glove-ui/board/deploy/README.md) | systemd 自启、直连网口、Windows 共享网络和故障恢复 |
| [三维手](glove-ui/index.html) · [录制回放](glove-ui/replay.py) | 五指姿态显示与 SQLite 录制回放 |
| [Linux 原生程序](glove-ui/native/) | C++17、100 Hz 模拟采集与 SQLite 录制实验 |
| [食指关节实验](食指关节/index.html) | 用滑块观察单个关节的弯曲 |
| [产品开发路线](智能手套自定义手势无声沟通板产品开发路线.md) | 开发阶段、验收条件与后续实物联调 |
