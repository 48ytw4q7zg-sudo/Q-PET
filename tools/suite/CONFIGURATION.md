# 统一配置生成器的接口与上游依据

`configure.py` 只读取、校验和写入本机配置。它不会启动组件、登录 QQ、调用模型接口或发送消息。首次下载与初始化由 `Install-QPetSuite.ps1` 完成；面板保存配置时会先校验、停止受管组件、应用配置，再同步 Q-PET 并重新启动组件。

## 文件位置

一体化源码安装的 `ROOT` 是项目内 `.runtime/suite`；Q-PET 本体位于 `.runtime/qpet`。旧发布包安装可继续使用 `%LOCALAPPDATA%\Q-PET\suite`。实际位置以 `state/install.json` 为准。

| 文件 | 内容 |
| --- | --- |
| `ROOT/config/suite.json` | 唯一的统一输入，含账号、群号、API Key 和自动生成的 OneBot Token；不要提交到 Git |
| `ROOT/state/configuration.json` | 经过白名单筛选的状态、端口、群数量、是否已填写凭据；不含账号或凭据内容 |
| `ROOT/instances/llbot/data/manager.json` | LLBot 统一网关及 `qpet-suite` 实例启动设置 |
| `ROOT/instances/llbot/data/instances/qpet-suite/plugins.json` | 官方 NTQQ 与 OneBot11 插件配置 |
| `ROOT/instances/astrbot/data/data_v4.db` | AstrBot 数据库；自动写入一个仅有 `chat`、`file` 权限的内部 API Key 哈希及套件角色，不删除其他数据；只升级归属于 Q-PET 且哈希匹配的旧专用 Key |
| `ROOT/state/persona.json` | 由 `personas/qpet.json` 生成的默认角色及指纹，用于保留用户后续编辑 |
| `ROOT/instances/astrbot/data/cmd_config.json` | AstrBot 模型、反向 WebSocket、白名单、WebUI 监听地址 |
| `ROOT/instances/maibot/config/bot_config.toml` | MaiBot 账号及后台运行设置，保留人格等原有字段 |
| `ROOT/instances/maibot/config/model_config.toml` | MaiBot 独立模型任务；首次启动前也保存供应商/模型定义 |
| `ROOT/instances/maibot/host/model_catalog.toml` | MaiBot 首次启动后迁移得到的宿主共享模型目录；存在时更新这里的供应商/模型 |
| `ROOT/instances/maibot/host/config.toml` | MaiBot WebUI 的回环地址和端口 |
| `ROOT/instances/maibot/config/adapter_policy.toml` | MaiBot 官方适配器的账号/群策略 |
| `ROOT/instances/maibot/plugins/MaiBot-SnowLuma-Adapter/config.toml` | MaiBot 官方 OneBot 插件的连接地址、Token 和开关 |

上游需要自己的凭据副本，所以 API Key 会进入 AstrBot 与 MaiBot 的上述私有配置；OneBot Token 会进入三个连接端的私有配置。安装器保护整个 `ROOT` 的 Windows ACL。Q-PET 通过套件绑定读取模型配置，并将 QQ Token 保存到 Windows 凭据管理器。`.runtime` 已被 Git 忽略；上传仓库时保留源码、无密钥模板和构建入口，运行数据保持本机私有。LLBot 源码模式通过 `paths.llbotWorkingDirectory` 解析上面的持久实例路径；旧发布包模式仍可沿用原核心目录下的 `data`。

LLBot Auth Token、QQ 登录状态、LLBot WebUI 密码与模型 API Key、OneBot Token 是不同的凭据。此工具不生成、不读取、不修改 LLBot Auth Token，也不会接受其许可或代替 QQ 登录。

安装目录移动后，安装器比较当前路径与 `state/install.json` 的归属，保留实例目录和配置，只重建受管 Python 环境与启动器。`state/relocation-pending.json` 在修复完成后移除；它存在时不能启动组件。源码缓存校验使用当前目录的文件，所有产物路径从固定布局重新解析，不使用旧记录中的绝对路径。受管 Python 不向全局命令目录或 Python 注册表创建入口。

uv 会为 Python 小版本创建指向具体补丁版本的目录链接，Windows 使用 junction，见 [uv 的版本目录说明](https://docs.astral.sh/uv/concepts/python-versions/#minor-version-directories)。迁移修复单独识别私有 Python 根目录中受管的 3.12／3.13 版本别名，核对原位置或当前位置的目标和已经移动的真实解释器目录，再解除旧链接并让 uv 重新生成。移除链接不递归删除它的目标；未知链接、目录外目标和嵌套链接仍会被拒绝。

若统一面板中的桌宠 QQ 与 LLBot 以前成功登录的自动登录账号不同，保存时会清空旧的 `autoLoginUin`。请在 LLBot 界面登录新账号，避免重启后仍使用以前的 QQ；相同账号的自动登录设置会保留。

## 输入格式

无秘密示例是仓库的 `deploy/suite.example.json`。它用空 OneBot Token 表示“初始化时自动生成”；应运行 `init`，不要直接把示例当成已经初始化的私有文件。

```json
{
  "schemaVersion": 1,
  "qq": {
    "enabled": false,
    "botQQ": "",
    "ownerQQ": "",
    "qpetGroups": [],
    "astrbotGroups": [],
    "maibotGroups": [],
    "qqPath": ""
  },
  "model": {
    "enabled": false,
    "baseUrl": "http://127.0.0.1:8317/v1",
    "id": "",
    "apiKey": "",
    "maxTokens": 4096,
    "allowEmptyApiKey": false,
    "agentBackend": "proxy"
  },
  "ports": {
    "llbotWeb": 3080,
    "onebot": 6700,
    "astrbotWeb": 6185,
    "astrbotWs": 6199,
    "maibotWeb": 8001,
    "qpetBridge": 17670,
    "maiBridge": 17671
  },
  "onebotToken": "",
  "cooperation": {
    "enabled": false,
    "dialogueAgent": "maibot",
    "toolAgent": "astrbot",
    "astrbotNativeEvents": false,
    "botQQ": "",
    "ownerQQ": "",
    "groups": [],
    "bridgeToken": "",
    "astrbotAgentUrl": "http://127.0.0.1:6185/",
    "astrbotApiKey": "",
    "astrbotKeyId": "",
    "astrbotConfigId": "default"
  }
}
```

规则：

- QQ 号及群号必须使用 JSON 字符串；不接收可能损失大整数精度的 JSON 数字。每项为 1 至 20 位 ASCII 数字且不等于 `0`，与 Q-PET 的 `QqBridge.AccountId` 一致。
- 独立模式的三个群列表互不重复，每个最多 32 项。协作模式使用单独的 `cooperation.groups`，QQ 统一由 Q-PET 收发，所选引擎可处理授权主人私聊及协作群。两套分工设置分别保留，切换时不会丢失。
- `botQQ` 与 `ownerQQ` 不可相同。启用 QQ 时必须填写机器人账号，并至少填写主人账号或一个群。
- 统一模型允许远程 HTTPS 或本机 HTTP(S) 的 OpenAI 兼容 API 根地址；`localhost` 被规范化为 `127.0.0.1`。地址不含凭据、查询参数或片段，只有裸域名/端口才自动补 `/v1`，供应商自定义路径原样保留。不能填写 `/models`、`/responses` 或 `/chat/completions` 这样的操作地址。
- 更换模型接口主机或端口时，必须重新提供对应 API Key，避免把旧密钥发送到另一个服务。模型列表和测试请求不会跟随 HTTP 跳转。Q-PET 旧的 CC Switch/CLI 配置导入仍维持其原有回环限制；远程 HTTPS 是显式统一配置能力。
- 模型 ID 应原样保留，例如列表显示 `cn/hy4flash-free` 就使用这个完整 ID。第一位为 ASCII 字母或数字，其余允许字母、数字及 `-_.:/@+~[]`，总长度不超过 200。Q-PET 还会在保存前拒绝形似秘密的模型 ID。
- `maxTokens` 为 256 至 32768；默认只配置文本模型任务。额外能力通过下述带类型的 `capabilities` 显式选择，不把文字模型自动当成 embedding、语音或视觉模型。
- API Key 与 OneBot Token 不允许空白、换行和非 ASCII 字符。正常启用模型需要 API Key；仅明确无鉴权的本机服务才可使用 `allowEmptyApiKey: true`。
- 七个监听端口均为 1024 至 65535 的不同整数。网关、AstrBot、MaiBot WebUI 及反向 WS 只绑定回环地址。
- `qqPath` 留空让 LLBot 自动寻找 QQ；填写时使用完整 Windows EXE 路径。路径不会出现在命令输出里。

## CLI 合约

### 可选模型角色与共用人设

```json
{
  "capabilities": {
    "urlReaderEnabled": true,
    "vision": {"mode": "native", "modelId": ""},
    "stt": {"mode": "native", "modelId": ""},
    "tts": {"mode": "native", "modelId": "", "voice": "alloy"},
    "embedding": {"mode": "native", "modelId": ""}
  },
  "persona": {"mode": "native", "name": "", "prompt": "", "voice": ""}
}
```

`shared` 模式必须显式提供对应模型 ID，与主模型共用 API 地址与 Key；不接受每个角色再夹带单独的 Key。`native` 保留现有上游任务，`disabled` 解除受管角色。角色写入使用 AstrBot/MaiBot 实际消费的类型和字段；MaiBot 原生宿主模型目录已迁移时更新宿主目录，旧文件仍按相同来源同步。

`persona.mode=shared` 表示明确选择由统一配置管理名称、人格和说话风格，进入 MaiBot、AstrBot 默认人设和 Q-PET 原生 system prompt；`native` 释放统一覆盖。非默认 AstrBot profile 保留自身配置与 runner。统一页通过真实 `GET /api/v1/chat/configs` 获取 ID；内部 Key 不因读取列表取得额外管理员权限。

状态查询重新检查当前实例的任务绑定，与进程监听、真实模型测试分别显示。输入/输出媒体限制、支持范围和部署后的逐项验证见 [能力说明](../../CAPABILITIES.md)。

### 命令与部分更新

```text
python configure.py --root ROOT init
python configure.py --root ROOT validate --stdin
python configure.py --root ROOT apply --stdin
python configure.py --root ROOT status
```

`init` 用于安装器已经初始化的新实例，自动生成 OneBot Token、桥接令牌和 AstrBot 内部 API Key，默认禁用 QQ 与实时模型。再次运行时保留用户设置，并迁移新增的可选字段；默认角色源改变时，只更新仍保持生成值的人设字段，不覆盖用户编辑。检测到无套件输入文件但已有 LLBot 实例、AstrBot 平台/模型或 MaiBot 运行工作区时会拒绝接管；使用新的安装目录即可，不会覆盖原实例。

安装记录和 `config/suite.json` 同时存在时，Q-PET 将模型及 QQ 连接字段交由套件管理，包括模型暂时关闭或协作模式关闭的情况。旧 `/api/social/settings` 可以保存参与度、主动发言与记忆相关偏好；提交受管字段的不同值会失败，兼容旧客户端原样回传相同值。旧供应商导入、选择、清空及 OneBot 令牌写入不能覆盖套件设置。状态响应只提供 `configurationOwner` 的受管标识和说明，不包含任何凭据。统一配置应用使用内部同步路径；安装升级也保留用户在统一页选定的模型和 Agent。

`validate` 与 `apply` 接受同一种部分 JSON 对象：

- 逐层合并；未出现的字段保留。
- 列表整体替换，不能给三个引擎重复分配同一个群。
- `model.apiKey`、`onebotToken` 和内部协作凭据的空字符串或 `null` 表示保留已有秘密，适合面板的空密码输入框。
- `model.clearApiKey: true` 是一次性的明确清除指令，不会存进配置。模型仍启用时，需要同时允许空 Key 或关闭实时模型。
- `validate` 也会读取并解析现有上游配置、在内存中准备全部变更；不写文件。由此可在停止组件前发现格式问题。
- `apply` 需要调用方先停止受管组件，避免上游同时保存覆盖。面板已经实现此顺序。直接调用 CLI 时应先执行 `Stop-QPetSuite.ps1`。

成功时 stdout 是一个 JSON 对象、退出码为 0，例如：

```json
{
  "ok": true,
  "schemaVersion": 1,
  "configured": true,
  "qqEnabled": true,
  "modelEnabled": true,
  "ports": {"llbotWeb": 3080, "onebot": 6700, "astrbotWeb": 6185, "astrbotWs": 6199, "maibotWeb": 8001},
  "groupCounts": {"qpet": 1, "astrbot": 1, "maibot": 1},
  "hasOwnerQQ": true,
  "hasApiKey": true,
  "hasOnebotToken": true,
  "llbotInstance": "qpet-suite",
  "memory": "separate-per-engine",
  "validated": true,
  "applied": true
}
```

失败时退出码为 2，stderr 是 `{ "ok": false, "error": "固定的中文错误说明" }`，不会回显输入或底层异常中的秘密。请勿使用 `--api-key` 等命令行参数；凭据通过 stdin 传入，避免留在进程参数中。

## 默认路由与保存行为

初始状态下 LLBot 的两条 OneBot 连接都禁用，AstrBot QQ 平台禁用，MaiBot 插件禁用。AstrBot 的空白名单意味着不检查，所以这里使用非空的不可匹配占位值，同时关闭管理员绕过。MaiBot 的群聊和私聊默认策略均为 `block`。

启用并分组后，Q-PET 和 MaiBot 连接 LLBot 的正向 WS 根路径；LLBot 的反向 WS 指向 AstrBot `/ws`。MaiBot 只有同时启用 QQ、实时模型并分配群时才启用适配器。关闭统一实时模型会停止其 QQ 适配器；其 WebUI 中用户手动配置的其他任务仍由上游管理。

保存只更新套件拥有的连接、模型和路由字段，保留其他插件、模型、人设、WebUI 密码和未知字段。TOML 会重新排版，原有值保留，注释与排版不会保留。每个文件先序列化并校验，再以临时文件原子替换；普通写入失败时尝试用内存中的原内容回滚，不产生 `.bak` 或凭据备份文件。进程被断电终止时不保证跨文件事务；保持组件停止并重新应用即可。

各引擎的数据库独立。默认角色来自 `personas/qpet.json`：未改动的 MaiBot 初始人格会转换为该角色；AstrBot 使用套件角色。保存 API 或切换模型不会覆盖用户已编辑的人设。协作会话通过独立平台、账号和聊天范围映射，工具上下文按当前任务传递。

## 统一协作与首次使用

统一协作要求 `state/install.json` 中 `sourceMode` 为 `Vendor`。官方发布包模式不含 MaiBot 可信工具上下文补丁，因此只保留独立群分工；页面会明确提示重新运行默认的源码安装入口，配置器也会拒绝把 Release 安装标成可用协作。

统一页面的“获取模型列表”和“测试所选模型”使用当前表单内容，可在保存前确认接口。测试发出真实模型请求，可能产生供应商计费，但不会发送 QQ 消息。完整模型 ID（例如 `cn/hy4flash-free`）不会删去前缀。未知或未安装的 pi/Codex 路线会明确显示不可用。

| 字段 | 可选值与行为 |
| --- | --- |
| `cooperation.enabled` | 开启所选协作引擎；需要实时模型，不要求先填 QQ 账号 |
| `cooperation.dialogueAgent` | `maibot`、`astrbot`、`qpet` |
| `cooperation.astrbotNativeEvents` | 默认 `false`。开启后仅将已授权的 QQ 会话事件交给 AstrBot 原生插件，不改变对话 Agent 或启用第二个 WebSocket。 |
| `cooperation.toolAgent` | MaiBot 可选 `astrbot` 或 `disabled`；Q-PET 路线为 `disabled`；AstrBot 自身运行已启用插件 |
| `model.agentBackend` | `proxy` 是直接统一 API；`pi`、`codex` 只适用于已安装 CLI 的 Q-PET 路线 |
| `cooperation.groups` | 最多 32 个获准协作的 QQ 群，空列表不开放群聊 |
| `cooperation.botQQ` / `ownerQQ` | 由 `qq.botQQ` / `ownerQQ` 同步，避免两个身份来源不一致 |
| `cooperation.astrbotAgentUrl` | 自动与 `ports.astrbotWeb` 同步，只访问套件本机 AstrBot |
| `cooperation.astrbotConfigId` | 默认 `default`，由同一模型生成器配置 |

开启协作时，生成器同时关闭 LLBot 到 AstrBot 的旧反向连接、AstrBot 直接 QQ 平台及 MaiBot 的旧 OneBot 直连，避免重复处理同一消息。QQ 只经 Q-PET 进入协作链路。桌面使用 `qpet_desktop / qpet / desktop`；QQ 使用实际机器人账号、主人私聊及协作群，二者均由 `qpet.cooperation-bridge` 的明确策略授权。

AstrBot 的内部 Key 自动存入私有 `suite.json`。数据库只存与固定版 `ApiKeyService` 相同的 PBKDF2-HMAC-SHA256 哈希，权限为 `chat`，生成的 UUID 同时用于 OpenAPI 用户名与会话归属。无需再到 AstrBot 手动创建第二个 Key。已有其他 Key、角色和数据库表保持不变。该步骤只在 `init/apply` 执行，`validate` 不写数据库。

统一页面显示内部服务状态、MaiBot 心跳、工具任务及最终发送回执。进程存在、消息已接收、工具已完成和 QQ 已发送是不同状态。QQ 仍需本人在 LLBot 完成其授权与账号登录；模型 API Key 不能代替 QQ 凭据。

修改 `ports.qpetBridge` 后，退出 Q-PET 并从总启动入口重启，以重新绑定本体监听端口。其他组件会在保存统一设置时重新启动。

## 真实上游运行测试

除离线配置测试外，`tests/smoke_astrbot_runtime.py` 可验证实际的 AstrBot 本地 wheel、数据库鉴权、公共角色、完整 Agent 和桥接插件。先在独立环境安装 `Build-QPetSources.ps1` 产出的 AstrBot wheel 及依赖，再传入该环境的 Python：

```text
python tools/suite/tests/smoke_astrbot_runtime.py --python /完整路径/环境中的python
```

脚本检查安装来源确为本地 `4.29.4` wheel 且包含 Dashboard，使用临时私有目录和随机凭据，实际执行 AstrBot `init` 与 `run`。模型服务和 Q-PET 工具端为回环测试服务；Agent 必须真实调用 `qpet_get_state`，携带宿主注入的会话，再把工具结果交回模型并输出最终 SSE。测试不启动 QQ、不调用真实供应商。成功后关闭进程并清理临时目录；加 `--keep` 可保留诊断，失败时也保留在忽略的 `.runtime/astrbot-integration` 中，终端不打印这些随机凭据。

套件默认把 MaiBot 的 `telemetry.enable` 设为 `false`。AstrBot 的现有 trace 数据仍保存在本机；上面的测试还显式关闭全局 OpenTelemetry SDK 导出。

## 核对过的上游源码

适配代码与 `deploy/components.lock.json` 固定版本绑定。更新组件版本时必须重新核对这些接口；生成器会拒绝未经适配的新版本锁。

| 上游固定版本 | 关键依据 |
| --- | --- |
| LLBot 9.0.6 | [`src/common/globalVars.ts`](https://github.com/LuckyLilliaDev/LuckyLilliaBot/blob/e10ba3e728693fbe8bbfacb1044c425fbd90f07f/src/common/globalVars.ts) 的 `path.resolve('data')`；`src/main/manager/registry.ts` 的 manager/gateway；`src/plugin/host/store.ts` 的 `version/entries/trusted` |
| NTQQ 1.0.5 | [`src/settings.ts`](https://github.com/LuckyLilliaDev/lucky-lillia-plugin-ntqq-protocol/blob/8a06b90e81357214e31d8b77f91431b51cde3b85/src/settings.ts) 的 `mode/nativeQQ/autoLoginUin` |
| OneBot11 1.0.4 | [`src/config.ts`](https://github.com/LuckyLilliaDev/lucky-lillia-plugin-onebot11/blob/e2b5d593071ab93a6e0a9494306f63b1ace5202d/src/config.ts) 与 `src/index.ts` 的 `ws/ws-reverse`、连接配置和插件启用 |
| AstrBot 4.29.4 | [`astrbot/core/config/default.py`](https://github.com/AstrBotDevs/AstrBot/blob/61335414433db721b3f7ecc93f90deafe0a59d78/astrbot/core/config/default.py)、[`whitelist_check/stage.py`](https://github.com/AstrBotDevs/AstrBot/blob/61335414433db721b3f7ecc93f90deafe0a59d78/astrbot/core/pipeline/whitelist_check/stage.py)、ProviderManager 的 source 合并与 `agent_runner.config.model.provider_id` |
| MaiBot 1.4.8 | [`src/config/shared_models.py`](https://github.com/Mai-with-u/MaiBot/blob/edf42446f123149c57fc79765dd5a8b004b8524c/src/config/shared_models.py) 的公共目录 3.0.0；`src/config/model_configs.py` 的 APIProvider/ModelInfo/TaskConfig；宿主 config 与 adapter policy |
| Mai OneBot 插件 1.3.3 | [`_manifest.json`](https://github.com/Mai-with-u/MaiBot-SnowLuma-Adapter/blob/bc3e98d1bae330d8e6ef633ad4bf14b3d727b883/_manifest.json)、[`config.py`](https://github.com/Mai-with-u/MaiBot-SnowLuma-Adapter/blob/bc3e98d1bae330d8e6ef633ad4bf14b3d727b883/config.py)、`constants.py` 的配置版本 2.8.0、`client_type=onebot_v11` |

测试命令：`python -m unittest discover -s tools/suite/tests -v`。测试不会启动任何 QQ 或模型服务。

开发时还以官方 MaiBot 1.4.8 wheel 实际运行了 `maibot init`，确认默认账号为空、初始配置版本为 `8.16.37` / `1.17.30`、尚未生成共享 catalog。对其产物应用统一配置后，实际上游 `Config.from_dict`、`ModelConfig.from_dict`、`HostConfig` 与官方适配器 `QQPluginSettings` 均能加载；实际上游策略评估也确认只放行分配给 MaiBot 的群，拒绝 Q-PET/AstrBot 的群和主人私聊。这些是离线配置验证，不代表已完成 Windows QQ 登录或真实消息收发验收。
