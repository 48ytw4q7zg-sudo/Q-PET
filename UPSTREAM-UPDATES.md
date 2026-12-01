# 上游每周维护与本机更新

Q-PET 的六份上游源码已在同一个仓库，`Install-QPetSuite.cmd` 从这些源码构建并安装。仓库周检负责把兼容稳定版带入 GitHub；项目内周报分析版本、代码和文档影响；本机一键更新器默认构建、验证并切换 Q-PET 面板、Electron 桌宠、桌面启动器及全部上游组件。三者分别记录状态。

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

NTQQ 的后备渠道仅在该版本 npm 请求返回 **404** 且策略明确配置 `releaseFallback` 时使用。它要求官方 Release 的 tgz 和 `github-source.json` 都通过发布资产的 SHA-256 校验，tgz 还需匹配声明中的 SHA-512；包内、源码及声明的名称／版本必须一致，发布标签必须指向选定的 `sourceCommit`。网络故障、鉴权失败或其他错误不会触发这个后备渠道，也不会跳过原生资源校验。

工具链、模型供应商、QQ 登录状态和第三方自装插件不属于这六项源码的自动升级范围。维护任务不会读取使用者电脑的 `.runtime`，模型 API Key、QQ 会话和聊天记录继续保存在本机。

## 2. 从发现版本到合并的实际流程

1. **查询官方来源。** 通过 GitHub API 获取稳定发布／标签及源码提交；OneBot11 同时查询 npm 的实际稳定发布。草稿、预发行、自动降级或已经移动到另一提交的旧版本标签不能直接导入。
2. **核对源码。** 取得固定提交的归档、Git tree 和必要 blob，校验源码身份与包散列。NTQQ 的 `native/production` 保持单独取得、校验的既有边界。
3. **保留 Q-PET 补丁。** 以旧上游原版、当前 Q-PET 源码、新上游原版做 Git 三方合并。会保留可合并的宿主上下文、主动调度、附件与延迟回传等集成修改；冲突、主版本、许可或受保护的构建要求变化会阻止自动导入。
4. **发布候选。** 更新版本锁、来源和校验清单，推送独立的 `automation/upstream-...` 分支并创建 PR；主分支此时不变。如果创建 PR 的响应中断，流程不会重复提交；只有只读查询找到唯一、且分支、基线提交和候选代码都匹配的 PR，才继续验证。
5. **验证精确候选。** 维护工作流显式调用 `suite.yml`，按候选提交执行完整检查，不能借用旧提交的绿色结果。验证阶段不继承发布阶段的写入凭据。
6. **按策略合并。** 只有自动合并启用且完整验证成功，才重新核对候选 SHA、tree、PR 身份和原 main。使用同一个已验证 tree 和确定的 base/head 创建普通合并提交，再以 `force: false` 原子更新 main。并发的新 main、权限或分支规则可以拒绝更新；没有强制覆盖或管理员绕过的后备步骤。
7. **记录结果。** 如果写入确认丢失，只读查询实际 main，不盲目重试写入。main 已到达目标但 GitHub 的 PR 合并索引尚未确认时，单独记录 `main_updated_pending_pr`，不把它混成“还未更新”或“PR 已确认合并”。

完整验证包括 Windows/Linux 基础检查、真实回环 HTTP/WebSocket、生产客户端与插件接口、实际 MaiBot Host，以及 Windows 六份源码构建安装、原生 Git/媒体工具、真实 LLBot/AstrBot/MaiBot、三进程协作和目录移动后重装测试。模型供应商及 QQ 平台使用隔离测试端；这些检查不能替代自己的真实 QQ 登录、供应商兼容性和 Windows 登录重启验收。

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

运行报告保存在固定 Git notes 引用 `refs/notes/qpet-upstream-status`，每次报告形成独立提交并保留历史，不创建长期维护分支，也不修改 main 的源码清单。每次发布以经过身份校验的当前 `main` 目录树为基础，只替换报告文件；已有 notes 或旧版报告时，其提交仍作为唯一父提交，旧报告和旧源码可从历史追溯。这样在清理旧分支后，报告不会重新引入已经退出主线的旧工作流文件。发布前再次核对 main，发现并发变化就停止；notes 更新也不能强制覆盖其他写入者。

页面先解析该引用，再读取精确提交的报告，原始链接也指向同一提交。旧版 `automation/upstream-status` 仅作为只读迁移来源；只有新引用尚不存在时才回退读取，访问失败或报告损坏会明确显示失败。仓库随附的 [报告基线](third_party/upstream-status.json) 不是未来每周任务已成功的证明。

仓库每周继续保存 `docs/upstream-reports/YYYY-Www.md`，但有潜在影响才发布 issue。提醒按上游提交、规则、风险、证据范围及建议验证项生成影响指纹；仅周次、检查时间或 Q-PET 控制器提交变化，不会重复提醒。相同影响与最近一份可信机器人提醒一致时保留旧 issue（包括已关闭的 issue），不重新打开；影响有变化时创建当周提醒，同一周内更正原提醒。风险先改变、后来恢复原状，也会与最近状态比较并重新记录。建议验证项仍是待执行建议，实际 CI 结果单独核验，不能将 issue 发布成功当作兼容性测试通过。

### 3.0 主分支与临时更新分支

`main` 是统一安装和后续发行的主要源码分支。自动更新在构建、测试和审核期间使用临时分支；合入后保留分支和精确 SHA。**Clean merged branches** 的自动事件只生成只读清单；实际删除必须先创建并核验归档标签，再取得 Q 对精确清单的确认。步骤见 [分支归档流程](docs/ops/branch-cleanup.md)。

清理前会检查完整分支列表、保护状态、打开的 PR、main 的祖先关系和分支当前提交，删除时再以预期 SHA 作为租约约束。未合并、仍有打开 PR、受保护或已被其他人推进的分支会保留并说明原因；不会为达到分支数量目标丢弃独有代码。合并提交与 PR 记录继续保留在仓库历史中。

### 3.1 项目内的每周报告与提醒

安装完成后，**每周上游变更报告** 默认每 7 天检查一次。没有 API Key、模型停用、请求失败或摘要超出预算时，仍保留固定规则生成的报告。启用统一模型 API 后，才使用相同的接口、密钥和模型 ID，以有界公开证据补充摘要，并消耗供应商的正常 API 额度；模型不能降低规则风险。点击 **暂停每周检查** 可停用；**立即检查变更** 可手动执行，15 分钟内不会重复调用同一次分析。

每次收集 LLBot、AstrBot、MaiBot 及其三个协议组件的官方发布、默认分支提交、相对于本机安装提交的代码／文档比较，以及固定提交的官方 README；同时读取已发布的八来源周报，将 LLBot、MaiBot 独立文档的接口和构建风险并入对应组件。应用校验固定来源、提交、当前新加坡 ISO 周和规则版本，原始周报链接绑定不可变提交。收集时跨周会标为证据缺口，历史周报则按原生成周保留，不修改已读状态或重复调用模型。默认分支动向明确标为未发布观察；标签与发布的身份、有限的 API 返回和被截断的差异都会影响证据范围。报告重点关注：

- OneBot v11 正向 WebSocket 的连接、鉴权、动作和文件回执。
- Q-PET、MaiBot Host／Planner、AstrBot Agent／插件之间的协作接口和授权范围。
- 本地源码构建、SDK、依赖和运行入口。

报告列出变更摘要、组件影响、兼容性风险、原始链接和建议验证项。模型只能引用本次已取得的证据 ID，页面链接由本机程序映射到原始来源；无效结构或伪造证据会被拒绝。上游文档只作为分析数据，模型请求没有执行命令、修改文件或安装软件的工具。建议验证项是待执行建议，不能冒充测试结果。

发现可能影响集成的变化或证据不足以排除风险时，桌宠显示提示，统一组件页显示未读报告。阅读后可点 **标记已读**。周报和下次到期时间保存于稳定安装目录的 `state/upstream-review.json`，检查开始前就持久化此次尝试；退出或重启不会再次自动消耗这一轮模型请求。来源暂时不可用时保留旧报告，按单独的来源重试时间等待恢复，不反复计费。电脑关闭时不执行，到期后下次联网运行时补查；这不是逐提交实时推送。

旧版周报记录如果仅因两次取时产生不超过一秒的正偏差，会在持有实例租约后迁移一次。报告、已读／暂停状态和原到期时间保持不变，手动冷却也不会提前；新版使用一次取时记录精确的七天间隔。损坏或超出兼容范围的记录会保留并停止调用，不通过删除记录来重新计费。

### 3.2 一键升级整套项目

保存设置后，打开 **统一组件 → 整套与组件更新**，保持默认的 **整套稳定**，点击 **检查并预览更新**。它使用当前 Q-PET main 的精确 CI 与独立验证证明，同时重新构建 Q-PET 面板、桌宠、桌面启动器和全部组件。查看版本、风险和文件清单后，点击 **确认这份计划并升级整套**。

其他来源仍共用同一预览与确认入口：**组件稳定**仅更新上游组件与控制器；**组件高级**使用官方上游与三方合并器，需要额外确认及本机完整验证；**整套发布版**要求已发布的 Windows 源码包支持本轮协议，并核对发布资产与同一源码的完整证明。不要求逐个安装 LLBot、AstrBot 和 MaiBot。

预览列出范围、候选提交、组件版本、变动文件、风险和 CI 原始链接。整套稳定明确标为 main 精确提交、没有发布 tag；整套发布版显示 tag、资产名、大小与 SHA-256。只有确认同一份计划编号与散列后才构建或停机；计划有效期为 24 小时且只能消费一次。确认前及构建完成、停机前均重新核对计划有效期、来源、CI、本机源码与程序指纹，变化后要求重新预览。

1. 校验当前来源与固定的更新策略，将源码准备到独立的更新目录。Git 工作区与完整 ZIP 安装都使用隔离副本，原目录保留。
2. 查询官方稳定版及精确源码，核对散列、许可和构建契约。冲突、来源变化、主版本或不兼容构建条件会阻止自动导入。
3. 在新目录构建并安装上游组件，运行本机验证。准备过程不把候选注册成当前安装。
4. 验证成功后停止受管组件与桌宠，待文件停止写入，再复制配置、会话、插件数据和历史。桌宠个人目录保持原位，组件的新安装代次与旧代并存。
5. 重建必要的受管理路径与桥接插件，固定启动候选代次，核对实际后端进程来源、健康状态和面板绑定。通过后切换稳定入口；失败时保留报告并恢复旧代。新版受管文件与已有个人文件重名且内容不同，或受管文件被用户改动／删除时，会阻止自动切换，保留原文件供处理。

任务独立于设置页面运行，界面展示查询、合并、构建、验证和切换阶段。更新期间设置保存与手动启动／停止受到互斥保护，避免两套控制流程同时更改运行环境。停止组件、切换和恢复期间会同时保留原安装入口、旧代及目标代的生命周期锁；异常恢复完成前不释放参与代次的锁。工作进程被终止后，恢复进程先重新取得相关锁；若其他控制操作已占用，则保留待恢复记录并停止处理。当前结果写入原安装目录的 `state/local-upstream-update.json`；激活记录是 `state/local-upstream-active.json`，新代位于 `updates/<任务编号>/`。这些运行数据不应提交到 GitHub。

**回退到保留版本** 恢复相应 Q-PET 程序及上一代组件和它的数据快照。新版产生的新增数据仍保留在新版目录，供核对或迁移；回退不会强行把未知的新数据库格式交给旧程序。使用中的桌宠个人目录保持原位。健康检查通过后，更新器以保留最近 3 份已验证备份为目标，仅逐文件清理被其他保留备份完整覆盖的冗余副本；独有、变化、未知或未完成的数据继续保留，数量可超过 3。活动数据和程序代次不能充当冗余备份证明，也不会被这项清理删除。

整套切换要求已安装程序支持运行期租约及启动恢复协议。旧安装需先通过本版本安装入口完成一次协议引导；不能把旧程序的存活状态假定为安全。当前整套更新会拒绝外置 `Q_PET_DATA_DIR` 或不受支持的数据绑定，不自动搬迁或覆盖该目录。拒绝发生在构建、停机和切换之前，原程序与个人设置继续保留。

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
| `merged` | 仓库合并已确认；在「整套与组件更新」检查并预览后切换本机版本 |

## 4. 立即执行一次仓库检查

1. 打开仓库 **Actions**。
2. 选择 **Maintain integrated upstream sources**。
3. 点击 **Run workflow**，分支选 `main`。
4. `mode=check` 只检查和发布报告；`mode=update` 会对符合条件的新版本准备 PR 并执行完整验证。
5. 需要人工审核时取消 `auto_merge`。只有本次选择与仓库 `autoMerge` 策略都允许，才会自动合并。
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

# 默认计划：北京时间每周一 11:17，启用检查和验证后自动合并。
& $QPetPython .\tools\upstream\set_schedule.py `
    --day monday --hour 11 --minute 17 --timezone Asia/Shanghai `
    --enabled --auto-merge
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

已有新版完整安装可优先使用上节的一键更新。以下手动方式适合升级 Q-PET 自身、旧版尚无更新按钮，或需要人工处理源码冲突的情况。GitHub 合并、`git pull` 和“立即检查版本”只改变仓库或观察结果；实际程序需要安装或更新器完成构建与切换。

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

### 整套程序升级与旧安装兼容门槛

整套稳定模式只接受同一官方提交或后续提交，拒绝自动降级。main 来源要求当前精确提交的完整官方 Git tree 与可信整套 CI，不需要另发离线安装包。可选发布包另须匹配 GitHub 的资产 SHA-256、剥离后的 tag 提交和完整官方 Git tree。新增或修改的本地源码会阻止整套替换，原文件继续保留。组件源码已经相同但桌宠尚未重建时，预览仍会明确说明本次重新构建程序。

新安装的面板、Electron 和模型／核心设置命令持有程序读租约；切换器先写持久恢复门，停止旧进程后取得独占租约，才备份个人目录与替换程序。恢复门在进程意外退出后仍会阻止普通启动。重启许可仅交给当前事务的精确程序集，健康检查完成后才恢复普通启动。既有的、支持该协议的 Codex 入口会跟随当前程序集。

**旧安装不会被假定支持新锁。** 当前程序、所有仍可启动的历史构建和既有 Codex 绑定必须具备安装器实际探测过的协议与文件散列凭据。旧 DLL、未知绑定、程序目录里的额外个人文件，或位于其他目录的 `Q_PET_DATA_DIR` 都会停止整套更新。需要先关闭旧客户端，通过当前安装器完成安装／重绑定，并审核归档仍可启动的旧构建；更新器不会自动删除或搬移这些目录。一次全新安装即可支持后续整套事务升级。操作细节见 [整套升级运维说明](docs/ops/whole-suite-update.md)。
