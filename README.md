# Q-PET · Windows 小鲸鱼桌宠

Q-PET 是一只蓝发鲸尾的小鲸鱼。Codex 开始跑工具时，她会翻开笔记。等你确认时，她会捧起咖啡。关闭 Codex 后，桌面分身仍能用本机 pi 和你聊天，记下想继续的话题，过一阵再来问一句。

![Q-PET 在工作、等待、验收和受阻时的四种表现](previews/states.gif)

**平台与交付**　Windows 源码安装，当前用户级运行。仓库包含原生图集、动作源图、Q-PET 的 Cubism 模型、Electron 分身、.NET 本机服务、安装器和测试。角色公开再分发与商用授权尚未核实，仓库保持私有。[下载主分支源码](https://github.com/48ytw4q7zg-sudo/Q-PET/archive/refs/heads/main.zip) · [全部上游与素材授权](CREDITS.md) · [QQ、记忆与模型配置](SOCIAL.md)

## 一、选你的运行方式

| 我想怎么用 | 入口 | 需要什么 |
| --- | --- | --- |
| 在 Codex 旁边看工作状态 | Codex 原生浮宠，带状态动画和 16 向视线 | Codex 桌面端和 `pets/q-pet/` |
| 在当前 Codex 窗口养成、看用量、调设置 | 对 Codex 说 **打开 Q-PET 面板** | Codex 桌面端、Codex CLI 和本机 .NET 服务 |
| 不开 Codex，让她常驻 Windows | 开始菜单 **Q-PET Desktop**，或启用 Windows 登录启动 | Electron 分身、本机 .NET 服务。使用 pi 回答时需已安装 pi |
| 在 QQ 做群友 | 面板或分身设置中的 **连接与记忆** | 本机 OneBot v11 正向 WebSocket、本人账号或授权群号 |

**Agent 和模型可以分别换。** 内置方式直接请求本机代理。选 pi 会按需启动真实 pi 进程。选 Codex CLI 时才以 Codex CLI 处理该轮对话。三种方式共用角色和当前范围的近期记忆。关闭「使用实时模型」后使用本地角色短句。

## 二、首次安装

使用有仓库访问权限的 GitHub 账号，点上方「下载主分支源码」，解压，在含有 `README.md` 和 `tools` 的目录打开 PowerShell。已使用 GitHub CLI 登录的用户也可以直接克隆仓库。

```powershell
gh repo clone 48ytw4q7zg-sudo/Q-PET
cd Q-PET
```

### 安装前自检

```powershell
dotnet --list-sdks
node --version
npm --version
```

构建本机服务需要 **.NET 10 SDK**，分身的首次依赖安装需要 Node.js、npm 和联网。选择 pi 时请确认 `pi --version` 能运行。需要 Codex 集成或 Codex CLI Agent 时可用 `codex --version` 确认。安装器按锁文件取得 Electron。Python 和 Rust 用于开发复验、重建素材。[.NET SDK](https://dotnet.microsoft.com/download/dotnet/10.0) · [Node.js](https://nodejs.org/) · [pi](https://github.com/earendil-works/pi) · [Codex CLI](https://developers.openai.com/codex/cli/)

### A. 独立 pi 桌宠，登录 Windows 后自动出现

```powershell
.\tools\Install-Standalone.ps1 -Agent pi -StartOnLogin
```

安装完成会打开桌面分身。点击对话栏的 **设置**，或右键托盘图标选 **Agent、记忆与启动设置**。在「连接与记忆」可看到当前 Agent、回复模型和登录启动项。省略 `-StartOnLogin` 可按需从开始菜单打开，已有的启动偏好也可在界面单独关闭。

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
| [farion1231/cc-switch](https://github.com/farion1231/cc-switch) | 管理多个 AI 工具的服务商配置，支持读取模型目录和选择模型 | **获取模型列表** 从绑定代理刷新可选项，保留已选模型。安装器自动匹配本机 pi 配置并复用凭据 |

### 本项目自己完成的部分

- **角色资源。** 以用户提供的 `deepseek-chibi` 为基础，对照 `deepseek-standard` 的角色设定，补绘视线和动作并修正鲸尾。Q-PET 的角色网格、纹理编排、动作与表情随库提供。原生透明图集为 1536 × 2288，9 行状态动画共 57 格，另外 16 格用于视线。互动图集为 8 组 × 4 帧。[八组动作预览](previews/actions.png)
- **Agent 接入。** pi、Codex CLI 与内置代理共用角色和近期卡。外部 Agent 按需启动，在临时工作目录中完成一轮。Q-PET 将该轮的限定上下文送给绑定的 Anthropic Messages 服务，并把文字回复转换为角色动作。长期记忆由 Q-PET 管理。
- **独立安装与升级。** Codex 面板、开始菜单和 Windows 登录入口都定位到本机安装。升级时会核对实际提供服务的构建，继续使用已有养成、记忆及设置。

## 四、日常功能与数据

| 功能 | 怎么用，数据从哪里来 |
| --- | --- |
| 状态与养成 | 读取本机 Codex Session、Tool Call 的状态和 token 计数，可关闭读取。摸头、投喂、每日签到积累经验，解锁四项成就。最近 180 条互动留在成长日记 |
| 动作与省电 | 打盹、伸懒腰、喝咖啡、记笔记、吃小鱼干、害羞、玩魔方、惊讶。内置 Cubism 模型使用 33 个 ArtMesh、7 个参数与 3 个表情。可设视线跟随、主题和减少动效。可见时最高 24 FPS，减少动效时最高 8 FPS，隐藏时暂停绘制 |
| 记忆与遗忘 | 普通记录的权重约每 3 天减半，明确偏好或事实约每 10 天减半。「遗忘」移除对应近期内容及关联意图。完整档案按事件留存，不回填提示词。本人 QQ 私聊、面板与桌面分身共用本人卡，各个群独立 |
| QQ 与主动搭话 | 连接经授权的本机 OneBot v11 正向 WebSocket，填入允许的群号及本人 QQ。可回复 0–3 条并引用本群消息。被点名时角色会回应。主动搭话取自本人近期意图，受时段、空闲和冷却约束，可选桌宠或 QQ 本人私聊。模拟群在本机即可使用 |
| 语音 | Windows 本机识别语音，转写可修改后发送。SAPI 可在互动和任务完成时播报，默认关闭。音量 0–100，默认安静时段 22:00–08:00 |
| 余额与用量 | 「看余额」「看今日消耗」「看本轮用量」分别生成反馈。账单默认关闭，本机代理默认地址为 `http://127.0.0.1:3020/balance`。面板将服务商金额与会话日志里的 token 计数分别显示 |
| 常驻 | 关闭 QQ 和主动搭话后，服务连续 15 分钟没有请求就会退出。启用任一功能可以继续后台活动。Windows 登录启动属于当前用户，可在「连接与记忆」单独关闭 |

### 模型、凭据与目录

随库预设 `http://127.0.0.1:8317`，协议 `anthropic-messages`。默认模型是 **glm-5.4**，另有 `kimi-k3.1-pro`、`step-5-preview`、`hy4std`。以后在 **连接与记忆 → 获取模型列表 → 选择模型 → 保存设置** 更换。刷新使用 `GET /v1/models`，只读取元数据。[预设及四个模型的完整参数](profiles/local-pi.json)

安装器优先匹配已有 pi Provider，也支持本机环境变量 `Q_PET_MODEL_KEY`。GitHub 可以保存同名加密 Actions Secret，源码下载只含预设。换电脑时，先在新电脑上运行自己的回环代理并配置本机凭据。当模型服务通过代理连接上游时，模型会收到这次对话的当前范围上下文。[连接、授权群与记忆说明](SOCIAL.md)

| 位置 | 内容 |
| --- | --- |
| `pets/q-pet/`、`art/`、`previews/` | 原生清单、图集、动作与视线源图、预览 |
| `model/`、`tools/model/` | Q-PET 的模型、纹理、动作、表情与可重建网格的 Rust 工程 |
| `panel/`、`desktop/`、`tools/` | 本机服务与两种渲染器、Electron 分身、安装脚本与测试 |
| `~/.codex/pets/q-pet/` | 安装到 Codex 的 `pet.json` 和 `spritesheet.webp` |
| `%LOCALAPPDATA%\Q-PET\builds`、`%LOCALAPPDATA%\Q-PET\desktop` | 已安装的服务与独立分身 |
| `%LOCALAPPDATA%\Q-PET\pet-state.json`、`%LOCALAPPDATA%\Q-PET\social\memory\` | 本机养成存档，以及按范围分开的 `active` 近期卡和 `archive` 全量档案 |

## 五、验证与排查

**本机验收记录，2026-11-28。** 在 Windows 启动文件夹中实际打开已登记的快捷方式，可以从服务和分身均已退出的状态冷启动 Live2D。真实 pi 和真实 Codex CLI 分别连接过隔离的模拟模型，在没有聊天窗口请求的一整分钟后，主动气泡由选定的 Agent 返回。真实 QQ 账号收发留待配置网关后验证。语音识别使用录音样本验证。实体麦克风和整机重新登录未纳入本轮实测。

| 检查 | 已覆盖 |
| --- | --- |
| 核心与面板 | 40 项核心断言、37 项面板集成检查。包含状态、养成、模型、权限边界、升级交接，以及一次性模型接口的来源、票据和用量 |
| 社交与本机 Agent | 27 项模拟 QQ 与记忆检查。pi 另有 13 项检查（含独立 PATH、登录项和主动搭话），Codex CLI 有 9 项检查 |
| Live2D | 使用本机官方 Core 检查 33 个姿势、相邻姿势插值和六个独立的动作参数 |

- **分身已打开，模型选项为空。** 先确认本机代理与 pi 配置匹配，再点「获取模型列表」。多套 Provider 指向同一端点时，可按 [手动绑定方法](SOCIAL.md) 指定。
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

角色参考来自用户的本地素材、社区作者与用户提供的人设卡。Q-PET 的网格与动作资源随库保存，当前私有仓库尚未为新增代码单列开源许可证。Ayatsuri2D、PixiJS、pixi-live2d-display、Electron 和官方 Cubism Core 保留各自的许可。仓库不分发专有 Core、第三方音色包或预录配音。Windows 音色实时合成的音频如需商用或再分发，请取得对应音色允许该用途的授权。[完整出处、许可证与原作者署名](CREDITS.md)
