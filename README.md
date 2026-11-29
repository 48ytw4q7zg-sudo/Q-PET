# Q-PET · Windows 桌宠与 QQ 伙伴一体化入口

**一个仓库、一个安装入口，在 Q-PET 中配置和管理 Q-PET + LLBot + AstrBot + MaiBot。** Q-PET 保留蓝发小鲸鱼桌宠、任务卡、动作、托盘与本机记忆；LLBot 登录 QQ 并提供消息通道；AstrBot 提供可扩展的对话与插件；MaiBot 提供独立的群聊参与与人格配置。

下载本仓库后运行 **`Install-QPetSuite.cmd`**，安装器从仓库内 `vendor/` 的固定版本源码准备隔离运行环境，构建上游组件，再构建桌宠。`tools/Build-QPetSources.ps1 -Plan` 可离线查看源码导入清单。日常运行 **`Start-QPetSuite.cmd`**；在 Q-PET 的 **统一组件** 页集中填写模型接口、机器人 QQ、主人 QQ 和每个引擎的群范围，保存配置、查看状态、启动或停止组件。完整操作见 [Windows 安装与迁移指南](INSTALL-WINDOWS.md)。

首次 QQ 登录与 **LLBot Auth Token** 仍需使用者自己完成；LLBot 的 NTQQ 插件原生和直连模式均检查 Auth Token。没有可用 Token 时，QQ 链路尚不能验收，桌宠与其他本机界面可以先配置。腾讯 QQ 客户端、模型服务账号和授权材料不随仓库提供。[上游版本、来源与许可边界](third_party/UPSTREAMS.md)

Q-PET 会把 Codex、pi、Claude 正在做的事显示在角色旁。任务卡滚动显示最新命令，点击可看完整任务和状态。角色可以拖动，大小滑块为 1～200 档，按屏幕分辨率换算物理尺寸；角色周围的透明区域可以点击穿透。八组互动使用 4K 姿势和带位移的中间帧。她也能在获授权的 QQ 群里判断什么时候接话、发贴图，或在冷场时接续本群的话题。

![Q-PET 在工作、等待、验收和受阻时的四种表现](previews/states.gif)

**平台与交付**　Windows x64，当前用户级安装。仓库包含 Q-PET 源码、六份固定上游源码、图集、动作源图、模型、安装器、统一控制界面、协作桥、配置生成器、版本锁与测试；主要程序和数据默认放在仓库下的 `.runtime`，可通过 `Q_PET_HOME` 与 `-QPetHome` 指定。`.runtime`、`deploy/local` 和所有凭据均不进入 Git。仓库公开可见，原角色素材的公开再分发与商用授权仍未核实，公开可见性不构成素材重新授权。[下载主分支源码](https://github.com/48ytw4q7zg-sudo/Q-PET/archive/refs/heads/main.zip) · [全部上游与素材署名](CREDITS.md) · [QQ、记忆与模型配置](SOCIAL.md)

![三种智能体同时工作时的桌面分身。示例任务来自本地测试数据。](previews/tasks.png)

**动作实拍与制作资料**　[4K／60 FPS 动作样片](previews/motion-4k60.mp4) · [动图](previews/motion.webp) · [原稿、生成脚本、完整验收与重建步骤](process/README.md)

## 一、整合了什么

| 组件 | 本版固定版本 | 职责与入口 |
| --- | --- | --- |
| Q-PET | 本仓库提交 | 桌面角色、统一组件页、本人对话、自己的社交与记忆 |
| [LLBot](https://github.com/LuckyLilliaDev/LuckyLilliaBot) | 9.0.6 | QQ 登录与 OneBot v11；自动安装 NTQQ 1.0.5、OneBot11 1.0.4 |
| [AstrBot](https://github.com/AstrBotDevs/AstrBot) | 4.29.4 | 指定群的对话、工具与插件；保留原生管理页 |
| [MaiBot](https://github.com/Mai-with-u/MaiBot) | 1.4.8 | 指定群的自然参与；自动安装 [官方 OneBot 插件](https://github.com/Mai-with-u/MaiBot-SnowLuma-Adapter) 1.3.3 |

本分支新增 **协作模式**：Q-PET 统一接收和发送 QQ 消息，MaiBot 负责角色回复与是否接话，AstrBot 负责工具和 Agent 执行。调用链为 `QQ → LLBot → Q-PET → MaiBot → Q-PET → AstrBot → MaiBot → Q-PET → LLBot → QQ`，避免同一条消息由三个引擎分别回复。内部桥接协议见 [contracts/cooperation-v1.schema.json](contracts/cooperation-v1.schema.json)，安装状态与真实收发仍需按 [Windows 安装指南](INSTALL-WINDOWS.md) 逐项验收。
```mermaid
flowchart TD
    qq["QQ 账号"] <--> ll["LLBot：一份登录"]
    ll <--> qp["Q-PET：主人私聊 / 分配的群"]
    ll <--> ab["AstrBot：分配的群"]
    ll <--> mb["MaiBot：分配的群"]
```

Q-PET 和 MaiBot 使用 LLBot 的正向 WebSocket `6700`；LLBot 通过反向 WebSocket 把 AstrBot 的消息交给 `6199/ws`。安装器与配置器统一管理这两种连接。三个回复引擎分别保存人格、上下文与记忆，**不合并记忆**。统一页要求群号分工不重叠；默认将主人私聊交给 Q-PET，其他两个引擎按各自群范围工作。模型统一入口使用本机 OpenAI 兼容服务，填写完整模型 ID（包括 `cn/` 等前缀）与自己的接口凭据。

### 其他已有入口

| 我想怎么用 | 入口 | 需要什么 |
| --- | --- | --- |
| 在 Codex 旁边看工作状态 | Codex 原生浮宠，带状态动画和 16 向视线 | Codex 桌面端和 `pets/q-pet/` |
| 在当前 Codex 窗口养成、看用量、调设置 | 对 Codex 说 **打开 Q-PET 面板** | Codex 桌面端、Codex CLI 和本机 .NET 服务 |
| 不开 Codex，让她常驻 Windows | 开始菜单 **Q-PET Desktop**，或启用 Windows 登录启动 | Electron 分身、本机 .NET 服务；LLM 可走本机 CLIProxyAPI、pi 或 Codex CLI |
| 在 QQ 做群友 | 面板或分身设置中的 **连接与记忆** | 本机 OneBot v11 正向 WebSocket、本人账号或授权群号 |

**Agent 和模型可以分别换。** 内置方式直接请求本机代理。选 pi 会按需启动真实 pi 进程。选 Codex CLI 时才以 Codex CLI 处理该轮对话。三种方式共用角色和当前范围的近期记忆。关闭「使用实时模型」后使用本地角色短句。

## 本机验收记录（2026-11-29）

在正式运行目录 `%LOCALAPPDATA%\Q-PET\suite` 中，一体化安装器 `-NoStart` 完整执行成功；LLBot 9.0.6、AstrBot 4.29.4、MaiBot 1.4.8、NTQQ、OneBot11 与 MaiBot OneBot 适配器均已安装。统一配置已写入本机：模型地址为 `http://127.0.0.1:8317/v1`，模型 ID 为完整的 `cn/hy4flash-free`，生成预算为 `4096`，API Key 已保存且页面不回显；QQ 接入保持关闭，主人 QQ 沿用既有配置，群分工留空，QQ 客户端路径为 `C:\Program Files\Tencent\QQNT\QQ.exe`。

本机面板实测 `GET /api/suite` 显示安装目录正确、三个组件已安装；`POST /api/providers/test` 使用 `cn/hy4flash-free` 返回 `模型已回应` 与回答 `7`，未回退到本地回应。LLBot、AstrBot、MaiBot 管理页端口 `3080`、`6185`、`8001` 已监听；`6700` 和 `6199` 需按指南启用 QQ 与分配群后才会出现。LLBot Auth Token、各管理页首次密码、QQ 扫码、真实私聊与群消息仍需在本人账号上完成，不能由安装器代替。
## 二、首次安装

1. 下载本仓库 ZIP，右键 **全部提取**。进入含 `README.md`、`tools` 和 `Install-QPetSuite.cmd` 的那一层目录；不要从压缩包预览中运行。
2. 如果此前使用 OpenQQ，先按 [迁移步骤](INSTALL-WINDOWS.md#迁移从-openqq-切换无备份) 正常退出旧网关与 QQ。专用清理脚本可删除明确的旧 OpenQQ 安装及其本地数据，不会由新安装器自动触发。
3. 双击 **`Install-QPetSuite.cmd`**，保持安装窗口打开。安装器自动准备 uv、Python 3.12 / 3.13，以及所需的 Node.js 24、.NET 10 SDK；下载并校验六项上游组件，再安装 Q-PET。首次安装需要联网。
4. 打开 Q-PET 设置的 **统一组件** 页，设置模型与 QQ 分工；完成 LLBot 的 Auth Token、QQ 登录及上游首次使用提示。按 [完整指南](INSTALL-WINDOWS.md) 逐项验证每个引擎的回复。
5. 日常双击 **`Start-QPetSuite.cmd`**。需登录 Windows 自动运行时，在统一组件页设置整套自启，或运行 `tools/Set-QPetSuiteStartup.ps1`。

默认安装位置为 `%LOCALAPPDATA%\Q-PET\suite`。已有 Q-PET 养成与记忆仍使用 `%LOCALAPPDATA%\Q-PET`。自定义目录可从 PowerShell 使用 `-Root`；只看安装计划可使用 `-Plan`，此选项不下载、不创建目录：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Install-QPetSuite.ps1 -Plan
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Install-QPetSuite.ps1 -Root "D:\Q-PET-Suite"
```

安装包和源代码固定在 [components.lock.json](deploy/components.lock.json)，下载会核对 SHA-256。Python / npm 的间接依赖以及 Node / .NET 补丁版仍按安装时的上游元数据解析；本版不是完整离线包，也不声称每项间接依赖都已锁定。原生 QQ 客户端与 LLBot 认证按上游要求准备。已有 CLIProxyAPI、CC Switch、pi / Codex 可继续使用，**它们不是整套默认安装的必要条件**。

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
| 常驻 | 关闭 QQ 和主动搭话后，服务连续 15 分钟没有请求就会退出。启用任一功能可以继续后台活动。Windows 登录启动属于当前用户，可在「连接与记忆」单独关闭 |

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

在「连接与记忆」填入本机 OneBot 网关、群白名单或本人 QQ。可选择安静、适中、活跃三种参与度，设置每群主动接话间隔，以及是否回应拍一拍、按要求发角色贴图。指定允许主动开口的群后，她只用本群的近期兴趣续聊。本人私聊、其他群和只存档的全量卡分别保存。[设置与模拟验收](SOCIAL.md)

整套安装由 LLBot 提供 QQ 通道。先完成 LLBot Auth Token 与 QQ 登录，再启动配置好的实例；Q-PET 使用 `ws://127.0.0.1:6700/`。这是 WebSocket 连接地址，浏览器地址栏出现 `ERR_UNKNOWN_URL_SCHEME` 不能用来判断是否在线。LLBot、AstrBot、MaiBot 的网页入口及启动状态集中显示在 **统一组件** 页。

统一配置会为这些组件安排 OneBot 连接；**OneBot Token、LLBot Auth Token、各管理页密码和模型 API Key 是不同凭据**。单独接入已有网关时，也可在「连接与记忆」保存 OneBot Token；Q-PET 用 Windows 凭据管理器保存，页面不会回显令牌。已有 `Q_PET_ONEBOT_TOKEN` 环境变量仍是未保存令牌时的后备。点击 **立即重连** 可查看端口拒绝、鉴权失败、错误路径、未收到事件等具体原因。[OneBot 正向 WS 规范](https://github.com/botuniverse/onebot-11/blob/master/communication/ws.md) · [上游连接来源](third_party/UPSTREAMS.md)

### 模型、凭据与目录

整套安装优先在 **统一组件** 页填写模型接口。已有 CC Switch 的用户仍可进入 **连接与记忆 → 一键导入 CC Switch 配置 → 使用所选接口**。三个来源的配置一次列出。选定接口后，可直接用原有模型，也可点 **获取模型列表**。选中模型后点 **测试所选模型回答**，启用实时模型并保存，可在对话中使用。首次导入优先采用已有 pi 配置中的 **glm-5.4**。只有你点测试或实际交谈时才请求回答。

换电脑后，从新电脑的 CC Switch 导入即可。接口凭据在本机后端按所选配置读取。真实对话会把本轮和当前范围内的活动记忆发给所选服务。测试按钮使用固定算术题和空记忆。[连接、授权群与记忆说明](SOCIAL.md)

模型 ID 按选择原样传递，不因使用 pi 而改回默认模型。**生成预算** 默认 4096 token，可设 256～32768；包含模型思考和最终输出，导入模型若声明更小的 `maxTokens`，实际请求还会遵守该上限。修改预算或 Agent 后先保存，再测试。最终角色回复仍限制为短句，不会因为预算增加而自动变成长文。

已修复 pi 重试把上游失败误报为「Agent 模型或输入与本轮不符」的问题：同一轮的合法重试和并发请求复用同一结果，实际模型最多调用一次。HTTP 错误、输出预算耗尽、纯思考但没有最终文字，会保留各自原因；不会自动换模型或接口。Step 官方也说明 Responses 的输出预算包含推理与最终输出，预算不足时可能只有推理项。[Step 官方输出预算说明](https://platform.stepfun.com/docs/zh/api-reference/responses/responses-create)

| 位置 | 内容 |
| --- | --- |
| `pets/q-pet/`、`art/`、`previews/` | 原生清单、图集、动作与视线源图、预览 |
| `model/`、`tools/model/` | Q-PET 的模型、纹理、动作、表情与可重建网格的 Rust 工程 |
| `panel/`、`desktop/`、`tools/` | 本机服务与两种渲染器、Electron 分身、安装脚本与测试 |
| `~/.codex/pets/q-pet/` | 安装到 Codex 的 `pet.json` 和 `spritesheet.webp` |
| `%LOCALAPPDATA%\Q-PET\builds`、`%LOCALAPPDATA%\Q-PET\desktop` | 已安装的服务与独立分身 |
| `%LOCALAPPDATA%\Q-PET\suite` | 整套组件、隔离运行环境、配置、日志与各引擎本机实例；不要上传个人运行目录 |
| `%LOCALAPPDATA%\Q-PET\pet-state.json`、`%LOCALAPPDATA%\Q-PET\social\memory\` | 本机养成存档，以及按范围分开的 `active` 近期卡和 `archive` 全量档案 |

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
