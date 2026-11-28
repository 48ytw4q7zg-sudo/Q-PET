# Q-PET

Q-PET 是 Codex 里的蓝发鲸鱼伙伴。工作时打开笔记，等待时捧起咖啡，验收时合掌微笑，任务受阻时睁大眼睛。移动鼠标时，角色有 16 个视线方向。

![Q-PET 的四种任务状态](previews/states.gif)

## 在 Codex 打开

在任意聊天里说 **打开 Q-PET 面板**。Codex 的 `open_q_pet` 工具会找到本机服务并把地址交给当前聊天的内置浏览器。说 **打开 Q-PET 桌面分身**、点击面板上的同名按钮，或使用开始菜单里的 **Q-PET Desktop**，可以单独打开 Electron 角色窗口。两处共用同一份角色、记忆和设置。

首次安装需要 Windows、Codex 桌面端及 CLI、.NET 10 SDK。在仓库根目录用 PowerShell 运行以下命令。

```powershell
.\tools\Install-Codex.ps1
```

需要桌面分身时，使用 `Install-Codex.ps1 -Desktop`。安装器按锁文件获取官方 Electron 到 `%LOCALAPPDATA%\Q-PET\desktop`，并创建当前用户的开始菜单快捷方式。首次安装桌面分身需本机 Node.js 和 npm。

如持有 Live2D 官方 Web SDK 的授权副本，可在安装时传入本机 Core，再在面板的 **设置 → 渲染方式 → Live2D** 切换。仓库提供 Q-PET 自己的模型、纹理、动作和表情。 [获取官方 SDK](https://www.live2d.com/en/sdk/download/web/)

```powershell
.\tools\Install-Codex.ps1 -CubismCore 'D:\CubismSdkForWeb\Core\live2dcubismcore.min.js'
```

面板程序、模型与浏览器素材安装在 `%LOCALAPPDATA%\Q-PET\builds`。养成日记和设置保存在 `%LOCALAPPDATA%\Q-PET\pet-state.json`。MCP 登记在当前用户的 Codex 配置中；聊天归档、关闭面板或删除下载的仓库副本后，可在其他聊天重新打开。要导入另一个有授权的模型，可通过 `dotnet <已安装的 QPet.Panel.dll> --use-model <模型.model3.json>` 选择本机文件。

### 原生浮宠

把 `pets/q-pet/` 整个目录复制到当前用户的 `~/.codex/pets/`。安装后的两个文件为 `~/.codex/pets/q-pet/pet.json` 和 `~/.codex/pets/q-pet/spritesheet.webp`。

本机 Windows 桌面端的入口是 **设置 → 迷你界面和智能伙伴 → 我的智能伙伴 → 刷新**。选中 **Q-PET**，点击 **显示迷你界面** 即可打开浮窗。按钮变为 **隐藏 Mini** 时，浮窗已打开。Windows 默认快捷键为 **Win + Alt + P**。 [OpenAI 宠物说明](https://learn.chatgpt.com/docs/pets)

## 动作资源

| 文件 | 内容 |
| --- | --- |
| `pets/q-pet/spritesheet.webp` | 1536 × 2288 无损透明图集。9 行状态动画共 57 格，另有 16 格视线姿势 |
| `art/gestures.webp` | 8 组动作，每组 4 个不同姿势，供查看和二次编排 |
| `previews/states.gif` | 从安装图集直接提取的工作、等待、验收和受阻动画 |
| `previews/actions.png` | 打盹、伸懒腰、喝咖啡、打开笔记、吃小鱼干、害羞微笑、玩魔方和惊讶回神 |

Codex 按宿主事件播放原生图集。下表按零起始行号列出四组已编入的姿势，每组使用动作素材中的四个原始帧。

| Codex 状态 | 安装图集行 | 动作素材行 | 动作 |
| --- | --- | --- | --- |
| 受阻 `failed` | 5 | 7 | 惊讶回神 |
| 等待 `waiting` | 6 | 2 | 喝咖啡 |
| 工作 `running` | 7 | 3 | 打开笔记 |
| 验收 `review` | 8 | 5 | 害羞微笑 |

面板可点播全部八组动作。 [全部动作预览](previews/actions.png) · [所有上游参考和素材署名](CREDITS.md)

## 面板功能

| 功能 | 实际行为 |
| --- | --- |
| 值班 | 读取本机 Codex 会话日志中的事件类型、工具状态和 token 计数。按工作、等待、完成、失败切换。设置中可关闭会话读取 |
| 养成 | 点角色摸头、投喂或每日签到会获得经验，累计解锁四项成就，最近 180 条互动写入本机日记 |
| 小鲸鱼人设 | 叫它、夸它、逗它，或告诉它今天很累。可选择本地短句或已绑定的本机模型。授权对话存入独立社交记忆，照料日记只记录养成事件 |
| 动作与主题 | 精灵模式使用无损图集。Cubism 模式使用 33 个 ArtMesh、7 个参数、8 组互动动作、任务状态动作和 3 个表情。可切换深浅主题、视线跟随和减少动效 |
| 语音 | Windows 本地 SAPI 在主动互动或任务完成时播报，默认关闭。音量 0–100，默认安静时段 22:00 至次日 08:00 |
| 余额与用量 | 由本机代理提供余额、当日花费和单轮费用或 token，本地会话 token 单列。默认关闭；精确金额需再开启显示。未连接或缺失的字段显示为空 |

「看余额」「看今日消耗」「看本轮用量」会让角色报出所选项目。关闭金额显示后，气泡只给出简短回应。

面板只监听 `127.0.0.1`，通过当前 Windows 用户专用的命名管道查找运行实例。账单服务只访问显式配置的 `127.0.0.1` 或 `[::1]` 代理，禁止跨地址重定向和含账号、查询参数的 URL。代理自行处理服务商鉴权。默认地址为 `http://127.0.0.1:3020/balance`，支持 DSH 格式和 `currency / balance / spentToday / lastTurnCost / lastTurnTokens` 合并格式。

省电设置使用精灵图。Cubism 可见时最多 24 FPS，减少动效时最多 8 FPS，切走面板会暂停绘制。QQ 与主动搭话均关闭时，服务在 15 分钟没有请求后退出。启用其中一项后，服务可在聊天归档、面板关闭后继续运行。本机重新登录后，可通过开始菜单或新聊天再次启动。

## QQ、记忆和主动气泡

在 **连接与记忆** 管理回复模型、授权群、记忆范围和主动搭话。每个群有独立的近期卡。本人 QQ 私聊、Codex 面板和 Electron 分身共用本人卡。同一 Windows 用户可在这里查看近期记忆、来源、分数和续聊线索，也可以遗忘一条记录。 [连接、数据位置和模拟验收](SOCIAL.md)

## 项目资源与复验

- `art/sources/` 保存本次使用的动作与视线源图；`art/gestures.webp` 是整理后的 32 帧动作。
- `model/` 保存 Q-PET 的 `.moc3`、`.model3.json`、纹理、动作和表情。`tools/model/` 是可重建网格的 Rust 工程。`tools/build-model-art.py` 重建纹理与动作描述。
- `panel/` 包含本机服务、Codex MCP 入口、页面、两个渲染器、授权声明和隔离集成测试。`tools/verify-cubism.mjs` 用本机官方 Core 逐项检查模型参数与姿势。
- `SHA256SUMS.txt` 列出仓库各资源的 SHA-256。日常运行直接读取已安装的资源。

```powershell
python .\tools\build-model-art.py
cargo run --release --locked --manifest-path .\tools\model\Cargo.toml -- .\model\q-pet.moc3
node .\tools\verify-cubism.mjs 'D:\CubismSdkForWeb\Core\live2dcubismcore.min.js'
dotnet publish .\panel\QPet.Panel.csproj -c Release --no-self-contained -o .\panel\bin\verify
python .\panel\tests\verify.py .\panel\bin\verify\QPet.Panel.dll --scratch .\panel\bin\test-data
```
