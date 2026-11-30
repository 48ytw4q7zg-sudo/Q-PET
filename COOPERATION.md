# Q-PET 协作运行与验收

## 运行边界

协作模式使用仓库中的 Vendor 构建，Q-PET 是 QQ 的唯一入口和发送出口。LLBot 是 QQ 传输；MaiBot 保留原生会话、人格、Planner、Replyer 和插件系统；AstrBot 调用完整 Agent API，包含用户实际启用的插件、工具和知识库。各程序仍有自己的进程与依赖，均由同一安装器构建和管理。

源代码在 `vendor/`，Q-PET 自有桥在 `integrations/`，协调器在 `panel/Integration/`。协议字段见 [contracts/cooperation-v1.schema.json](contracts/cooperation-v1.schema.json)。安装与账号配置见 [INSTALL-WINDOWS.md](INSTALL-WINDOWS.md)。

## 一条消息经过哪里

1. `QqBridge` 接收真实 OneBot 事件，核对机器人账号、私聊主人或群白名单，保留消息 ID、作者、引用、提及和消息段。
2. `SocialEngine` 根据所选对话引擎进入本地对话或 `CompanionOrchestrator`。
3. MaiBot 模式向桥插件 `POST /bridge/v1/events` 投递。插件用真正的 `ctx.chat.open_session` 和 `ctx.gateway.route_message` 进入上游流程；返回 `accepted` 后释放 QQ 接收队列。
4. MaiBot 可以不答、合并消息、分句或调用 `qpet_lookup`。该工具的模型参数只有查询内容，会话与工具调用 ID 由宿主可信上下文注入。
5. 查询经 Q-PET 的 `/bridge/v1/tools/astrbot` 调 AstrBot `POST /api/v1/chat`。认证用户名绑定内部 API Key ID，各聊天范围有稳定、不同的 AstrBot 会话 ID。
6. AstrBot 的 SSE 按事件解析最终正文和 `attachment_saved`；附件通过有鉴权的 `/api/v1/file` 读取，不采用 SSE 中任意路径。推理和工具参数不会拼成 QQ 回复。断流、取消或不完整流会报告失败并尝试停止远端任务，不会自动重试已经可能产生副作用的工具。
7. 工具结果返回 MaiBot 继续处理；原生 MessageGateway 的出站回调把生成内容交回 Q-PET。
8. Q-PET 写入发送前记录，重新检查权限和实际登录账号，调用 LLBot。普通消息以实际 `message_id`、普通文件以对应上传动作的实际 `file_id` 确认；全部动作获确认后才记为 `sent` 并回传给 MaiBot。

桌面会话使用固定独立范围 `desktop / desktop / qpet`，不需要 QQ 登录。出站文字通过桌宠气泡和会话历史显示。直接选择 AstrBot 时，Q-PET 调其完整 Agent 并通过同一个发送器回传。

## 双向工具

AstrBot 插件注册 `qpet_get_state`、`qpet_suggest_action` 与 `qpet_read_url`。工具从 AstrBot 真实事件上下文解析 `webchat!api_key:<key_id>!<session_id>`，再由 Q-PET 检查该会话是否已登记。模型不能自由填写另一个群号或另一个会话来读取记忆。网址工具默认启用，可由统一页关闭；它读取明确的公开网址并返回来源，拒绝私网、凭据地址、非公开 DNS 结果和不安全重定向，不声称提供搜索引擎。

允许的桌宠动作：`doze`、`stretch`、`coffee`、`inspect`、`snack`、`blush`、`cube`、`surprise`。动作会进入 Q-PET 状态轮询，驱动真实渲染器。减少动效设置仍然生效。

共同人格模板是 `personas/qpet.json`。生成器把默认人格写入受管的 MaiBot 和 AstrBot；以后用户改过的人格不由 API 配置覆盖。数据库不合并，内部状态工具只提供当前授权会话的摘要。

## 接口、鉴权与状态

| 服务 | 默认位置 | 用途 |
| --- | --- | --- |
| Q-PET 浏览器面板 | 启动时分配的回环端口 | 带来源检查的用户设置和状态界面 |
| Q-PET 内部桥 | `http://127.0.0.1:17670` | 独立 Bearer 鉴权、会话登记、工具与出站回调 |
| MaiBot 桥插件 | `http://127.0.0.1:17671` | 受鉴权的入站投递和 proactive 请求 |
| AstrBot | `http://127.0.0.1:6185` | 原生管理页及 chat-only OpenAPI |
| LLBot | 管理 `3080`，OneBot `6700` | 原生管理与 QQ 传输 |
| MaiBot | `http://127.0.0.1:8001` | 原生管理页 |

内部桥与浏览器面板完全分开。`X-Q-Pet-Bridge` 之类的任意请求头不能绕过面板的来源保护。内部请求拒绝浏览器 Origin，校验独立随机令牌。令牌及自动生成的 AstrBot chat key 位于 `.runtime`，公开状态接口不会返回秘密。

| 状态 | 含义 |
| --- | --- |
| `accepted` | MaiBot 已接纳事件，之后可能回复，也可能沉默 |
| `tool_completed` | AstrBot 工具流程完成，结果可交回 MaiBot |
| `sending` | 发送前已写入记录，正在等待网关回执 |
| `sent` | QQ 全部消息/文件动作已取得对应的实际 `message_id`/`file_id`；桌面则表示已提交显示 |
| `failed` | 本次操作失败，页面显示诊断 |
| `uncertain` | 可能已投递或已发送，但没有可靠确认，不自动重放 |

统一组件页显示实际协作状态、近期入站/工具/出站记录和 QQ 回执。Q-PET 任务卡也显示近期协作操作。记录不包含原始密钥或模型推理内容。

## 会话、去重与生命周期

会话以账号、群/私聊类型及目标 ID 区分；桌面另用独立范围。桥接方只能绑定由可信入口事先登记的会话。修改授权范围后，入站与出站均重新检查；机器人 QQ 与网关实际 self_id 不一致时禁止发送。

协作记忆保存在 Q-PET 数据目录的 `social/cooperation`，按上述完整会话身份区分。旧版本人卡和群档案保留在原处，不自动导入新的协作上下文；更换主人 QQ 或机器人账号不会把旧账号记忆交给新会话。已授权的协作桌面、主人私聊和群记忆可在「连接与记忆」的记忆范围选择器中查看和遗忘。发送失败或回执不确定的内容不会记成已发送回复。

出站采用发送前落盘，相同 deliveryId 和相同内容返回既有结果；同 ID 改内容会拒绝。整批附件通过规范化与限额校验后，逐动作持久保存 `receipts`、`completedActions` 和 `totalActions`，保存确认结果后才发送下一项。崩溃时的 sending 恢复为 uncertain，已确认的文件 ID 和进度仍可查询。事件与已完成结果使用有上限的滚动记录，未确认/进行中的记录不随意重发；这是有限窗口去重，不宣称无限历史全局幂等。

Q-PET 的主动发言调度检查时段、空闲、冷却和该会话近期意图；MaiBot 模式通过原生 `ctx.maisaka.proactive.trigger` 接收主动意图。不要在同范围另建重复上游发送定时器。协作模式关闭旧 AstrBot 反向 QQ 入口和 MaiBot 原 OneBot 直连，保留这些源码和非协作群分工模式供兼容。

## 媒体与功能扩展

桥接保留文本、引用、提及、QQ 表情以及可转换的图片/语音；出站接受受限的 OneBot 消息段与有大小限制的媒体。桌面可预览图片、手动播放音视频及下载文件；QQ 图片/record/video 使用消息接口，普通文件使用 LLBot 的 `upload_group_file` 或 `upload_private_file`。即时 AstrBot 回复、MaiBot 调用 AstrBot 得到的文件、MaiBot 文件出站及 AstrBot 延迟任务共用这条出口。完整原生插件和管理功能继续保留，可在上游页面配置。

发送前会准备整条消息的附件，单个最多 **4 MiB**、合计 **5 MiB**，拒绝空文件、任意本机路径、未知段及超限数据。公开 HTTP(S) 地址经 DNS/IP 与重定向检查后转为有界字节。MaiBot 的 `file`/`fileurl` 可提供受限 base64 或公开地址；原生 Host 文件则必须来自已登记会话的 `file_ref`。固定版本 Host 先按真实 `message.session_id` 检查文件归属，再签发短时下载票据。桥只接受统一配置的本机 Host 文件传输端点，禁止重定向，核对大小与 Host 提供的 SHA-256，最后转为 base64；票据、Host 引用和磁盘路径不会交给 QQ。

混合内容按原顺序拆成动作：例如“文字 → 文件 → 文字”依次调用消息接口、文件上传接口、消息接口。每个动作发送前再次检查当前授权、机器人账号和原收件目标。收到失败、取消或未确认回执后，停止后续动作；已有部分成功时整次投递显示 `uncertain`，保留已确认的逐项回执，不自动重发整条消息。

桥响应的 `receipts` 列表保留每个动作的 `action`、`status` 及对应 `messageId` 或 `fileId`；文件还带安全文件名。原 `qqMessageId`（AstrBot 响应中的 `receipt`）保持兼容，纯文件发送时可以为空。`file_id` 不能当成可引用的 QQ `message_id`；MaiBot 的纯文件结果不提供平台消息 ID，也不把 Host 内部 ID 写入平台消息索引，真实文件回执放入元数据。LLBot 回执表示发送动作已成功，不表示对方已经下载或阅读。文件投递使用有界等待，调用超时后依然按原 deliveryId 查询、去重，不重新生成或重跑工具。

统一页的 `capabilities` 可以显式配置视觉、STT、TTS、embedding；默认保留原生值。`persona` 可以显式同步共用角色，或保留原生编辑。具体公网网址读取由自带工具完成，搜索引擎和其他第三方服务仍需要对应服务。参见 [能力矩阵](CAPABILITIES.md)。

AstrBot 原生延迟输出通过独立 `POST /bridge/v1/astrbot/deliveries` 回到已登记会话；活动 SSE 存在时不重复回调。持久投递队列在超时后查询 `GET /bridge/v1/astrbot/deliveries/{deliveryId}?sessionId=...`，只在确认原 ID 不存在时重投同一内容，不重新生成或执行 Agent。输出仍经过当前范围授权、媒体限制和统一发送回执。

## 自动验证

```powershell
dotnet run --project .\panel\tests\CoreChecks\CoreChecks.csproj -c Release --no-launch-profile
python -m unittest discover -s .\tools\suite\tests -p "test_*.py" -v
python -m unittest discover -s .\tools\tests -p "test_suite_*.py" -v
# 下列插件测试需要真实 maibot-plugin-sdk==2.23.0 和 aiohttp。
python -m unittest discover -s .\integrations\tests -p "test_*.py" -v
```

CoreChecks 使用真实生产协调器和独立 HTTP/WebSocket 对端测试完整协议、消息/文件回执、群聊/主人私聊、混合动作顺序、SSE、延迟投递、重启去重、失败、取消和权限；Python 测试导入真实固定 SDK 和真实 aiohttp 服务，验证 Host 文件票据、字节与校验值、禁止重定向、大小限制及回执传播，宿主 RPC 对端使用可控测试实例。

`QqFileChecks` 另外通过真实 WebSocket 客户端验证群／私聊文件动作、文件字节、实际 typed `file_id`、延迟回调、混合投递的部分进度、排队取消、丢失回执和重复请求。OneBot 响应来自测试端，不能当作真实账号已经上传的证明。

Windows 完整安装任务还执行四个运行测试：未配置 QQ 账号的实际 LLBot 管理页和本地插件、实际安装的 AstrBot Agent、实际安装的 MaiBot Host，以及 `tools/suite/tests/smoke_cooperative_runtime.py` 的三进程桌面链路。最后一项只用本机服务模拟模型供应商，Q-PET、MaiBot、AstrBot、内部接口、会话绑定和出站记录均为实际实现；从 `/api/talk` 输入，要求查询工具经过 AstrBot 返回 MaiBot，最终写入真实桌面气泡和发送记录。命令及分层测试范围见 [integrations/README.md](integrations/README.md)。

独立的 Ubuntu 任务提前验证实际 MaiBot 后端、Host 与 SDK 调用，避免等所有前端构建完才发现工具参数不匹配。该任务构建本地后端 wheel，并使用固定版本的已发布 Dashboard；完整 Windows 安装任务仍负责验证本地 Dashboard 的构建与安装。

这些测试不使用 QQ 登录态，不证明维护者账号已发送消息，也不替代你的真实供应商与 Windows 登录重启验收。`--load-only` 和 `--prepare-only` 只检查加载或准备步骤，不代表完整运行链已通过。

## 上游更新怎样保持协作

每周维护以固定的旧上游源码、当前 Q-PET 源码及新稳定源码做三方合并，保留 MaiBot 可信工具上下文、主动调度及 AstrBot 延迟回传等补丁。发生冲突或许可／构建要求变化时停止自动导入；候选必须通过同一套完整源码安装和实际运行测试。合并成功只更新 GitHub 源码；本机在 **统一组件 → 整套与组件更新** 预览并确认 **整套稳定**，才会构建、备份和切换 Q-PET 与全部组件。尚未安装新升级协议的旧版需要一次新版安装器引导；手动安装仍可用于修复。计划、外置数据目录限制、维护报告与操作步骤见 [UPSTREAM-UPDATES.md](UPSTREAM-UPDATES.md)。


## AstrBot 原生 QQ 事件插件（按需启用）

用源码版安装，在 **统一组件 → 对话与工具** 选择 **统一协作** 并勾选 **启用 AstrBot 原生 QQ 事件插件**。同时启用 QQ，填已登录的 LLBot 机器人 QQ、允许的主人 QQ 和协作群，保存设置并启动。默认关闭；开启后仍可选择任意对话引擎。只安装、启用你信任的 AstrBot 插件。

- Q-PET 仍是唯一的 QQ 正向 OneBot v11 客户端；LLBot 的可信连接控制事件确认账号后，才允许该账号的常规群聊或主人好友私聊进入桥接。有权限的群与主人分别核验，未经授权的群、私聊、其他 bot 身份及自身回显不转发。
- 首批事件为纯文本或带普通 @ 的消息、戳机器人、授权群的正常入群及主动退群。插件可用原生 `AiocqhttpMessageEvent`、`raw_message` 和 AIOCQHTTP 过滤器。含其他消息段、加好友/加群请求、管理/封禁、账号状态和其他通知不会转发。
- 每个事件可通过 `event.send` 或同一目标的纯文本 OneBot 发送方法回复一次。回复不接受目标参数、CQ 命令、图片、文件、群发、成员查询、管理操作及脱离已授权事件的定时跨会话发送。QQ 回执必须由现有 Q-PET 发送器取得；状态不确定不自动补发。插件桥接不额外启动 AstrBot Agent，原有对话路线不变。
- 第三方 Python 插件仍在本机 AstrBot 进程内运行，这个事件和发送范围约束不是操作系统沙箱。普通插件的文件、网络权限不由此开关更改。完全依赖 QQ 协议客户端、原生媒体、管理 API 或第二条 WebSocket 的插件不在兼容范围。
