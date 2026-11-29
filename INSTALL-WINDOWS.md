# Q-PET 四助手 Windows 部署（Q-PET + LLBot + AstrBot + MaiBot）

这份指南以本机实际文件和安装结果为准。旧 OpenQQ 路线已移除，不再创建 `OpenQQ` 目录。所有第三方程序的运行目录都放在本仓库的 `deploy/local/`，该目录已在 `.gitignore` 中排除，便于直接打包或上传仓库而不带入令牌、QQ 会话和聊天数据库。

## 0. 本机已核实状态（2026-11-29）

| 项目 | 本机状态 |
| --- | --- |
| Q-PET | 已安装、可运行；`cn/hy4flash-free` 曾实测成功 |
| CLIProxyAPI | `D:\AI\CLIProxyAPI\app\8.1.8\cli-proxy-api.exe`，`8317` 监听中 |
| OpenQQ | 安装目录、启动快捷方式、用户与进程级专用环境变量已删除 |
| LLBot | v9.0.6 Windows x64 Desktop 包已下载并解压到 `deploy/local/LLBot`，`LuckyLillia.exe` 存在 |
| AstrBot | uv tool 4.29.4 已安装，实例目录 `deploy/local/AstrBot` 已初始化 |
| MaiBot | uv tool 1.4.8 已安装，实例目录 `deploy/local/MaiBot` 已初始化 |
| QQ | Windows QQ 9.9.29-47354 已安装，账号需由 LLBot 重新登录 |
| uv / git / winget | 均已安装 |

LLBot 官方发布包 SHA-256：`cbed51836f3f29c134918d4ca97d0c5fc2485652a6411a04c3cefa18d14bacdc`。AstrBot 与 MaiBot 的版本来自 PyPI，AstrBot 4.29.4 与 MaiBot 1.4.8 均要求 Python 3.12 或以上，uv 已分别准备 3.12、3.13 环境。

## 1. 组合与职责

| 程序 | 职责 | 连接 |
| --- | --- | --- |
| LLBot | 登录机器人 QQ，提供 OneBot v11 | 正向 `6700`、反向 `6199/ws` |
| Q-PET | 桌宠、主人私聊、群 A | 主动连接 `ws://127.0.0.1:6700/` |
| AstrBot | 工具助手、插件、群 B | LLBot 反向连接 `ws://127.0.0.1:6199/ws` |
| MaiBot | 自然群聊、人设、群 C | 主动连接 `ws://127.0.0.1:6700/` |
| CLIProxyAPI | 为聊天程序提供 `8317/v1` 模型接口 | 保持现有配置 |

群 A、B、C 不重叠。首次验收可以让 Q-PET 只负责主人私聊，群 A 留空。

## 2. 旧 OpenQQ 清理结果

以下本机项目已清理：

- `%USERPROFILE%\QPet-Deploy\OpenQQ` 整个目录，无备份。
- 启动文件夹中的 `OpenQQ.lnk`。
- `Q_PET_ONEBOT_TOKEN` 的用户级与当前进程级环境变量。
- `OPENQQ_DATA_DIR`、`OPENQQ_QQ_ROOT`、`OPENQQ_QQ_NO_SANDBOX`、`OPENQQ_WS_HOST`、`OPENQQ_WEB_HOST`、`OPENQQ_WEB_ALLOW_HOSTS` 的用户级与当前进程级环境变量。
- 系统级同名环境变量未发现残留。

清理后 `17860`、`6700` 不再监听，`8317` 继续监听。QQ 安装保留，供 LLBot 使用。

Q-PET 的聊天记忆没有自动删除。若要删除旧 QQ 与桌面主人记忆，先完全退出 Q-PET，再删除 `%LOCALAPPDATA%\Q-PET\social\memory` 和 `%LOCALAPPDATA%\Q-PET\social\delivery.json`。主人私聊与桌面主人聊天共用 `owner` 范围，这一步会同时删除桌面记忆。

## 3. 目录结构

```text
deploy/
  ports.example.json
  local/                         # 不进入 Git
    ports.json
    LLBot/
    AstrBot/
    MaiBot/
    Start-AstrBot.cmd
    Start-MaiBot.cmd
    downloads/
    runtime/
```

`deploy/local/ports.json` 只含端口和地址，不含密钥。真实令牌、QQ 会话、网页密码和聊天数据库都留在 `deploy/local/`。

## 4. 部署检查

在仓库根目录运行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\tools\Check-WindowsSetup.ps1"
```

它通过时只说明文件、工具和基础软件存在，不证明 QQ 登录、端口监听或模型调用已经成功。

查看端口与进程：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\tools\Get-CompanionStatus.ps1"
```

## 5. LLBot

### 5.1 启动

```powershell
& ".\deploy\local\LLBot\LuckyLillia.exe"
```

工作目录必须是 `deploy/local/LLBot`。管理页面通常是 `http://127.0.0.1:3080/`，以程序显示为准。首次启动按提示设置 WebUI 密码，启动 `default` 实例。

### 5.2 安装并启用插件

进入实例的插件页面，安装并启用：

- `@luckylillia-dev/plugin-nt-protocol`
- `@luckylillia-dev/plugin-onebot11`

如果插件市场未启用，先启用内置插件市场。

### 5.3 QQ 登录的授权门槛

NTQQ 协议页面选择 **官方 QQ 客户端桥接**，QQ 路径：

```text
C:\Program Files\Tencent\QQNT\QQ.exe
```

当前 LLBot 需要有效的 LLBot Auth Token。打开页面中的 **获取 Auth Token**，用自己的账号完成授权，回到 LLBot 点 **验证并保存**，再完成 QQ 扫码或快速登录。授权网站若提示新用户注册关闭且没有已有 Token，这一步就是实际阻塞点；更换端口或安装 AstrBot、MaiBot 不能解决。

### 5.4 创建正向 WebSocket

在 **OneBot 11 → 添加适配器 → WebSocket 正向** 中填写：

| 字段 | 值 |
| --- | --- |
| 名称 | `Q-PET-MaiBot` |
| 启用 | 开 |
| 监听地址 | `127.0.0.1` |
| 端口 | `6700` |
| Token | 新生成的 OneBot Token |
| 消息格式 | `array` |
| 上报自己发送的消息 | 关 |
| 上报离线消息 | 关 |

生成随机令牌可运行：

```powershell
[Guid]::NewGuid().ToString('N') | Set-Clipboard
```

把令牌保存到你自己的密码管理器。Q-PET 与 MaiBot 使用同一个正向 OneBot Token。

检查：

```powershell
Test-NetConnection 127.0.0.1 -Port 6700 -InformationLevel Quiet
```

QQ 在线和 `6700` 监听同时满足，才算通路就绪。

## 6. Q-PET

角色右键 → 设置 → 连接与记忆：

| 设置 | 内容 |
| --- | --- |
| 网关地址 | `ws://127.0.0.1:6700/` |
| 访问令牌 | LLBot 正向 `6700` 的 OneBot Token |
| 主人 QQ | 你本人用于私聊测试的另一个 QQ |
| 群白名单 | 群 A，首次可留空 |
| 启用 QQ 连接 | 开 |
| 启用主动发言 | 首次验收先关 |

填令牌 → **保存令牌** → 填其他项 → **保存设置** → **立即重连**。令牌框保存后清空是正常行为。

先用主人 QQ 私聊机器人，确认本地回应；再恢复已有的 `cn/hy4flash-free` 实时模型并测试。QQ 网关 401/403 查 OneBot Token；模型测试 401/403 查 CLIProxyAPI 密钥，两者互不相干。

## 7. AstrBot

### 7.1 启动

```powershell
& ".\deploy\local\Start-AstrBot.cmd"
```

浏览器打开 `http://127.0.0.1:6185/`，按启动日志的初始账号密码登录并设置新密码。

### 7.2 模型

在 **模型提供商 → 对话 → 新增 → OpenAI Compatible**：

| 字段 | 值 |
| --- | --- |
| 名称 | `qpet-local-proxy` |
| API Base URL | `http://127.0.0.1:8317/v1` |
| API Key | CLIProxyAPI 客户端 API Key |
| 模型 | 代理列表中的完整 ID，例如 `cn/hy4flash-free` |

保存后测试模型，再在 WebChat 验证一句话回复。

### 7.3 只处理群 B

在使用的配置 → 访问控制 → 白名单：

```text
enable_id_white_list = true
id_whitelist = ["群B真实群号"]
wl_ignore_admin_on_group = false
wl_ignore_admin_on_friend = false
ignore_bot_self_message = true
```

AstrBot 空列表表示不过滤，因此不能留空。

### 7.4 反向连接

在 AstrBot 创建 OneBot v11 机器人：

| 字段 | 值 |
| --- | --- |
| ID | `llbot-astr` |
| 反向 WS 主机 | `127.0.0.1` |
| 反向 WS 端口 | `6199` |
| 反向 WS Token | 单独生成的连接令牌 |

回到 LLBot，在 **OneBot 11 → 添加适配器 → WebSocket 反向** 填写：

```text
ws://127.0.0.1:6199/ws
```

Token 必须与 AstrBot 中一致。LLBot 原来的 `6700` 正向服务保持启用。

## 8. MaiBot

### 8.1 启动

```powershell
& ".\deploy\local\Start-MaiBot.cmd"
```

首次启动按终端提示阅读条款并完成设置，然后打开 `http://127.0.0.1:8001/`，使用终端显示的临时密码登录并设置固定密码。

### 8.2 模型

添加提供商 `qpet-local-proxy`，API 类型 `openai`，Base URL `http://127.0.0.1:8317/v1`，填入 CLIProxyAPI 客户端 API Key。再添加 `cn/hy4flash-free`，并把 `replyer`、`planner`、`utils` 三个任务都分配给它。先在麦麦聊天中验证模型。

### 8.3 只处理群 C

在启用 QQ 适配器之前，把全局默认规则设为群聊、私聊都不接收。安装官方 OneBot 适配器 `MaiBot-SnowLuma-Adapter`，然后填写：

| 字段 | 值 |
| --- | --- |
| 启用适配器 | 开 |
| client_type | `onebot_v11` |
| server | `127.0.0.1` |
| port | `6700` |
| token | LLBot 正向 OneBot Token |
| ignore_self_message | 开 |
| QQ 账号 | LLBot 登录的机器人 QQ |

连接成功后，在黑白名单规则中只放行群 C，私聊接收名单留空。

## 9. 四项同时工作的验收

| 测试位置 | Q-PET | AstrBot | MaiBot |
| --- | --- | --- | --- |
| 主人 QQ 私聊机器人 | 回复 | 不回复 | 不回复 |
| 群 A `@机器人` | 回复 | 不回复 | 不回复 |
| 群 B `@机器人` | 不回复 | 回复 | 不回复 |
| 群 C `@机器人` | 不回复 | 不回复 | 回复 |
| 其他未授权群 | 不回复 | 不回复 | 不回复 |

一句话收到多个回复时，检查群号是否重叠、AstrBot 白名单是否为空、管理员豁免是否开启、MaiBot 全局默认规则是否为不接收、Q-PET 主动群是否包含群 B/C。

## 10. 自启动

手动测试全部通过后：

1. LLBot：Desktop 登录自启动、实例随管理器启动、NTQQ 自动登录分别检查。
2. Q-PET：勾选 **登录系统后自动启动 Q-PET**，点 **应用自启设置**。
3. CLIProxyAPI：保留当前可用启动方式。
4. AstrBot / MaiBot：把 `deploy/local/Start-AstrBot.cmd`、`Start-MaiBot.cmd` 的快捷方式放入 `shell:startup`，可设为最小化运行。

仓库辅助脚本：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\tools\Create-StartupShortcuts.ps1"
```

它创建 AstrBot、MaiBot、CLIProxyAPI 的当前用户启动快捷方式，不再创建 OpenQQ 项。LLBot 与 Q-PET 使用各自界面中的自启动设置。

`Start-Companions.ps1` 用于统一启动 LLBot Desktop、AstrBot、MaiBot，默认跳过已运行实例。`Get-CompanionStatus.ps1` 汇总端口和进程。

## 11. 故障定位

| 现象 | 先检查 |
| --- | --- |
| LLBot Auth Token 无效 | LLBot 官方授权，其他安装不能替代 |
| QQ 在线但 `6700` 未监听 | OneBot 11 插件和正向适配器是否启用 |
| Q-PET / MaiBot 端口拒绝 | LLBot 正向 `6700` 是否运行 |
| Q-PET / MaiBot 401/403 | 正向 OneBot Token 是否一致 |
| AstrBot 连不上 | `6199` 是否监听，LLBot 地址是否为 `ws://127.0.0.1:6199/ws` |
| AstrBot 指定群无回复 | 配置绑定、群白名单、模型默认选择 |
| MaiBot 群里无回复 | 全局默认规则、群 C 允许规则、三个模型任务 |
| 模型 401/403 | CLIProxyAPI 客户端 API Key |
| 模型 400 | 完整模型 ID、接口类型、请求参数 |
| 多程序同时回复 | 群号重叠、AstrBot 空白名单、管理员豁免、MaiBot 默认规则 |

四项目并行部署已完成的是会话分工。让 AstrBot 或 MaiBot 的结果统一显示在 Q-PET 桌宠上，仍需要后续新增路由器和状态映射代码；安装这些程序不会自动增加 Q-PET 的 Agent 选项。
