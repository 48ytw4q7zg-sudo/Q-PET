# 上游每周维护与本机更新

Q-PET 的六份上游源码已在同一个仓库，`Install-QPetSuite.cmd` 从这些源码构建并安装。仓库周检准备兼容稳定版的更新 PR，默认等待非作者审核；规则周报跟踪版本、代码和文档影响，本机模型 API 可补充摘要；本机更新器默认预览已通过 Q-PET 完整 CI 的精确版本，再一起构建、验证和切换 Q-PET 本体与组件。三者分别记录状态。

**默认计划：每周一 03:17 UTC，即新加坡／北京时间每周一 11:17。** GitHub 定时任务可能延后开始；电脑关机不影响仓库端执行。是否已启用、某次检查或候选是否成功，以 Actions、维护报告和精确提交的测试结果为准。

## 1. 自动维护的范围

| 组件 | 项目内源码 | 稳定版本来源 |
| --- | --- | --- |
| LLBot 核心 | `vendor/llbot-core` | 上游 GitHub Releases 与对应源码提交 |
| NTQQ 协议插件 | `vendor/llbot-ntqq` | 上游稳定发布与源码；优先取得对应 npm 包，特定版本返回 404 时使用策略明确允许的官方 Release tgz |
| OneBot11 插件 | `vendor/llbot-onebot11` | npm 已发布稳定版，并核对唯一对应的 GitHub 源码标签 |
| AstrBot | `vendor/astrbot` | 上游 GitHub Releases、源码和对应 Python 包 |
| MaiBot | `vendor/maibot` | 上游 GitHub Releases、源码和对应 Python 包 |
| MaiBot OneBot 适配器 | `vendor/maibot-onebot` | 上游 GitHub Releases 与固定源码归档 |

实际版本、完整提交、包散列和许可见 [版本锁](deploy/components.lock.json) 与 [来源记录](third_party/UPSTREAMS.md)。快照来源和本地修改摘要在 [upstream-snapshots.json](third_party/upstream-snapshots.json)，集成补丁说明在 [PATCHES.md](third_party/PATCHES.md)。

仓库周报在这六个组件仓库之外，还固定跟踪 [LLBot 独立文档](https://github.com/LuckyLilliaDev/LuckyLilliaDoc) 和 [MaiBot 独立文档](https://github.com/Mai-with-u/docs)，共 **8 个来源**。AstrBot 的部署、OneBot 与 OpenAPI 文档随其组件仓库跟踪。文档仓库用于影响分析，不会成为额外安装组件。

NTQQ 的后备渠道仅在该版本 npm 请求返回 **404** 且策略明确配置 `releaseFallback` 时使用。它要求官方 Release 的 tgz 和 `github-source.json` 都通过发布资产的 SHA-256 校验，tgz 还需匹配声明中的 SHA-512；包内、源码及声明的名称／版本必须一致，发布标签必须指向选定的 `sourceCommit`。网络故障、鉴权失败或其他错误不会触发这个后备渠道，也不会跳过原生资源校验。

工具链、模型供应商、QQ 登录状态和第三方自装插件不属于这六项源码的自动升级范围。维护任务不会读取使用者电脑的 `.runtime`，模型 API Key、QQ 会话和聊天记录继续保存在本机。

## 2. 从发现版本到合并的实际流程

1. **查询官方来源。** 通过 GitHub API 获取稳定发布／标签及源码提交；OneBot11 同时查询 npm 的实际稳定发布。草稿、预发行、自动降级或已经移动到另一提交的旧版本标签不能直接导入。
2. **核对源码。** 取得固定提交的归档、Git tree 和必要 blob，校验源码身份与包散列。NTQQ 的 `native/production` 保持单独取得、校验的既有边界。
3. **保留 Q-PET 补丁。** 以旧上游原版、当前 Q-PET 源码、新上游原版做 Git 三方合并。会保留可合并的宿主上下文、主动调度、附件与延迟回传等集成修改；冲突、主版本、许可或受保护的构建要求变化会阻止自动导入。
4. **发布候选。** 更新版本锁、来源和校验清单，推送独立的 `automation/upstream-...` 分支并创建 PR；主分支此时不变。如果创建 PR 的响应中断，流程不会重复提交；只有只读查询找到唯一、且分支、基线提交和候选代码都匹配的 PR，才继续验证。
5. **验证精确候选。** 维护工作流显式调用 `suite.yml`，按候选提交执行完整检查，不能借用旧提交的绿色结果。验证阶段不继承发布阶段的写入凭据。
6. **默认等待审核。** 当前策略为 `autoMerge: false`，完整验证通过后保留 PR，等待至少一次非作者批准及主分支要求的五项完整 suite 检查。合并前分支须包含当前 base，新提交需重新检查和批准。既有自动合并路径只有在本次请求与仓库策略都允许时才会尝试，并再次核对候选 SHA、tree、PR 身份和原 main；它以同一个已验证 tree、确定的 base/head 和 `force: false` 更新引用，不能替代审核或绕过分支规则。并发的新 main、权限或保护拒绝都保留诊断。
7. **记录结果。** 如果写入确认丢失，只读查询实际 main，不盲目重试写入。main 已到达目标但 GitHub 的 PR 合并索引尚未确认时，单独记录 `main_updated_pending_pr`，不把它混成“还未更新”或“PR 已确认合并”。

完整验证包括 Windows/Linux 基础检查、真实回环 HTTP/WebSocket、生产客户端与插件接口、实际 MaiBot Host，以及 Windows 六份源码构建安装、原生 Git/媒体工具、真实 LLBot/AstrBot/MaiBot、三进程协作和目录移动后重装测试。模型供应商及 QQ 平台使用隔离测试端；这些检查不能替代自己的真实 QQ 登录、供应商兼容性和 Windows 登录重启验收。

`GITHUB_TOKEN` 创建的 PR 可能显示 **Approve workflows to run**。维护者应先查看差异，再批准原始 `pull_request` 工作流运行，取得五项真实检查结果；批准运行不等于批准代码合并。上游的可复用验证与 `qpet/upstream-integration` 提供额外证据，不能代替这五项必需检查。当前流程不自行批准 PR；手动 dispatch 的成功结果也不代替必需检查。具体保护与证明边界见 [CI 证明说明](docs/ops/ci-attestation.md) 和 [GitHub 的工作流触发规则](https://docs.github.com/en/actions/concepts/security/github_token)。

实现入口是 [.github/workflows/upstream.yml](.github/workflows/upstream.yml)、[tools/upstream/manage.py](tools/upstream/manage.py) 和 [tools/upstream/workflow.py](tools/upstream/workflow.py)。这些是流程能力说明，不是某个候选已经通过或合并的验收记录。

## 3. 在统一组件页读懂当前阶段

打开 **统一组件 → 上游维护与版本 → 立即检查版本**。该按钮只查询公开元数据，不消耗模型 API、不停止组件、不修改设置或安装程序；短时间重复查询可以使用 15 分钟内的缓存，失败和过期会标出。

| 页面信息 | 具体含义 |
| --- | --- |
| 本机已安装 | 安装记录中的组件版本与源码指纹；不是网络上刚发布的版本 |
| 安装锁版本 | 当前安装控制器携带的锁定版本 |
| 上游最新稳定版 | 本次公开来源查询结果；较新不代表已兼容 Q-PET。OneBot11 的 GitHub 标签参考以仓库检查报告核对实际发布 |
| 仓库检查候选 | 自动维护报告发现或准备的候选，不代表已安装 |
| 本机 Q-PET 来源 | 安装时记录的 Git 提交及是否有修改；ZIP／旧安装没有可信 Git 提交时明确显示未记录 |
| 当前 main 验证 | 仅使用与当前 main 精确对应的完整 CI 或上游整套验证证明 |
| 周检工作流／检查报告 | GitHub 的启用状态、最近任务、最后尝试及最近成功；失败不抹掉旧成功，但旧结果不冒充新结果 |

运行报告保存在固定 Git notes 引用 `refs/notes/qpet-upstream-status`，每次报告形成独立提交并保留历史，不创建长期维护分支，也不修改 main 的源码清单。每次发布以经过身份校验的当前 `main` 目录树为基础，叠加状态 JSON、本周 `docs/upstream-reports/YYYY-Www.md`，并保留经校验的历周 Markdown。周名按新加坡／北京时间（UTC+8）的 ISO 周计算；报告文件位于该报告提交，页面的原始链接指向精确提交，并非要求在 main 每周产生一次源码提交。已有 notes 或旧版报告时，其提交仍作为唯一父提交，旧报告和旧源码可从历史追溯。这样在清理旧分支后，报告不会重新引入已经退出主线的旧工作流文件。发布前再次核对 main，发现并发变化就停止；notes 更新也不能强制覆盖其他写入者。

仓库周报使用固定规则，**不调用模型 API，也不需要模型 Key**。每个来源列出摘要、影响到的 Q-PET 模块、风险及理由、原始链接和具体建议验证项。证据足够且关注范围无影响时写“本周无影响”；证据缺失、截断或来源异常会标明限制，不能据此判定兼容。只有潜在影响或证据缺口时才创建／更新同周 issue，按周标记去重；周报发布与源码候选是否成功分别记录。

页面先解析该引用，再读取精确提交的报告，原始链接也指向同一提交。旧版 `automation/upstream-status` 仅作为只读迁移来源；只有新引用尚不存在时才回退读取，访问失败或报告损坏会明确显示失败。仓库随附的 [报告基线](third_party/upstream-status.json) 不是未来每周任务已成功的证明。

### 3.0 主分支与临时更新分支

`main` 是统一安装和后续发行的主要源码分支。自动更新在构建、测试和审核期间使用临时分支；合入后保留分支和精确 SHA。**Clean merged branches** 的自动事件只生成只读清单；实际删除必须先创建并核验归档标签，再取得 Q 对精确清单的确认。步骤见 [分支归档流程](docs/ops/branch-cleanup.md)。

清理前会检查完整分支列表、保护状态、打开的 PR、main 的祖先关系和分支当前提交，删除时再以预期 SHA 作为租约约束。未合并、仍有打开 PR、受保护或已被其他人推进的分支会保留并说明原因；不会为达到分支数量目标丢弃独有代码。合并提交与 PR 记录继续保留在仓库历史中。

### 3.1 规则周报、可选模型摘要与提醒

安装完整套件后，**每周上游变更报告** 默认每 7 天检查一次，不以模型 API 已启用为前提。点击 **立即检查变更** 可手动生成规则报告；点击 **暂停每周检查** 停用自动检查，之后可用 **启用每周检查** 恢复。模型已保存、启用且可用时，才使用同一接口、密钥和模型 ID，以有界公开证据补充摘要，消耗供应商的正常 API 额度。无 Key、模型停用、调用失败、限流、输入超预算或返回结构不合规时，仍保留规则结论；模型不得降低风险或把建议验证项当作已执行测试。

本机直接收集六个组件仓库的官方发布、默认分支提交、相对于本机安装提交的代码／文档比较及固定提交的文档，并读取经过身份核对的仓库八来源周报，补充独立文档影响及完整周报链接。若无法取得官方周报，会明确标注独立文档影响待确认，不声称完成八来源取证。默认分支动向明确标为未发布观察；标签与发布的身份、有限的 API 返回和被截断的差异都会影响证据范围。报告重点关注：

- OneBot v11 正向 WebSocket 的连接、鉴权、动作和文件回执。
- Q-PET、MaiBot Host／Planner、AstrBot Agent／插件之间的协作接口和授权范围。
- 本地源码构建、SDK、依赖和运行入口。
- 配置 schema、数据迁移、许可证／NOTICE 和 changelog 的变化。

报告列出变更摘要、组件影响、兼容性风险、原始链接和建议验证项，风险由固定规则判定。模型只能引用本次已取得的证据 ID，页面链接由本机程序映射到原始来源；无效结构或伪造证据会被拒绝并保留规则报告。上游文档只作为分析数据，模型请求没有执行命令、修改文件或安装软件的工具。建议验证项是待执行建议，实际兼容性须由构建、契约及运行验证确认。

发现可能影响集成的变化或证据不足以排除风险时，桌宠显示提示，统一组件页显示未读报告。阅读后可点 **标记已读**。周报和检查时间保存于稳定安装目录的 `state/upstream-review.json`。程序在取得跨进程租约后、取证前持久化本次尝试时间，并将下次自动检查设为该时间加 **7 天**；这一周期按已接纳的尝试计算，不以模型调用成功为前提。

无 Key 的规则检查、离线或取证超时的静默略过、失败和中断都会保留已记录的七天周期。离线略过不调用模型，不生成虚假新报告，也不会因重启或网络恢复立即自动重试；旧报告继续保留并注明本次状态。电脑关闭时不执行，到期后下次运行会尝试检查。需要提前重试时，可在上次尝试的 **15 分钟冷却期**之后点击 **立即检查变更**；每次接纳的手动尝试也会重新设置七天后的自动检查时间。检查频率是自动每七天加用户主动触发，不是逐提交实时推送。

旧版周报记录如果仅因两次取时产生不超过一秒的正偏差，会在持有实例租约后迁移一次。报告、已读／暂停状态和原到期时间保持不变，手动冷却也不会提前；新版使用一次取时记录精确的七天间隔。损坏或超出兼容范围的记录会保留并停止调用，不通过删除记录来重新计费。

### 3.2 预览并更新 Q-PET 本体与组件

先保存或还原表单中的修改，再在 **本机源码与组件更新** 选择模式并点击 **检查并预览更新**。不需要逐个安装 LLBot、AstrBot 和 MaiBot：同一事务包含 Q-PET panel／desktop 本体及所需组件。

- **稳定 · 已通过 Q-PET 完整验证** 是默认模式，只选择固定 Q-PET 仓库已通过完整 CI 的精确 main 提交，核对五个作业及必要步骤，不凭标签、版本名或整体绿色图标认定通过。最新 main 还在验证时，预览会明确说明采用此前已验证的版本；无法确认的降级或分叉会被拒绝。
- **高级 · 直接同步上游并本机构建** 使用官方来源和既有三方合并器导入上游更新，保留可合并的 Q-PET 集成修改。它没有稳定候选的云端验证证明，须查看风险及完整文件清单，额外勾选确认，再接受第二次确认；本地构建与契约验证通过后才切换。

预览包含当前及候选精确提交、风险理由、完整变更文件清单和可用的 CI 证明，有效期 **24 小时**。点击 **确认并更新此版本** 只授权该候选。预览已消费、过期，或来源、安装、候选及验证证明发生变化时必须重新检查；构建完成后仍会复核有效性。

1. 核对本次预览、当前来源、安装归属和个人数据目录，将候选源码准备到独立更新目录。Git 工作区与完整 ZIP 安装都使用隔离副本，原目录保留。
2. 稳定模式复核精确 Q-PET CI 证明；高级模式核对上游散列、许可和构建契约。冲突、来源变化、主版本或不兼容构建条件会阻止自动导入。
3. 在新代际中构建并安装组件，同时把 Q-PET 本体构建到该代际的 `apps/qpet`，运行源码与组件契约验证。不会运行覆盖活跃桌面目录和快捷方式的普通安装入口，准备过程不激活候选。
4. 验证成功后正常停止受管组件与桌宠，待文件停止写入，再备份个人数据并记录哈希，复制组件配置、会话、插件数据和历史，保留未知配置字段。桌宠个人数据目录保持原位，新旧程序和组件代际并存。
5. 重建必要的受管理路径与桥接插件，通过**同一个激活指针**选择 Q-PET 本体和组件，启动前校验程序清单、完整文件哈希及私有运行时，再核对实际进程来源、健康状态和面板绑定。失败时保留报告，按事务记录恢复旧指针和进程。新版受管文件与已有个人文件重名且内容不同，或受管文件被用户改动／删除时，会阻止自动切换，保留原文件供处理。

任务独立于设置页面运行，界面展示查询、合并、构建、验证和切换阶段。更新期间设置保存与手动启动／停止受到互斥保护，避免两套控制流程同时更改运行环境。停止组件、切换和恢复期间会同时保留原安装入口、旧代及目标代的生命周期锁；异常恢复完成前不释放参与代次的锁。工作进程被终止后，恢复进程先重新取得相关锁；若其他控制操作已占用，则保留待恢复记录并停止处理。当前结果写入原安装目录的 `state/local-upstream-update.json`；激活记录是 `state/local-upstream-active.json`，新代位于 `updates/<任务编号>/`。这些运行数据不应提交到 GitHub。

明确配置的外置 `Q_PET_DATA_DIR` 也纳入只读备份及哈希记录，不移动其位置；若它位于 `Q_PET_HOME` 内则避免重复备份。路径为相对路径、符号链接或与更新目录互相包含等无法安全界定的情形，会在应用前拒绝。外部 CC Switch 原数据库、外部 Live2D 文件和操作系统凭据库等引用资源不会被搬动，完整范围见 [数据位置审计](docs/ops/data-storage-audit.md)。

**回退到保留版本** 恢复之前的 Q-PET 本体、组件和该组件代际的数据快照。新版产生的新增组件数据仍保留在新版目录，供核对或迁移；回退不会强行把未知的新数据库格式交给旧程序。使用中的桌宠个人数据目录保持原位。备份默认保留最近 **3 份**，但只清理能证明内容已有其他保留副本的旧备份；独有、用户修改过、未完成或无法验证的备份继续保护，实际数量可能超过 3 份并在状态中说明。程序与数据代际不自动删除，因此仍需预留额外磁盘空间。

详细事务、恢复与验证边界见 [本机整套更新与恢复](docs/ops/local-update.md)。NTQQ 原生部分仍依赖锁定、校验的官方二进制；更新流程不提供 QQ 登录、LLBot 授权，也不替代自有代码、桥接插件和素材的分发授权，不能宣称所有文件均可从公开源码重建。

常见候选阶段：

| 阶段 | 下一步 |
| --- | --- |
| `unchanged` | 本次没有源码更新；按需检查本机是否落后于既有 main |
| `testing` | 候选正在完整验证，等待结果 |
| `awaiting_review` | 验证通过且自动合并关闭，审核 PR |
| `validation_failed`／`blocked` | 查看 CI、兼容性或冲突诊断，修复后重新验证 |
| `merge_blocked` | 查看分支规则、权限或 main 并发变化；不强推覆盖 |
| `identity_changed`／`needs_revalidation` | 当前身份或内容不再匹配原验证，需要新一轮检查 |
| `main_updated_pending_pr` | 精确已验证 tree 已写入 main，PR 合并索引仍待 GitHub 确认；本机未更新 |
| `merged` | 仓库合并已确认；本机仍需预览更新或手动安装 |

## 4. 立即执行一次仓库检查

1. 打开仓库 **Actions**。
2. 选择 **Maintain integrated upstream sources**。
3. 点击 **Run workflow**，分支选 `main`。
4. `mode=check` 只检查和发布报告；`mode=update` 会对符合条件的新版本准备 PR 并执行完整验证。
5. 保持 `auto_merge` 关闭；当前仓库 `autoMerge` 也默认关闭，验证成功后等待非作者审核。即使将来两项开关都启用，也不能替代主分支要求的批准和五项完整检查。
6. 查看本次运行的 summary、检查报告和实际 PR；不要只根据任务已开始判断结果。

仓库必须允许 Actions 运行，并在 **Settings → Actions → General → Workflow permissions** 中启用 **Allow GitHub Actions to create and approve pull requests**。任务在自身工作流中声明所需的 `contents` 和 `pull-requests` 写权限，不需要把仓库所有任务的默认令牌改成读写权限。

若报告显示 `actions-pr-creation-disabled`，表示 GitHub 明确拒绝 Actions 创建 PR，应检查上述选项；无法开启时仍可选择 `mode=check`，不会跳过验证或直接写入 main。

若 GitHub 仓库策略或分支规则阻止操作，工作流会保留 HTTP 状态、固定错误分类、请求编号及经过校验的权限／限流响应头，不输出令牌或任意服务端错误正文。`integration-permission-denied` 代表接口拒绝了当前集成的权限，不能仅据此认定具体缺少哪项权限；`rate-limited`、`protected-reference` 和 `reference-conflict` 分别提示限流、保护规则及并发冲突。报告发布失败时，上一份成功记录继续保留，新运行在 Actions 中显示失败；不要把“存在 workflow 文件”或旧报告当作本轮已经成功。关闭策略 `enabled` 后，即使工作流被触发也只记录停用状态。

## 5. 修改时间、启用状态与自动合并

`tools/upstream/set_schedule.py` 同时修改策略和 workflow 的 UTC cron，避免只改一个文件。支持的时区是 **UTC、Asia/Singapore、Asia/Shanghai**；星期参数使用 `monday` 到 `sunday`，时为 0–23、分为 0–59。跨 UTC 日期时会换算星期。

下面在**已有 Git 工作区且套件安装完成**的项目根目录执行，使用项目内的 Python 和 Git：

```powershell
if (!(Test-Path -LiteralPath '.git')) {
    throw '这是 ZIP 副本；修改计划需要在自己的 Git 工作区提交到 GitHub。'
}
$QPetInstalled = Get-Content '.\.runtime\suite\state\install.json' -Raw | ConvertFrom-Json
$QPetPython = $QPetInstalled.paths.python
$QPetGit = $QPetInstalled.paths.git
$env:PATH = (Split-Path -Parent $QPetGit) + [IO.Path]::PathSeparator + $env:PATH

# 默认计划：新加坡/北京时间每周一 11:17，自动检查、准备更新与验证，等待非作者审核。
& $QPetPython .\tools\upstream\set_schedule.py `
    --day monday --hour 11 --minute 17 --timezone Asia/Shanghai `
    --enabled --no-auto-merge
if ($LASTEXITCODE -ne 0) { throw '计划修改失败，请查看上面的错误。' }
```

例如改为每周二新加坡时间 20:30，并保留人工审核：

```powershell
& $QPetPython .\tools\upstream\set_schedule.py `
    --day tuesday --hour 20 --minute 30 --timezone Asia/Singapore `
    --enabled --no-auto-merge
```

`--no-enabled` 停用仓库维护；`--enabled` 恢复。每次调用都会设置计划，单独修改开关时也应明确带上要保留的星期与时间；不传时间参数会采用脚本默认的周一 11:17 新加坡时间。

检查差异，只提交此次计划修改和重算后的资源清单：

```powershell
& $QPetGit diff -- deploy/upstream-policy.json .github/workflows/upstream.yml
& $QPetGit add -- deploy/upstream-policy.json .github/workflows/upstream.yml
& $QPetPython .\tools\file-checksums.py --write
if ($LASTEXITCODE -ne 0) { throw '生成资源清单失败。' }
& $QPetGit add -- SHA256SUMS.txt
& $QPetGit diff --cached --check
if ($LASTEXITCODE -ne 0) { throw '待提交文件检查失败。' }
& $QPetPython .\tools\file-checksums.py
if ($LASTEXITCODE -ne 0) { throw '资源校验失败。' }
& $QPetGit commit -m 'Configure weekly upstream maintenance schedule'
if ($LASTEXITCODE -ne 0) { throw '提交未完成。' }
& $QPetGit push
if ($LASTEXITCODE -ne 0) { throw '推送未完成。' }
```

运行前检查 `git status` 和已暂存内容，避免把无关改动混入此提交。在功能分支修改时，通过自己的 PR 合入默认分支后才改变周检。脚本只改源码，不直接向 GitHub 写设置，也不会创建 Windows 后台任务。新计划推送到默认分支还会触发工作流自身的配置变更检查。

## 6. 将已验证源码安装到自己的电脑

已有新版完整安装可优先使用上节的预览更新，一起升级 Q-PET 本体与组件。以下手动方式适合旧版尚无预览更新入口、手工维护源码改动或处理冲突的情况。GitHub 合并、`git pull` 和“立即检查版本”只改变仓库或观察结果；实际程序需要安装或更新器完成构建与切换。

### 使用 Git

1. 在统一组件页停止全部组件，从托盘退出桌宠。
2. 在项目目录检查 `git status --short`、当前分支和 origin。个人改动先保留并处理，不能用强制重置删除。
3. 工作区干净、已经处于自己的 `main` 时，执行 `git pull --ff-only origin main`；失败时按差异处理，不继续安装未知混合版本。
4. 双击 **`Install-QPetSuite.cmd`**。它构建所选源码，保留 `.runtime` 下的模型设置、QQ 配置、插件数据和聊天历史。
5. 成功后运行 **`Start-QPetSuite.cmd`**，核对统一页的本机版本、Agent 测试及 QQ 实际状态。

没有全局 Git 时可使用上节 `$QPetGit` 的私有路径。下载的是某个精确提交时，先在 GitHub 核对该提交的整套验证，不将另一个 main 的绿色结果套用过来。

### 使用 ZIP

1. 停止全部组件并退出桌宠，取得所需的完整新源码 ZIP，在另一个短路径完整解压。
2. 保留旧源码文件夹。旧目录有个人源码改动时，先对照并移入新版本；不要直接用 ZIP 覆盖它们。
3. 若要沿用同机配置，把旧项目的**整个 `.runtime`** 移到新项目根目录。新位置尚不应有另一套正在使用的 `.runtime`；不要混合两个实例的数据库或虚拟环境。
4. 在新目录运行 **`Install-QPetSuite.cmd`**。安装器按目录移动流程重建绝对路径相关环境，同时保留实例数据；不要直接启动移动后的旧 Python 入口。
5. 成功后运行新目录的 **`Start-QPetSuite.cmd`** 并验收；移动详情见 [Windows 指南](INSTALL-WINDOWS.md#34-同一台电脑上移动整个项目文件夹)。

本机更新器在独立代次中保存新源码和程序；手动安装仍应先保留原目录。ZIP 来源没有记录可信 Git 提交时，页面会明确显示；源码指纹与实际安装记录仍可用于核对。不要删除 `.runtime` 来“强制升级”，也不要把它提交到 GitHub。

## 7. 更新后验收与故障定位

- **先看来源：** Vendor、源码指纹、buildId 与实际运行路径正确，安装退出码为 0。
- **再测桌面：** 模型接口返回真实内容，当前 Agent 进入真实 MaiBot／AstrBot 流程，附件、工具和延迟输出正常。
- **最后测 QQ：** 授权私聊和测试群文字获得实际 `message_id`；普通文件获得实际 `file_id`。混合输出部分失败时保留进度，不重复整批。
- **候选失败：** 查看自动维护报告及 CI，不改本机凭据来掩盖源码构建或接口问题。
- **本机安装失败：** 保留具体错误和 `.runtime`，处理对应组件后重跑安装器。返回旧源码也应重新安装；不能假定更换一个版本号就回滚了上游已经迁移的数据。

功能边界见 [CAPABILITIES.md](CAPABILITIES.md)，发送回执与实际测试分层见 [COOPERATION.md](COOPERATION.md)，上游作者与许可见 [CREDITS.md](CREDITS.md)。
