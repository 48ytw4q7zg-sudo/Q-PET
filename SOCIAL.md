# Q-PET 的社交与记忆

**本人对话**可从 Codex 面板或桌面分身开始。分身支持打字、点麦克风说一句、修改转写并发送。语音识别使用 Windows 离线识别器，取消录音会终止这次捕获。语音回复沿用面板里的总开关、音量和安静时段。

## 群友怎样接话

QQ 使用已有的本机 OneBot v11 正向 WebSocket。先在「连接与记忆」填写回环地址、允许收发的群号及本人 QQ，再开启连接。有鉴权的网关从 Q-PET 进程环境读取 `Q_PET_ONEBOT_TOKEN`。请在本机配置令牌。浏览器没有令牌输入框。没有 QQ 网关时，面板内的模拟群仍可使用。

网关只处理授权群和本人私聊的事件。普通群聊中，模型可以跳过观察、看过后保持安静、回复一至三条、引用当前群的消息，以及在收尾时留下续聊线索。小鲸鱼沿用角色卡里的点名习惯，私聊、直接点名、@ 或引用她的消息会得到简短回应。若模型对此选择沉默，本地角色会接一句。无关的第三方引用可以直接跳过。每条回复单独发送，网关确认后才记为已发。重复事件会去重。

## 两份记忆

| 本机位置 | 用途 |
| --- | --- |
| `%LOCALAPPDATA%\Q-PET\social\memory\active` | 每个范围独立保存近期卡、重要度、时间、来源消息 ID、最近上下文、续聊线索和意图。提示词取分数较高的有效记忆，附少量本范围近期消息 |
| `%LOCALAPPDATA%\Q-PET\social\memory\archive` | 对获准范围内接收或发出的文字按事件留存。每条有来源 ID 和时间，按事件去重。完整档案只在本机保存，正常对话不从中检索或重新填充近期卡 |

普通记录会逐渐淡化，明确偏好或事实保留更久。查看卡片不会增加权重。忘掉一条会移除对应的近期内容与关联意图，原始档案继续保留。本人卡、各个 QQ 群卡和本机模拟群互相独立。可识别的密钥、密码与验证码用省略标记代替。

## 主动搭话

近期意图取自本人卡中真实出现的疑问和计划。满足设定的空闲时长、允许时间窗和冷却间隔后，发送到选定载体。桌宠气泡可以直接回复。QQ 主动消息发给配置的本人账号。预览只展示候选内容。网关未连通时会等待，收到与发送均可用本机模拟网关验证。

## 本机模型

在「连接与记忆」分别选择 **对话 Agent** 和 **模型**。内置方式由 Q-PET 直接请求本机模型。pi 会启动本机 pi 处理本轮，优先使用已有的 pic 启动器。Codex CLI 只在选中并有一轮需要处理时启动。关闭「使用实时模型」可以完全使用离线角色规则。界面显示最近一轮实际使用的 Agent，遇到运行失败会说明已改用本地回应。

两个外部 Agent 都使用临时工作目录和一次性本机连接。pi 使用 Messages 接口，Codex CLI 使用 Responses 接口，Q-PET 将当前范围的对话交给同一个 Anthropic Messages 代理并取回文本。每轮只接受一次上游模型请求。真实凭据由 Q-PET 后端持有。群消息和模型输出只能产生文字、引用及白名单内的角色动作。存在近期意图时，所选 Agent 可以在允许的空闲时段开口，也可以保持安静。

Windows 的「登录启动」使用当前用户的启动文件夹。登录桌面后，系统通过快捷方式打开 Electron 和本机服务。重启分身会沿用持久化的 Agent、模型、近期卡和设置。

使用 `anthropic-messages` 和本机回环端点。在面板选择已配置的模型。后端只把本范围的活动卡、续聊线索和本轮文字送给选定的本机代理。代理可能连接上游服务，其路由与计费由代理管理。凭据在后端从已有 pi provider 绑定解析，发送目标与该绑定的协议和地址必须一致。

在「连接与记忆」点「获取模型列表」，后端会向绑定代理的 `GET /v1/models` 读取目录。目录优先使用 Bearer 鉴权；仅在首个请求返回 401 或 403 时改用 Anthropic 鉴权。两种方式在同一代理上可能列出不同的模型。聊天沿用 Anthropic Messages。选择模型后点「保存设置」，桌宠和 QQ 的下一次模型对话即使用该选择。列表在本机缓存，刷新失败时继续保留。首次绑定时优先选用 `glm-5.4`。

```powershell
.\tools\Bind-PiModel.ps1 -Provider '<本机已有的 provider ID>' -DefaultModel '<模型名>'
```

此命令只保存模型元数据和凭据引用。项目仓库不保存用户的凭据、QQ 账号、私聊、群聊、记忆档案或养成存档。仓库负责恢复程序，本机应用数据负责保留个人状态。

首次安装会自动使用 `profiles/local-pi.json`。它带有地址、协议、四个模型的上下文、输出上限、输入类型和推理设置。本机已有绑定时会保留原设置。多个匹配的 pi Provider 优先使用 pi 当前选定的一项。仍有歧义时可用上面的命令指定。新电脑需要先有可用的本机代理及其凭据。

没有匹配的 pi Provider 时，安装器也识别当前用户的环境变量 `Q_PET_MODEL_KEY`，并只保存这个变量名。仓库所有者可以把凭据放在同名 GitHub Actions 加密 Secret 中。GitHub 的 ZIP 和 git clone 只包含预设，无法导出 Secret；日常桌面运行直接读取本机绑定。

## 模拟复验

`panel/tests/social.py` 启动临时 OneBot WebSocket 与临时 Anthropic Messages 服务，使用独立档案。测试包括允许群、私聊接收人、分条回复、引用、静默收尾、跨群隔离、忘掉后的提示词和两个主动载体。测试用的 Python 需要 `websockets`，日常使用不依赖 Python。

```powershell
dotnet publish .\panel\QPet.Panel.csproj -c Release --no-self-contained -o .\panel\bin\verify
python .\panel\tests\social.py .\panel\bin\verify\QPet.Panel.dll --scratch .\panel\bin\test-data
python .\panel\tests\agents.py .\panel\bin\verify\QPet.Panel.dll --scratch .\panel\bin\test-data --agent both --resident
dotnet run --project .\panel\tests\CoreChecks\CoreChecks.csproj
```
