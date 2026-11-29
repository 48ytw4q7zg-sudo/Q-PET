# Windows 一体化安装：Q-PET + LLBot + AstrBot + MaiBot
## 协作模式与统一目录

本分支的 `Install-QPetSuite.cmd` 显式传入 `-Root "%~dp0.runtime\suite"`、`-QPetHome "%~dp0.runtime\qpet"` 和 `-SourceMode Vendor`。日常运行入口为 `Start-QPetSuite.cmd`，它设置相同的 `Q_PET_HOME`，把 Q-PET 本体、组件实例和主要数据集中到仓库内的 `.runtime`。Windows 登录启动由「统一组件」页管理 `Q-PET Suite.lnk`；单独 Q-PET 启动项在该模式下会被 retirement 逻辑清理，避免两个入口同时控制自启动。

协作模式在 `deploy/suite.example.json` 的 `cooperation` 段配置，包含机器人 QQ、主人 QQ、协作群、桥接令牌和 AstrBot OpenAPI 凭据。实际启用前必须先在 AstrBot 设置中生成 OpenAPI Key 和专用配置，并在 MaiBot 安装 `integrations/maibot-qpet-bridge`、在 AstrBot 安装 `integrations/astrbot_plugin_qpet`。协作模式下禁用 AstrBot 的 `6199` 反向直连和 MaiBot OneBot 适配器的QQ 直连，QQ 最终发送只由 Q-PET 执行。文本与工具调用链路可以用 `tools/Test-QPetCooperation.ps1` 做本机接口验收；真实 QQ 登录与收发仍需在本人账号下完成。

本指南从一台尚未准备开发环境的 **Windows x64** 电脑开始。软件准备、上游插件安装和基础配置由本仓库统一处理。你只需下载这一个仓库；首次还要完成自己的 QQ 客户端安装、LLBot 认证、QQ 登录和模型服务配置。本文不把历史电脑上的进程号、目录或登录状态当作新电脑已经具备的条件。

**主要入口：首次运行 `Install-QPetSuite.cmd`，日常运行 `Start-QPetSuite.cmd`，设置进入 Q-PET 的「统一组件」页。**

## 0. 先看这套安装会做什么

| 项目 | 安装器的工作 | 使用者需要完成 |
| --- | --- | --- |
| Q-PET | 构建本机 .NET 服务、安装 Electron 桌宠和统一组件页 | 选择角色、互动、主动发言与显示偏好 |
| LLBot 9.0.6 | 下载并校验官方 Windows Desktop 包；安装 NTQQ 1.0.5 与 OneBot11 1.0.4；生成 `qpet-suite` 实例 | 提供有效的 LLBot Auth Token、定位 QQ.exe、登录自己的 QQ |
| AstrBot 4.29.4 | 创建 Python 3.12 工具环境与独立实例；生成 OneBot 反向连接及基础模型配置 | 完成原生管理页的首次提示；按需选择插件 |
| MaiBot 1.4.8 | 创建 Python 3.13 工具环境与独立实例；安装官方 OneBot 插件 1.3.3；生成基础配置 | 完成原生管理页的首次提示；调整人格与群聊参与 |
| 运行环境 | 安装本机隔离的 uv / Python，复用兼容的 Node / .NET 或下载所需版本 | 无需预先安装 Git、Docker、Visual Studio、Python、npm |
| 模型 | 把你填写的本机兼容接口、完整模型 ID 与 Key 同步到三个回复引擎 | 准备可用的本机模型 / 代理服务及自己的账号或模型文件 |

主要发行包由 [components.lock.json](deploy/components.lock.json) 固定版本和 SHA-256。程序放在 `%LOCALAPPDATA%\Q-PET\suite`，不会把你的 QQ 登录态、API Key、聊天数据库或运行日志提交到源码仓库。LLBot Desktop、腾讯 QQ 和 Live2D Core 的许可范围见 [上游说明](third_party/UPSTREAMS.md) 与 [素材署名](CREDITS.md)。

**“安装完成”只代表程序已准备好。** “进程运行”“端口监听”“QQ 已登录”“模型成功生成”“目标群实际收发”是不同检查，后文逐项验收。

## 1. 安装前准备

### 1.1 确认电脑架构

1. 右击 Windows 开始按钮，打开 **系统**。
2. 在 **设备规格 → 系统类型** 查看是否为 **基于 x64 的处理器**。
3. 本安装入口只面向 Windows x64。ARM64、Linux、macOS 需要各自上游适配，不能直接套用本指南。
4. 使用自己的普通 Windows 用户打开安装程序即可；本仓库的运行环境和启动项按当前用户管理。

首次需要从 GitHub、npm、PyPI 和官方运行时下载站联网取包。解压源码与各环境会占用磁盘空间；仓库还含高清角色素材，请选择有足够可用空间的本地磁盘。

### 1.2 准备 QQ 客户端与两个账号身份

1. 打开 [腾讯 QQ 官方下载页](https://im.qq.com/)，下载并安装 Windows QQ。
2. 记下 `QQ.exe` 所在位置。常见位置为 `C:\Program Files\Tencent\QQNT\QQ.exe`；实际以你的安装为准，不要直接照抄不存在的路径。
3. 如果找不到，打开开始菜单搜索 QQ，右击快捷方式 → **打开文件所在的位置** → 查看快捷方式属性中的 **目标**。
4. 准备作为机器人的 **机器人 QQ**，以及向机器人发送验证消息的 **主人 QQ**。两者不同；机器人发给自己的消息不会用于私聊验收。
5. 如旧 OpenQQ 或普通 QQ 正在运行，先完成下方迁移或从托盘正常退出，避免两种 QQ 宿主同时争用同一个登录实例。旧 OpenQQ 的兼容性检查结果不能替代 LLBot 的兼容性要求。

### 1.3 确认 LLBot Auth Token 可用

本版本 NTQQ 插件的原生和直连模式都会检查 **LLBot Auth Token**。安装器会安装插件，但不生成、代领或跳过这项认证。

在 [LLBot 官方仓库](https://github.com/LuckyLilliaDev/LuckyLilliaBot) 及其官方渠道查看当前认证方式。若上游暂时不开放新账号或你尚无有效 Token，先将 **启用 QQ 接入** 保持关闭。程序可以装好，QQ 链路需要等该条件满足后继续，不能仅凭本仓库的安装成功提示判定 QQ 已接通。[认证来源与实现说明](third_party/UPSTREAMS.md)

### 1.4 模型服务：已有就复用，没有就先关闭实时模型

统一组件页使用 **本机 OpenAI 兼容接口**，例如 `http://127.0.0.1:8317/v1`。目前统一入口只接受 `127.0.0.1`、`localhost` 或 `::1` 回环地址，保持 Q-PET 现有接口边界。

- **已有 CLIProxyAPI 的电脑：** 继续使用原来的实例、配置和账号。你此前报告的 `8317` 端口可作为检查起点，但先按第 6 节在自己电脑上验证；安装器不会升级或覆盖 CLIProxyAPI。
- **从未安装任何模型服务：** 先保持实时模型关闭，完成程序安装和 QQ 通道测试。需要使用 CLIProxyAPI 时，从 [官方项目](https://github.com/router-for-me/CLIProxyAPI) / [官方发行页](https://github.com/router-for-me/CLIProxyAPI/releases/latest) 按当前文档部署，完成自己的供应商授权，再填写它提供的本机接口与客户端 API Key。其他本机 OpenAI 兼容服务也可以使用。
- **已有 CC Switch、pi 或 Codex：** 保留原有配置。Q-PET 的「连接与记忆」仍支持这些入口，它们不会被本安装器卸载或重建。

LLBot 负责 QQ 通信，不负责提供大模型。AstrBot 和 MaiBot 也需要能真实生成文字的模型接口。安装四个项目不会自动产生供应商账号、API 额度或本地大模型权重。

## 2. 下载这一个仓库

1. 打开 [Q-PET 仓库](https://github.com/48ytw4q7zg-sudo/Q-PET)。
2. 点击绿色 **Code** → **Download ZIP**。如果正在审核尚未合并的 PR，要在该 PR 的分支下载，主分支中尚未出现的文件不能用于这次测试。
3. 等下载完成，右击 ZIP → **全部提取**。
4. 建议将解压后的目录放到固定位置，例如 `D:\Q-PET-Source`。不要在 ZIP 预览窗口里双击安装脚本。
5. 进入源码最内层，确认同一层有：

| 应存在的文件 / 目录 | 用途 |
| --- | --- |
| `README.md` | 项目首页 |
| `Install-QPetSuite.cmd` | 一体化安装 |
| `Start-QPetSuite.cmd` | 日常启动 |
| `deploy\components.lock.json` | 固定上游版本与散列 |
| `tools\Install-QPetSuite.ps1` | 安装主脚本 |
| `panel\`、`desktop\` | 桌宠本机服务与界面源码 |

如果这一层只有另一个 `Q-PET-main` 文件夹，再进入那一层。已经用 Git 的用户也可正常克隆或拉取，但没有 Git 不影响 ZIP 安装。

## 3. 运行安装器

### 3.1 最简单的安装

1. 双击根目录 **`Install-QPetSuite.cmd`**。
2. 保持安装窗口打开。首次会准备运行环境、下载六个上游组件、校验 SHA-256、安装依赖、初始化实例，再构建 Q-PET。
3. 出现上游首次使用提示时，阅读原程序的提示再操作。安装器不会替你接受 QQ 登录或领取 LLBot 认证。
4. 安装结束后会启动受管组件并打开桌宠。初始配置将 **QQ 接入与实时模型关闭**；这时尚未给任何群配置回复引擎。
5. 找到桌面上的小鲸鱼。左击头部或右击角色打开菜单，进入设置，再切到 **统一组件**。

首次创建 Python 环境和 npm 依赖可能较慢。若出现下载失败或 SHA-256 不一致，保留错误提示，不要手改锁文件把失败值改成当前文件散列；应确认下载来源和网络后重试。

### 3.2 从 PowerShell 运行、指定目录或只看计划

在源码文件夹的资源管理器地址栏输入 `powershell`，回车。以下命令都在该窗口执行：

```powershell
# 只显示计划，不下载、不创建目录。
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Install-QPetSuite.ps1 -Plan

# 正式安装到默认位置。
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Install-QPetSuite.ps1
```

要换安装目录，使用：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Install-QPetSuite.ps1 -Root "D:\Q-PET-Suite"
```

只安装、暂不启动整套组件时，加 `-NoStart`。`-SkipQPet` 用于已有桌宠时修复组件环境，不适合第一次从零安装。

默认运行目录为 `%LOCALAPPDATA%\Q-PET\suite`。自定义目录会记录到当前用户配置与 `Q_PET_SUITE_ROOT`，日常不需要反复填写。运行脚本的临时执行策略参数只影响这次 PowerShell，不要求修改系统全局策略。

## 4. 在「统一组件」填写一次基础配置

### 4.1 认识页面

页面显示 LLBot、AstrBot、MaiBot 的安装情况、受管进程、端口和管理页入口。可以分别 **启动**、**停止**、打开 **管理页**，也可以 **启动全部组件** / **停止全部组件**。

此处的端口检测用于排障；端口正常不表示账号在线、认证成功或模型已经回答。首次管理页需要密码、条款确认或认证时，以对应组件的窗口和日志提示为准。不要把各项目的不同密码都填成同一个 Token。

### 4.2 填「QQ 账号与分工」

第一轮可以先不勾选 **启用 QQ 接入**，填好其他字段后保存，完成下一节的 LLBot 登录，再开启。

| 字段 | 怎样填写 |
| --- | --- |
| 机器人 QQ | LLBot 将登录的机器人账号，纯数字 |
| 主人 QQ | 用于向机器人发私聊的另一个账号，不能等于机器人 QQ |
| Q-PET 互动群 | 只由 Q-PET 处理的群；没有则留空 |
| AstrBot 工具群 | 只由 AstrBot 处理的群；没有则留空 |
| MaiBot 闲聊群 | 只由 MaiBot 处理的群；没有则留空 |
| QQ 客户端路径 | 实际 `QQ.exe` 完整路径；填写前确认文件存在 |

每个群只填进一个列表。群号写数字，多个按界面提示分隔；不要填群名称、邀请链接或示例群号。统一配置会拒绝重复分配，主人私聊由 Q-PET 负责，AstrBot / MaiBot 的私聊默认关闭。尚未分配的群保持不参与。

例如你有三个自己的测试群，可以将 A 交给 Q-PET、B 交给 AstrBot、C 交给 MaiBot。先只加测试群，逐个通过第 7 节验收，再添加实际希望使用的群。

### 4.3 填「共用模型接口」

如果模型服务暂时未准备好，保持 **启用实时模型** 关闭，先做 QQ 通道与 Q-PET 离线回应测试。服务已就绪时填写：

| 字段 | 示例 / 规则 |
| --- | --- |
| 模型接口地址 | `http://127.0.0.1:8317/v1`，以代理实际基础地址为准 |
| 完整模型 ID | 按服务实际返回值，例如 `cn/hy4flash-free`；保留 `cn/`、斜杠和大小写 |
| 模型 API Key | 这个本机代理的客户端访问 Key，不是 LLBot Token 或网页登录密码 |
| 生成预算（token） | 可从 4096 开始，按模型支持的上限调整；含推理与最终输出 |

基础地址通常填写到 `/v1`，不要再拼 `/chat/completions`。列表能获取某个模型，只说明服务提供了目录，仍需实际生成测试。已有 `cn/hy4flash-free` 等配置时，不要去掉前缀后另建一个看起来相同的模型。

统一配置负责基础文字模型。图片理解、语音、额外检索、插件工具等功能，仍取决于所选模型和各项目支持情况，需要时在原生管理页进一步配置。

### 4.4 保存配置

点击 **保存配置并重启组件**。后台会：

1. 检查模型地址、QQ 号、群分工与端口是否合法。
2. 停止本安装器受管的 LLBot / AstrBot / MaiBot 进程。
3. 更新这三个实例的对应配置，同时保留不归统一字段管理的其他设置。
4. 把 Q-PET 的模型、QQ 范围和 OneBot Token 同步到本机设置。
5. 再启动受管组件。

保存会短暂中断 QQ 通道；先等完成再测试。密钥不会在状态 JSON 中回显，页面中空的密钥输入不等于已存密钥丢失。各组件运行目录可能含供应商 Key、QQ 登录数据或聊天记录，不能作为源码上传。

## 5. 完成 LLBot 认证与 QQ 登录

1. 在统一组件页确认 LLBot 已启动；如果未启动，点击其卡片的 **启动**。
2. 打开 LLBot 的窗口或 **管理页**，默认地址为 `http://127.0.0.1:3080/`。如修改过端口，用卡片显示的地址。
3. 选择安装器生成的 **`qpet-suite`** 实例。NTQQ 和 OneBot11 插件已经安装，不需要从旧 OpenQQ 复制插件，也不要再建一套占用 `6700` 的连接。
4. 在 LLBot / NTQQ 的认证界面按上游提示填入 **LLBot Auth Token**。这项认证只在 LLBot 原界面处理，Q-PET 不收集这项 Token。
5. 确认插件指向你的 QQ 客户端。如果 LLBot 报 QQ 路径或版本不兼容，按其提示修复；不要用 OpenQQ 的旧 `doctor` 输出当作 LLBot 已兼容的依据。
6. 按 LLBot 提示完成机器人 QQ 登录、扫码或账号验证。二维码和验证码只在自己的电脑上使用。
7. 确认 LLBot 显示机器人账号在线。
8. 回到统一组件页，勾选 **启用 QQ 接入**，确认机器人 QQ、主人 QQ 和群分工，点 **保存配置并重启组件**。
9. 如果组件重启后要求重新确认登录，在 LLBot 窗口按提示完成。随后检查 Q-PET「连接与记忆」里的 OneBot 状态。

这一套配置同时使用：

| 通道 | 谁发起连接 | 地址 |
| --- | --- | --- |
| Q-PET 正向 WS | Q-PET → LLBot | `ws://127.0.0.1:6700/` |
| MaiBot 正向 WS | MaiBot OneBot 插件 → LLBot | `ws://127.0.0.1:6700/` |
| AstrBot 反向 WS | LLBot → AstrBot | `ws://127.0.0.1:6199/ws` |

Q-PET 自身仍只使用正向 WS，反向连接供 AstrBot 使用。统一配置已生成这些连接，无需套用旧 OpenQQ 六页向导。

**浏览器只打开 `http://...` 管理页。** 把 `ws://127.0.0.1:6700/` 输入浏览器地址栏导致 `ERR_UNKNOWN_URL_SCHEME`，不能用来判断服务失败。Q-PET 需要同一连接同时收事件与发 API，所以不要把它的路径改成 `/api` 或 `/event`。

### 凭据对应表

| 凭据 | 用在哪里 | 不要混用成 |
| --- | --- | --- |
| LLBot Auth Token | LLBot NTQQ 认证 | OneBot 访问令牌 |
| OneBot Token | LLBot 与三个客户端之间；由统一配置生成并同步 | LLBot 认证、WebUI 密码 |
| 管理页密码 / 登录 Token | 各项目自己的管理页 | 模型 API Key |
| 模型 API Key | 本机模型代理的客户端访问 | QQ Token、供应商 WebUI 密码 |

## 6. 确认模型服务实际可用

如果复用 CLIProxyAPI 的默认 `8317` 端口，可在 PowerShell 执行：

```powershell
Test-NetConnection 127.0.0.1 -Port 8317 -InformationLevel Quiet
```

- `True`：该端口有服务监听，继续进行真实生成测试。
- `False`：先启动你自己的模型服务，核对它实际监听的端口。重新安装桌宠不能让未运行的代理自动出现。

回到 Q-PET 的 **连接与记忆**，确认实际模型 ID 与统一配置一致，点 **测试所选模型回答**。测试使用固定问题和空记忆，不发送 QQ 消息。成功后，在 AstrBot 与 MaiBot 的原生界面分别做一次文字测试，确保它们确实使用同一可用服务。

| 结果 | 下一步 |
| --- | --- |
| HTTP 401 / 403 | 检查本机代理客户端 Key，确认供应商授权是否有效 |
| HTTP 400 / 404 | 核对完整模型 ID、`/v1` 基础地址与 Chat Completions 兼容性 |
| 只有模型列表，没有回答 | 检查生成接口是否支持这个模型、额度和上游日志 |
| 提示预算耗尽 | 在模型允许范围内提高生成预算，再保存重试 |
| 端口无法连接 | 启动本机代理，检查实际端口与监听地址 |

本安装器不会停止、升级或重新配置你原来运行的 CLIProxyAPI。QQ 认证失败与模型 API 认证失败是两条不同链路，应分开检查。

## 7. 分别验收三套回复引擎

不要只以界面显示“正在运行”结束部署。按以下顺序发送你自己授权的测试消息：

1. **Q-PET 私聊。** 用主人 QQ 向机器人发一句「你好」。Q-PET 应收到并回复。实时模型尚未启用时，可先确认本地角色回应。
2. **Q-PET 群。** 在只分给 Q-PET 的群里 `@机器人`。确认是 Q-PET 这一路处理，其他两套日志没有回复同一条。
3. **AstrBot 群。** 在只分给 AstrBot 的群里按其设置 `@机器人` 发一个普通问题。先测试文字，再逐个启用所需插件。
4. **MaiBot 群。** 在只分给 MaiBot 的群中点名或 `@机器人`。先确认消息进入插件并得到一次模型回答，再调自然参与程度。
5. **未分配范围。** 在未加入三个列表的测试群中发送消息，应没有这套统一配置的自动回复。
6. **重启。** 在统一页停止全部组件，再启动全部组件；检查 QQ 登录恢复情况，再重复一次私聊和一个群测试。

三套引擎共享一个 QQ 身份，但它们的记忆、角色配置和回复策略分别保存。群互斥避免同一账号在同一个群里由多个引擎重复回答；本版没有把 AstrBot / MaiBot 的全部记忆搬进 Q-PET，也没有承诺自动同步各项目的所有插件和人格参数。

### 想让角色更活泼

- **桌面动画与 Q-PET 互动：** 在桌宠设置中调整动作与显示偏好；在「连接与记忆」开启主动发言，先选择桌面，设置合理的空闲、允许时段和冷却。主动发言需要真实的近期话题，不保证固定每隔几分钟机械发一句。
- **Q-PET 群：** 参与度可选活跃；主动开口的群必须同时在 Q-PET 自己的群范围中。每群仍受时段、空闲和冷却约束。
- **AstrBot：** 在其管理页选择所需工具、人格与插件；插件若另有账号或模型要求，按各自说明配置。
- **MaiBot：** 在其管理页调整人格和群聊策略。先只对自己的测试群调整频率，再看消息密度与模型调用量决定是否继续提高。

这里的三套主动行为互相独立。停止某个组件或清空它负责的群不会自动关闭另外两个引擎的行为。

## 8. 日常启动、停止、托盘与开机启动

### 日常使用

双击源码根目录的 **`Start-QPetSuite.cmd`**，会启动受管的 LLBot、AstrBot、MaiBot，再打开桌宠。已经安装后的控制脚本也保存在运行目录的 `control` 中。

只停止某一个组件或查看状态，在源码根目录 PowerShell 中运行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Get-QPetSuiteStatus.ps1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Stop-QPetSuite.ps1 -Component maibot
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Start-QPetSuite.ps1 -Component maibot
```

`-Component` 可选 `llbot`、`astrbot`、`maibot` 或 `All`。停止全部只停止这套工具已登记的三个组件进程树，Q-PET 面板保留，方便重新启动；不会按名字结束所有 `node.exe` 或所有 Python。检测到被其他程序占用的端口或无法确认归属的进程时，先解决冲突再继续。

### 托盘

Q-PET 角色菜单 **最小化到托盘** 会隐藏桌宠，点 / 双击托盘图标可恢复。它不等于停止 QQ 回复。要停整套 QQ 组件，用统一页的停止按钮；要只禁用 QQ 接入，关闭该开关后保存。LLBot、AstrBot、MaiBot 自己的窗口和托盘行为由上游决定。

### 登录 Windows 后启动整套

先确认第 7 节验收通过，再点击统一组件页的 **启用整套登录启动**。也可执行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Set-QPetSuiteStartup.ps1
```

取消：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Set-QPetSuiteStartup.ps1 -Disable
```

这会管理当前用户的 `Q-PET Suite.lnk`，并处理本项目已知的旧桌宠单独启动入口，避免重复启动。已安装整套组件时，角色菜单及「连接与记忆」中原来的桌宠单独自启开关会禁用并提示改用 **统一组件**；这属于统一管理行为，不是启动功能损坏。整套入口不会替你创建 CLIProxyAPI 自启，也不删除其他软件的启动项。模型代理需要登录启动时，使用你原来的代理启动方式。

旧的 `Create-StartupShortcuts.ps1` 现在转调整套启动设置，旧的 `Check-WindowsSetup.ps1` 现在转调只读状态检查；它们不再创建 OpenQQ 目录或快捷方式。

### 已按旧手动指南安装过 LLBot / AstrBot / MaiBot

旧版 `Start-Companions.ps1`、`Get-CompanionStatus.ps1` 与 `deploy/ports.example.json` 仍保留给此前放在 `deploy/local` 的手动部署。它们不会读取新套件的安装记录，也不会被新入口调用。新套件请使用 `Start-QPetSuite.cmd` 和 `Get-QPetSuiteStatus.ps1`。

迁移时，先在各旧程序自己的窗口正常退出，再运行新的统一安装入口。新套件使用独立目录，不自动搬移旧账号凭据或聊天历史；在统一页填写新配置，并在 LLBot 完成登录。若过去创建过 `AstrBot.lnk`、`MaiBot.lnk` 或其他独立登录启动项，先在 Windows 启动文件夹中停用明确属于旧部署的项，再启用 `Q-PET Suite`，避免新旧程序争用端口。旧的 CLIProxyAPI 启动项可继续用于原模型服务。

## 9. 更新、日志与故障定位

### 更新这套项目

1. 下载审核后的新源码，或正常拉取合并后的提交。
2. 在统一页停止全部组件。
3. 运行新源码中的 `Install-QPetSuite.cmd`；遇到已有目录被手工改动或未验证时，先查看错误信息，不要直接删除整个运行目录。
4. 重新启动并做一次私聊、群聊与模型测试。上游锁文件变化应随代码一起审核，不要自行把版本号改成 `latest` 绕过散列校验。

### 查看状态

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Get-QPetSuiteStatus.ps1 -Json
Test-NetConnection 127.0.0.1 -Port 6700 -InformationLevel Quiet
Test-NetConnection 127.0.0.1 -Port 6199 -InformationLevel Quiet
```

管理页默认地址：LLBot `http://127.0.0.1:3080/`，AstrBot `http://127.0.0.1:6185/`，MaiBot `http://127.0.0.1:8001/`。修改端口后以统一页为准；不要向局域网或公网开放这些本机管理入口来解决本机配置问题。

| 现象 | 检查顺序 |
| --- | --- |
| 安装窗口报下载 / 散列失败 | 网络、官方发行地址、下载是否完整；不跳过校验 |
| 组件未安装 | 确认运行的是完整仓库的安装入口，查看上一次安装错误 |
| 管理页端口被占用 | 状态页确认占用；先退出旧服务，或在统一配置修改为不冲突的端口 |
| LLBot 运行但 QQ 离线 | Auth Token、QQ 客户端路径与兼容版本、扫码 / 登录状态 |
| `6700` 未监听 | QQ 接入是否启用、LLBot 实例 / OneBot 插件是否正常、是否仍有旧 OpenQQ |
| Q-PET 401 / 403 | OneBot Token 是否与 LLBot 一致；重新保存统一配置同步，不填 LLBot Auth |
| Q-PET 已连但没消息 | QQ 在线状态、主人与机器人是否不同、群是否分给 Q-PET |
| AstrBot 没事件 | `6199/ws` 监听与 LLBot 反向连接、AstrBot 群分工 |
| MaiBot 没事件 | 官方 OneBot 插件是否启用、正向连接、MaiBot 群分工与插件日志 |
| 三套同时回复同一群 | 检查是否在原生页面另开了重复范围 / 其他插件；重新按互斥分工保存 |
| 模型报 HTTP 400 | 完整模型 ID、API 协议与预算；不能仅靠换一个显示名解决 |
| 登录后没启动 | Windows 启动应用是否禁用 `Q-PET Suite`、自定义运行目录是否还存在 |

运行目录的 `logs` 保存启动包装器日志，各上游还会在自己的实例目录写日志。分享诊断时先查看内容，删去 Key、Token、账号、二维码、聊天正文等个人信息；不要打包整个 `suite` 目录上传仓库。`state/configuration.json` 是用于状态展示的脱敏摘要，`config/suite.json` 是本机私有配置，二者用途不同。

## 迁移：从 OpenQQ 切换（无备份）

这一节是独立的、主动选择执行的删除操作。**新安装器不会自动删除旧 OpenQQ。** 专用脚本永久删除明确选中的 OpenQQ 安装目录及其中的配置、日志、Bot 记忆和令牌文件，不创建备份。QQ 客户端、QQ 自身聊天数据库、Q-PET 记忆、CLIProxyAPI / CC Switch 凭据不属于这一步的删除范围。

### A. 正常退出旧程序

1. 找到旧 OpenQQ 终端窗口，按 `Ctrl + C` 停止，按窗口提示完成退出。
2. 展开右下角托盘，右击 QQ → **退出**。只关主窗口 `×` 可能还在后台运行。
3. 暂时不要启动 LLBot，等旧目录清理后再按第 3～5 节继续。
4. 进入新 Q-PET 源码根目录，打开 PowerShell。

### B. 只检查即将处理的范围

旧指南默认安装在 `%USERPROFILE%\QPet-Deploy\OpenQQ`。运行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Remove-OpenQQ.ps1 -CheckOnly
```

自定义过旧位置时，明确传入那一个 OpenQQ 文件夹：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Remove-OpenQQ.ps1 -OpenQqDir "D:\OldApps\OpenQQ" -CheckOnly
```

检查会显示选中的目录、指向它的当前用户 `OpenQQ.lnk`、已有 OpenQQ 环境变量名称，以及 QQ / 相关 Node 进程是否仍在运行。不会打印令牌内容、结束进程或删除文件。若仍有 QQ / OpenQQ 进程，先正常退出再检查；不要把其他项目的全部 Node 进程强行结束。

脚本要求旧目录中有 `openqq.cmd` 与 `src\main.mjs`，拒绝磁盘根目录、用户目录、Q-PET 目录和穿过符号链接 / 目录联接的删除路径。自定义数据位置会单独列出，脚本不会据环境变量就递归删除那些外部目录。

### C. 删除选中的旧安装，不备份

确认上一步路径准确且无运行阻塞后，执行去掉 `-CheckOnly` 的命令：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Remove-OpenQQ.ps1
```

使用自定义位置时，同样保留 `-OpenQqDir` 参数。想先预览逐项删除动作，可使用 `-WhatIf`。

脚本只会删除指向该目录 `openqq.cmd` 的 `OpenQQ.lnk`。指向别处的同名快捷方式会保留并提示；机器级启动项、任务计划、服务或其他独立副本不会凭名称猜测删除。

### D. 清理外部配置与旧令牌

1. 若检查列出 `OPENQQ_DATA_DIR` 或 `OPENQQ_CONFIG` 的外部位置，先打开那个**具体位置**，确认是 OpenQQ 的数据 / 配置，再用资源管理器删除相应文件夹或文件。它们不一定在旧安装目录内。
2. 脚本会移除当前用户和当前进程中的已知 `OPENQQ_*` 变量。机器级变量仅报告；若以前确实创建过，在 Windows **编辑系统环境变量 → 环境变量** 中逐项移除对应 OpenQQ 变量。不要删除 `PATH`、`USERPROFILE` 或其他软件的变量。
3. 进入 Q-PET **连接与记忆**，点 **清除已存令牌**，关闭旧 QQ 连接并保存。之后在统一页保存 LLBot 配置，新的 OneBot Token 会同步。
4. 如果你曾单独设置 `Q_PET_ONEBOT_TOKEN`，且确认它就是旧 OpenQQ 的令牌，在环境变量界面删除这一项并重新打开 Q-PET。清理脚本不会自动删除它，以免误伤新网关正在使用的凭据。
5. 在浏览器设置中删除你实际使用的旧 OpenQQ 管理地址的站点数据；如保存过密码、带 `#token=` 的书签、下载的旧压缩包或额外复制的 OpenQQ 目录，按具体条目手工移除。不会为了 OpenQQ 清空整个浏览器或 QQ 聊天数据。
6. 重新打开 PowerShell / Q-PET，避免继承仍在旧进程中的环境变量。然后按第 3～7 节继续 LLBot 安装与验证。

这一步只处理已明确识别的旧组件；“脚本执行成功”不代表已经搜索并删除电脑上所有历史副本、浏览器记录或外部数据。源代码仓库也不应保存这些个人运行文件。

## 开发与验收范围

仓库提供安装计划、配置生成、端口与进程状态工具和自动化检查。它们可以验证固定包来源、配置结构与隔离边界。**Windows 真机安装、LLBot 认证与 QQ 登录、真实群收发、外部模型回答和整机重新登录后的启动行为，仍要按本指南在实际电脑上完成。** 旧文档中的 OpenQQ `doctor` 记录及历史 PID 不再作为当前整套部署验收结论。
