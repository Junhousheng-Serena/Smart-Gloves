# 香橙派 5 部署与恢复

## 日常使用

给香橙派通电，接好直连网线。在 Windows 电脑上打开[表达页](http://192.168.50.2:8765/)和[接收页](http://192.168.50.2:8765/receive)。也可以在板端浏览器使用相同地址。两个页面都要使用板端地址，`127.0.0.1` 始终指向浏览器所在的机器。

服务只绑定板端网口 `192.168.50.2:8765`，仅接受来自该地址和直连电脑 `192.168.50.1` 的连接。当前是双机直连的 HTTP 部署，没有设置账号登录，不适合直接开放到公共网络。访问[服务检查](http://192.168.50.2:8765/api/health)可以查看数据库是否就绪及本次启动标识。

## 2026 年 12 月 12 日实机验收

| 验收内容 | 本次结果 |
| --- | --- |
| 退出 SSH | 退出后 Windows 仍可读取两个页面、三维手、词表和消息。 |
| 重启香橙派 | 核对了重启前后不同的系统启动标识。未重新登录 SSH 即可访问，系统自动启动服务。 |
| 恢复数据 | 重启前后对话和词表接口的内容完全一致，含 5 条消息、2 条已保存短句、1 个待回答问题。当时没有历史记忆轮次。 |
| 断线重连 | 在 Windows 浏览器中让接收页离线后恢复，再刷新页面。板端仍显示原有 5 条消息，三维手可加载。 |
| 编号与回执 | Windows 和板端的 20 项测试通过。独立测试库中，重启后重发同一编号只保留一条消息，重复回执保留首次查看时间。 |
| 系统时间 | 已按 Windows 时间校准，校时后通过 HTTP 复核误差不到 1 秒。未能写入硬件时钟，断电或重启后需复核日期。 |
| 云端功能 | 初次部署时板上没有默认路由和 DNS，场景生成返回 503。随后配置 Windows 共享网络，板端通过 HTTPS 调用 DeepSeek，返回 200 和 3 条候选。验证期间原有对话未改变。 |

## 通过 Windows 电脑联网

香橙派的 `eth0` 通过网线接电脑以太网口。电脑用 WLAN 上网，通过 WinNAT 转发直连网段的流量。已实测板端 DNS 和 HTTPS 连接使用电脑的 WLAN 地址出网。上网时电脑需要保持开机、唤醒并能访问外网。只要直连链路正常，外网断开时仍可在电脑上使用本地词表、发送消息和查看回执。

| 位置 | 配置 |
| --- | --- |
| Windows 以太网 | `192.168.50.1/24`，不在此网口配置默认网关 |
| Windows WinNAT | `GloveBoard-Direct`，源网段 `192.168.50.0/24` |
| 香橙派 eth0 | `192.168.50.2/24`，网关 `192.168.50.1`，写入 NetworkManager 的有线连接配置 |
| 香橙派 DNS | 取自 Windows 当前上网的 WLAN，换网络后可能需要更新 |

以下命令都在 Windows 的 `glove-ui/board` 目录执行。已有共享配置时无需每次运行。使用管理员 PowerShell 检查专用规则是否处于活动状态。

```powershell
.\deploy\share-internet.ps1 -Mode Status
```

如果专用规则丢失，使用管理员 PowerShell 重新创建。脚本检测到其他 NAT 或已有 Internet 连接共享时会退出，不会删除其他配置。

```powershell
.\deploy\share-internet.ps1 -Mode Enable
```

换 Wi-Fi 后若板端无法解析域名，先用下面的命令读取并查看当前 WLAN 的 DNS 地址。网卡名称不同的电脑需替换 `WLAN`。

```powershell
$dns = (Get-DnsClientServerAddress -InterfaceAlias 'WLAN' -AddressFamily IPv4).ServerAddresses
$dns
```

确认地址后在同一个 PowerShell 窗口执行下面的命令，按提示登录香橙派。脚本保留板上原 IP，设置网关和 DNS，再检查 DeepSeek 域名及 HTTPS。首次运行前的网关和 DNS 备份在板端 `~/.local/share/glove-board/ethernet-before.json`。

```powershell
python -B deploy/connect_board.py --dns $dns
```

如要取消共享，先在网线仍连接时运行以下命令，恢复板端最初的网关和 DNS。

```powershell
python -B deploy/connect_board.py --restore
```

最后在管理员 PowerShell 运行以下命令，仅移除沟通板的专用 NAT 规则。

```powershell
.\deploy\share-internet.ps1 -Mode Disable
```

## 首次安装和后续更新

目标为已核对 SSH 主机密钥的 `orangepi@192.168.50.2`，板上需要 Python 3.10 或更新版本、SQLite、tar 和 systemd 用户服务。Windows 端使用自带 OpenSSH，迁移数据库需要支持 SQLite 序列化的 Python 3.11 或更新版本。

在 Windows 的 `glove-ui/board` 目录运行以下命令，首次安装时把当前消息库快照和 DeepSeek 凭据随代码通过 SSH 加密传送。已有的板端数据库和凭据配置会保留。终端依次提示登录、验证自启，首次开启用户驻留可能需要输入 sudo 密码。

```powershell
python -B deploy/deploy.py --seed --with-key
```

以后只更新程序时运行下面一行，保留板端数据。安装器先用隔离数据库跑测试，再切换服务。老版本代码会保留，已有库会做一致性备份。

```powershell
python -B deploy/deploy.py
```

需要整机验收时，在确认板上其他任务可以中断后，给部署命令追加 `--reboot`。工具会在服务重启检查通过后，重启香橙派，等待启动标识改变，并在没有再次登录 SSH 的情况下核对网页、消息编号、回执、待回答问题、多轮记忆和短句。核对期间请暂停发送和修改消息。

## 数据放在哪里

| 板端路径，均以 orangepi 的家目录为起点 | 用途 |
| --- | --- |
| `~/.config/systemd/user/glove-board.service` | 开机运行、退出 SSH 后继续服务、进程异常退出后自动拉起 |
| `~/.local/share/glove-board/current` | 指向当前程序版本，含网页、三维手和 Python 后端 |
| `~/.local/share/glove-board/messages.sqlite3` | 消息、回执、问答和已保存的短句 |
| `~/.local/share/glove-board/backups/` | 更新前的数据库快照，文件名对应本次安装批次 |
| `~/.config/glove-board/deepseek.env` | 仅当前用户可读写的密钥配置，网页不提供此文件 |

## 排查和恢复

在 Windows PowerShell 运行下面的命令，登录板端普通用户。

```powershell
ssh orangepi@192.168.50.2
```

以下命令在板端执行，依次检查直连地址、用户开机驻留、服务自启及当前状态和最近日志。正常状态应包含 `192.168.50.2`、`Linger=yes`、`enabled` 和 `active (running)`。

```bash
ip -4 -br addr
loginctl show-user orangepi -p Linger
systemctl --user is-enabled glove-board.service
systemctl --user status glove-board.service --no-pager
journalctl --user -u glove-board.service -n 30 --no-pager
```

若网线重接后地址已经恢复，服务仍未就绪，可用以下命令重启沟通板，已有数据库会继续使用。

```bash
systemctl --user restart glove-board.service
```

页面断线时会自动重连。发送结果未知时选“重试发送”，同一编号只会入库一次。确认前的草稿没有写进数据库。AI 请求中断时，重启后未完成的问题会改用本地选项，已经保存的短句仍能使用。若只有 AI 不可用，请先核对板上网络能否解析并通过 HTTPS 连接 `api.deepseek.com`。直连网口本身不提供外网。

如数据库检查失败，先保留当前库及其同名日志文件，再核对备份时间。恢复旧备份会丢失该时间之后的新消息，普通断线、服务重启和整机重启均无需替换数据库。

## 校正板上时间

板端消息和回执使用板上系统时间。如果断电后日期异常，先确认 Windows 时间正确，并确认校时不会影响正在运行的实验。在 Windows 的 `glove-ui/board` 目录运行以下命令，登录香橙派并完成 sudo 验证。

```powershell
python -B deploy/sync_clock.py
```

校时工具通过 SSH 会话临时传递 Windows 时间，校准板端系统时间，并尝试写入可用的硬件时钟。它还会检查默认路由、DNS 和 DeepSeek 的 HTTPS 连接，不更改网络配置。连接关闭后工具即退出。既有消息保留原始时间。
