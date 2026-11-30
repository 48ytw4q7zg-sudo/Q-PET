# Q-PET 组件协作实现

这部分包含运行中的协议客户端、两个上游插件和回归测试。使用根目录默认的 `Install-QPetSuite.cmd`，安装器从 `vendor/` 构建上游并把桥接插件部署到受管实例。独立的官方发布包不包含这里需要的 MaiBot Host 补丁，因此配置器和运行时都会拒绝在 Release 安装中启用协作模式。

## 实际调用链

选择 **MaiBot** 对话引擎时：

1. Q-PET 接收桌面输入，或通过 LLBot OneBot 接收已授权的 QQ 事件。
2. Q-PET 先登记账号与会话范围，再通过独立的本机 HTTP 服务投递 MaiBot 插件。
3. 插件调用 SDK 的 `chat.open_session`，把 Host 返回的真实 `session_id` 绑定到 Q-PET，再调用 `gateway.route_message`。返回 `accepted` 只表示 Host 接纳消息。
4. MaiBot 按完整的 Maisaka 流程决定何时回复、是否调用工具和如何分句。`qpet_lookup` 只有 `query` 一个模型参数；它按上游机制作为延迟工具，通过 `tool_search` 发现并加载定义，再由 Planner 调用。会话信息由本仓库的 Host 补丁强制注入，插件不相信模型填写的群号或会话号。
5. 查询工具通过 Q-PET 调用 AstrBot `POST /api/v1/chat`，经过 AstrBot 的完整 Agent 和已配置的插件工具。客户端按 SSE 事件读取正文，排除推理、工具参数和结果控制事件。
6. 工具资料返回 MaiBot，之后通过注册的双工 `MessageGateway` 提交最终消息。
7. Q-PET 的发送队列先持久化投递记录，再调用真正的 OneBot 发送器。普通消息需要实际 `message_id`，普通文件需要实际 `file_id`，整批全部确认后才记录 `sent`。只有真实消息 ID 会通过 `message_id_echo` 更新 MaiBot 的引用映射；文件 ID 单独保留。

选择 **AstrBot** 对话引擎时，Q-PET 直接调用同一完整 Agent API，最终仍通过统一发送队列。选择 **Q-PET** 时使用 Q-PET 既有的本机代理 / pi / Codex 路线；该路线没有额外的 `qpet_lookup` 工具链。

桌面对话使用 `platform=qpet_desktop`、`account_id=qpet`、私聊对象 `desktop`。QQ 使用实际机器人账号和独立的群聊/主人私聊范围；所有桥接会话的路由 `scope` 为 `qpet-cooperation`。桌面对话不要求安装或登录 QQ。

## 真实监听与鉴权

| 服务 | 默认地址 | 职责 |
| --- | --- | --- |
| Q-PET 内部协作服务 | `http://127.0.0.1:17670` | 绑定会话、统一发送、AstrBot 工具、受限桌宠状态和动作 |
| MaiBot 插件 HTTP 服务 | `http://127.0.0.1:17671` | 接收已授权事件或主动任务 |
| AstrBot 完整 Agent API | `http://127.0.0.1:6185/api/v1/chat` | 完整 Agent、工具执行、SSE 输出 |

两个协作服务只监听 IPv4 回环地址。它们要求私有 `Authorization: Bearer ...` 令牌，并拒绝携带浏览器 `Origin` 的请求。协作服务与面板服务分开，原有面板的浏览器校验不因插件接入而放宽。

插件从 `Q_PET_SUITE_CONFIG` 指向的 `config/suite.json` 读取实际端口、令牌和授权范围。受管启动器会传入这个路径。更改监听端口后应由统一页面应用配置并重启受管组件；更换白名单和凭据会在后续请求中重新读取。

`contracts/cooperation-v1.schema.json` 记录请求体。主要端点如下：

| 接收方 | 方法及路径 | 含义 |
| --- | --- | --- |
| Q-PET | `POST /bridge/v1/handshake` | 协议确认和 MaiBot 心跳 |
| Q-PET | `POST /bridge/v1/streams/bind` | 将真实 MaiBot stream 绑定到已登记范围 |
| Q-PET | `POST /bridge/v1/deliveries` | 提交消息段，等待实际发送回执 |
| Q-PET | `GET /bridge/v1/deliveries/{deliveryId}` | 查询既有投递状态，不重发 |
| Q-PET | `POST /bridge/v1/astrbot/deliveries` | AstrBot 原 SSE 结束后的延迟输出，按已登记 session 找目标 |
| Q-PET | `GET /bridge/v1/astrbot/deliveries/{deliveryId}?sessionId=...` | 延迟投递回执；发送结果不确定时只查询，不重跑 Agent |
| Q-PET | `POST /bridge/v1/tools/astrbot` | 对当前已绑定会话执行 AstrBot Agent |
| Q-PET | `GET /bridge/v1/pet/state?sessionId=...` | 读取当前 AstrBot 会话允许的角色状态/摘要 |
| Q-PET | `POST /bridge/v1/pet/actions` | 请求已实现的桌宠动作 |
| Q-PET | `GET /bridge/v1/status` | 有限的状态与任务回执，不返回聊天内容或密钥 |
| MaiBot | `POST /bridge/v1/events` | 接收 `message` 或 `proactive` 事件 |

AstrBot 使用 `username=api_key:<key_id>` 对齐 API Key 身份与停止接口的所有者检查。角色工具从 Host 的 `webchat!api_key:<key_id>!<session_id>` 上下文中提取真实会话，参数里没有可让模型自行选择的群号。请求超时、取消或 SSE 中断时会调用官方停止接口；不能确认停止时会明确报告，不自动重试工具。

## 消息格式和当前范围

MaiBot 的入站转换保留文本、@、引用消息 ID、QQ 表情描述、图片和语音二进制。图片/语音读取限于受限大小的内联 base64 或 QQ CDN，不读取任意本地文件。出站支持文本、单独 @、引用、图片、动画表情、原生 QQ 表情，以及 Host 提供的语音和 HTTP(S) 媒体 URL；最终仍由 OneBot 校验与发送。`@全体` 被拒绝。

普通文件输出经 `upload_group_file` 或 `upload_private_file` 执行。文件段先规范化为受限的内联字节，最终发送器不接受本机文件路径；NTQQ 负责自身的临时文件、上传及文件消息发送。MaiBot 原生 `FileComponent` 的 base64 字节可直接转换；`file_ref` 仅允许下载当前实例端口下、符合宿主路径格式的本机传输 URL，拒绝重定向且不携带桥接 Authorization。下载后只有字节和名称交给 Q-PET。

转发合集、群管理及其他上游特有消息操作仍需各自原生平台入口。未知入站段会明确显示类型说明，未知出站段会报告失败。视觉/STT/TTS/embedding 可在统一页显式选择，默认保留原生；模型能否处理这些类型取决于实际服务。

直接 AstrBot 对话支持文字和附件输入、SSE 正文及附件输出；图片/语音/视频可回到桌面及 QQ 消息出口，普通文件可下载到桌面或发送至授权 QQ 群／主人私聊。只有媒体的回复也有效。MaiBot 工具链中的 AstrBot 附件先经过 Q-PET 实际投递，再将结果交还 MaiBot。媒体单个最大 4 MiB、合计 5 MiB；输出不接受任意本地路径。公开地址下载做 DNS/IP 校验并直接连接已验证 IP，重定向逐跳复验。

`qpet_read_url` 是默认启用的公开网址读取工具，使用相同可信会话边界；具体限制与模型配置见 [CAPABILITIES](../CAPABILITIES.md)。AstrBot 原生 Cron/插件在活动 SSE 结束后通过 WebChat `send_by_session` 输出时，最小上游 observer 补丁通知插件的持久队列。插件仅接管 Q-PET Key 下的 `qpet-` 会话，保留其他会话的原生行为。超时后查询原投递 ID，`uncertain` 不自动重试。

可请求的桌宠动作与真实前端一致：`doze`、`stretch`、`coffee`、`inspect`、`snack`、`blush`、`cube`、`surprise`。没有动作入口时返回不可用，不只回显一个成功标志。

## 去重、失败与主动发言

私有数据目录保存会话映射、入站记录、工具结果和发送回执。账号也属于会话键，因此切换 QQ 账号不会把同名群/私聊误认为旧账号的会话。

- 同一入站消息不会在记账窗口中再次交给 Agent。
- 同一出站 ID 必须对应相同内容；重复回调返回已有回执。
- 混合消息按顺序拆成连续普通消息段及逐个文件动作；每步确认后立即保存实际 `receipts`、`completedActions` 与 `totalActions`。
- 发送中断或程序在等待回执时退出，记录为 `uncertain` 并保留此前已确认部分，不会盲目重发。
- 含文件的整批投递最多 60 秒，包含等待发送锁；排队取消而尚未执行任何动作时不会伪造上传结果。
- 工具执行开始前先写记录；崩溃后的不确定工具任务不会自动再次执行。
- 记录采用有界的滚动窗口：入站和出站各最多 4096 项，工具最多 512 项；达到上限时淘汰最早的已完成项，保留运行中和不确定项。窗口以外的历史 ID 不提供无限期去重保证。
- 统一状态显示 `ingress`、`tool`、`delivery`，区分 `accepted`、`tool_completed` 和获得相应消息／文件回执的 `sent`。

回执协议见根目录 `contracts/cooperation-v1.schema.json` 的 `qqActionReceipt`。`kind=file` 使用 `fileId`，`kind=message` 使用 `messageId`，并记录实际账号、目标和动作。纯文件结果的 `qqMessageId` 为 null；MaiBot 使用空 `external_message_id` 和真实文件 metadata，AstrBot 的旧 `receipt` 字段也可为 null。调用方以 `status` 和 typed `receipts` 判断整批结果，不能再要求每个成功结果都有普通消息 ID。MaiBot 网关留出 75 秒调用期限；AstrBot 延迟 POST 同样最多 75 秒，超时后走原有按 ID 查询路径。

Q-PET 是受管会话的主动发言调度者。插件收到 `proactive` 事件时调用 `ctx.maisaka.proactive.trigger`，不会把主动任务伪装成一条用户聊天。对 `qpet-cooperation` 会话，本仓库补丁禁止 MaiBot 自己的静默/空等待定时器再次开口，也禁止其他插件绕过 Q-PET 发起主动任务。普通消息、已有消息的接续和 Q-PET 明确请求的主动任务仍进入完整的 MaiBot 流程。其他独立 MaiBot 会话保持上游行为。

## 验证

```powershell
dotnet run --project panel/tests/CoreChecks/CoreChecks.csproj -c Release --no-launch-profile
python -m pip install maibot-plugin-sdk==2.23.0 aiohttp
python -m unittest discover -s integrations/tests -p 'test_*.py' -v
```

CoreChecks 使用真实的本机 HTTP/WebSocket 服务、生产客户端、AstrBot SSE 帧和 OneBot 回执模拟端。Python 测试导入实际固定版本 SDK，通过其装饰器、PluginContext 和能力代理运行真实的 aiohttp 插件监听器；只有 Host RPC 与平台回复是测试端。

文件专项测试覆盖实际群／私聊上传动作与字节、纯文件没有虚构消息 ID、受鉴权的 AstrBot 延迟回调、MaiBot 原生文件下载、混合发送的部分持久回执、排队取消、重启和丢失确认后的查询。相关入口是 `panel/tests/CoreChecks/QqFileChecks.cs`、`integrations/tests/test_cooperation_plugins.py` 与 `integrations/tests/test_astrbot_services.py`。

源码安装完成后，还可以运行四个独立的进程测试：

| 脚本 | 实际运行的部分 | 使用测试端的部分 |
| --- | --- | --- |
| `tools/suite/tests/smoke_llbot_runtime.py` | 本地构建 LLBot 管理进程、WebUI、NTQQ 与 OneBot11 插件的加载和共享 SDK | 无 QQ 账号、无 Auth Token，关闭 OneBot 连接，检查未登录状态 |
| `tools/suite/tests/smoke_astrbot_runtime.py` | 本地构建 AstrBot、真实 Agent、SDK 工具注册、SSE、自动生成的 API Key | 模型供应商、Q-PET 状态接口 |
| `tools/suite/tests/smoke_maibot_runtime.py` | 本地构建 MaiBot、真实 Host/Planner、工具发现、SDK 双工网关与回调 | 模型供应商、Q-PET/AstrBot 接口 |
| `tools/suite/tests/smoke_cooperative_runtime.py` | Q-PET 本机服务、MaiBot Host/Planner、AstrBot 完整 Agent、实际角色状态工具、桌面气泡和持久化发送回执 | 仅模型供应商 |

最后一项从真实 Q-PET `/api/talk` 输入，要求 MaiBot 调用 `qpet_lookup`、AstrBot 再调用真实 Q-PET 状态工具，随后 MaiBot 继续回复，并检查 Q-PET 实际保存的会话映射与出站记录。这个链路测试不会启动 LLBot、登录 QQ 或调用真实模型供应商；它证明桌面协作链路，不冒充 QQ 实机验收。独立的 LLBot 测试只加载组件和管理页，账号保持未配置。

默认安装目录下，在仓库根目录用 PowerShell 执行：

```powershell
$SuiteRoot = Join-Path $PWD '.runtime\suite'
$SuiteState = Get-Content (Join-Path $SuiteRoot 'state\install.json') -Raw | ConvertFrom-Json
$QPetRuntime = Get-Content '.runtime\qpet\desktop\runtime.json' -Raw | ConvertFrom-Json
$MaiPython = Join-Path $SuiteRoot 'runtime\uv-tools\maibot\Scripts\python.exe'
$AstrPython = Join-Path $SuiteRoot 'runtime\uv-tools\astrbot\Scripts\python.exe'

& $SuiteState.paths.python .\tools\suite\tests\smoke_cooperative_runtime.py `
    --maibot-python $MaiPython --astrbot-python $AstrPython `
    --qpet-dll $QPetRuntime.assembly --dotnet $QPetRuntime.dotnet
```

完整测试需要系统允许 MaiBot 的原生进程通信：Windows 使用命名管道，Linux/macOS 使用 Unix Socket。`smoke_maibot_runtime.py --load-only` 仅验证真实 Host 的插件加载接口；`smoke_cooperative_runtime.py --prepare-only` 仅验证实际包、CLI 初始化与配置生成。这两个选项都会明确输出尚未验证完整运行链路，不能作为完整协作通过的依据。

这些检查证明协议、调用、身份、去重、媒体转换和失败路径。真正 QQ 登录后的发送、供应商模型是否接受当前参数、Windows 桌宠动画与整机自启动，仍应在运行它们的 Windows 电脑上验收；测试端返回的 QQ 消息 ID不会称为真实账号的发送记录。

## 随上游维护

六份源码的实际版本和提交见 [版本锁](../deploy/components.lock.json) 与 [来源记录](../third_party/UPSTREAMS.md)。维护工作流会保留集成补丁，并对候选重新执行源码构建、插件接口、完整运行与迁移验证；有冲突或构建要求变化就停止。自动维护不直接执行本机安装器。更改计划、查看阶段或将已验证源码部署到本机，请按 [UPSTREAM-UPDATES.md](../UPSTREAM-UPDATES.md) 操作。
