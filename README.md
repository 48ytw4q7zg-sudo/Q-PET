# Q-PET · 桌宠、QQ 与 Agent 协作合集

**一个仓库、一份源码、一个安装入口。** Q-PET 包含 LLBot、AstrBot、MaiBot 及配套适配器的固定源码，构建后由 Q-PET 统一配置、启动和调用。默认把主要程序、独立运行环境和数据放在项目里的 `.runtime/`；换电脑时下载这个仓库并执行同一个安装器即可。

[下载完整源码 ZIP](https://github.com/48ytw4q7zg-sudo/Q-PET/archive/refs/heads/main.zip) · [逐步安装指南](INSTALL-WINDOWS.md) · [制作新版发行包](RELEASE-PACKAGE.md) · [安装后能做什么](CAPABILITIES.md) · [实际协作协议与验收](COOPERATION.md) · [每周上游维护与本机更新](UPSTREAM-UPDATES.md) · [上游致谢](CREDITS.md) · [来源、版本与许可证](third_party/UPSTREAMS.md)

## 第一次使用

1. 在 **Windows x64** 上把整个仓库解压到短路径，例如 `D:\Q-PET`。不要直接在压缩包预览里运行脚本。
2. 双击 **`Install-QPetSuite.cmd`**。安装器自动准备私有 .NET 10、Node 24、uv、Python 3.12/3.13、Yarn、pnpm、Bun、Git、FFmpeg/ffprobe，构建仓库内源码和前端，再安装桌宠。首次安装需要联网下载工具、依赖和已校验的 NTQQ 原生资源；下载 ZIP 使用者也无需另外安装 Git 才能加载插件。
3. 进入桌宠设置的 **统一组件**，先勾选 **启用实时模型**。填写 OpenAI 兼容 API 根地址和 API Key，点击 **获取模型列表**，选完整模型 ID，再点 **测试所选模型**。测试不会自动开启实时模型。可用本机代理，也可直接用远端 HTTPS 服务；不必额外安装 CLIProxyAPI 或 CC Switch。
4. 在 **运行方式** 中选择 **统一协作（推荐）**，选择 **MaiBot / AstrBot / Q-PET** 对话引擎。MaiBot 可以把工具任务交给 AstrBot；AstrBot 可调用 Q-PET 的角色状态、当前会话上下文和动作。点击 **保存设置并启动**，由统一控制器应用配置并重新启动组件。
5. 先在桌面聊天。需要 QQ 时，再填机器人 QQ、主人 QQ、允许的协作群，并在 LLBot 管理页完成上游 Auth Token 与 QQ 登录。**模型 API Key 不能代替 QQ 登录或 LLBot 授权。**
6. 以后双击 **`Start-QPetSuite.cmd`**。整套登录自启、状态、重启和三个原生管理页都在统一组件页。

整套安装后，**统一组件是模型开关、API、Agent、QQ 连接和授权范围的配置入口**。“连接与记忆”页仍可调整参与度、主动发言和记忆；其中由套件管理的连接与模型字段会显示为只读，并提供跳转按钮。这样关闭实时模型或更换 Agent 时，桌宠与协作组件使用同一份配置。单独安装桌宠时，原来的配置入口继续可用。

**统一页面还可选择视觉、语音识别、语音合成和 embedding 模型，编辑共用角色，并选择 AstrBot 原生 Agent 配置。** 这些可选能力默认保留原生设置；选择“使用统一接口”时只填写该能力的实际模型 ID，共用已保存的 API 地址与 Key。不会把文字模型冒充语音或向量模型。

桌面和主面板可以直接选择附件；回复中的图片可查看、语音和视频可手动播放、文件可下载。QQ 群聊和主人私聊也支持普通文件输出，保存实际 `file_id`；文字与文件混合投递时逐项记录回执，失败不会抹掉已经完成的部分。媒体单个最大 4 MiB、合计 5 MiB。MaiBot 可把查询任务交给 AstrBot，内置 `qpet_read_url` 可读取明确给出的公开网址，无需额外搜索服务 Key。AstrBot 的延迟任务结果也能回到原来的 Q-PET 会话。点击 **测试当前 Agent** 验证实际协作入口；“测试所选模型”只验证模型接口，两者分别显示结果。

安装后保留上游管理页、插件市场、知识库和原生 Agent 配置。已配置的第三方服务、平台专属插件、知识库资料、QQ 登录仍有自己的输入条件；可查看 [能力与配置对照表](CAPABILITIES.md)。统一协作的 Agent 对话使用 AstrBot WebChat；需要原生 QQ 事件插件时，可按需打开默认关闭的 **启用 AstrBot 原生 QQ 事件插件**。该受限事件桥只接收已授权群聊或主人好友私聊中支持的真实 QQ 事件，每个事件仅允许向原目标回复一次纯文本，仍经过 Q-PET 的统一发送与回执。媒体、QQ 管理接口、任意目标及跨会话发送不在此桥的范围内，不能据此保证全部插件兼容。原有独立群分工模式仍可选择；具体事件与权限边界见 [协作协议](COOPERATION.md)。

![Q-PET 的工作、等待、验收与受阻状态](previews/states.gif)

## 一、实际怎样协作

| 组件 | 仓库内源码 | 负责什么 |
| --- | --- | --- |
| Q-PET | `panel/`、`desktop/` | 桌面角色、统一设置、会话授权、调度、消息去重、最终发送与真实 QQ 回执 |
| [LLBot](https://github.com/LuckyLilliaDev/LuckyLilliaBot) | `vendor/llbot-core`、`llbot-ntqq`、`llbot-onebot11` | QQ 登录、协议插件和 OneBot 收发 |
| [AstrBot](https://github.com/AstrBotDevs/AstrBot) | `vendor/astrbot` | 完整 Agent、已启用插件和工具、知识库及原生管理页 |
| [MaiBot](https://github.com/Mai-with-u/MaiBot) | `vendor/maibot`、`maibot-onebot` | 原生会话、人格、自然接话与主动交流，保留原生 OneBot 适配器 |

六份上游源码的当前版本、完整提交和下载校验值以 [版本锁](deploy/components.lock.json) 与 [来源记录](third_party/UPSTREAMS.md) 为准；本机已安装版本另见统一组件页。

```mermaid
flowchart TD
    QQ["QQ"] <--> LL["LLBot"]
    LL <--> Q["Q-PET · 授权与发送"]
    Q <--> M["MaiBot · 人格与会话"]
    M -->|工具请求| Q
    Q <--> A["AstrBot · Agent 与插件"]
    A -->|状态与动作| Q
```

协作模式下，Q-PET 是唯一的 QQ 收发入口。MaiBot 通过真正的双向 MessageGateway 接收事件，独立回调生成的回复；`qpet_lookup` 通过 Q-PET 调 AstrBot 的完整 `/api/v1/chat` Agent 流程，再把结果交回 MaiBot。AstrBot 的 Q-PET 插件使用宿主提供的会话身份读取范围内上下文或请求桌宠动作。回复经过统一发送器：普通消息验证 OneBot `message_id`，普通文件通过群聊或私聊文件接口发送并验证 `file_id`；混合内容逐项按顺序发送、保留各自回执。全部确认后才显示 `sent`。断线或部分成功导致结果不确定时显示 `uncertain`，不会自动重复发送。

**三个内置对话引擎可以切换。** MaiBot 适合自然群聊与角色；AstrBot 直接进入其 Agent 和插件流程；Q-PET 使用自己的短句与记忆。Q-PET 还保留 pi / Codex CLI 后端，只有本机已安装对应 CLI 时才可选择；日常使用三个内置引擎无需它们。模型 ID 原样传递，`cn/hy4flash-free` 与 `hy4flash-free` 是两个不同 ID。

未启用协作时保留旧的“群分工”模式：Q-PET、AstrBot、MaiBot 各自负责互不重叠的群。协作模式会关闭同范围的旧反向和直接 OneBot 入口，避免重复回复。各组件继续使用独立数据库，通过受限接口共享当前会话所需信息。

## 二、一个目录中的源码和程序

| 项目内路径 | 内容 | 提交 GitHub |
| --- | --- | --- |
| `panel/`、`desktop/` | Q-PET 服务、桌面与统一界面 | 是 |
| `vendor/llbot-core`、`vendor/llbot-ntqq`、`vendor/llbot-onebot11` | LLBot 及插件固定源码 | 是 |
| `vendor/astrbot`、`vendor/maibot`、`vendor/maibot-onebot` | 后端、Dashboard、适配器固定源码 | 是 |
| `integrations/`、`contracts/`、`personas/` | 双向桥接插件、协议和共同角色模板 | 是 |
| `tools/`、`deploy/`、`third_party/` | 构建、安装、版本锁、无秘密模板与许可材料 | 是 |
| `.runtime/qpet/` | Q-PET 本体、角色数据、桌面配置与记忆 | 否 |
| `.runtime/suite/` | 受管工具、组件实例、API Key、账号状态、日志 | 否 |
| `.runtime/build/` | 本地源码构建副本、前端产物和 wheel | 否 |

默认 **Vendor** 模式确实构建本仓库源码：LLBot 完整 `dist`、两个插件、AstrBot 本地 Dashboard 和 wheel、MaiBot 本地主程序及 Dashboard wheel 均进入安装产物。状态页记录源指纹和 `buildId`。修改 `vendor/` 后重新运行安装器会生成新构建，不会悄悄换回官方 wheel。代码产物按构建指纹隔离，重新安装保留实例数据；本机整套更新另建程序与组件代际，再切换激活指针。

同机移动整个项目后，先在新目录重新运行安装器。它会复用校验通过的源码产物，重建带绝对路径的 Python 环境，并保留原配置、插件数据和记忆；修复完成前不会启动旧路径的程序。详细步骤见 [移动项目文件夹](INSTALL-WINDOWS.md#34-同一台电脑上移动整个项目文件夹)。

```powershell
# 只看计划，不创建目录、不下载。
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Install-QPetSuite.ps1 -Plan

# 完整安装但不启动，不连接 QQ、模型或创建开机启动项。
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Install-QPetSuite.ps1 -NoStart

# 查看源码、组件与进程的真实状态。
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Get-QPetSuiteStatus.ps1 -Root .\.runtime\suite -Json
```

`.runtime/` 已被 Git 忽略；不要使用 `git add -f` 上传它。GitHub 同步的是可重建的源码与安装流程，账号和聊天数据留在本机。腾讯 QQ、LLBot 授权、模型账号及 Live2D 专有 Core 由使用者准备；首次使用上游程序时按其界面完成设置。素材署名与原有授权说明保持有效。

## 每周上游维护与本机更新

仓库配置了每周一 **03:17 UTC（新加坡／北京时间 11:17）** 的 GitHub Actions 维护任务。它查询稳定发布及对应源码，核对来源，在三方合并中保留 Q-PET 的宿主补丁和本地集成代码，创建可审核的更新 PR，再对精确候选执行完整 Windows/Linux、源码安装和实际组件运行验证。**自动合并默认关闭**；候选等待非作者审核，并须满足主分支要求的五项完整 suite 检查和当前基线要求。冲突、许可或构建要求变化、分支规则阻止都保留诊断，不强行覆盖。

仓库规则周报覆盖六个组件仓库及 LLBot、MaiBot 的两个独立文档仓库，共 **8 个固定来源**。报告按周保存在报告引用中的 `docs/upstream-reports/YYYY-Www.md`，保留历史；有潜在集成影响或证据缺口时才创建或更新同周 issue。仓库周报不调用模型，也不需要模型 API Key。

**统一组件 → 上游维护与版本** 分别显示本机安装、安装锁、上游稳定版、候选 PR、维护阶段和精确 main 的验证状态。点 **立即检查版本** 查询公开元数据；点 **立即检查变更** 生成包含摘要、影响范围、兼容性风险、原始链接和建议验证项的规则报告。已启用且可用的模型 API 可补充摘要；没有 Key 或模型不可用时仍能出规则报告，风险由固定规则判定。

本机默认每 **7 天**检查一次，关注 OneBot v11 正向 WebSocket、协作接口、本地构建以及配置和许可证变化。每次接纳检查时，先记录本次尝试及七天后的下次时间；无 Key、离线略过、失败或中断都不会因重启而自动重试这一轮。电脑关闭期间的到期检查会在下次运行时尝试；离线或取证超时静默略过并保留旧报告。需要重试时可在 15 分钟冷却后点 **立即检查变更**，新的尝试会重新计算七天周期。可用 **暂停每周检查** 停用自动检查；发现潜在影响时，桌宠与统一组件页显示未读提醒。

本机更新默认选择 **稳定 · 已通过 Q-PET 完整验证**。点 **检查并预览更新**，查看精确候选、风险、CI 证明和完整文件清单，再点 **确认并更新此版本**。稳定候选来自已通过完整 CI 的精确 Q-PET main 提交；最新 main 尚未验证完成时，预览会明确显示此前已验证版本。**高级 · 直接同步上游并本机构建** 才会直接导入官方上游更新，并要求勾选风险确认和再次确认。本地构建与契约验证全部通过后，更新器备份个人数据，通过同一个激活指针切换 **Q-PET 本体和组件**；失败恢复旧代。预览有效期为 24 小时，来源、安装或候选变化后必须重新检查。

旧版、个人设置、QQ 会话、插件数据和历史会保留；冲突或验证失败会阻止切换。更新任务独立于设置窗口，关闭页面不会中止已接纳的任务。**回退到保留版本** 恢复之前的程序、组件及该组件代际的数据快照，桌宠个人数据目录保持原位，升级后新增的组件数据仍保留在较新代际。备份默认保留最近 3 份，但独有或无法验证的备份继续保护，程序和数据代际不自动删除。更新方式见 [维护指南](UPSTREAM-UPDATES.md)，完整事务和数据边界见 [本机整套更新与恢复](docs/ops/local-update.md)。

时间和启用／自动合并策略可用 `tools/upstream/set_schedule.py` 设置，提交并推送后才改变仓库任务。详细步骤、手动检查、失败状态与本机更新方法见 [UPSTREAM-UPDATES.md](UPSTREAM-UPDATES.md)。

仓库以 `main` 作为统一主线。维护报告保存在独立的 Git notes 引用，更新期间使用临时分支；清理任务先生成只读清单，删除前须归档精确提交并取得 Q 对清单的确认。已有提交、PR 审查和维护报告历史仍可追溯，详见 [分支归档流程](docs/ops/branch-cleanup.md)。

## 验证说明

CI 在 Windows 和 Linux 验证编译、真实回环 HTTP/WebSocket 通信、协作鉴权、会话隔离、出站去重、模型选择、安装边界和跨平台资源校验。另有 Windows 完整源码安装任务，构建六项源码并检查本地前端/wheel 产物。测试使用隔离档案与协议服务，不使用维护者 QQ 或 API Key。

代码与安装测试通过不代表任意 QQ 账号都已登录，也不代表任意模型都支持所需工具调用。实际 QQ 消息和授权状态、所选供应商、Windows 原生托盘及登录重启应按 [验收表](INSTALL-WINDOWS.md#8-逐项验收) 在使用者电脑确认。仓库中保留的旧机器验收记录仅代表当时的环境。

![三种智能体工作时的桌面任务卡，使用本地测试数据](previews/tasks.png)

### 仅安装桌宠或既有 Codex 集成

以下入口保留给只需桌宠的用户，不安装 LLBot / AstrBot / MaiBot。此路径需要预先安装 .NET 10 SDK、Node.js / npm；使用 pi 时另外准备 pi，使用 CC Switch 导入时另外准备 Python 3.11 或更新版本。整套安装用户无需重复执行。[.NET SDK](https://dotnet.microsoft.com/download/dotnet/10.0) · [Node.js](https://nodejs.org/) · [pi](https://github.com/earendil-works/pi) · [Codex CLI](https://developers.openai.com/codex/cli/)

### A. 独立 pi 桌宠

```powershell
.\tools\Install-Standalone.ps1 -Agent pi -StartOnLogin
```

安装完成会打开桌面分身。单独安装桌宠时，左击角色头部或右击角色，可勾选或取消 **开机自启动**。也可以进入 **设置 → 连接与记忆**，或从托盘打开 **伙伴、记忆与启动设置**，查看当前 Agent、回复模型和登录启动项。省略 `-StartOnLogin` 可按需从开始菜单打开。已安装整套组件时，旧的桌宠单独自启开关会提示改由 **统一组件** 页管理，避免与整套启动项冲突。任务管理器禁用了启动项时，还需在 Windows 的「启动应用」中重新启用。

### B. 同时安装 Codex 面板和桌面分身

```powershell
.\tools\Install-Codex.ps1 -Desktop -Agent pi -StartOnLogin
```

在任意 Codex 聊天里说 **打开 Q-PET 面板**，即可在当前窗口使用。说 **打开 Q-PET 桌面分身** 可显示独立窗口。只需 Codex 面板与原生资源时运行 `.\tools\Install-Codex.ps1`。安装登记在当前用户下，归档安装时的聊天后，仍可在其他聊天打开。

原生浮宠的入口为 **设置 → 迷你界面和智能伙伴 → 我的智能伙伴 → 刷新 → Q-PET → 显示迷你界面**。Windows 默认快捷键是 **Win + Alt + P**。也可手动将 `pets/q-pet/` 复制到 `~/.codex/pets/`，目录内包含 `pet.json` 和 `spritesheet.webp`。[OpenAI 宠物说明](https://learn.chatgpt.com/docs/pets)

### C. 启用 Live2D

本项目提供 Q-PET 的 `.moc3`、纹理、动作与表情。持有 Live2D 官方 Web SDK 的授权副本时，将自己的 Core 路径交给安装器，然后在 **设置 → 渲染方式 → Live2D** 启用。以下为独立分身示例，Codex 安装器也接受 `-CubismCore`。

```powershell
.\tools\Install-Standalone.ps1 -Agent pi -StartOnLogin -CubismCore 'D:\CubismSdkForWeb\Core\live2dcubismcore.min.js'
```

没有 Core 时可使用随仓库提供的透明精灵图。导入其他有授权的模型时，对已安装的 `QPet.Panel.dll` 运行 `dotnet <程序集路径> --use-model <模型.model3.json>`。[官方 SDK 下载](https://www.live2d.com/en/sdk/download/web/) · [Live2D 发行许可](https://www.live2d.com/en/sdk/license/)

### D. 桌宠操作与画质

桌宠首次启动默认置顶，记住最后一次选择、位置和大小档位。按住角色可拖到屏幕任意位置或相邻显示器。滚轮缩放，角色菜单里也有 **1～200 档**大小滑块和拖动手柄。以 **2560×1600** 为基准，第 1 档角色绘制宽度为 **329 物理像素**，第 200 档为 **1246.5 物理像素**，中间档位线性变化。角色高度始终是宽度的 **13/12**，不再限制为屏幕的四分之一。

其他分辨率采用 `min(屏幕物理宽度/2560, 屏幕物理高度/1600)` 等比例换算：

| 屏幕分辨率 | 第 1 档宽度（物理像素） | 第 200 档宽度（物理像素） |
| --- | ---: | ---: |
| 1280×720 | 148.05 | 560.925 |
| 1920×1080 | 222.075 | 841.3875 |
| 2560×1440 | 296.1 | 1121.85 |
| **2560×1600** | **329** | **1246.5** |
| 3840×2160 | 444.15 | 1682.775 |

同一分辨率下，改变 Windows 的 100%、125%、150% 或 200% 缩放后，桌宠根据已保存的档位重新换算逻辑尺寸；重启及反复保存不会累积缩放误差。旧版只有逻辑宽度的存档会在首次打开时转换为档位。角色保留小数逻辑尺寸，仅透明原生窗口外框向外取整。上述表格是精确分辨率的目标值；Electron 的整数逻辑屏幕尺寸及像素栅格仍有舍入差异，本次 100%～200% 缩放测试中的误差不到 1 个物理像素。跨屏时以角色左上角确定所在显示器，避免屏幕交界处来回跳变。

鼠标命中范围跟随当前角色的可见轮廓，透明边缘、角色内部空洞和任务卡周围的空白可以穿透到后面的应用。菜单、任务卡、对话面板和气泡保留点击能力。按住角色或缩放滑块拖动时，会持续捕获鼠标，直到松开。左击头部或右击角色可打开菜单，按 Esc 收起。

角色菜单中的 **最小化到托盘** 会隐藏桌宠并保留后台运行；设置窗口的最小化按钮也会收进托盘。点击或双击右下角 Q-PET 托盘图标可恢复桌宠，以及刚才最小化的设置窗口。重新打开开始菜单中的 Q-PET 也会恢复已有实例。完全结束时选择托盘菜单 **退出桌宠**。Windows 安全桌面、锁屏和独占全屏由系统管理。

桌面分身与 Codex 内的本地面板共用 105 个高清姿势。73 帧来自原生角色与 16 向视线，32 帧来自八组互动。每个姿势有 384×416、960×1040、1920×2080 和 3840×4160 四档。素材由本机 PyTorch 和 Real-ESRGAN AnimeVideo V3 对已有角色超分，透明边缘与脚底位置保留。渲染器按角色的物理像素取最近的一档。Codex 自带浮宠继续使用宿主规定的 192×208 单格。超分方法、精确权重散列和预制结果均在仓库内。[超分构建脚本](tools/build-hd-poses.py) · [全部姿势清单](art/hd/poses.json)

桌宠同时展示最近三项活动。卡片宽度独立于角色大小，每张分两行显示任务名、智能体、阶段与最新工具活动。较长的标题和命令会滚动，鼠标悬停可暂停。点任意任务卡，或打开角色菜单中的「智能体任务」，可查看全部已追踪的会话和换行详情。Codex 优先采用会话索引中的名称；pi 和 Claude 使用各自日志里的会话名与工具事件。隐藏窗口或开启减少动效时可停用滚动。命令中的敏感参数在本机过滤，工具输出与个人任务日志不随仓库发布。

## 三、上游分别做了什么，Q-PET 融合了什么

这里列出设计来源和对应实现。固定提交、许可证和素材原作者的分项署名见 [CREDITS.md](CREDITS.md)。

| 上游项目 | 原项目的功能 | Q-PET 中怎样使用 |
| --- | --- | --- |
| [PC2005-cloud/dsh-pet](https://github.com/PC2005-cloud/dsh-pet) | 在 DeepSeek Harness 中用待机、互动动作和事件动画表现角色，也能点播动作 | 会话和工具事件映射为工作、等待、完成、失败。另做八组可点播动作，空闲时可打盹或玩魔方 |
| [crafter-station/petdex](https://github.com/crafter-station/petdex) | Codex 精灵格式的宠物图库、提交和安装工具 | 使用可直接安装的 `pet.json` 与图集目录，按宿主状态分行，并补齐 v2 的 16 向视线 |
| [MerZlin/dsh-pet-indesktop](https://github.com/MerZlin/dsh-pet-indesktop) | 独立桌面窗口、拖动、置顶、系统托盘及可选 AI 对话 | 用 Electron 实现透明分身、托盘和置顶，面板与分身共用一个本机服务 |
| [Sutera-Diffusus/dsh-whale-musume](https://github.com/Sutera-Diffusus/dsh-whale-musume) | 读取宿主工作状态，让鲸鱼娘喝咖啡、记笔记、陪伴和养成 | 等待与工作有不同姿势。摸头、投喂、签到写入本机成长日记，语音有独立免打扰设置 |
| [polang233/dsh-plugin-index](https://github.com/polang233/dsh-plugin-index) | 社区插件索引与可选的深浅色视觉主题 | 对来源、查阅版本和组件许可逐项记录。面板提供深浅色主题 |
| [nanonocturne-altago/DeepSeek-Pet](https://github.com/nanonocturne-altago/DeepSeek-Pet) | 整合透明动画、点击互动、余额展示与记账，并按来源署名 | 三个入口分别触发余额、今日消耗、本轮用量反馈，角色与余额挂件来源分别注明 |
| [MeteorNOX/DeepSeek-Balance-Whale-Widget](https://github.com/MeteorNOX/DeepSeek-Balance-Whale-Widget) | 用鲸鱼气泡展示 API 余额、今日消耗和单轮消耗，支持自定义气泡 | 金额从本机代理读取，支持余额心情、单项气泡和隐藏精确金额 |
| [kibsmdadah-lgtm/dafeiyu-character-cards](https://github.com/kibsmdadah-lgtm/dafeiyu-character-cards) | 按角色卡区分群聊语气、称呼、个性与出处 | 结合用户提供的「小鲸鱼 QQ 群友版」另写短句、称呼反应与动作，集中维护在 [角色配置](panel/persona/q-pet.json) |
| [Mieksido/surfcore](https://github.com/Mieksido/surfcore) | 让群友 Agent 自主决定是否接话、如何收尾，以衰减记忆、档案和近期意图延续交流 | 本机 OneBot 连接支持观察、潜水、分条、引用与续聊。近期意图可触发 QQ 私聊或桌宠气泡 |
| [Mieksido/surfpet](https://github.com/Mieksido/surfpet) | SurfCore 的独立桌面分身，支持文字、语音、气泡与主动搭话 | 桌面端可打字、录一句话、修改转写和回复气泡，与 QQ 本人私聊共用本人卡 |
| [oceanbase/powercontext](https://github.com/oceanbase/powercontext) | 按 Scope 管理会话与记忆，将当前上下文关联到可追溯的证据 | 用本机文件分别保存本人、每个群和模拟群的近期卡及来源消息 ID。全量档案单独留存 |
| [farion1231/cc-switch](https://github.com/farion1231/cc-switch) | 管理多个 AI 工具的服务商配置，支持读取模型目录和选择模型 | 从本机 CC Switch 一键导入 Codex、pi、Claude 的服务配置，按来源切换。后端按已选配置取凭据、刷新模型并测试真实回答 |
| [MaiBot](https://github.com/Mai-with-u/MaiBot) | 判断回复目标是否明确，在回复和等待之间选择 | 对象含糊时等待，开着的群话题优先接原发言者，用户可调整参与度 |
| [NoneBot OneBot 适配器](https://github.com/nonebot/adapter-onebot) | 识别回复、提及自己和普通群消息 | 原生数组及 CQ 字符串均可用，分清引用本人、引用他人和单独点名 |
| [OneBot 11](https://github.com/botuniverse/onebot-11) | 群及私聊消息段、通知、回复和图片 | 接收拍一拍，文本和本地角色贴图分开发送，按回执确认 |
| [OpenCV](https://github.com/opencv/opencv) 与 [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) | 稠密光流和动漫超分 | 保留原角色，在本机生成 4K 透明纹理与空间插值网格 |

### 本项目自己完成的部分

- **角色资源。** 以用户提供的 `deepseek-chibi` 为基础，对照 `deepseek-standard` 的角色设定，补绘视线和动作并修正鲸尾。Q-PET 的角色网格、纹理编排、动作与表情随库提供。原生透明图集为 1536 × 2288，9 行状态动画共 57 格，另外 16 格用于视线。互动图集为 8 组 × 4 帧。[八组动作预览](previews/actions.png)
- **Agent 接入。** pi、Codex CLI 与内置代理共用角色和近期卡。外部 Agent 按需启动，在临时工作目录中完成一轮。Q-PET 将该轮的限定上下文送给用户选定的模型及接口，支持 Anthropic Messages、OpenAI Responses 和 Chat Completions，并把最终文字回复转换为角色动作。长期记忆由 Q-PET 管理。
- **独立安装与升级。** Codex 面板、开始菜单和 Windows 登录入口都定位到本机安装。升级时会核对实际提供服务的构建，继续使用已有养成、记忆及设置。

## 四、日常功能与数据

| 功能 | 怎么用，数据从哪里来 |
| --- | --- |
| 状态与养成 | 读取本机 Codex Session、Tool Call 的状态和 token 计数，可关闭读取。摸头、投喂、每日签到积累经验，解锁四项成就。最近 180 条互动留在成长日记 |
| 动作与省电 | 打盹、伸懒腰、喝咖啡、记笔记、吃小鱼干、害羞、玩魔方、惊讶。内置 Cubism 模型使用 33 个 ArtMesh、7 个参数与 3 个表情。可设视线跟随、主题和减少动效。每次切换经过 36 步位移插值，含首尾共 37 个姿势采样。常规动作目标 60 FPS，支持实时连按并顺序接续。空闲降频，隐藏时暂停，开启减少动效可关闭过渡 |
| 记忆与遗忘 | 普通记录的权重约每 3 天减半，明确偏好或事实约每 10 天减半。「遗忘」移除对应近期内容及关联意图。完整档案按事件留存，不回填提示词。本人 QQ 私聊、面板与桌面分身共用本人卡，各个群独立 |
| QQ 与主动搭话 | 连接经授权的本机 OneBot v11 正向 WebSocket，填入允许的群号及本人 QQ。可回复 0–3 条并引用本群消息。被点名时角色会回应。主动搭话取自本人近期意图，受时段、空闲和冷却约束，可选桌宠或 QQ 本人私聊。模拟群在本机即可使用 |
| 语音 | Windows 本机识别语音，转写可修改后发送。SAPI 可在互动和任务完成时播报，默认关闭。音量 0–100，默认安静时段 22:00–08:00 |
| 余额与用量 | 「看余额」「看今日消耗」「看本轮用量」分别生成反馈。账单默认关闭，本机代理默认地址为 `http://127.0.0.1:3020/balance`。面板将服务商金额与会话日志里的 token 计数分别显示 |
| 常驻 | 关闭 QQ、主动搭话和协作模式后，服务连续 15 分钟没有请求就会退出。启用任一功能或协作模式可以继续后台活动。Windows 登录启动属于当前用户，可在「连接与记忆」单独关闭 |

其他程序也能接入任务卡。向当前用户 Q-PET 数据目录的 activity 子目录写 JSONL 事件，字段为 sessionId、agent、title、phase、tool、timestamp 和可选 command。timestamp 使用带时区的 ISO 8601 时间。录入 working、waiting、completed 或 failed 即可驱动状态切换。

### 复验桌面任务卡

原生窗口测试使用临时目录和合成会话，可重现三种智能体同时工作、第四项进入任务列表、缩放角色后卡片继续完整显示，以及鼠标悬停时暂停滚动的交互。先完成桌面分身安装，然后在仓库根目录运行。

```powershell
dotnet publish .\panel\QPet.Panel.csproj -c Release -o .\panel\bin\verify
python .\panel\tests\desktop_window.py .\panel\bin\verify\QPet.Panel.dll --scratch .\panel\bin\window-test
```

### 复验尺寸、点击范围和托盘

无需启动模型或改动真实用户设置的 Node 测试：

```powershell
node --test .\desktop\window-geometry.test.cjs .\desktop\main.test.cjs .\panel\tests\hit-test.mjs
```

其中几何测试覆盖多分辨率和 100%～200% 缩放，主进程测试在模拟 Electron 系统边界下执行实际窗口代码，透明度测试覆盖缓存命中及 WebGL 状态恢复。主进程模拟测试不替代 Windows 原生验收。上面的 `desktop_window.py` 还会验证真实窗口最小化、第二次启动恢复、设置窗口收进托盘及小数尺寸存档。

启动项 API 与快捷方式的隔离验证使用临时目录，不写入真实开机启动项：

```powershell
python .\panel\tests\startup.py .\panel\bin\verify\QPet.Panel.dll --scratch .\panel\bin\startup-test --require-installed
```

已安装 Playwright 和 Chromium 的开发环境可运行 `panel/tests/desktop-renderer.py --chromium <浏览器可执行文件路径>`，检查真实桌面页面的菜单、启动开关、滑块及鼠标捕获。`panel/tests/hit-test-browser.cjs` 使用 Node Playwright，设置 `QPET_BROWSER` 后可单独检查真实 WebGL、Canvas2D 和 PIXI 的透明度采样。

### 既有桌宠实测

在 RTX 3050 Ti Laptop GPU 上，真实 Electron 的 3840×4160 Live2D 画布连续换动作平均为 **54.2 FPS**。三次快速点播各绘制了 **37 个连续姿势采样**。几何验证覆盖全部 **10,920 种有方向的姿势切换**。另提供经 FFmpeg 复核的 4K／60 FPS 样片。消息卡、模型接口和 QQ 分别有独立的验收记录。[测试条件与数据](process/verification.json)

### QQ 对话

整套安装请在「统一组件」设置 QQ 接入、机器人与主人 QQ、授权群和 OneBot 端口；这些设置由整套配置统一管理。未安装统一组件的单独桌宠可在「连接与记忆」填入已有的本机 OneBot 网关、群白名单或本人 QQ。两种安装方式都可在「连接与记忆」选择安静、适中、活跃三种参与度，设置每群主动接话间隔，以及是否回应拍一拍、按要求发角色贴图。指定允许主动开口的群后，她只用本群的近期兴趣续聊。本人私聊、其他群和只存档的全量卡分别保存。[设置与模拟验收](SOCIAL.md)

整套安装由 LLBot 提供 QQ 通道。先完成 LLBot Auth Token 与 QQ 登录，再启动配置好的实例；Q-PET 使用 `ws://127.0.0.1:6700/`。这是 WebSocket 连接地址，浏览器地址栏出现 `ERR_UNKNOWN_URL_SCHEME` 不能用来判断是否在线。LLBot、AstrBot、MaiBot 的网页入口及启动状态集中显示在 **统一组件** 页。

统一配置会为这些组件安排 OneBot 连接和令牌；**OneBot Token、LLBot Auth Token、各管理页密码和模型 API Key 是不同凭据**。仅在未安装统一组件、单独接入已有网关时，才在「连接与记忆」保存 OneBot Token；Q-PET 用 Windows 凭据管理器保存，页面不会回显令牌。单独桌宠已有的 `Q_PET_ONEBOT_TOKEN` 环境变量仍是未保存令牌时的后备。点击 **立即重连** 可查看端口拒绝、鉴权失败、错误路径、未收到事件等具体原因。[OneBot 正向 WS 规范](https://github.com/botuniverse/onebot-11/blob/master/communication/ws.md) · [上游连接来源](third_party/UPSTREAMS.md)

### 模型、凭据与目录

整套安装的模型接口、API Key、Agent、完整模型 ID 和实时模型开关均在 **统一组件** 页设置。填写接口后获取模型列表、选择并测试模型，再启用实时模型并保存。此时「连接与记忆」中的 CC Switch 导入和接口切换由统一配置接管，不能另行覆盖。

未安装统一组件的单独桌宠可使用 **连接与记忆 → 一键导入 CC Switch 配置 → 使用所选接口**。三个来源的配置一次列出。选定接口后，可直接用原有模型，也可点 **获取模型列表**。选中模型后点 **测试所选模型回答**，启用实时模型并保存，可在对话中使用。首次导入优先采用已有 pi 配置中的 **glm-5.4**；单独桌宠换电脑后可从新电脑的 CC Switch 重新导入。接口凭据在本机后端按所选配置读取。

只有你点测试或实际交谈时才请求回答。真实对话会把本轮和当前范围内的活动记忆发给所选服务。测试按钮使用固定算术题和空记忆。[连接、授权群与记忆说明](SOCIAL.md)

模型 ID 按选择原样传递，不因使用 pi 而改回默认模型。**生成预算** 默认 4096 token，可设 256～32768；包含模型思考和最终输出，导入模型若声明更小的 `maxTokens`，实际请求还会遵守该上限。修改预算或 Agent 后先保存，再测试。最终角色回复仍限制为短句，不会因为预算增加而自动变成长文。

已修复 pi 重试把上游失败误报为「Agent 模型或输入与本轮不符」的问题：同一轮的合法重试和并发请求复用同一结果，实际模型最多调用一次。HTTP 错误、输出预算耗尽、纯思考但没有最终文字，会保留各自原因；不会自动换模型或接口。Step 官方也说明 Responses 的输出预算包含推理与最终输出，预算不足时可能只有推理项。[Step 官方输出预算说明](https://platform.stepfun.com/docs/zh/api-reference/responses/responses-create)

| 位置 | 内容 |
| --- | --- |
| `pets/q-pet/`、`art/`、`previews/` | 原生清单、图集、动作与视线源图、预览 |
| `model/`、`tools/model/` | Q-PET 的模型、纹理、动作、表情与可重建网格的 Rust 工程 |
| `panel/`、`desktop/`、`tools/` | 本机服务与两种渲染器、Electron 分身、安装脚本与测试 |
| `~/.codex/pets/q-pet/` | 安装到 Codex 的 `pet.json` 和 `spritesheet.webp` |
| `.runtime/qpet/builds`、`.runtime/qpet/desktop` | 已安装的服务与独立分身 |
| `.runtime/suite` | 整套组件、隔离运行环境、配置、日志与各引擎本机实例；不要上传个人运行目录 |
| `.runtime/qpet/pet-state.json`、`.runtime/qpet/social/memory/` | 本机养成存档，以及按范围分开的 `active` 近期卡和 `archive` 全量档案 |

## 五、验证与排查

**既有修复检查，2026-11-29。** 以下记录来自整套集成之前的桌宠版本：Linux 隔离 .NET SDK 10.0.404 构建为 0 警告、0 错误；`CoreChecks` 的 131 项断言、32 项 Node 测试及 CC Switch 导入测试通过。模型和 QQ 为模拟服务。它们说明当时的桌宠实现已通过这些检查，不能代替新一体化安装器的 Windows 实机部署或真实 QQ / 模型验收。整套部署的逐项验收见 [Windows 指南](INSTALL-WINDOWS.md)。

**本机验收记录，2026-11-28。** 在 Windows 启动文件夹中实际打开已登记的快捷方式，可以从服务和分身均已退出的状态冷启动 Live2D。真实 pi 和真实 Codex CLI 分别连接过隔离的模拟模型，在没有聊天窗口请求的一整分钟后，主动气泡由选定的 Agent 返回。真实 QQ 账号收发留待配置网关后验证。语音识别使用录音样本验证。实体麦克风和整机重新登录未纳入本轮实测。

| 检查 | 已覆盖 |
| --- | --- |
| 核心与面板 | 40 项核心断言、37 项面板集成检查。包含状态、养成、模型、权限边界、升级交接，以及一次性模型接口的来源、票据和用量 |
| 社交与本机 Agent | 27 项模拟 QQ 与记忆检查。pi 另有 13 项检查（含独立 PATH、登录项和主动搭话），Codex CLI 有 9 项检查 |
| Live2D | 使用本机官方 Core 检查 33 个姿势、相邻姿势插值和六个独立的动作参数 |

- **模型选项为空。** 在「连接与记忆」先导入 CC Switch，再选可用接口并点「获取模型列表」。需原客户端登录的条目会显示原因。
- **切换模型后失败。** 先保存 Agent 和生成预算，再测试所选模型。HTTP 401/403 请检查所选接口的凭据；400/404 请核对模型 ID 与接口协议；提示生成预算上限时可提高预算，但不会超过模型声明的最大值。目录里出现某个模型，并不保证该代理的所有接口都支持它。
- **QQ 网关离线。** 先确认独立网关已运行并登录，启用的是正向 WebSocket 服务器，端口和访问令牌与 Q-PET 一致。使用同时支持事件与 API 的 `/` 路径；不要填写管理网页、`/api` 或 `/event`。Q-PET 的立即重连只重建连接，不会发送测试 QQ 消息。
- **只看到精灵图。** 核对本机 Core 授权文件、渲染方式和此窗口的 WebGL 支持。只使用原生浮宠时，宿主直接播放图集。
- **没有 QQ 回复、语音或账单数值。** 在「连接与记忆」查看网关状态和授权群。在「设置」检查语音总开关、安静时段及账单代理。模型地址与账单地址分别配置。

<details>
<summary>开发复验、素材重建与原生图集行号</summary>

从仓库根目录执行。Python 社交测试使用 `websockets`，素材重建使用 Pillow 与 Rust。日常桌宠不依赖这些开发工具。

```powershell
dotnet run --project .\panel\tests\CoreChecks\CoreChecks.csproj
dotnet publish .\panel\QPet.Panel.csproj -c Release --no-self-contained -o .\panel\bin\verify
python .\panel\tests\verify.py .\panel\bin\verify\QPet.Panel.dll --scratch .\panel\bin\test-data
python .\panel\tests\social.py .\panel\bin\verify\QPet.Panel.dll --scratch .\panel\bin\test-data
python .\panel\tests\qq_connection.py .\panel\bin\verify\QPet.Panel.dll --scratch .\panel\bin\qq-connection-test
python .\panel\tests\agents.py .\panel\bin\verify\QPet.Panel.dll --scratch .\panel\bin\test-data --agent pi --resident --startup --standalone-path
python .\panel\tests\agents.py .\panel\bin\verify\QPet.Panel.dll --scratch .\panel\bin\test-data --agent codex --resident
python .\tools\build-model-art.py
cargo run --release --locked --manifest-path .\tools\model\Cargo.toml -- .\model\q-pet.moc3
node .\tools\verify-cubism.mjs 'D:\CubismSdkForWeb\Core\live2dcubismcore.min.js'
```

| 原生状态 | 安装图集行，从 0 起算 | 动作素材行 | 动作 |
| --- | --- | --- | --- |
| `failed` | 5 | 7 | 惊讶回神 |
| `waiting` | 6 | 2 | 喝咖啡 |
| `running` | 7 | 3 | 打开笔记 |
| `review` | 8 | 5 | 害羞微笑 |

`SHA256SUMS.txt` 列出发行源码与素材的逐文件校验值。安装器会先核对校验清单，再将资源写入当前用户的应用目录。

</details>

## 六、素材、代码与语音授权

角色参考来自用户的本地素材、社区作者与用户提供的人设卡。Q-PET 的网格与动作资源随库保存，仓库目前公开可见，尚未为本项目新增代码单列开源许可证。已有素材的授权状态见 [CREDITS.md](CREDITS.md)，不会因集成上游组件而改变。LLBot 核心、AstrBot、MaiBot 与适配器保留各自许可；LLBot Desktop 包的许可不能直接视作核心的 GPL-2.0，本项目从官方发布页取得，不将整包重新授权或打包进仓库。固定来源、散列与许可证副本见 [third_party/UPSTREAMS.md](third_party/UPSTREAMS.md)。

感谢 **LuckyLilliaDev、AstrBotDevs、Mai-with-u / MaiBot 团队、OneBot 协议作者**，以及本文件第三节和 CREDITS 列出的原角色作者与桌宠社区。Ayatsuri2D、PixiJS、pixi-live2d-display、Electron 和官方 Cubism Core 保留各自许可。仓库不分发专有 Core、第三方音色包或预录配音；Windows 合成音频的对外分发与商用需按所用音色许可处理。
