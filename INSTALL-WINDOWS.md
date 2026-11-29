# Q-PET Windows 完整安装（按本机现状核对）

这份指南以**当前本地文件**为准，补齐“点什么、复制哪一层、PowerShell 在哪里打开、配置怎么生成、CC Switch 字段怎么填”。代码基线包含 `665c8f4` 的 Windows 文档和辅助脚本。系统假设是 Windows 10/11 64 位；本机已有的运行环境和凭据不要重复安装或覆盖。仅文档或辅助脚本变更时无需重新构建；以后修改 `panel/`、`desktop/` 等运行代码，仍必须重新构建并部署到已安装目录。

## 0. 本机当前状态（2026-11-29 核对）

| 项目 | 本机实际值 | 结论 |
| --- | --- | --- |
| 仓库 | `C:\Users\Administrator\Documents\Codex\2026-11-28\pets-plugin-work-pets-openai-curated\work\Q-pet`，`main = 665c8f4` | 已更新 |
| .NET SDK | `10.0.100` | 满足 Q-PET 的 .NET 10 要求 |
| Node.js / npm | `v26.13.1` / `11.18.0` | 满足 |
| Python | `3.14.4`，`sqlite3` 可用 | 满足 CC Switch 导入 |
| CLIProxyAPI | `D:\AI\CLIProxyAPI\app\8.1.8\cli-proxy-api.exe`，PID 在 8317 监听 | **已经更新到 v8.1.8 并正在运行** |
| CC Switch | `C:\Users\Administrator\.cc-switch\cc-switch.db` 存在 | 已安装 |
| OpenQQ | `%USERPROFILE%\QPet-Deploy\OpenQQ\openqq.cmd` 已就位，`doctor` 全部启动前检查通过 | 可启动向导 |
| Q-PET 桌宠 | 已安装并可运行，`cn/hy4flash-free` 已实测 | 已可用 |

因此：**不要再下载/覆盖当前 CLIProxyAPI 与 CC Switch 配置**。OpenQQ v0.5.0 已下载、校验并放到统一目录，本机 `doctor` 全部启动前检查通过。接下来在 PowerShell 中启动 OpenQQ，通过浏览器向导配置正向 WebSocket `6700`，登录桌宠 QQ，再连接 Q-PET 并验证真实收发。QQ 登录、令牌复制和扫码需要你本人完成。

## 1. 两种窗口

- **资源管理器**：按 `Win + E` 打开。顶部显示路径的栏叫地址栏。
- **PowerShell**：按 `Win + R`，输入 `powershell`，回车。只复制代码框中的命令，不要复制 `PS C:\...>` 提示符。多行命令可以整块粘贴。

## 2. A 段：基础软件（本机已满足）

换电脑或重装时才需要下载：

1. .NET 10 SDK：https://dotnet.microsoft.com/download/dotnet/10.0
2. Node.js LTS Windows x64 Installer：https://nodejs.org/en/download
3. Python 3.11+ Windows 64 位安装包：https://www.python.org/downloads/

Python 安装时**先勾选 `Add python.exe to PATH`**，再点 `Install Now`。

装完关闭所有 PowerShell，重新打开一个，检查：

```powershell
dotnet --list-sdks
node --version
npm.cmd --version
python --version
python -c "import sqlite3; print('Python/SQLite OK')"
```

五项都要输出版本号或 `Python/SQLite OK`。其中 `npm.cmd` 用于避开 PowerShell 执行策略对 `npm.ps1` 的限制。复制源码后可运行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\tools\Check-WindowsSetup.ps1"`；它会创建部署目录并列出基础软件与部署路径，**不是完整部署验收**，也不会构建 Q-PET 或验证 QQ、模型、托盘。

## 3. B 段：下载并复制 Q-PET 源码

### 3.1 建立固定目录

```powershell
New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\QPet-Deploy\Q-PET" | Out-Null
New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\QPet-Deploy\OpenQQ" | Out-Null
New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\QPet-Deploy\CLIProxyAPI" | Out-Null
explorer.exe "$env:USERPROFILE\QPet-Deploy"
```

### 3.2 下载 ZIP 后复制哪一层

1. 打开 https://github.com/48ytw4q7zg-sudo/Q-PET ，确认已登录有权限的 GitHub 账号。
2. 点绿色 **Code** → **Download ZIP**。
3. 按 `Ctrl + J` 打开下载列表，点“在文件夹中显示”。
4. 右键 ZIP → **全部提取**。
5. 打开解压出的文件夹。如果只看到一层 `Q-PET-main`，双击进入。
6. 一直进到能同时看到 `README.md`、`SHA256SUMS.txt`、`tools`、`panel`、`desktop`、`model`、`pets` 的那一层。
7. 在这一层按 `Ctrl + A` → `Ctrl + C`。
8. 按 `Win + R`，输入 `%USERPROFILE%\QPet-Deploy\Q-PET`，回车。
9. 在空文件夹里按 `Ctrl + V`。

检查：

```powershell
Set-Location -LiteralPath "$env:USERPROFILE\QPet-Deploy\Q-PET"
Get-Location
Test-Path -LiteralPath ".\tools\Install-Standalone.ps1"
Test-Path -LiteralPath ".\SHA256SUMS.txt"
```

必须两个 `True`。若是 `False`，常见错误是把 `Q-PET-main` 又套了一层，把里面内容复制到上一层即可。

### 3.3 安装

本次 `665c8f4` 只包含文档和辅助脚本，无需为了这次变更重新安装 Q-PET。换电脑或以后修改 `panel/`、`desktop/` 运行代码时运行：

```powershell
Set-Location -LiteralPath "$env:USERPROFILE\QPet-Deploy\Q-PET"
Start-Transcript -Path "$env:USERPROFILE\QPet-Deploy\qpet-install.log" -Append
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\tools\Install-Standalone.ps1" -Agent proxy
$LASTEXITCODE
Stop-Transcript
```

`$LASTEXITCODE` 应为 `0`。`-Agent proxy` 让它在未安装 pi 的机器上先用本机代理/本地规则工作；已有 pi 时可换成 `-Agent pi`。

### 3.4 找到桌宠并说第一句话

- 安装后通常自动出现；否则开始菜单搜索 **Q-PET Desktop**。
- 也可点右下角托盘 `^`，找到 Q-PET 图标。
- 右击角色可见身体 → **设置 → 连接与记忆**：对话智能体选 **本机代理**，暂时关闭 **使用实时模型**、**启用 QQ 连接**、**启用主动发言**，保存。
- 右击角色 → **文字** → 输入 `你好` → 发送。收到本地角色回应即通过。

## 4. C 段：OpenQQ + 真实 QQ（本机尚未做）

### 4.1 准备 QQ

1. 打开 https://im.qq.com/ 安装 Windows 64 位 QQ。
2. 登录准备给桌宠使用的 QQ。
3. 启动 OpenQQ 前，**从托盘右键 QQ → 退出**。只关主窗口的 `×` 不够，QQ 可能仍在托盘。

准备两个 QQ 身份：由 OpenQQ 启动的“桌宠 QQ”，以及另一个“主人 QQ”用于私聊测试。Q-PET 会忽略网关账号自己发出的消息。

### 4.2 下载 OpenQQ

打开 https://github.com/feijx3/OpenQQ/releases/download/v0.5.0/openqq-v0.5.0-win-x64.zip ，按 `Ctrl + J` → 在文件夹中显示 → 右键 ZIP → 全部提取。

打开到直接包含 `openqq.cmd` 的那一层，全选复制，粘贴到：

```text
%USERPROFILE%\QPet-Deploy\OpenQQ
```

检查：

```powershell
Set-Location -LiteralPath "$env:USERPROFILE\QPet-Deploy\OpenQQ"
Test-Path -LiteralPath ".\openqq.cmd"
Test-Path -LiteralPath ".\native\bin\openqq-launch.exe"
Test-Path -LiteralPath ".\native\bin\openqq-bootstrap.dll"
.\openqq.cmd doctor
```

`doctor` 中应看到 `platform=win32`、`arch=x64`、`detected.qq.valid=true`、`detected.native.ready=true`、`detected.qqRunning=false`、`qq.supported=true`、`qq.missingExports=[]`。若 QQ 正在运行，回到 4.1 从托盘菜单退出。仓库脚本 `tools/Check-OpenQQReady.ps1` 会把这些条件整理成 PASS/FAIL 表格，便于逐项核对。若 `detected.native.ready=false`，检查是否下载成源码包以及两个原生文件是否存在。若 `detected.qq.valid=false`，找到含 `QQ.exe` 的安装根目录，运行 `.\openqq.cmd doctor --qq-root <目录>`，并在后面的向导中填同一目录。单独出现 `qq.targetMatch=false` 不能单独判定失败，继续看 `qq.supported` 和缺失导出检查。

本机 2026-11-29 实测：OpenQQ 发布包 `SHA256SUMS.txt` 给出 `openqq-v0.5.0-win-x64.zip` 的 SHA-256 为 `55626197e3f0f57438e8043a709b76b0c5725aee99720af769044bdb48a12d9d`，下载文件哈希一致。QQ 安装目录为 `C:\Program Files\Tencent\QQNT`，版本已更新为 `9.9.37-54395`。`doctor` 结果：`platform=win32`、`arch=x64`、`detected.qq.valid=true`、`targetMatch=true`、`detected.native.ready=true`、`detected.qqRunning=false`、`qq.supported=true`、`missingExports=[]`。也可运行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\tools\Check-OpenQQReady.ps1"` 做只读复验；输出 `OpenQQ preflight PASSED` 且退出码为 `0` 表示启动前检查通过。启动 OpenQQ 后，可运行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\tools\Get-OpenQQStatus.ps1"` 查看当前阶段：它会显示 WebUI 与 `6700` 是否监听、`config\openqq.json` 是否已保存，以及 QQ 进程是否存在，不读取令牌内容。2026-11-29 首次启动后实测状态为 `WebUiListening=True`、`SavedConfigExists=False`、`ForwardWsListening=False`，即仍在配置向导阶段，必须完成向导并点击最后的 **启动 OpenQQ**。注意：OpenQQ 正常启动 QQ 后，再次出现 QQ 进程属于正常现象，此时不要再强行退出 QQ。

### 4.3 向导必须点的选项

```powershell
.\openqq.cmd
```

终端会打印一个类似 `http://127.0.0.1:17860/setup#token=...` 的网址，复制**整条**到浏览器。

| 向导页 | 操作 |
| --- | --- |
| 开始之前 | 确认 QQ 已找到、原生引导器就绪、QQ 未运行 → **开始** |
| 客户端 | 核对 QQ 安装目录 → **校验路径** → **下一步** |
| 连接方式 | 选 **正向 WebSocket**；监听 **仅本机 127.0.0.1**；端口 **6700**；下一步 |
| 访问密钥 | 保留生成的 **OneBot Access Token**；WebUI 端口保持 `17860`；下一步 |
| 确认配置 | 正向 WS 监听本机、WS `6700`、WebUI `17860` → **保存配置** |
| 完成 | 先点 **启动 OpenQQ** 并登录桌宠 QQ；OneBot Access Token 可在管理页“管理 → 连接 → 鉴权”中再复制 |

配置网址中 `#token=` 后面的值只用于打开 OpenQQ 管理网页；稍后填入 Q-PET 的是 **OneBot Access Token**，两者不同。在 OpenQQ 管理页点击“复制令牌”，不要点旁边的重新生成按钮。OpenQQ v0.5.0 没有 `array` 选择框。之后在弹出的 QQ 窗口登录桌宠 QQ，等终端出现 **QQ 会话就绪**，把终端最小化保持运行。随后另开 PowerShell 运行 `Test-NetConnection 127.0.0.1 -Port 6700 -InformationLevel Quiet`；返回 `True` 才说明正向 WebSocket 已监听。

### 4.4 把令牌填进 Q-PET

打开 Q-PET → 角色右键 → 设置 → 连接与记忆：

- 网关地址：`ws://127.0.0.1:6700/`
- 访问令牌：粘贴向导中的 **OneBot Access Token**，点 **保存令牌**。注意不是管理网址 `#token=` 后面的字符。
- 主人 QQ：填用于私聊测试的 QQ 号。
- 群白名单：先留空。
- 勾选 **启用 QQ 连接**，保持 **使用实时模型** 关闭。
- 点 **保存设置** → **立即重连**。

先粘贴并保存 OneBot Access Token，令牌框保存后清空是正常行为。然后填写网关 `ws://127.0.0.1:6700/`、主人 QQ，群白名单留空，勾选 **启用 QQ 连接**，暂时关闭 **使用实时模型** 与 **启用主动发言**，点 **保存设置** → **立即重连**。期望状态：`OneBot v11 已连接`。短暂显示 `WebSocket 已握手，等待 OneBot v11 事件确认` 表示已握手，仍在等事件确认。然后用另一个主人 QQ 私聊“你好，能收到我的消息吗？”，收到本地回应即完成；不能用桌宠 QQ 给自己发消息验证。

## 5. D 段：CLIProxyAPI（本机已装 8.1.8，不要覆盖）

本机当前版本和运行位置：

```powershell
Get-Item -LiteralPath 'D:\AI\CLIProxyAPI\app\8.1.8\cli-proxy-api.exe' |
    Select-Object FullName, Length, LastWriteTime
Get-NetTCPConnection -LocalPort 8317 -State Listen -ErrorAction SilentlyContinue |
    Select-Object LocalAddress, LocalPort, OwningProcess
```

正在运行的是 `D:\AI\CLIProxyAPI\app\8.1.8\cli-proxy-api.exe`，启动日志显示 `CLIProxyAPI Version: 8.1.8`。`config.yaml` 中 `auth-dir` 指向 `D:\AI\CLIProxyAPI\auths`，个人信息在活跃目录中。**不要再复制新版覆盖该目录**。

换电脑或全新安装时才需要：

1. 下载 `CLIProxyAPI_8.1.8_windows_amd64.zip` 并解压到 `%USERPROFILE%\QPet-Deploy\CLIProxyAPI`，复制“直接包含 `cli-proxy-api.exe` 的那一层”，不要多套一层。
2. 生成首次配置：

```powershell
$qpetApiDir = Join-Path $env:USERPROFILE 'QPet-Deploy\CLIProxyAPI'
$qpetConfigPath = Join-Path $qpetApiDir 'config.yaml'
if (Test-Path -LiteralPath $qpetConfigPath) {
    Write-Host 'config.yaml 已存在，已保留原配置。'
} else {
    $qpetClientKey = [guid]::NewGuid().ToString('N')
    $qpetConfigText = @"
config-version: 8
server:
  host: "127.0.0.1"
  port: 8317
access:
  api-keys:
    - "$qpetClientKey"
oauth:
  auth-dir: "~/.cli-proxy-api"
management:
  allow-remote: false
  secret-key: ""
"@
    [System.IO.File]::WriteAllText($qpetConfigPath,$qpetConfigText,[System.Text.UTF8Encoding]::new($false))
    Write-Host 'config.yaml 已创建。'
}
notepad.exe $qpetConfigPath
```

3. 真实模型来源二选一：
   - Codex 账号授权：`.\cli-proxy-api.exe --config .\config.yaml --codex-login`
   - 已有模型 API 服务：由服务商提供地址、Key、协议、完整模型 ID 与上下文/输出上限。**仅凭模型名不能推断这些值。**
4. 启动代理：`.\cli-proxy-api.exe --config .\config.yaml`。窗口会一直运行，最小化即可，不要关闭。
5. 查模型列表（只读示例，不输出密钥）：

```powershell
$qpetSecureKey = Read-Host "请粘贴 CLIProxyAPI 本机接口密钥" -AsSecureString
$qpetProxyKey = [System.Net.NetworkCredential]::new("", $qpetSecureKey).Password
$qpetModelResult = Invoke-RestMethod -Uri "http://127.0.0.1:8317/v1/models" -Headers @{ Authorization = "Bearer $qpetProxyKey" }
$qpetModelResult.data | Select-Object -ExpandProperty id
```

## 6. E 段：CC Switch 字段（本机已装，导入即可）

Q-PET 只读 CC Switch 已保存配置，**不要求点“启用”**。本机 CC Switch 数据库在 `%USERPROFILE%\.cc-switch\cc-switch.db`。

换电脑或新增供应商时：

1. 安装 CC Switch 4.0.44：https://github.com/farion1231/cc-switch/releases/download/v4.0.44/CC-Switch-v4.0.44-Windows.msi 。若提示 WebView2，安装 https://developer.microsoft.com/en-us/microsoft-edge/webview2/ 的 Evergreen Standalone x64。
2. 打开 CC Switch → 左侧 **Pi**。若没有 Pi，点侧栏底部 **应用**，把 Pi 显示在侧栏。
3. 点右上角 **添加供应商** → **自定义配置**。
4. 必填项：

| 字段 | 值 |
| --- | --- |
| 供应商标识 | `qpet-local`（重复则编辑已有项） |
| 名称 | `Q-PET 本机模型` |
| 接口格式 | **OpenAI Chat Completions** |
| Base URL | `http://127.0.0.1:8317/v1` |
| API Key／凭据 | `config.yaml` 中 `access.api-keys` 的本机接口密钥 |

5. 模型配置：点 **获取模型列表**，选你有权调用的完整 ID（例如 `cn/hy4flash-free`），展开检查：模型 ID、显示名称、上下文窗口（正数）、最大输出（正数）。获取列表只保证 ID，不保证补齐后两项；按真实服务文档填写。保存后供应商列表应出现 **Q-PET 本机模型**。

已有模型配置不要重建。QQ 本地收发通过后，回到角色右键 → 设置 → 连接与记忆，确认原接口、完整模型 ID `cn/hy4flash-free` 和已成功的对话智能体路线仍在，重新勾选 **使用实时模型** → **保存设置** → **测试所选模型回答**。换电脑或新增供应商时：一键导入 CC Switch 配置 → 选 **Q-PET 本机模型** → **使用所选接口** → **获取模型列表** → 选完整模型 ID → 对话智能体首次验证可选 **本机代理**，本机 `pi` 已实测可用时可继续用 `pi` → 生成预算 `4096`（不超过模型上限）→ 勾选 **使用实时模型** → **保存设置** → **测试所选模型回答**。

成功标准是看到模型实际回答；若显示“已使用本地回应”，真实模型尚未通过。HTTP 400 时检查界面显示的协议、完整 ID、请求路径、生成预算。当前代码会输出这些诊断。

## 7. F/G 段：启动、托盘、活泼度

- Q-PET 自启动必须先勾选 **登录系统后自动启动 Q-PET**，再点 **应用自启设置**；普通“保存设置”不会替代这一步。若任务管理器禁用了启动项，在“启动应用”中重新启用。
- OpenQQ / CLIProxyAPI 自启动：先手动完成 QQ 收发和模型测试，再在复制了源码的目录运行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\tools\Create-StartupShortcuts.ps1"`。脚本会先找 `%USERPROFILE%\QPet-Deploy\OpenQQ\openqq.cmd`，优先使用本机现有的 `D:\AI\CLIProxyAPI\app\8.1.8\cli-proxy-api.exe`，并把 CLIProxyAPI 快捷方式起始位置设为 `D:\AI\CLIProxyAPI`；换电脑时可用 `-OpenQqCmd`、`-ProxyExe`、`-ProxyConfig` 覆盖路径。若启动文件夹或任务管理器已有可正常运行的 CLIProxyAPI 自启动项，保留原项即可。普通 QQ 若也自启，在任务管理器禁用普通 QQ 的启动项，让 OpenQQ 按顺序启动 QQ。
- 托盘：右击角色可见身体 → **最小化到托盘** → 点/双击托盘图标恢复。OpenQQ 与 CLIProxyAPI 只最小化窗口，它们的终端不会变成托盘程序。隐藏桌宠不等于停止 QQ 收发；要停止 QQ 回复，取消“启用 QQ 连接”并保存。
- 自动小动作：设置中勾选 **闲置时自发小动作**、**跟随指针**，取消 **减少动效**，保存。当前版本在 idle/working 下以约 6～12 秒随机等待触发小动作。
- 主动搭话：连接与记忆中设置空闲 1 分钟、冷却 2 分钟、时段覆盖当前时间，保存。桌面对话发“我准备明天整理电脑里的照片。”，到记忆证据看本人范围是否出现意图，再点 **预览主动搭话**，然后停止对话等待。日常可改为空闲 5 分钟、冷却 15 分钟、09:00～23:00。每条意图只使用一次，冷却不是固定每分钟播报。

## 8. 重启验收清单

重启 Windows 后逐项检查：

| 检查 | 期望 |
| --- | --- |
| Q-PET | 桌面出现角色或托盘有图标 |
| OpenQQ | 自动启动，QQ 登录或恢复登录 |
| CLIProxyAPI | `8317` 有监听，进程路径正确 |
| QQ 状态 | Q-PET 显示 `OneBot v11 已连接` |
| 私聊 | 主人 QQ 发消息能收到回应 |
| 模型 | 测试所选模型回答成功 |
| 托盘 | 桌宠隐藏后能恢复 |

QQ 要求再次扫码时必须扫码；启动快捷方式不能替代账号验证。端口检查可运行：

```powershell
Test-NetConnection 127.0.0.1 -Port 6700 -InformationLevel Quiet
Test-NetConnection 127.0.0.1 -Port 8317 -InformationLevel Quiet
```

两项都应返回 `True`。端口只说明服务监听，QQ 登录、令牌和模型生成仍以功能测试为准。若 `6700` 为 `False`，先查 OpenQQ 终端和正向 WebSocket 端口；若模型测试报 HTTP 401/403，重查代理本机密钥和接口绑定；若提示“检查 NapCat 登录状态”，这是 Q-PET 的旧文案，实际检查 OpenQQ 和 QQ 登录。

**HTTP 429 的处理。** 本机实测 OpenQQ 的 `session_ready`、`6700=True` 且 `status.json` 中 `clients=0` 时，Q-PET 仍显示 `WebSocket 握手失败（HTTP 429）`，同时页面提示 `尚未配置访问令牌`。OpenQQ 源码会按来源 IP 统计失败鉴权：60 秒内达到 20 次就返回 429；成功令牌会清除该计数。处理顺序是：先在 OpenQQ 管理页“管理 → 连接 → 鉴权”点击令牌右侧的**复制图标**（不要点循环箭头），粘贴到 Q-PET 的“访问令牌”并点**保存令牌**；确认页面不再显示“尚未配置访问令牌”后，等待约 60 秒让限流窗口过期，再点**立即重连**。不要反复点重连。若保存令牌后仍持续 429，按 Q-PET 提示停止重连，只重启 OpenQQ 运行实例以清空限流计数，然后使用同一份已保存配置，不要重新生成令牌。QQ 网关 401/403/429 检查 OneBot Access Token；模型测试 401/403 检查代理密钥，两类凭据互不相干。