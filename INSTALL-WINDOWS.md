# Windows 安装：一个 Q-PET 目录运行完整协作套件

本指南对应 **Vendor 源码融合版**：仓库已有六份上游源码，安装器实际构建这些源码；统一界面配置模型；Q-PET、MaiBot、AstrBot 通过内部协议协作；LLBot 负责 QQ。无需再次克隆六个上游仓库。

实际组件版本与来源见 [版本锁](deploy/components.lock.json) 和 [UPSTREAMS](third_party/UPSTREAMS.md)；每周上游维护及已安装电脑的更新步骤见 [UPSTREAM-UPDATES.md](UPSTREAM-UPDATES.md)。安装目录中的状态与 GitHub 源码版本分别记录，不以文档中的固定版本号代替实际检查。

## 已有安装：先确认再升级

已经配置模型、CC Switch 或 QQ 的用户，不要用“解压到新目录并双击安装”来替换旧安装：按默认路径运行会创建一套新的 `.runtime`，不会读取另一个目录里的数据。

1. 已安装版本若有 **统一组件 → 上游维护与版本 → 整套与组件更新**，保持默认的 **整套稳定**，点击 **检查并预览更新**。核对范围、候选提交、风险、文件清单和对应 CI 后，再点击 **确认这份计划并升级整套**。预览不会构建或停止当前程序；确认后才升级 Q-PET 面板、Electron 桌宠、启动器及全部组件。
2. 没有整套更新入口时，先确认正在使用的套件目录和 Q-PET home。将准备好的源码解压到另一个目录，从该源码目录运行只读计划。以下是示例，请替换为已核实的旧路径：

   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Install-QPetSuite.ps1 -Plan -NoStart -Root 'D:\Q-PET\.runtime\suite' -QPetHome 'D:\Q-PET\.runtime\qpet'
   ```

   核对 `root`、`qpetHome` 和 `diagnostics`。默认 Vendor 计划只检查六个必要源码目录和面板项目入口是否存在、指定目标是否有安装记录/目录，以及本次 shell 的 `Q_PET_DATA_DIR` 是否指向不同目录；不输出该外置目录的值。它不自动寻找正在运行的旧实例，不校验全部源码、旧数据或升级协议，也不会启动组件、下载或写文件。没有警告不代表旧安装已经兼容。
3. 旧程序必须先具备新版启动协议，才可用「整套稳定」。停止全部组件并退出桌宠和旧客户端，备份已核实的套件和个人数据，再按[整套升级指南的旧安装限制](docs/ops/whole-suite-update.md#旧安装的明确限制)检查保留的构建和 Codex MCP 绑定。确认路径、来源和兼容处理后，使用同一组明确的 `-Root`、`-QPetHome` 参数运行安装器，去掉 `-Plan` 并保留 `-NoStart`；完成安装和必要的重绑定后再启动、预览。若仍有旧 DLL、未知绑定或额外个人文件，先按提示处理，不删检查标记来绕过。

外置 `Q_PET_DATA_DIR` 或不受支持的数据绑定目前会阻止整套更新，且在构建、停机和切换前拒绝。不要清除环境变量来假装使用默认数据，也不要把外置个人目录覆盖到新安装。路径不能确定时保留原目录，先确认实际数据位置；仅切换源码目录不会迁移个人设置。

## 1. 明确你需要准备什么

| 项目 | 怎样获得 |
| --- | --- |
| Windows x64 | 当前支持的桌面安装目标；普通当前用户运行即可 |
| 完整 Q-PET 项目目录 | GitHub 下载 ZIP 并全部解压，或 Git 克隆 |
| .NET、Node、uv、Python、Yarn、pnpm、Bun、Git、FFmpeg/ffprobe | 安装器按版本锁安装在项目 `.runtime`；无需先全局安装 |
| 模型 | 一个可用的 OpenAI 兼容服务根地址、API Key 和模型 ID；本机 HTTP 或远端 HTTPS |
| QQ（可选） | 使用 QQ 时准备官方客户端、机器人账号、上游要求的 LLBot Auth Token，并自己完成登录 |
| 扩展能力（可选） | 视觉、STT、TTS、embedding 与共用人设可在统一页选择；插件服务、知识库资料及原生 Agent 配置仍按对应功能提供 |

桌面文字聊天可以在没有 QQ、CLIProxyAPI、CC Switch、pi 和 Codex CLI 的情况下使用。选择 MaiBot 或 AstrBot 不会要求先安装其他 CLI。只在明确选择可选 pi / Codex 后端时，才需要本机对应程序。

## 2. 放进一个短路径

### 2.1 使用 ZIP（无需 Git）

1. 打开 [Q-PET 仓库](https://github.com/48ytw4q7zg-sudo/Q-PET)。
2. 点击绿色 **Code → Download ZIP**。
3. 在下载的 ZIP 上右键 → **全部提取**。不要在 ZIP 预览里运行安装器。
4. 将含 `README.md`、`Install-QPetSuite.cmd` 的那层文件夹放在 `D:\Q-PET`，或另一个可写短路径。
5. 打开它，应看到 `vendor`、`panel`、`desktop`、`integrations`、`tools`、`deploy`。六个 `vendor` 子目录都应存在。

这个 ZIP 包含实际上游源码；不需要 Git 子模块或额外执行 subtree 命令。`.runtime` 会在安装时生成，不会包含其他人的账号。

### 2.2 使用已有 Git 工作区

若使用 Git 克隆的工作区，在当前仓库根目录运行：

```powershell
git status --short
git branch --show-current
git remote get-url origin
```

确认远端是自己的 Q-PET 仓库，查看是否有尚未提交的源码修改。工作区干净时更新：

```powershell
git switch main
if ($LASTEXITCODE -ne 0) { throw "切换失败，请先处理工作区提示。" }
git pull --ff-only origin main
if ($LASTEXITCODE -ne 0) { throw "更新失败，请检查分支差异。" }
```

已有本地源码改动时不要直接覆盖或强制重置它们。以下步骤都从包含 `Install-QPetSuite.cmd` 的目录开始。

### 2.3 退出已有运行实例

如果当前已运行旧套件，先从它的统一组件页停止组件，再退出桌宠。不要同时启动旧实例和新目录，否则它们会争用管理页与桥接端口。

旧版默认套件目录是 `%LOCALAPPDATA%\Q-PET\suite`。确实使用这个旧目录时，可从新仓库执行：

```powershell
$QPetOldSuite = Join-Path $env:LOCALAPPDATA 'Q-PET\suite'
if (Test-Path -LiteralPath (Join-Path $QPetOldSuite 'state\install.json')) {
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Stop-QPetSuite.ps1 -Root $QPetOldSuite
    if ($LASTEXITCODE -ne 0) { throw "旧套件未能正常停止，请查看上面的具体进程提示。" }
}
```

上面只用于确实采用旧 `%LOCALAPPDATA%` 目录的安装；已有项目内 `.runtime` 的正常升级按本文开头的[已有安装流程](#已有安装先确认再升级)进行，保留原配置和记忆。如果你明确要建立另一套独立安装，先关闭旧套件的登录自启动，或对同一个旧目录运行 `tools\Set-QPetSuiteStartup.ps1 -Root $QPetOldSuite -Disable`，再从托盘退出旧桌宠。新安装会创建独立配置，不自动迁移旧数据；不要把“重新填写模型和 QQ”当作升级时的数据保留。需要沿用旧安装时先核对真实路径，不复制旧进程记录或单独搬动含绝对路径的 Python 环境。

## 3. 一次安装全部组件

### 3.1 双击安装

1. 双击 `Install-QPetSuite.cmd`。
2. 保持安装窗口打开。第一次要下载工具、依赖、原生资源，并编译三个 Dashboard/前后端；耗时取决于网络与机器。
3. 安装器遇到真实错误会停止并保留错误文本。不要只看窗口是否关闭；应看到安装成功和后续入口。
4. 默认启动桌宠与组件管理。若某上游首次运行弹出许可、管理账户或设置提示，按窗口说明完成。

安装器的实际顺序：校验和准备工具 → 指纹与源码副本 → LLBot 核心和两个插件 → AstrBot Dashboard/wheel → MaiBot Dashboard/wheel → 运行环境与实例 → 两个 Q-PET 桥插件 → 默认配置 → Q-PET 本体。

当前构建工具链固定为 **Node 24.22.3、.NET SDK 10.0.404、uv 0.13.10、AstrBot Python 3.12.16、MaiBot Python 3.13.18**。只读计划的 `toolchain` 字段显示这组精确版本；上游发布新补丁不会改变同一份 Q-PET 源码的选择。旧 Node、.NET、uv 目录只有通过锁定官方包和文件收据校验才复用；其他版本目录继续保留。若提示工具文件修改、缺失或 Python 指向外部目录，保留原安装与数据，先检查所选路径和备份，不删除收据强行继续。Python 缓存与完整可复现范围见[构建证据说明](docs/ops/build-reproducibility.md)。

默认源码安装还会核对 LLBot 核心、管理界面及两个协议插件的依赖锁。输入或锁不一致时，安装会停止；不会重新选择最新版依赖继续安装，也不会修改正在使用的个人配置。请取得同一版本的完整 Q-PET 源码后重试，不手动删除锁文件或加入 `--no-immutable` 绕过检查。已有未带依赖证明的纯构建缓存不能冒充新版本构建；用户实例、插件数据和账号配置另行保留。维护者的锁更新与验证步骤见 [LLBot 依赖说明](docs/ops/llbot-dependency-locks.md)。

私有工具还包括 Git（MinGit）、FFmpeg 与 ffprobe，统一启动时自动放到组件进程的 PATH 前面。它们安装在 `.runtime/suite/runtime/`，不会修改你的全局 PATH 或 Git 配置。下载 ZIP 的用户无需预装全局 Git 才能安装上游插件。

### 3.2 希望先装好再启动

在项目目录空白处右键打开 PowerShell，执行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Install-QPetSuite.ps1 -NoStart
if ($LASTEXITCODE -ne 0) { throw "安装未完成，先处理上一条错误。" }
```

`-NoStart` 会完成构建、发布和安装，但不启动 Q-PET/QQ/模型，不创建登录启动项。之后双击 `Start-QPetSuite.cmd`。

只想预览安装计划：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Install-QPetSuite.ps1 -Plan
```

此命令不创建目录、不下载、不更改系统。默认 Vendor 计划检查六个必要源码目录和面板项目入口是否存在，并报告所选目标的安装记录/目录及本次 shell 的外置数据设置；它不是完整性校验、数据迁移或旧协议验收。已有安装请传入核实后的目标路径，见本文开头。默认 `SourceMode=Vendor`；`Release` 是旧官方发行包兼容模式，不能代替带宿主补丁的完整协作模式。

### 3.3 安装结束后核对位置

| 内容 | 默认位置 |
| --- | --- |
| 桌面与服务 | `D:\Q-PET\.runtime\qpet` |
| 组件、运行工具、独立 Python 环境 | `D:\Q-PET\.runtime\suite` |
| LLBot 持久配置与登录数据 | `.runtime\suite\instances\llbot` |
| AstrBot 工作目录 | `.runtime\suite\instances\astrbot` |
| MaiBot 工作目录 | `.runtime\suite\instances\maibot` |
| 统一私有配置 | `.runtime\suite\config\suite.json` |
| 本地源码构建及 wheel | `.runtime\build\vendor-<指纹>` |
| 安装记录与源码来源 | `.runtime\suite\state\install.json` |

快捷方式在 Windows 当前用户的开始菜单/启动文件夹，官方 QQ 客户端可位于腾讯安装目录。这些系统入口不影响主要程序和业务数据位于同一个 Q-PET 文件夹。

### 3.4 同一台电脑上移动整个项目文件夹

1. 在统一组件页点 **停止全部组件**，然后从托盘退出 Q-PET；保持旧实例停止。
2. 将整个 Q-PET 文件夹移动到新位置，包括里面的 `.runtime`。例如从 `D:\Q-PET` 移到 `E:\Q-PET`。
3. 在新位置重新双击 **`Install-QPetSuite.cmd`**。已经安装的 Python 虚拟环境含绝对路径，不能移动后直接运行；启动入口检测到目录变化时会提示先修复。
4. 安装器校验当前目录下的构建产物，重写产物路径，重建受管 Python 环境和启动器，再生成当前位置的 Q-PET 入口。已校验且源码未变的构建产物可以复用；重新安装 Python 依赖仍可能需要联网。
5. 等待成功，再运行新目录的 **`Start-QPetSuite.cmd`**。统一 API／模型／Agent 设置、QQ 配置、插件设置、实例数据库和桌宠数据都留在原文件夹内，不需要清空后重配。
6. 如果原来已启用整套登录启动，并且旧目录已不存在，安装器会将精确匹配旧安装的启动快捷方式改到新目录。它不会新建原本没有的自启动，也不会接管仍然存在的另一套安装；可在统一组件页查看最终状态。

修复途中失败时，保留错误提示并再次运行同一安装器。修复未完成前，启动入口和统一页不会执行旧目录下的程序。不要手动删除修复标记来跳过这一步。

本节处理同机目录移动。换电脑时下载完整源码，运行安装器，再使用自己的凭据；Windows 凭据管理器中的登录信息不属于可直接打包复用的源码。

## 4. 只填写一次模型配置

1. 打开 Q-PET 设置，进入 **统一组件**。
2. 找到 **模型接口**，勾选 **启用实时模型**。后面的连接测试不会自动勾选这个开关；未勾选时，保存后仍不会启用实时模型或协作对话。
3. **API 根地址**填写供应商的 OpenAI 兼容根路径。例如本机代理 `http://127.0.0.1:8317/v1`；远端填写供应商给出的 HTTPS 根路径。不要把 `/chat/completions` 或 `/models` 的完整端点填到根地址。
4. **API Key** 填该模型服务的 Key。它不是 LLBot Auth Token，也不是 QQ/管理页密码。
5. 点 **获取模型列表**。这一步会请求真实 `/models`，不会发送 QQ 消息。
6. 选择列表里的完整 ID，包括 `cn/` 等前缀。供应商没有列表接口时，可直接填供应商文档给出的 ID。
7. 点 **测试所选模型**，应显示实际模型回答。列表成功但生成 HTTP 400，表示生成请求或该模型能力仍有问题，不能当作已验证。
8. 输出预算默认 4096，按模型需要调整。推理模型通常需要留出最终回答空间。
9. 改 API 根地址到另一家服务时重新填 Key；页面不会把原有密钥自动带到另一个服务商。

Key 保存后输入框清空/不回显属于正常行为，页面会显示是否已配置。留空表示保留已有值，清除按钮才会清除。无鉴权选项只适用于你明确配置的本机无鉴权服务，远端 HTTPS 必须有自己的 Key。

### 4.1 以前的“连接与记忆”页怎样使用

整套安装后，该页的模型开关、模型 ID、预算、Agent、QQ 地址、账号和授权群由统一组件同步，显示为只读。点击页内的 **统一组件** 入口再修改这些设置。旧的 CC Switch 导入、切换接口、清空绑定和手动 OneBot 令牌操作也不会覆盖套件配置；服务端会拒绝绕过页面的冲突写入。

该页的群聊参与度、冷却、主动发言时段、空闲条件和记忆管理仍可保存。无需为了调整角色活跃度重新填写 API Key。使用单独桌宠而没有安装整套组件时，这些旧配置入口保持原来行为。

## 5. 选 Agent，先接通桌面协作

1. 在统一组件页的 **运行方式** 中选择 **统一协作（推荐）**。
2. **对话引擎** 选 **MaiBot**；**MaiBot 的工具助手** 选 **AstrBot**。
3. 先保持 QQ 关闭，群号留空。
4. 点 **保存设置并启动**。控制器先校验，再停止受管组件、生成配置并重新启动；无需手工复制多个 Key。
5. 配置器自动生成 OneBot 令牌、内部桥令牌和仅授予 `chat`、`file` 权限的 AstrBot API Key，写入各组件的私有配置。`file` 用于实际附件上传/下载；没有授予管理员或直接 IM 发送权限。它不会替你填写 LLBot Auth Token 或接受账号登录。
6. 查看三个组件状态；打开原生管理页完成必要的首次设置。MaiBot 的实例/许可提示按上游窗口完成，保持受管窗口运行。
7. 回统一页刷新，查看协作监听和 MaiBot 桥状态；桥未就绪时打开组件日志，不要在多个地方手工重新建立另一份实例。
8. 对桌宠说一句话。MaiBot 接纳是异步过程；后续回复通过桌宠气泡/历史显示。自然群聊引擎可以决定沉默，并非每次接纳都等于生成。
9. 再问“看看你现在的状态，并做一个伸懒腰动作”。启用对应工具、模型支持工具选择时，应能看到工具任务、AstrBot 执行结果和 Q-PET 动作。

也可以点击 **测试当前 Agent**。它使用已经保存的 Agent 配置，在桌面对话范围验证实际调用。MaiBot 的“已接纳”是异步状态，仍要等实际气泡/出站回执；该按钮和只测供应商接口的 **测试所选模型** 分开。

### 5.1 可选能力、人设和附件

1. 展开统一页中的能力模型，视觉、STT、TTS、embedding 各自默认为 **保留原生**。希望共用主 API 时，将该项改为 **使用统一接口**，填写该服务真实提供的对应模型 ID；TTS 另填音色。不要把聊天模型 ID 直接复制到所有能力。
2. 想让三个引擎使用同一角色，选择统一人设并填写名称、人格和说话风格。只选择原生模式时不覆盖原来的人设编辑。
3. 想使用 AstrBot 自建的 Agent/知识库/runner，先在其原生管理页配置，再点 **从 AstrBot 获取配置**，选该实际配置 ID。非默认配置保留自己的模型、人设与工具。
4. 点 **保存设置并启动**。这些设置有的需要对应服务提供能力；保存成功不代表供应商已经接受了语音或向量请求。
5. 桌面或首页的附件框可选择图片/音频；AstrBot 入口另支持视频/普通文件。单个不超过 4 MiB、合计不超过 5 MiB。返回附件可在首页、桌面或「连接与记忆」最近发言中查看或下载；音视频不会自动播放。
6. 试着问“请读取 https://github.com/48ytw4q7zg-sudo/Q-PET 并概括首页”。自带 `qpet_read_url` 读取明确公开网址，不需搜索 Key；需要搜索引擎时另配置原生搜索插件。

具体能力、必要输入、原生 QQ 插件与协作模式差异见 [CAPABILITIES.md](CAPABILITIES.md)。

切换到 **AstrBot**，同一对话会直接使用 AstrBot 完整 Agent；切换到 **Q-PET**，使用桌宠自己的短句与记忆。选 pi / Codex 只适用于 Q-PET 后端，未安装时按钮不可选。切换后保存，下一轮按新选择执行。

默认人格来自 `personas/qpet.json`，首次生成到 MaiBot 和 AstrBot。之后在上游界面手工编辑的人格会保留，重新保存 API 不会抹掉。各组件数据库保持独立，不要让它们使用同一个数据库文件。

## 6. 再接入 QQ

### 6.1 在统一页设范围

1. **机器人 QQ**：准备用来登录 LLBot 的账号。
2. **主人 QQ**：你自己的另一个 QQ 账号。不能用机器人账号给自己发私聊测试。
3. **协作群**：只填你要让机器人参与的群号，一行一个；先用自己的小测试群。
4. 开启 QQ 接入并保存。
5. 协作模式下只需填协作群；不要再给 AstrBot/MaiBot 配置同群的旧直连入口。生成器会关闭相应旧入口。

### 6.2 打开 LLBot 并登录

1. 从统一组件卡片点击 **打开 LLBot 管理页**，默认 `http://127.0.0.1:3080/`。
2. 按 LLBot 页面完成管理密码、NTQQ 的上游 Auth Token 和 QQ 客户端/账号选择。
3. 机器人账号扫码或完成上游要求的登录验证。
4. 确认页面显示实际登录的账号与统一页机器人 QQ 一致。
5. 等待正向 OneBot 端口 `6700` 就绪，Q-PET 显示 OneBot 已连接。

不要在浏览器地址栏打开 `ws://127.0.0.1:6700/`，它是 WebSocket 服务地址。网页入口是 `http://127.0.0.1:3080/`。端口监听只证明服务存在，QQ 离线仍需完成账号登录。

### 6.3 凭据用途

| 凭据 | 由谁提供 | 用在哪里 |
| --- | --- | --- |
| 模型 API Key | 模型供应商/自己的代理 | 统一模型设置 |
| LLBot Auth Token | LLBot 上游授权 | LLBot/NTQQ 登录配置 |
| LLBot WebUI 密码 | 首次管理设置 | 管理页登录 |
| OneBot Token | Q-PET 自动生成 | Q-PET ↔ LLBot |
| 内部桥令牌 | Q-PET 自动生成 | Q-PET ↔ 自有桥接插件 |
| AstrBot chat API Key | Q-PET 自动生成并写入该受管实例 | Q-PET → AstrBot Agent |

### 6.4 测真正的收发

1. 用主人账号私聊机器人：“你好”。
2. 看 Q-PET 统一页的入站、投递、工具和出站记录。
3. 普通消息成功发送应出现 `sent` 与真正的 QQ 消息 ID；普通文件则显示实际文件回执。只出现 `accepted` 表示 MaiBot 接纳了消息。
4. 用测试群发 `@机器人` 和一句问题；未列入协作群的其他群应不进入协作。
5. 如需查询类功能，先在 AstrBot 启用真实查询工具，再让 MaiBot执行相关任务。没有查询插件时，不能把模型文本当成联网查询结果。
6. 测试期间保持一个 QQ 登录链路和一个受管套件，不要同时启动旧 OpenQQ/另一份同账号网关。

### 6.5 验证普通文件和混合回复

1. 先按上一节确认授权私聊及测试群文字收发正常。
2. 使用 AstrBot 已启用的文件生成插件，或 MaiBot 原生文件能力，产生一个小文本文件。仅让模型声称“已生成”不算完成，插件必须实际返回文件内容。
3. 在 QQ 检查实际文件能否打开／下载；统一组件的协作任务应显示文件回执数量。群与主人私聊各验证一次。
4. 文件接口返回 `file_id`，不是普通 `message_id`。纯文件 `sent` 没有普通消息 ID 属于正常结果。
5. 再验证“文字 + 文件 + 文字”。统一出口按原顺序执行并保存每步回执，全部动作确认后才显示 `sent`。如果中途失败，查看已完成／总动作数量；先检查 QQ 实际收到的部分，再决定后续操作。

文件单个不超过 4 MiB，一批媒体合计不超过 5 MiB；含文件的投递等待总计最多 60 秒。`uncertain` 表示某一步可能已发生但回执丢失，系统不会自动重发整批。传入本机任意磁盘路径会被拒绝，插件需使用受支持的附件／原生文件接口。

### 6.6 按需启用 AstrBot 原生 QQ 事件插件

在 **统一组件 → 对话与工具** 保持 **统一协作**，按需勾选 **启用 AstrBot 原生 QQ 事件插件**，然后保存设置并启动。此项默认关闭；只安装并启用你信任的插件。Q-PET 仍统一接收和发送 QQ 消息，不需另建同群的 AstrBot WebSocket 入口。

桥接支持已授权会话的纯文本／普通 @ 消息、戳机器人、授权群正常入群及主动退群。插件通过真实 AstrBot 事件流水线处理，每个事件最多向同一会话回复一次受限纯文本；不会另启动第二个对话 Agent。原生媒体、群管理、加好友／加群请求及依赖独立协议客户端的插件不在此桥接范围，相关能力可按 [CAPABILITIES.md](CAPABILITIES.md#选择协作还是原生-qq-群分工) 使用互不重叠的独立群分工。

先用受支持的文本插件在授权测试群验证事件和实际发送回执，再确认未授权群／私聊不进入桥接。开关关闭时应停止原生事件转发，原有协作对话继续按所选引擎运行。该范围控制不是 Python 插件的操作系统沙箱；详细限制见 [COOPERATION.md](COOPERATION.md#astrbot-原生-qq-事件插件按需启用)。

## 7. 更活泼、日常启动和更新

### 主动交流

在 **连接与记忆** 中启用主动发言，选择桌面或 QQ 主人私聊，设置允许时段、空闲分钟和冷却分钟。先使用较温和的设置，如空闲 10 分钟、冷却 30 分钟、白天时段，再根据实际使用调整。允许主动开口的群必须属于已授权群。

Q-PET 从该会话真实的近期问题和计划产生意图，再交给当前对话引擎。MaiBot 使用原生 proactive API；没有合适意图时可以保持安静。人格、自然接话风格和上游高级策略可在 MaiBot 原生管理页进一步调整。为避免重叠调度，同范围不要另建重复的上游自动发送任务。

### 启停与托盘

- 日常启动：`Start-QPetSuite.cmd`。
- 查看/启停单个组件：统一组件页。
- 桌宠最小化到系统托盘，点击托盘图标恢复；退出桌宠与停止上游组件是不同操作。
- 完整停止组件：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Stop-QPetSuite.ps1 -Root .\.runtime\suite
```

整套开机启动使用统一组件页的登录启动开关；安装器默认不会替你开启。命令行等价操作：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Set-QPetSuiteStartup.ps1 -Root .\.runtime\suite
# 关闭整套自启动时添加 -Disable。
```

### 修改源码后同步 GitHub

1. 在统一页停止三个组件，退出桌宠。
2. 修改 `vendor/`、`integrations/` 或 Q-PET 自身代码；保留上游许可和修改说明。
3. 完成对应测试，按下方命令将需要提交的源文件加入 Git，并重新生成、验证资源清单。安装器会核对该清单，不能修改源码后直接跳过这一步。
4. 重新运行 `Install-QPetSuite.cmd`。本地源码指纹改变会产生新构建；状态页显示实际加载路径和来源。验证后提交并推送源码，所有运行凭据留在 `.runtime`。

```powershell
git status --short
git ls-files .runtime deploy/local
# 上一条应无输出。不要对这些目录使用 git add -f。
git add -- panel desktop vendor integrations contracts personas tools deploy third_party README.md INSTALL-WINDOWS.md SOCIAL.md COOPERATION.md CAPABILITIES.md UPSTREAM-UPDATES.md CREDITS.md .github
python .\tools\file-checksums.py --write
git add -- SHA256SUMS.txt
git diff --cached --check
python .\tools\file-checksums.py
# 在继续提交前重新运行 Install-QPetSuite.cmd，并完成本轮改动的验收。
git commit -m "Update integrated Q-PET suite"
git push
```

如果改了新文件却尚未 `git add`，校验清单不会包含它；因此先添加实际要提交的源码，再写清单。ZIP 用户不需要 Git 即可安装，但要同步自己的源码改动需使用 Git 工作区。

### 上游周检与已安装电脑更新

1. 打开 **统一组件 → 上游维护与版本**，点 **立即检查版本**。它只查询公开 GitHub 元数据，不请求模型、不停止组件，也不安装更新。
2. 分开查看 **本机已安装**、**安装锁版本**、**上游最新稳定版** 和 **仓库检查候选**。新的上游版本号不表示已经通过 Q-PET 的集成验证。
3. 查看 **当前 main 的 CI／上游整套验证** 和候选阶段。只有与该提交精确对应的验证结果，才可用于判断这份源码。未检查、缓存过期、检查失败、候选正在测试和合并受阻都会单独显示。
4. 默认周检在 GitHub 每周一 **03:17 UTC（新加坡／北京时间 11:17）** 执行；电脑关机不影响仓库任务。实际是否启用仍以 Actions 工作流与页面读取结果为准。
5. **每周上游变更报告** 默认每 7 天执行一次，也可点 **立即检查变更**。无 API Key、模型停用或摘要失败时仍生成规则报告；启用统一模型后仅补摘要，使用供应商正常额度，模型不能降低规则风险。报告包含摘要、影响范围、风险、官方链接和建议验证项。可能影响集成或证据不足时显示提醒；读后点 **标记已读**，按需 **暂停每周检查**。离线时等待来源重试，关机时下次运行再检查。
6. 在 **整套与组件更新** 保持 **整套稳定**，点 **检查并预览更新**。默认范围包括 Q-PET 面板、Electron 桌宠、启动器及六个上游组件。查看候选提交、完整 CI、风险和文件清单；此时不构建、不停机。需要不同范围时参照 [更新来源说明](UPSTREAM-UPDATES.md#32-一键升级整套项目)，不要把“上游最新”当作已经通过 Q-PET 验证。
7. 确认后点 **确认这份计划并升级整套**，才会隔离构建、验证、备份、切换和自检。计划有效期为 24 小时，候选、CI 或本机内容变化时需重新预览。关闭设置窗口不会取消已接纳的任务；切换时桌宠会短暂退出后重新打开。不要同时修改实例配置或启动第二套组件。
8. 更新后核对 **本机已安装**、实际运行路径、原 API／Agent／QQ 设置、记忆和插件数据。冲突或验证失败会停止切换，切换失败会尝试自动恢复旧代。若页面提示恢复尚未完成，保留目录和报告，先点 **恢复中断更新**，不要手动清除恢复记录。
9. 可用时，**回退到保留版本** 恢复相应 Q-PET 程序及上一代组件和它的数据快照；更新后新增的数据仍留在较新代次，桌宠个人目录保持原位。保留版本与备份不应手工删除来腾出升级空间；空间不足先处理后再重试。

GitHub 周检维护仓库源码，本机周报分析公开证据，本机更新器部署整套程序或所选组件，三者分别记录结果；每周检查不是逐提交实时推送。`tools/upstream/set_schedule.py` 修改的是 GitHub 计划，提交到默认分支后生效。旧安装没有新版入口或被协议检查阻止时，先按本文开头完成兼容引导；外置个人目录目前不支持整套事务。完整操作、备份保留、回退边界及手动安装方式见 [UPSTREAM-UPDATES.md](UPSTREAM-UPDATES.md)。

## 8. 逐项验收

| 检查 | 正确结果 |
| --- | --- |
| 安装退出码 | 0，组件入口真实存在 |
| 源码生效 | 状态显示 Vendor、buildId、源指纹和实际加载路径 |
| 模型列表 | 返回真实供应商模型 ID，前缀不丢失 |
| 模型测试 | 真实返回内容；失败显示错误，不声称成功 |
| 无 QQ 桌面 | 关闭 QQ 仍可使用 MaiBot/AstrBot 对话 |
| MaiBot 桥 | 心跳就绪，HTTP 投递 accepted；回复异步到达 |
| 工具调用 | Recent tasks 出现 tool_completed；失败有对应错误 |
| QQ 普通消息成功 | 出站 sent，含 OneBot 实际 message_id |
| QQ 文件成功 | 出站 sent，含实际 file_id；纯文件不伪造 message_id |
| QQ 混合投递中断 | 已确认回执及已完成／总动作数量保留，不重复发送 |
| 去重 | 相同投递 ID 回调返回既有结果，不发第二次 |
| 会话隔离 | 群 A、群 B、主人私聊、桌面有独立桥会话 |
| 动作 | AstrBot 工具请求的是实际八种桌宠动作之一 |
| 自启动 | 本机登录重启后入口指向当前 .runtime，账号状态需本人检查 |
| 上游维护页面 | 安装版本、上游候选、精确 main 验证和最近维护阶段分别显示 |
| 无模型周报 | 未配置模型时仍可检查并显示规则报告；证据不足明确标出，不假称无影响 |
| 更新预览 | 显示整套范围、候选提交、风险、文件清单与对应 CI；确认前当前程序继续运行 |
| 整套更新后 | 面板、桌宠、启动器和组件来源对应目标；原设置、记忆、插件数据及未知配置字段保留 |
| 恢复与回退 | 失败有明确结果；需恢复时先处理恢复记录，回退后较新数据仍保留 |
| 原生事件桥（可选） | 默认关闭；启用后仅授权的受支持事件进入插件，回复取得真实回执 |

### 只读状态与端口

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Get-QPetSuiteStatus.ps1 -Root .\.runtime\suite -Json
$QPetPorts = @(3080, 6185, 8001, 6700, 17670, 17671)
Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
    Where-Object { $_.LocalPort -in $QPetPorts } |
    Select-Object LocalAddress, LocalPort, OwningProcess |
    Sort-Object LocalPort
```

| 现象 | 下一步 |
| --- | --- |
| 找不到 vendor | 使用完整仓库 ZIP，不是单独下载脚本 |
| 下载/哈希失败 | 检查网络与固定来源，重试；不要跳过校验 |
| 源码编译失败 | 保留具体组件的错误，修复后重跑；不要当作已安装 |
| 提示另一实例占用端口 | 正常停止那个实例，或在统一配置改端口；控制器不会杀掉无关进程 |
| 6700 拒绝连接 | LLBot/OneBot 未就绪或 QQ 未登录，先查 LLBot 页面 |
| QQ 401/403 | 统一 OneBot Token 与网关配置不一致，重新保存统一配置 |
| Mai 桥未就绪 | 查 Mai 首次设置、桥插件加载、17670/17671 和受管运行目录 |
| Astr 401/403 | 查看自动生成的 chat key 与数据库配置，重新保存统一配置；不要重建任意别人的 Key |
| 模型 HTTP 400 | 用列表中的完整 ID，核对供应商接口类型、模型工具能力与预算 |
| 只有 accepted | Mai 可能决定沉默或仍在处理；查看桥状态和日志，不代表 QQ 已发送 |
| uncertain | 回执不确定，先检查 QQ 实际消息，系统不会盲目重发 |
| 原生管理页缺少某功能 | 到对应上游管理页配置该插件/专用模型，确认它实际已启用 |
| 只有旧更新按钮或旧 DLL／绑定被拒绝 | 按本文开头核对旧安装与协议引导，不替换检查标记或删除旧数据 |
| 提示外置个人数据目录不受支持 | 保留 `Q_PET_DATA_DIR` 和原目录；当前整套更新不会自动迁移或覆盖它 |
| 更新计划过期或来源／CI 改变 | 重新检查并预览，确认新的计划；不重复使用旧计划 |
| 恢复尚未完成 | 保留报告和原目录，使用 **恢复中断更新**；不要另行安装覆盖事务目录 |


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
