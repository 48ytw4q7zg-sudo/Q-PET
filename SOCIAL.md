# Q-PET 的社交与记忆

## 一体化入口与 QQ 分工

新安装从根目录运行 **`Install-QPetSuite.cmd`**。在 Q-PET **统一组件** 页填写「机器人 QQ」「主人 QQ」、各引擎负责的群与模型接口，点 **保存配置并重启组件**。安装步骤、LLBot 认证、旧 OpenQQ 清理和逐项验收见 [Windows 完整指南](INSTALL-WINDOWS.md)。

| 消息范围 | 默认处理方 | 连接 |
| --- | --- | --- |
| 桌面与主人私聊 | Q-PET | Q-PET → LLBot 的 `ws://127.0.0.1:6700/` |
| 「Q-PET 互动群」 | Q-PET | 同一正向 WebSocket |
| 「AstrBot 工具群」 | AstrBot | LLBot → AstrBot 的 `ws://127.0.0.1:6199/ws` 反向 WebSocket |
| 「MaiBot 闲聊群」 | MaiBot | MaiBot 官方 OneBot 插件 → LLBot 的正向 WebSocket |

三个群列表必须互不重叠。未分配的群不启用这套配置的自动回复；初装的 QQ 联动和实时模型均关闭。主人 QQ 是向机器人发私聊的**另一个账号**，不填写桌宠自身 QQ。AstrBot 与 MaiBot 的私聊在统一配置中关闭，避免与 Q-PET 重复回答。后续安装第三方插件或直接修改上游管理页时，也应维持这条分工。

一次保存会先验证配置，再停止受管组件、生成各引擎配置、同步 Q-PET 的模型与 OneBot 设置，最后启动组件。这里的统一配置不合并聊天记录、人格或记忆。下文的近期卡、档案和主动搭话规则特指 **Q-PET 自己的引擎**；AstrBot 与 MaiBot 的功能仍在各自管理页设置。

**本人对话**可从 Codex 面板或桌面分身开始。分身支持打字、点麦克风说一句、修改转写并发送。语音识别使用 Windows 离线识别器，取消录音会终止这次捕获。语音回复沿用面板里的总开关、音量和安静时段。

## 群友怎样接话

QQ 使用已有的本机 OneBot v11 正向 WebSocket。Q-PET 不包含 QQ 登录客户端，需先运行网关并登录 QQ。在「连接与记忆」填写回环地址、允许收发的群号及本人 QQ，再开启连接。有鉴权时可在页面保存访问令牌；令牌存入当前用户的 Windows 凭据管理器，不写进社交设置或返回页面。未保存令牌时仍兼容进程环境中的 `Q_PET_ONEBOT_TOKEN`。没有 QQ 网关时，面板内的模拟群仍可使用。

### LLBot 与现有 OneBot 网关

整套安装会配置 LLBot 正向 WS `6700` 和 AstrBot 反向 WS `6199/ws`，不需要再手工添加第二套同端口网络。先完成 LLBot 的 **Auth Token** 和 QQ 登录，回到统一组件页勾选 **启用 QQ 接入** 并保存。OneBot 网络令牌由整套配置在本机生成、同步；它与 LLBot Auth Token、WebUI 登录密码、模型 API Key 分别保存和使用。

已有独立 OneBot 网关也可以继续通过「连接与记忆」接入：

1. 启动网关，登录 QQ，并启用只监听 `127.0.0.1` 的 **正向 WebSocket 服务器**。
2. 在 Q-PET 填 `ws://127.0.0.1:6700/`，或实际监听端口。`/` 同时提供事件和 API；`/api` 或 `/event` 不能满足 Q-PET 的完整收发。
3. 将网关的 **OneBot 网络访问令牌** 保存到 Q-PET。清除页面中保存的令牌后，若仍有 `Q_PET_ONEBOT_TOKEN` 环境变量，连接会使用环境变量。
4. 填写主人 QQ 或 Q-PET 负责的群，勾选启用连接、保存并点 **立即重连**。用另一账号发私聊验证；网关登录账号发出的自身消息会被忽略。

Q-PET 的客户端本身仍使用正向 WebSocket；整套中同时存在的反向连接服务于 AstrBot。端口、进程与登录是否就绪应分别查看。

`ws://` 不是可在浏览器地址栏打开的网页。`ERR_UNKNOWN_URL_SCHEME` 不等于网关连接失败；以 Q-PET 的连接状态为准。重连按钮只建立连接和接收事件，不会主动发送 QQ 消息。状态中的「主动发言 → 桌面」仅决定主动搭话的目的地，不会把收到的 QQ 对话回复转移到桌面。

| 连接状态 | 检查什么 |
| --- | --- |
| 端口拒绝连接 | 网关是否运行、正向 WS 是否启用、两边端口是否一致 |
| HTTP 401 / 403 | OneBot 网络访问令牌是否一致 |
| HTTP 404 或未升级为 WebSocket | 是否填了错误路径、HTTP 管理端口，或配置了错误服务类型 |
| 握手超时 | 本机网关是否卡住，WS 服务是否正常响应 |
| WebSocket 已连接但未收到 OneBot v11 事件 | 是否连接到正确的双向网关，事件推送和登录是否正常 |
| QQ 账号离线 | 在网关中重新登录 QQ，等待在线心跳 |

官方说明：[OneBot 正向 WebSocket](https://github.com/botuniverse/onebot-11/blob/master/communication/ws.md)、[OneBot 鉴权](https://github.com/botuniverse/onebot-11/blob/master/communication/authorization.md)、[LLBot OneBot11 插件](https://github.com/LuckyLilliaDev/lucky-lillia-plugin-onebot11)。

Q-PET 只处理自己的授权群和本人私聊事件。普通群聊中，模型可以跳过观察、看过后保持安静、回复一至三条、引用当前群的消息，以及在收尾时留下续聊线索。小鲸鱼沿用角色卡里的点名习惯，私聊、直接点名、@ 或引用她的消息会得到简短回应。若模型对此选择沉默，本地角色会接一句。无关的第三方引用可以直接跳过。每条回复单独发送，网关确认后才记为已发。重复事件会去重。

## 两份记忆

| 本机位置 | 用途 |
| --- | --- |
| `%LOCALAPPDATA%\Q-PET\social\memory\active` | 每个范围独立保存近期卡、重要度、时间、来源消息 ID、最近上下文、续聊线索和意图。提示词取分数较高的有效记忆，附少量本范围近期消息 |
| `%LOCALAPPDATA%\Q-PET\social\memory\archive` | 对获准范围内接收或发出的文字按事件留存。每条有来源 ID 和时间，按事件去重。完整档案只在本机保存，正常对话不从中检索或重新填充近期卡 |

普通记录会逐渐淡化，明确偏好或事实保留更久。查看卡片不会增加权重。忘掉一条会移除对应的近期内容与关联意图，原始档案继续保留。本人卡、各个 QQ 群卡和本机模拟群互相独立。可识别的密钥、密码与验证码用省略标记代替。

## 在群里怎样接话

「连接与记忆」可选择安静、适中或活跃。被直接点名、引用桌宠、对她拍一拍时可接话。明确叫了别人或引用了第三方时会让他们继续。每群单独排队、独立冷却，多个群可同时交谈。短回复可以分成数个气泡。网关确认送达后，这一轮才保存收尾状态与下次线索。

拍一拍和角色贴图有独立开关。开启贴图后，在授权群里点名说“发个表情”，或者在本人私聊提出同样请求，桌宠会把本地角色 PNG 单独发出。贴图使用固定的八种动作。模型不能指定任意文件和地址。

除本人私聊或桌面主动搭话外，也可在白名单内另选允许主动开口的群。每个群只从自己的活动卡提取话题，要同时满足空闲时长、开放时段及冷却；近期没有合适的话题时继续潜水。可清空主动群名单，继续正常接收被点名的消息。

## 主动搭话

近期意图取自本人卡中真实出现的疑问和计划。满足设定的空闲时长、允许时间窗和冷却间隔后，发送到选定载体。桌宠气泡可以直接回复。QQ 主动消息发给配置的本人账号。预览只展示候选内容。网关未连通时会等待，收到与发送均可用本机模拟网关验证。

## 本机模型

整套用户可先在 **统一组件** 页填写一个本机 OpenAI 兼容的接口地址、完整模型 ID 和 API Key，再保存。接口限 `127.0.0.1`、`localhost` 或 `::1`；没有正在运行的模型服务时先关闭实时模型。已有 CLIProxyAPI 可复用，CC Switch、pi 或 Codex 用户也可以按下面的既有入口继续使用。模型列表可见不等于生成接口已经验证成功。

在「连接与记忆」分别选择 **对话 Agent** 和 **模型**。内置方式由 Q-PET 直接请求本机模型。pi 会启动本机 pi 处理本轮，优先使用已有的 pic 启动器。Codex CLI 只在选中并有一轮需要处理时启动。关闭「使用实时模型」可以完全使用离线角色规则。界面显示最近一轮实际使用的 Agent，遇到运行失败会说明已改用本地回应。

两个外部 Agent 都使用临时工作目录和一次性本机连接。pi 使用临时 Messages 接口，Codex CLI 使用临时 Responses 接口，Q-PET 再将当前范围的对话交给用户选定的真实接口。模型 ID 原样保留。同一轮只启动一次上游生成；合法重试、并发请求和短暂断线重连共享已有结果或已有失败，不会重复调用模型，也不会把先前的 HTTP 错误改写成模型或输入不符。错误模型、越界输入和无效凭据仍会拒绝。真实凭据由 Q-PET 后端持有。群消息和模型输出只能产生文字、引用及白名单内的角色动作。存在近期意图时，所选 Agent 可以在允许的空闲时段开口，也可以保持安静。

**生成预算** 默认 4096 token，设置范围 256～32768；导入模型声明的更小 `maxTokens` 也会约束实际请求。预算包括推理与最终输出，角色的短句长度限制另行保留。修改后先保存，再测试所选模型。明确的 `length`、`max_tokens` 或 `incomplete/max_output_tokens` 结束状态会报告预算耗尽，即使残留文本碰巧是合法 JSON，也不会作为完整决定执行。纯思考内容不会作为最终回复。HTTP 错误仅显示状态码和固定说明，不回显服务商响应正文、凭据或思考文本。

Windows 的「登录启动」使用当前用户的启动文件夹。单独桌宠通过自己的入口启动 Electron 和本机服务；已安装整套组件时，原桌宠自启开关提示改用 **统一组件** 页的整套登录启动，统一打开桌宠及三个受管组件。重启分身会沿用持久化的 Agent、模型、近期卡和设置。

在「连接与记忆」点 **一键导入 CC Switch 配置**。Q-PET 只读当前用户的 CC Switch 数据库，按 Codex、pi、Claude 列出每个服务商。配置中的模型、上下文长度、输出上限、推理映射、输入类型和费率在本机解析。启用的 pi 配置有 glm-5.4 时优先选用它。只有原客户端能管理的 OAuth 登录项或不支持的协议会附上原因。

选中服务后点 **使用所选接口**。可使用导入的模型，也可点击 **获取模型列表** 动态刷新。**测试所选模型回答** 向已选模型发送一道简单算术题，测试结果带有模型名和它的实际回答。这个入口使用空记忆卡，测试结果不写入记忆或 QQ。日常启用时选好对话智能体和模型，再勾选「使用实时模型」并保存。

聊天支持 Anthropic Messages、OpenAI Responses 和 Chat Completions。所选接口会接收当前聊天范围必要的上下文。地址通常是本机代理，也可显式选用已导入的 HTTPS 服务。鉴权仅在本机后端解析。**清空本桌宠的接口配置** 可移除 Q-PET 的绑定、选项与模型目录缓存，关闭实时模型。CC Switch 的原始配置、记忆与养成进度独立保存。更新程序会保留现有绑定。新电脑需要先安装 Python 3.11 或更新版本，并准备好自己的 CC Switch 配置。

## 模拟复验

`panel/tests/social.py` 启动临时 OneBot WebSocket 与临时 Anthropic Messages 服务，使用独立档案。测试包括允许群、私聊接收人、分条回复、引用、静默收尾、跨群隔离、忘掉后的提示词和两个主动载体。测试用的 Python 需要 `websockets`，使用 CC Switch 接口时需要 Python 标准库。

```powershell
dotnet publish .\panel\QPet.Panel.csproj -c Release --no-self-contained -o .\panel\bin\verify
python .\panel\tests\social.py .\panel\bin\verify\QPet.Panel.dll --scratch .\panel\bin\test-data
python .\panel\tests\qq_connection.py .\panel\bin\verify\QPet.Panel.dll --scratch .\panel\bin\qq-connection-test
python .\panel\tests\agents.py .\panel\bin\verify\QPet.Panel.dll --scratch .\panel\bin\test-data --agent both --resident
dotnet run --project .\panel\tests\CoreChecks\CoreChecks.csproj
```

`CoreChecks` 增加了同轮重试与取消、三种模型协议的结束状态、生成预算及 Windows 凭据隔离检查。`agents.py` 使用真实已安装的 pi/Codex 进程连接模拟上游，切换 `glm-5.4`、`step-5-preview`、`hy4flash-free` 及带斜杠和冒号的模型 ID，并核对实际发送的模型和预算。`qq_connection.py` 只使用临时本机模拟网关验证握手、鉴权、断线和事件确认，不连接真实 QQ。以上新增 Windows/.NET 检查须在相应环境运行；模拟服务成功不能代替真实账号或模型服务验收。
