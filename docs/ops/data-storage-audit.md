# 个人数据存储与本地更新边界审计

审计日期：2026-11-30。代码基线：`main@6cf5e1e96dd5264c06d3a00acc3847ec82e80ff9`。

本报告对应阶段 A3、A4，以及新增阶段 E 的验收差距。审计读取了源码和合成测试，没有读取用户实际运行目录中的凭据或个人内容。测试仅使用临时目录；本阶段没有修改程序代码、仓库设置或远程分支。

## 结论

现有本地更新器已经实现独立代际构建、停止旧进程后备份、带哈希的个人数据复制、托管代码冲突检查、原子激活、运行健康检查和失败自动恢复。旧审查风险中涉及激活代际与托管文件冲突的修复已经存在，不应重复列为未修问题。

新增要求仍有明确差距：当前按钮直接准备上游候选并在本机验证，没有默认的 Q-PET CI 验证稳定通道、更新文件预览、高级模式二次确认或最近 N 份备份保留策略。它还固定跳过 Q-PET 本体安装，因此不能视为完整应用代码升级。

个人数据保护也需要区分两个层次：更新器保留文件，不等于应用再次读取和保存后仍保留未知字段。真实面板启动时会重新保存 `social/settings.json`；当前封闭的 C# 设置类型会丢弃未知字段。现有复制保护测试未覆盖这条真实面板回写路径。

## 1. 目录定义与 Git 边界

| 记号 | 定义与默认位置 | 依据 |
| --- | --- | --- |
| `H` | Q-PET 主目录。`Q_PET_HOME` 优先；独立 Windows 默认 `%LOCALAPPDATA%\Q-PET`；一体化源码安装默认 `<repo>\.runtime\qpet`。 | `panel/AppPaths.cs:5–28`；`tools/Install-QPetSuite.ps1:185–188` |
| `D` | 面板数据根，默认等于 `H`。`Q_PET_DATA_DIR` 可单独覆盖它，主要用于测试与兼容。 | `panel/AppPaths.cs:23–25` |
| `S` | 当前组件实例根。首次源码安装默认 `<repo>\.runtime\suite`；本地更新后为锚点下 `updates/<job>/suite`。实际路径以 `state/install.json` 与激活记录为准。 | `tools/suite/CONFIGURATION.md:7`；`tools/upstream/local_update.py:610–618,641–651` |
| `A` | 初始套件锚点，拥有更新事务、报告、备份与当前代际指针。 | `tools/upstream/local_update.py:33–35,610–618` |

默认源码安装的个人数据都落在 `/.runtime/`，由 `.gitignore:9` 忽略。独立安装的 `%LOCALAPPDATA%` 位于源码树之外。用户可以指定任意合法绝对目录，因此静态审计不能保证所有自定义 `QPetHome`、`Q_PET_DATA_DIR` 或 Live2D 路径也被 Git 忽略；应以安装记录与选择文件核实，不能以读取真实凭据来证明这一点。

`H` 同时包含 `builds/`、`desktop/` 程序子目录以及用户 JSON、`social/` 数据子目录。当前是同一根下的子目录分离。完整应用更新需要明确哪些程序子目录可替换，不能把整个 `H` 视为可覆盖的程序目录。

## 2. 个人设置与状态清单

| 类别 | 实际存储位置 | 更新保护与限制 |
| --- | --- | --- |
| 宠物设置与成长 | `D/pet-state.json`：主题、跟随、动作、语音开关、音量、安静时段、余额显示、渲染器、经验、签到与日记等。 | 更新器备份并原地保留 `H`；`PetStore` 使用临时文件原子保存。当前类型化读取/保存没有通用未知字段保留，也没有完整设置 schema。 |
| 统一组件设置与 API Key | `S/config/suite.json`：账号、群、模型地址/ID/API Key、OneBot Token、端口、协作、能力和统一角色。 | 整体私有备份和复制；配置后递归比较所有旧键和值。当前 schemaVersion 为 1，未知字段会阻止更新，尚不能带未知字段成功升级。 |
| 组件公开状态与角色指纹 | `S/state/configuration.json`、`S/state/persona.json`。 | 公开状态通过白名单输出，只含端口、数量、凭据是否存在等摘要；角色指纹用于保留用户后续编辑。 |
| CC Switch 导入结果 | `D/social/cc-switch-providers.json`。 | 保存服务商目录、选择和指纹，不含 Key 字段；属于 `H` 内时纳入完整备份。 |
| CC Switch 原始凭据来源 | 默认 `~/.cc-switch/cc-switch.db`，或 `Q_PET_CC_SWITCH_DB` 指定的路径。 | 导入器以只读 SQLite 连接按需解析凭据，不写数据库。外部原库不在 `H` 备份中，更新不触及它。 |
| 模型绑定与目录缓存 | `D/social/model-provider.json`、`D/social/model-directory.json`。 | 绑定文件保存凭据引用。套件模式读取 `S/config/suite.json`；独立模式可能引用 `Q_PET_MODEL_KEY` 或 `~/.pi/agent/models.json`。外部环境变量与 pi 原文件不属于 `H` 备份。 |
| QQ/OneBot 与主动消息偏好 | `D/social/settings.json`。 | 包含网关、授权范围、参与度、冷却、主动消息时段与路线；面板启动绑定套件时会重写。当前未知字段可能因此丢失。 |
| Q-PET OneBot Token | Windows Credential Manager，目标名 `Q-PET/OneBot/v1/<socialRoot 路径 SHA256>`；环境变量回退 `Q_PET_ONEBOT_TOKEN`。 | 不在文件备份中。当前更新保持 `H` 路径，凭据目标稳定；目录迁移则需要重新绑定。组件私有配置还各自保存必要的 Token 副本。 |
| LLBot 设置与登录状态 | `S/instances/llbot/data/manager.json`、`data/instances/qpet-suite/settings.json`、`plugins.json` 及实例内其他私有文件。 | 实例整体复制，未知文件保留。旧核心目录的非托管文件有额外备份复制；托管文件删改或新文件撞个人文件时中止。 |
| AstrBot 设置、历史、插件、用量 | `S/instances/astrbot/data/cmd_config.json`、`data_v4.db`、`data/plugins/` 等。 | 整个实例私有目录复制；真实配置测试验证数据库记录、原生未知设置与个人插件保留。 |
| MaiBot 设置、历史、用量 | `S/instances/maibot/config/bot_config.toml`、`model_config.toml`、`host/model_catalog.toml`、`host/config.toml`、`data/MaiBot.db` 等。 | 整个实例复制；配置生成器保留不归它管理的人格、模型任务与扩展字段。 |
| Q-PET 记忆库 | `D/social/memory/active/<hash>.json`、`archive/<prefix>/<hash>.json`；协作记忆位于 `D/social/cooperation/memory/`。 | 全部备份和原地保留。协作记忆有独立账号/会话边界。活动记忆的类型化保存尚无通用未知字段保留。 |
| 记忆衰减参数 | Q-PET 自带记忆目前是代码常量：普通半衰期 3 天、明确陈述 10 天、阈值 0.15。MaiBot 原生设置位于 `bot_config.toml` 的 `a_memorix.memory.half_life_hours` 等字段。 | 不存在独立的 Q-PET 衰减偏好文件，不能虚构已有可调设置。用户的 MaiBot 原生参数随实例复制保留。 |
| 语音 | Q-PET 开关、音量、安静时段在 `pet-state.json`；本机 SAPI 选择首个中文音色。套件 TTS 的模型/voice 在 `suite.json.capabilities.tts` 与组件私有配置中。 | 系统语音包不在备份中；原生组件设置随实例保留。当前没有单独的 Q-PET 用户音色库。 |
| Live2D 选择 | `D/runtime.json` 保存 `Core`、`Hash`、`Model`；自选模型使用绝对本机文件路径。 | 选择文件属于 `H` 时会备份；外部资源只保存引用，资源本体不在 `H` 备份中。不能声称全部自选模型和贴图都已经迁入私有数据目录。 |
| 安装器导入的 Cubism Core | `H/runtime/<hash16>/live2dcubismcore.min.js`。 | `Install-Codex.ps1 -CubismCore` 会复制并核对哈希；这一路径被完整备份。直接 `--use-model` 则仅记录模型路径。 |
| 桌宠位置、尺寸与置顶 | `H/desktop-window.json`。 | 原子保存。正常退出桌面时刷新状态；更新完整备份 `H`。 |
| Electron 用户资料 | `H/desktop-profile/`。 | 原地保留并完整备份。 |
| 弹幕/气泡与未读提醒 | 最新气泡、去重及主动消息状态在 `D/social/delivery.json`；主动消息偏好在 `social/settings.json`；周报未读状态在 `S/state/upstream-review.json`。 | 没有独立可自定义的“弹幕设置文件”。气泡显示 12 秒、轮询 8 秒为前端常量。现有状态由相应目录保存；不要把代码常量当作用户偏好。 |
| 外部用量记录 | Codex 日志来自 `Q_PET_SESSIONS_DIR` 或 `${CODEX_HOME}/sessions`；pi/Claude 默认 `~/.pi/agent/sessions`、`~/.claude/projects`。余额由本机代理提供，面板只做内存缓存。 | 这些外部账本不归 Q-PET 更新器拥有，不会被更新器修改，也不在 `H` 备份中。AstrBot/MaiBot 数据库里的用量随实例保存。 |

### 清单源码依据

- 统一组件路径与凭据副本：`tools/suite/CONFIGURATION.md:9–27`。
- 宠物设置及保存：`panel/Core/PetProfile.cs:6–36,125–172`。
- 社交根、设置、气泡与绑定：`panel/Social/SocialEngine.cs:9–30,94–121,143–159,192–227,280–315`。
- CC Switch：`panel/Social/SwitchProviders.cs:9–21,65–94`；`panel/providers/cc-switch.py:2–12,441–445`。
- 模型凭据引用：`panel/Social/LocalModel.cs:29–32,54–72`；`panel/Social/SuiteProvider.cs:24–64`。
- Windows 凭据：`panel/Social/QqCredential.cs:20–25,31–61`。
- 记忆：`panel/Social/CompanionMemory.cs:29–53,534–536,605–663`。
- MaiBot 数据库与衰减：`vendor/maibot/src/common/database/database.py:26–33`；`vendor/maibot/src/config/config.py:74,137`；`vendor/maibot/src/config/official_configs.py:3315–3347`。
- Live2D：`panel/ModelLibrary.cs:9–39`；`tools/Install-Codex.ps1:83–93`。
- 桌面窗口与资料：`desktop/main.cjs:10–16,47–68`。
- 气泡与提醒：`panel/www/desktop.mjs:135–173,406`；`panel/UpstreamReview.cs:44–45,59–70`。
- 外部用量：`panel/Program.cs:153`；`panel/PanelService.cs:29–39,249–256`。

## 3. 已实现的更新事务

1. 准备 `A/updates/<job>/source` 与独立 `suite`，构建后执行 5 类运行冒烟。旧代仍保留。依据 `tools/upstream/local_update.py:579–618,704–746`。
2. 对旧代、目标代和锚点持有生命周期锁，停止面板与组件后才复制个人数据。依据 `737–750`。
3. `preserve_personal` 将组件个人文件复制到 `backup/suite` 并复制至新代；将完整 `H` 复制到 `backup/qpet`，但 `H` 自身保持原位；旧 LLBot 核心的非托管文件进入 `backup/llbot`。每项校验哈希，写 `backup/inventory.json`。依据 `412–482`。
4. 托管代码被修改/删除、新托管文件或管理标记与个人文件冲突时拒绝切换。旧 R3/R4 对应保护在当前代码中已经存在。依据 `421–437,458–472`。
5. 新代配置完成后，`require_preserved` 递归要求旧统一配置的所有键和值仍存在，只允许增加默认字段。依据 `373–386,752–754`。
6. 原子发布激活指针并启动组件和面板；健康检查完成后，事务日志的 `verified` 记录才成为完成证据。依据 `636–680`。
7. 失败时恢复旧指针和运行进程；显式回滚使用上一代快照，同时保留停用的新代和其中更新后的聊天/设置。依据 `695–702,755–799`。

### 回滚语义

“保留新数据”不等于旧代立即能够使用新代数据库。显式回滚恢复上一代的设置和数据库快照；新代期间产生的数据仍保存在停用的新代目录，避免将新 schema 数据库盲目复制到旧程序。任何保留策略都必须尊重这个边界。

`H` 全目录备份还包括程序构建、Electron 和资料目录。因此每次备份可能较大；当前没有自动清理策略，磁盘占用会随更新增加。

## 4. 测试证据与覆盖边界

本次执行：

```text
python -B -m unittest discover -s tools/upstream/tests -p test_local_update_preservation.py -v
Ran 5 tests in 0.787s
OK
```

5 个通过的测试分别验证：

- 实际配置生成器保留原生设置、历史、数据库、个人插件和授权范围。
- 统一配置出现未知字段时拒绝更新并保留原件与已验证备份。
- 共享角色、API 与群配置保留。
- 显式回滚不覆盖新代设置/历史，Q-PET 原地数据保持。
- 激活失败后恢复原配置、数据库和运行目标。

依据为 `tools/upstream/tests/test_local_update_preservation.py:151–253`。测试文件开头明确说明进程启动是 fixture，而配置生成、SQLite 写入、备份、指针、回滚使用生产实现。

仓库另外包含真实 Windows 运行验证：`tools/upstream/tests/smoke_local_update.py:95–103,155–185` 创建 LLBot、AstrBot、MaiBot、Q-PET 四类合成私有 sentinel，验证真实进程切换、生命周期锁与回滚。本次只读审计没有重新执行 Windows runner，不能将代码存在写成新一次 Windows 实测结果。

现测试没有覆盖真实 `SocialEngine` 启动后对带未知字段设置的回写，也没有穷举宠物设置、外部 Live2D 资源、CC Switch 原库、语音与气泡偏好的真实往返。`private-preferences.json` 中任意字节保留，不能替代真实设置加载/保存测试。

## 5. 新阶段 E 的差距与可实施范围

| 编号 | 触发条件与根因 | 当前结果与影响 | 建议修复及验证 |
| --- | --- | --- | --- |
| E-G1 | 点击一键更新时，`local_update.py:708–721` 直接检查上游并生成本机候选。 | 有本机构建和测试，但没有证明候选已经通过 Q-PET CI；不满足默认稳定通道。 | 增加 Q-PET 已验证发布/commit 选择与证据检查；保留当前上游准备流程为高级模式。测试未过 CI、证据错配或版本变化时拒绝稳定应用。 |
| E-G2 | `suite.mjs:679–682` 直接发送空对象启动更新。 | 没有候选摘要、风险、文件列表或高级二次确认。 | 增加不可变候选预览，绑定安装代际与候选 SHA；确认后重新核验；高级更新需要服务端可核对的二次确认。 |
| E-G3 | `WindowsRuntime.build` 固定 `-SkipQPet -NoBind`，测试引用现有 Q-PET DLL。 | 只重建上游组件；Q-PET 本体/桌面代码不随该按钮升级。 | 完整稳定更新需要增加 Q-PET 程序暂存、验证、切换与回滚；不能以现组件更新代替整应用验收。 |
| E-G4 | `configure.py` 对已保存配置使用字段集合全等校验。 | 未知字段会安全阻止更新，原件不丢；但无法带未知字段成功升级。 | 分离磁盘保留规则与 API 输入白名单；同 schema 的未知扩展原样保留，不受理未知 API patch，不透传未知字段为执行参数。保留 `require_preserved` 检查。 |
| E-G5 | 社交设置包含未来字段；真实启动 `RefreshSuite → ApplySuite → ConfigureCore`。`SocialSettings` 没有扩展数据。 | 未知字段在反序列化后消失，随后 `settings.json` 被重写。这是文件复制测试以外的实际保护缺口。 | 先写真实设置往返失败测试；加入 schema 与扩展字段保存；API 可修改字段仍需独立白名单。覆盖套件绑定与普通保存两条路径。 |
| E-G6 | 宠物存档、模型选择或活动记忆含未知字段，随后触发保存。 | 类型化写回可能丢弃未知数据；尚无覆盖全部个人设置的 schema 迁移策略。 | 优先修复 `PetData/PetSettings/PetGrowth` 与社交设置；模型与记忆独立验证。支持旧无 schema 的加法迁移；未知未来 schema 停止写入。 |
| E-G7 | 多次更新产生备份与代际目录。 | 无最近 N 份保留策略，空间持续增加。 | 首先只清理有完成证据、未被事务引用的旧备份；活动代、上一代、未完成任务、含需保留新数据的停用代不能自动删除。测试失败/回滚/中断时不清理必要数据。 |
| E-G8 | 自选 Live2D 模型或 Core 在 `H` 外。 | 选择文件保留，外部资源本体不属于备份；无法保证资源被第三方删除后恢复。 | 明确外部引用边界并验证可读；如需统一托管，新增用户资产导入到 `H/assets/`，完整解析模型依赖和路径边界，保留授权文件，不移动原件。 |

### 推荐最先拆分的修复

1. **个人设置未知字段往返**：范围 `panel/Core/PetProfile.cs`、`panel/Social/SocialEngine.cs` 及对应 CoreChecks。测试应执行实际读取、套件绑定/已知设置保存，再逐字段比较。未知字段保留不能扩大远程/API 可修改的字段集合。
2. **统一配置扩展字段兼容**：范围 `tools/suite/configure.py` 与配置/更新保护测试。现未知字段 fail-closed 测试提供了真实复现基础，应提升为成功升级且值原样保留，同时继续拒绝未知输入和不支持 schema。
3. **更新预览与通道选择**：复用现有事务和恢复引擎，新增候选选择、验证证据和预览确认。完整本体升级另需程序切换设计，不应仅修改按钮文字就宣布完成。

## 6. 当前可验收状态

| 要求 | 审计状态 |
| --- | --- |
| 独立构建、备份、原子切换、自检与失败回滚 | 已实现；本次 5 个配置/保留测试通过。 |
| 默认拉取已过 Q-PET CI 的稳定版本 | 未实现。 |
| 预览摘要、风险与文件，并确认高级模式 | 未实现。 |
| 统一配置有 schema | 已有 schemaVersion 1；其未知字段策略当前是拒绝。 |
| 所有个人设置未知字段成功保留 | 未完成；真实面板回写存在缺口。 |
| 最近 N 份备份保留 | 未实现。 |
| 所有自选 Live2D 资源都被备份 | 不成立；外部路径只保存引用。 |
| 原生实例设置、DB、个人插件保留 | 有生产逻辑和有效合成测试。 |
| 当前按钮升级完整 Q-PET 本体 | 不成立；固定跳过本体安装。 |

