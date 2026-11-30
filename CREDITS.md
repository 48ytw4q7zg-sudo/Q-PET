# 上游参考与素材出处

Q-PET 的基础角色来自用户提供的 `deepseek-chibi`。`deepseek-standard` 用来对照角色设定。本次制作补绘了视线和动作，并修正两处鲸尾。下表记录设计参考，以及本次查阅的提交。

| 上游项目 | 查阅的提交 | 项目参考点 |
| --- | --- | --- |
| PC2005-cloud/dsh-pet | `556547af0c7fddb266b21f9e33662002288e5232` | 根据会话切换工作状态，闲时伸懒腰、玩魔方，按余额档位反馈。 [项目与许可证](https://github.com/PC2005-cloud/dsh-pet/tree/556547af0c7fddb266b21f9e33662002288e5232) |
| crafter-station/petdex | `566889f8cbdc49919b0ba1dc8f26a577f6402f66` | 可移植 Codex 宠物目录、按状态分行的图集，以及本机 Agent 活动联动。 [项目与许可证](https://github.com/crafter-station/petdex/tree/566889f8cbdc49919b0ba1dc8f26a577f6402f66) |
| MerZlin/dsh-pet-indesktop | `34d810b1eadd98d00e7cb9b3b51428a45b5bf03e` | 独立透明浮窗、托盘、免打扰和多会话状态表现。 [项目与许可证](https://github.com/MerZlin/dsh-pet-indesktop/tree/34d810b1eadd98d00e7cb9b3b51428a45b5bf03e) |
| Sutera-Diffusus/dsh-whale-musume | `0e5787fca3d0acbe7ae51647fd04c1b61ba879f9` | 安静陪伴、喝咖啡、签到与成长日记。 [项目与许可证](https://github.com/Sutera-Diffusus/dsh-whale-musume/tree/0e5787fca3d0acbe7ae51647fd04c1b61ba879f9) |
| polang233/dsh-plugin-index | `7bab0cb0f9989dc0b9ef6ede4e00378fbbe5bc3b` | 记录来源、许可证与审查版本，并参考深浅主题的适配方式。 [项目与许可证](https://github.com/polang233/dsh-plugin-index/tree/7bab0cb0f9989dc0b9ef6ede4e00378fbbe5bc3b) |
| nanonocturne-altago/DeepSeek-Pet | `addffb8b60a4953faa94fe1e0b6d28db1c832b75` | 将余额、当日消费和单轮使用量分别呈现，参考其交互与上游署名。 [项目与许可证](https://github.com/nanonocturne-altago/DeepSeek-Pet/tree/addffb8b60a4953faa94fe1e0b6d28db1c832b75) |
| MeteorNOX/DeepSeek-Balance-Whale-Widget | `5247dd6813d6e4430728f39ccc63d43cda046022` | 借鉴按余额、今日消耗、单轮用量选择气泡，以及低余额时的表情反馈。Q-PET 的金额由本机代理提供。 [原项目与 MIT 许可](https://github.com/MeteorNOX/DeepSeek-Balance-Whale-Widget/tree/5247dd6813d6e4430728f39ccc63d43cda046022) |
| kibsmdadah-lgtm/dafeiyu-character-cards | `005e178da3ba4ca84a4aa084b749cfff1a85b18a` | 参考其分项标注的群聊短句、贪吃和轻傲娇语气，以及对社区卡片与原创内容的出处区分。 [角色卡目录与授权说明](https://github.com/kibsmdadah-lgtm/dafeiyu-character-cards/tree/005e178da3ba4ca84a4aa084b749cfff1a85b18a) |
| Mieksido/surfcore | `0ce8580048d3dddb21860114edb8b115d5d79d1e` | 参考群友决定、结束后留下续聊线索、衰减卡与全量卡分离，以及主动意图选择 QQ 或桌宠载体。本项目独立实现 OneBot 协议连接。 [仓库与许可说明](https://github.com/Mieksido/surfcore/tree/0ce8580048d3dddb21860114edb8b115d5d79d1e) |
| oceanbase/powercontext | `901247c5ffc5876501f316e9a90fd3890fc53bd6` | 参考按 Scope 拆分记忆、从有效记忆回到来源证据，以及只给模型相关的当前上下文。Q-PET 使用本机文件保存每个范围的工作卡与来源记录。 [项目与 Apache-2.0 许可](https://github.com/oceanbase/powercontext/tree/901247c5ffc5876501f316e9a90fd3890fc53bd6) |
| Mieksido/surfpet | `d825d236a2afb760c15b9332eee3a8ccad1958a4` | 补充参考 SurfCore 所列外置 Electron 分身的文字、语音和气泡回复方式。Q-PET 自己的 Electron 主进程与界面包含在本仓库。 [分身项目](https://github.com/Mieksido/surfpet/tree/d825d236a2afb760c15b9332eee3a8ccad1958a4) |
| farion1231/cc-switch | `2932fb412c671f57380f452ade32222011cc8862` | 参考获取模型目录按钮及选中模型的交互。Q-PET 后端从绑定的本机代理读取模型 ID，并保留当前选择。 [模型获取与选择实现](https://github.com/farion1231/cc-switch/tree/2932fb412c671f57380f452ade32222011cc8862/src/components/providers/forms) |

DeepSeek-Pet 将参考角色设计署名给 **@ZipZipPipe**，将原版 dsh-pet 相关成果署名给 **@宇宙之外的浩瀚宇／PC2005-cloud**，将余额挂件相关成果署名给 **@月匠**。 [上游的分项署名](https://github.com/nanonocturne-altago/DeepSeek-Pet/blob/addffb8b60a4953faa94fe1e0b6d28db1c832b75/README.md)

另一个人设参考来自用户提供的 `xiaojingyu/prompt.txt` 与 `xiaojingyu/persona.json`，原卡标注作者为「QQ Agent 内置」。本项目据此另写本地台词，在 `panel/persona/q-pet.json` 中维护称呼、动作回应和认真话题的语气。

各作者保留其代码、角色和素材的权利。该角色的公开再分发与商用授权尚未核实。仓库目前公开可见；仓库可见性本身不授予角色、素材的再分发或商用权利。本次一体化改动保留上述署名，不把上游组件的代码许可证套用于角色素材，也不替原作者重新授权。

图集遵循 OpenAI Pets `create-pet` v2 规范，动作使用本次生成的姿势，以 Pillow 分帧并导出为无损 WebP。 [OpenAI Pets](https://learn.chatgpt.com/docs/pets) · [Pillow](https://github.com/python-pillow/Pillow)

本机 Agent 使用现有 pi 的非交互 JSON 接口及 Codex CLI 的临时执行接口。本项目实现了当轮模型协议转换、独立启动和记忆传递。Agent 可执行程序由各自的安装来源提供。 [pi CLI](https://github.com/earendil-works/pi) · [Codex CLI](https://developers.openai.com/codex/cli/reference/)

## 模型、运行库与语音

- Q-PET 的角色网格、参数、动作、表情与纹理由本项目制作。模型导出使用 Ayatsuri2D 提交 `170d889986ede267ace09ee388bca05c8788f9b7` 的 `ayatsuri-format`、`ayatsuri-core`、`ayatsuri-import` 和 `openmoc3`，这些 crate 采用 MIT 许可。 [项目许可说明](https://github.com/Ayatsuri2D/ayatsuri_2d/blob/170d889986ede267ace09ee388bca05c8788f9b7/LICENSING.md)
- 面板渲染采用 PixiJS 6.5.10 和 pixi-live2d-display 0.4.0。对应的 MIT 许可文本与浏览器运行库保存在 `panel/www/vendor/`。 [PixiJS](https://github.com/pixijs/pixijs/tree/v6.5.10) · [pixi-live2d-display](https://github.com/guansss/pixi-live2d-display/tree/v0.4.0)
- Live2D Cubism Core 为用户另行取得的官方文件，按其 SDK 条款使用。本机开发验证使用了官方 Core，Hiyori 样例另用于兼容性测试。分发本项目时应按角色、SDK 及各组件自己的授权处理。 [官方 SDK](https://www.live2d.com/en/sdk/download/web/) · [Live2D 发行许可](https://www.live2d.com/en/sdk/license/) · [Hiyori 样例许可](https://github.com/Live2D/CubismWebSamples/blob/b1de66b0b1f1cb881d95fb6158622aeb6a2827bd/LICENSE.md)
- 语音由用户电脑的 Windows SAPI 音色实时合成。仓库不含录音或音色包，也没有可转授的语音商用或再分发许可。对外分发或商用合成音频须取得所用音色允许该用途的授权。 [Microsoft SAPI](https://learn.microsoft.com/en-us/previous-versions/windows/desktop/ms723602(v=vs.85))
- Electron 使用官方 `45.5.0` 发行版及其随附的第三方声明。OneBot 的群消息按 v11 消息段发送，文中提到的 SurfCore 配套服务与第三方 QQ 登录器均由各自作者维护。 [Electron 发行版](https://github.com/electron/electron/releases/tag/v45.5.0) · [OneBot v11 协议](https://11.onebot.dev/)

## 高清姿势与桌面渲染

Q-PET 使用 Real-ESRGAN AnimeVideo V3 离线处理自有姿势。推理网络对应 Real-ESRGAN 提交 `a4abfb2979a7bbff3f69f58f58ae324608821e27` 的 SRVGGNetCompact，权重来自官方 v0.2.5.0 发布，SHA-256 为 `b8a8376811077954d82ca3fcf476f1ac3da3e8a68a4f4d71363008000a18b75d`。运行桌宠使用预制的透明 WebP。BSD-3-Clause 授权文本随源码提供，角色素材沿用本文件上方的署名和使用范围。[模型与发行记录](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0) · [上游许可证](sources/Real-ESRGAN-LICENSE.txt)

## QQ 与动作流程参考（2026-11-29）

| 上游 | 核对的实现 | Q-PET 中的应用 |
| --- | --- | --- |
| [SurfCore 收尾规划](https://github.com/Mieksido/surfcore/blob/0ce8580048d3dddb21860114edb8b115d5d79d1e/src/action-planner.js) | 区分发送结果与结束一轮的决定 | 分条消息经网关确认后再保存续聊线索，各群独立处理 |
| [MaiBot 焦点决策](https://github.com/Mai-with-u/MaiBot/blob/edf42446f123149c57fc79765dd5a8b004b8524c/prompts/en-US/instructions/planner/focus/planner_action_judge_focus.prompt) | 用会话来源约束回复目标，目标不清楚时等待 | 同群说话人、点名与引用决定本轮是否加入，本人和群记忆各自取用 |
| [NoneBot OneBot 11](https://github.com/nonebot/adapter-onebot/blob/8e0d1145a7106f0c4e2b383e39e5bcf1dfd1d86d/nonebot/adapters/onebot/v11/bot.py) | 回复与提及识别 | 同群已确认发送的消息可识别为引用自己，数组和 CQ 码分别处理 |
| [OneBot 通知规范](https://github.com/botuniverse/onebot-11/blob/d4456ee706f9ada9c2dfde56a2bcfc69752600e4/event/notice.md) · [消息段规范](https://github.com/botuniverse/onebot-11/blob/d4456ee706f9ada9c2dfde56a2bcfc69752600e4/message/segment.md) | 拍一拍事件、回复与图片消息段 | 核对账号与目标，八张本地角色贴图可单独发送 |
| [OpenCV DIS 光流](https://docs.opencv.org/4.x/de/d4f/classcv_1_1DISOpticalFlow.html) | 稠密位移场估算 | 离线双向追踪原稿，检查每对姿势过渡中的三角形，驱动 4K 中间帧 |

## 一体化运行组件与致谢

本版纳入六份固定上游源码，并实现源码构建、统一目录、集中模型配置和实际的双向协作调用。以下核心能力由上游实现；Q-PET 的协作层保留原项目结构、许可证与管理功能，安装器默认构建本仓库中的源码。实际版本、完整提交、运行工具版本及下载校验值以 [components.lock.json](deploy/components.lock.json) 和 [UPSTREAMS.md](third_party/UPSTREAMS.md) 为准。

| 上游与维护团队 | 整合方式与许可记录 |
| --- | --- |
| [LuckyLilliaBot / LuckyLilliaDev](https://github.com/LuckyLilliaDev/LuckyLilliaBot) | 默认构建核心源码，以受管 Node 运行，GPL-2.0；可选 Release 模式才使用官方 Desktop 包，其独立许可边界另行保留 |
| [NTQQ 协议插件 / LuckyLilliaDev](https://github.com/LuckyLilliaDev/lucky-lillia-plugin-ntqq-protocol) | 原生 / 直连协议插件与文件上传动作，GPL-2.0；Auth Token 与原生组件要求由上游决定 |
| [OneBot11 插件 / LuckyLilliaDev](https://github.com/LuckyLilliaDev/lucky-lillia-plugin-onebot11) | 正向与反向 OneBot v11 WebSocket，GPL-2.0 |
| [AstrBot / AstrBotDevs](https://github.com/AstrBotDevs/AstrBot) | 完整 Agent、插件、WebChat、附件及延迟输出，在独立 Python 3.12 工具环境运行，AGPL-3.0-or-later |
| [MaiBot / Mai-with-u](https://github.com/Mai-with-u/MaiBot) | 原生会话、人格、MessageGateway、工具与文件服务，在独立 Python 3.13 工具环境运行，GPL-3.0 |
| [MaiBot-SnowLuma-Adapter / MaiBot 团队](https://github.com/Mai-with-u/MaiBot-SnowLuma-Adapter) | 安装为 MaiBot 官方 OneBot 插件；其 `_manifest.json` 声明 GPL-v3.0-or-later，声明原文随本仓库保留 |
| [uv / Astral](https://github.com/astral-sh/uv) | 取得和隔离 Python 工具环境，MIT / Apache-2.0 |
| [Git for Windows](https://github.com/git-for-windows/git) | 私有 MinGit 运行环境，用于源码构建与上游插件安装；保留官方包完整许可文件 |
| [FFmpeg](https://ffmpeg.org/) / [Gyan builds](https://github.com/GyanD/codexffmpeg) | 私有 FFmpeg/ffprobe，供实际音视频转换与探测；来源及原许可副本在 third_party |

感谢这些维护者提供 QQ 协议适配、插件生态、群聊人格、运行环境和文档，也感谢 [OneBot](https://github.com/botuniverse/onebot-11)、[Node.js](https://nodejs.org/)、[.NET](https://dotnet.microsoft.com/)、[Python](https://www.python.org/) 与 [Electron](https://www.electronjs.org/) 社区。统一目录和进程管理之外，MaiBot 的 MessageGateway 与 Tool、AstrBot 完整 Agent API 和 Q-PET 受限工具组成实际调用链。各组件保持独立运行环境与数据库；上游项目没有因此成为 Q-PET 原创代码。

每周维护会核对固定上游来源、保留 Q-PET 的集成补丁与原有署名，并将许可变化交由人工审核。维护报告、版本锁、源码快照记录和补丁说明共同区分上游原版与本项目修改；自动合并不改变上游的许可或作者归属。流程见 [UPSTREAM-UPDATES.md](UPSTREAM-UPDATES.md)，集成改动见 [third_party/PATCHES.md](third_party/PATCHES.md)。

固定提交、原许可证链接、逐包 SHA-256、保存的许可证副本和 Desktop 包授权边界详见 [third_party/UPSTREAMS.md](third_party/UPSTREAMS.md)。本仓库没有重新托管腾讯 QQ、LLBot Desktop 二进制、Live2D 专有 Core 或使用者的密钥、登录态和聊天记录；安装器按来源取得所需组件。将来若制作离线整包或修改上游代码分发，需另行满足对应许可的源码提供、署名和其他条件。
