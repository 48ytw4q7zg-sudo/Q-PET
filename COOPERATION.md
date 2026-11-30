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
8. Q-PET 写入发送前记录，重新检查权限和实际登录账号，调用 LLBot。普通消息保存实际 `message_id`，普通文件保存实际 `file_id`；整批动作都获得对应回执后才记为 `sent` 并回传给 MaiBot。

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
| `sent` | QQ 的全部动作获得对应消息／文件回执；桌面则表示已提交显示 |
| `failed` | 操作明确失败；可能已经完成部分动作，页面保留其回执与诊断 |
| `uncertain` | 某一步可能已发送但未获得可靠确认；保留已确认部分，不自动重放 |

统一组件页显示实际协作状态、近期入站/工具/出站记录和 QQ 回执。Q-PET 任务卡也显示近期协作操作。记录不包含原始密钥或模型推理内容。

## 会话、去重与生命周期

会话以账号、群/私聊类型及目标 ID 区分；桌面另用独立范围。桥接方只能绑定由可信入口事先登记的会话。修改授权范围后，入站与出站均重新检查；机器人 QQ 与网关实际 self_id 不一致时禁止发送。

协作记忆保存在 Q-PET 数据目录的 `social/cooperation`，按上述完整会话身份区分。旧版本人卡和群档案保留在原处，不自动导入新的协作上下文；更换主人 QQ 或机器人账号不会把旧账号记忆交给新会话。已授权的协作桌面、主人私聊和群记忆可在「连接与记忆」的记忆范围选择器中查看和遗忘。发送失败或回执不确定的内容不会记成已发送回复。

出站采用发送前落盘，相同 deliveryId 和相同内容返回既有结果；同 ID 改内容会拒绝。混合消息逐动作保存 `receipts`、`completedActions` 和 `totalActions`。崩溃时的 sending 恢复为 uncertain，已确认的回执仍保留。事件与已完成结果使用有上限的滚动记录，未确认/进行中的记录不随意重发；这是有限窗口去重，不宣称无限历史全局幂等。

Q-PET 的主动发言调度检查时段、空闲、冷却和该会话近期意图；MaiBot 模式通过原生 `ctx.maisaka.proactive.trigger` 接收主动意图。不要在同范围另建重复上游发送定时器。协作模式关闭旧 AstrBot 反向 QQ 入口和 MaiBot 原 OneBot 直连，保留这些源码和非协作群分工模式供兼容。

## 媒体与功能扩展

桥接保留文本、引用、提及、QQ 表情以及可转换的图片/语音；出站接受受限的 OneBot 消息段与有大小限制的媒体。任意本机路径、未知段或超限数据会失败，不会伪装成发送成功。桌面可预览图片、手动播放音视频及下载文件；QQ 接收图片/record/video 消息段，也支持普通群文件和主人私聊文件。完整原生插件和管理功能继续保留，可在上游页面配置。

普通文件由 `upload_group_file`／`upload_private_file` 动作发送，传入已规范化的 `base64://` 内容与文件名。当前 NTQQ 在上传及文件消息发送完成后返回 `{file_id}`；Q-PET 将它存为 `kind=file` 的独立回执，包含动作、账号和目标，不伪造 `message_id`。MaiBot 纯文件成功返回空 `external_message_id`，实际文件回执在 metadata 中；AstrBot 回调也保留 `fileReceipts`，旧 `receipt` 字段可为 null。

单个媒体最大 4 MiB、合计 5 MiB。含文件投递的 60 秒预算覆盖排队、媒体规范化及全部顺序动作。失败或超时后不自动重发整批，调用方可按同一 deliveryId 查询已有结果。MaiBot 原生 `file_ref` 仅能读取当前受管实例对应的本机传输端点，下载链接和令牌不会进入 QQ 参数。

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

CoreChecks 使用真实生产协调器和独立 HTTP/WebSocket 对端测试完整协议、实际 OneBot 回执、SSE、去重、失败和权限；Python 测试导入真实固定 SDK 和真实 aiohttp 服务，宿主 RPC 对端使用可控测试实例。

`QqFileChecks` 另外通过真实 WebSocket 客户端验证群／私聊文件动作、文件字节、实际 typed `file_id`、延迟回调、混合投递的部分进度、排队取消、丢失回执和重复请求。OneBot 响应来自测试端，不能当作真实账号已经上传的证明。

Windows 完整安装任务还执行四个运行测试：未配置 QQ 账号的实际 LLBot 管理页和本地插件、实际安装的 AstrBot Agent、实际安装的 MaiBot Host，以及 `tools/suite/tests/smoke_cooperative_runtime.py` 的三进程桌面链路。最后一项只用本机服务模拟模型供应商，Q-PET、MaiBot、AstrBot、内部接口、会话绑定和出站记录均为实际实现；从 `/api/talk` 输入，要求查询工具经过 AstrBot 返回 MaiBot，最终写入真实桌面气泡和发送记录。命令及分层测试范围见 [integrations/README.md](integrations/README.md)。

独立的 Ubuntu 任务提前验证实际 MaiBot 后端、Host 与 SDK 调用，避免等所有前端构建完才发现工具参数不匹配。该任务构建本地后端 wheel，并使用固定版本的已发布 Dashboard；完整 Windows 安装任务仍负责验证本地 Dashboard 的构建与安装。

这些测试不使用 QQ 登录态，不证明维护者账号已发送消息，也不替代你的真实供应商与 Windows 登录重启验收。`--load-only` 和 `--prepare-only` 只检查加载或准备步骤，不代表完整运行链已通过。

## 上游更新怎样保持协作

每周维护以固定的旧上游源码、当前 Q-PET 源码及新稳定源码做三方合并，保留 MaiBot 可信工具上下文、主动调度及 AstrBot 延迟回传等补丁。发生冲突或许可／构建要求变化时停止自动导入；候选必须通过同一套完整源码安装和实际运行测试。合并成功只更新 GitHub 源码，本机需重新运行安装器。计划、维护报告与操作步骤见 [UPSTREAM-UPDATES.md](UPSTREAM-UPDATES.md)。
