# 统一配置生成器的接口与上游依据

`configure.py` 只读取、校验和写入本机配置。它不会启动组件、登录 QQ、调用模型接口或发送消息。首次下载与初始化由 `Install-QPetSuite.ps1` 完成；面板保存配置时会先校验、停止受管组件、应用配置，再同步 Q-PET 并重新启动组件。

## 文件位置

以下 `ROOT` 默认是 `%LOCALAPPDATA%\Q-PET\suite`，也可以在安装时指定另一处私有目录。

| 文件 | 内容 |
| --- | --- |
| `ROOT/config/suite.json` | 唯一的统一输入，含账号、群号、API Key 和自动生成的 OneBot Token；不要提交到 Git |
| `ROOT/state/configuration.json` | 经过白名单筛选的状态、端口、群数量、是否已填写凭据；不含账号或凭据内容 |
| `ROOT/apps/llbot/9.0.6/bin/llbot/data/manager.json` | LLBot 统一网关及 `qpet-suite` 实例启动设置 |
| `ROOT/apps/llbot/9.0.6/bin/llbot/data/instances/qpet-suite/plugins.json` | 官方 NTQQ 与 OneBot11 插件配置 |
| `ROOT/instances/astrbot/data/cmd_config.json` | AstrBot 模型、反向 WebSocket、白名单、WebUI 监听地址 |
| `ROOT/instances/maibot/config/bot_config.toml` | MaiBot 账号及后台运行设置，保留人格等原有字段 |
| `ROOT/instances/maibot/config/model_config.toml` | MaiBot 独立模型任务；首次启动前也保存供应商/模型定义 |
| `ROOT/instances/maibot/host/model_catalog.toml` | MaiBot 首次启动后迁移得到的宿主共享模型目录；存在时更新这里的供应商/模型 |
| `ROOT/instances/maibot/host/config.toml` | MaiBot WebUI 的回环地址和端口 |
| `ROOT/instances/maibot/config/adapter_policy.toml` | MaiBot 官方适配器的账号/群策略 |
| `ROOT/instances/maibot/plugins/MaiBot-SnowLuma-Adapter/config.toml` | MaiBot 官方 OneBot 插件的连接地址、Token 和开关 |

上游需要自己的凭据副本，所以 API Key 会进入 AstrBot 与 MaiBot 的上述私有配置；OneBot Token 会进入三个连接端的私有配置。安装器保护整个 `ROOT` 的 Windows ACL。Q-PET 通过套件绑定读取模型配置，并将 QQ Token 保存到 Windows 凭据管理器。不要把整个 `ROOT` 放进源码仓库。

LLBot Auth Token、QQ 登录状态、LLBot WebUI 密码与模型 API Key、OneBot Token 是不同的凭据。此工具不生成、不读取、不修改 LLBot Auth Token，也不会接受其许可或代替 QQ 登录。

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
    "allowEmptyApiKey": false
  },
  "ports": {
    "llbotWeb": 3080,
    "onebot": 6700,
    "astrbotWeb": 6185,
    "astrbotWs": 6199,
    "maibotWeb": 8001
  },
  "onebotToken": ""
}
```

规则：

- QQ 号及群号必须使用 JSON 字符串；不接收可能损失大整数精度的 JSON 数字。每项为 1 至 20 位 ASCII 数字且不等于 `0`，与 Q-PET 的 `QqBridge.AccountId` 一致。
- 三个群列表互不重复，每个最多 32 项。主人私聊只交给 Q-PET。AstrBot 与 MaiBot 默认不接管私聊。
- `botQQ` 与 `ownerQQ` 不可相同。启用 QQ 时必须填写机器人账号，并至少填写主人账号或一个群。
- 模型地址维持 Q-PET 原有的本机接口边界：只接收 `127.0.0.1`、`::1` 或 `localhost` 的 HTTP(S) 地址；`localhost` 被规范化为 `127.0.0.1`，不做 DNS 查询。地址不含凭据、查询参数或片段，缺少 `/v1` 时自动补齐。
- 模型 ID 应原样保留，例如列表显示 `cn/hy4flash-free` 就使用这个完整 ID。第一位为 ASCII 字母或数字，其余允许字母、数字及 `-_.:/@+~[]`，总长度不超过 200。Q-PET 还会在保存前拒绝形似秘密的模型 ID。
- `maxTokens` 为 256 至 32768；只配置文本模型任务，不把同一个文本模型伪装成 embedding、语音或视觉模型。
- API Key 与 OneBot Token 不允许空白、换行和非 ASCII 字符。正常启用模型需要 API Key；仅明确无鉴权的本机服务才可使用 `allowEmptyApiKey: true`。
- 五个监听端口均为 1024 至 65535 的不同整数。网关、AstrBot、MaiBot WebUI 及反向 WS 只绑定回环地址。
- `qqPath` 留空让 LLBot 自动寻找 QQ；填写时使用完整 Windows EXE 路径。路径不会出现在命令输出里。

## CLI 合约

```text
python configure.py --root ROOT init
python configure.py --root ROOT validate --stdin
python configure.py --root ROOT apply --stdin
python configure.py --root ROOT status
```

`init` 用于已经执行 `astrbot init` 和 `maibot init` 的新实例，自动生成随机 32 字节 OneBot Token 并写入禁用 QQ 的默认配置。再次运行时只报告已有状态，保留用户设置。检测到无套件输入文件但已有 LLBot 实例、AstrBot 平台/模型或 MaiBot 运行工作区时会拒绝接管；使用新的安装目录即可，不会覆盖原实例。

`validate` 与 `apply` 接受同一种部分 JSON 对象：

- 逐层合并；未出现的字段保留。
- 列表整体替换，不能给三个引擎重复分配同一个群。
- `model.apiKey` 和 `onebotToken` 的空字符串或 `null` 表示保留已有秘密，适合面板的空密码输入框。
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

三个引擎的记忆、提示词、插件与模型任务各自独立。此工具统一安装和路由，不合并聊天数据库，也不声称一个模型自动拥有电脑控制权限。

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
