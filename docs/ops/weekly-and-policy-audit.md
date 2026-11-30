# 每周上游报告与仓库策略审计

审计日期：2026-11-30（UTC）。

审计基线：`48ytw4q7zg-sudo/Q-PET`，默认分支 `main`，提交 `6cf5e1e96dd5264c06d3a00acc3847ec82e80ff9`。

本文件记录阶段 A3、D、F 的基线事实与最小修复范围。审计时没有修改产品代码、提交 Git 变更、删除分支或改变远程设置。后续实现应记录自己的提交和验证结果，不能把本文件中的待办描述为已通过的验收。

## 1. 仓库与权限事实

仓库清单及登录浏览器核对结果：

| 项目 | 审计时的实际状态 | 证据来源 |
| --- | --- | --- |
| 默认分支 | `main`，上述基线提交 | GitHub 分支/仓库读取与本地 checkout |
| 其他分支与 PR | 当前仅有 `main`，无 open PR；PR #1–#12 已合并 | GitHub 分支与 PR 清单 |
| Allow GitHub Actions to create and approve pull requests | 已开启 | 登录浏览器：Settings → Actions → General → Workflow permissions |
| 默认 Actions token | 只读；具体 job 按需声明写权限 | 同一设置页与 `.github/workflows/upstream.yml` |
| GitHub 内置合并后删分支 | `delete_branch_on_merge=false` | 登录浏览器：仓库 General 设置 |
| 主分支保护 | `main protected=false`；rulesets 为空 | GitHub 分支/ruleset 读取，登录浏览器核对 |

已开启的 Actions 设置允许工作流创建/批准 PR，但不表示必须批准，也不授予本地 CLI 或 GitHub 连接器额外的 administration 权限。当前上游工作流没有批准 review 的步骤。

## 2. D1–D6 差距矩阵

| 要求 | 当前实现 | 判定 |
| --- | --- | --- |
| D1 每周 cron 与手动触发 | `upstream.yml:4–18` 使用 `17 3 * * 1`，有 `workflow_dispatch`。全局 `contents: read`，准备/最终合并 job 分别申请需要的写权限。 | 已有。 |
| D2 创建 PR 后人工批准或独立检查；不得在同一工作流创建、批准、合并三连 | `upstream.yml:86–96` 显式执行只读 reusable `suite.yml`，checkout 精确 candidate SHA，不继承 Secrets。最终写入 helper 来自受信任的旧 base。没有 approve-review API。 | 已有独立验证环节；不是自我批准三连。 |
| D3 跟踪版本、代码与文档 | `UpstreamReview.cs:409–479` 读取稳定 release/官方 tag、默认分支 tip、安装基线到 tip 的 compare 和当前 README，来源固定为六个官方组件仓库。 | 部分满足；不是完整 changelog/文档跟踪，配置 schema、许可证等报告路径规则有缺口。 |
| D4 `docs/upstream-reports/YYYY-Www.md` | 当前维护程序生成版本状态 JSON，并发布 `third_party/upstream-status.json` 到 `refs/notes/qpet-upstream-status`。 | 没有要求的 Markdown 周报归档。 |
| D4 有潜在影响再开 issue | 工作流没有 `issues: write`，当前维护代码没有 issue 创建/更新 API。 | 没有影响 issue 或幂等去重。 |
| D4 应用通知 | `UpstreamReview.cs:195` 对潜在影响且未读的报告返回 `Unread=true`；`desktop.mjs:167–178` 显示 `maintenanceNotice` 按钮并打开维护界面。 | 已有提醒按钮，未连接 Actions 规则周报/issue，也不是弹幕消息。 |
| D5 无 Key、超时、限流或预算不足时规则降级 | 手动入口 `CompanionSuite.cs:105` 拒绝无模型；自动入口 `UpstreamReview.cs:258–261` 直接返回。模型出错后只记录 failed/interrupted 并保留旧报告。 | 真实差距：没有规则降级。Actions 版本检查不依赖模型，但不是完整规则影响周报。 |
| D5 JSON 校验与有界输入 | `UpstreamReview.cs:516–552` 严格校验字段、枚举、组件完整性和官方 evidence ID。compare 最多八个文件、每段 patch 260 字符、摘要 2,400 字符；模型输出最多 8,192 tokens。 | 已有，必须保留。尚无独立预算耗尽的降级路径。 |
| D5 模型只摘要，风险来自规则/测试 | `ParseReport` 使用模型的 `potentialImpact` 和总体/组件 `risk`；仅在证据不足或模型自身报告高风险时上调。 | 不满足；需要规则先确定风险，模型不得降低规则风险。 |
| D6 每周一次、本机模型配置与离线处理 | 七天尝试记录、跨进程 lease、本机模型配置使用均已存在。离线取证失败仍消费七天尝试并记录失败。 | 正常模型场景已有；离线不是静默跳过。 |

上述位置均指审计基线；行号可能随后续修复移动。

## 3. 自动合并的精确身份与状态顺序

`tools/upstream/workflow.py` 的 `finalize` 当前按以下顺序执行：

1. 第 575 行前后：核对 PR、base、candidate head、candidate tree 的身份。身份发生变化时不能发布借用旧结果的成功证明。
2. 第 583–586 行：向 **candidate head SHA** 发布 commit status，context 为 **`qpet/upstream-integration`**。
3. 第 603–609 行：创建普通 merge commit；其 tree 必须等于已验证的 candidate tree，parents 必须精确为 `[base, head]`。
4. 第 610 行：向 **新 merge SHA** 再发布相同的 `qpet/upstream-integration` status。
5. 第 612–613 行：以 `force: false` 更新默认分支 ref。
6. 第 616–622 行：若写入确认丢失，仅回读精确 ref，不重复发送写请求；若保护拒绝且 main 不等于精确 merge SHA，记录 `merge_blocked`。

因此，状态不是只写 candidate，也不叫 `qpet/upstream-validation`。工作流没有自我批准 review，也没有保护拒绝后的管理员绕过或 force fallback。

当前 `suite.yml` 通过 `upstream.yml` 的独立只读 validate job 执行；最终写 token 只交给旧 base 中的受信任 helper。F4 若选择 required status 作为等效独立检查，应明确使用的 context 与可信执行身份，并在受保护分支下验证实际行为。若选择“必须通过 PR/非作者批准”，应相应修改最终合并路径；不能为了维持旧路径而临时降低保护。

已有测试证据入口：

- `tools/upstream/tests/test_workflow.py:706–711`：精确 merge tree/parents，当前路径刻意不调用 PR merge API。
- `test_concurrent_base_commit_is_atomically_preserved_without_force_or_retry`：main 并发推进时原子拒绝，无 force 或写重试。
- `test_lost_write_ack_is_resolved_by_reading_the_ref_without_resending`：确认丢失只回读。
- `test_failed_validation_never_creates_or_updates_a_merge_ref`：验证失败不创建或推进合并 ref。

## 4. F3：自动清理与最新归档/确认要求冲突

当前存在两个删除入口：

- `.github/workflows/cleanup-merged-branches.yml:59–63`：只有手动运行且 `dry_run=true` 时不传 `--apply`。push、合并后的 PR closed、上游 workflow completed 这些自动事件都会传 `--apply`。
- `tools/upstream/workflow.py:635–641`：上游 PR 合并确认后，也会直接调用清理程序的 `--apply`。

`cleanup_branches.py` 已检查 main、protected、open PR、未合并工作和精确 SHA lease，避免并发删错。但普通分支删除前不创建 `archive/<日期>/<分支>` tag，也没有用户确认输入。旧报告分支先保存到 notes 的特例不等于新 F3 对每个待删分支的归档 tag 要求。

### 最小、可逆的立即调整

将 `deploy/upstream-policy.json` 的 `cleanupMergedBranches` 设置为 `false`。

`cleanup_branches.py:180–182` 对非 true 策略立即返回 `status=disabled`；`workflow.py:635` 同样按此字段决定是否启动清理。因此一个现有配置开关即可停止两条自动删除路径，无需改变 `enabled`、`autoMerge`、cron、Actions PR 创建权限或默认分支名。

GitHub 内置 `delete_branch_on_merge` 已确认是 false。当前仅有 main，没有必须立刻删除的其他分支。后续修复 PR 可以保留自己的分支，等形成具体删除清单、归档 tag、回滚信息并取得用户确认后再删。

以后若恢复清理，必须验证明确的分支/SHA 清单、每个归档 tag 的精确目标和用户确认，并保留已有 lease 检查。不能把“已合并”视为最新 F3 的自动删除许可。

### 最小新回归测试

- policy false 且 `apply=True` 时，cleanup 返回 disabled，不发生删除、归档或任何远程写。
- policy false 时，成功 finalize 保持其合并/报告行为，但不启动 cleanup 子进程。
- 未来删除流程在归档缺失、tag SHA 不符、确认缺失或 head 变化时全部拒绝删除。

现有 `test_cleanup_branches.py` 已覆盖已合并分支、并发 head、main 变化、open PR、保护和分页；这些测试证明竞态安全，不能证明满足新的归档与确认要求。

## 5. D5 规则报告的最小实现范围

### 5.1 规则先决定事实、风险和验证项

先根据固定官方来源与关注路径生成完整规则报告：变更统计、涉及路径、对应 Q-PET 模块、风险与理由、原始链接、建议验证项。随后才可选择调用项目模型 API 改写摘要。

以下情况应使用同一套规则报告，不得把旧报告冒充本周成功：无模型配置/API Key、模型 429、超时、预算不足、调用前模型被停用、非法 JSON、伪造 evidence ID 或组件不完整。被拒绝的模型内容不应混入降级报告。

证据不足必须明确表示“不确定/证据不足”；不能宣称“本周无影响”。规则风险不得被模型降低。报告不得宣称执行了未执行的构建或测试。

### 5.2 状态兼容必须联动

`UpstreamReview.cs:574` 的 `ValidReport` 当前要求 `ModelAssisted=true`。仅修改生成器以返回 `ModelAssisted=false` 会导致重启后报告被判无效。应同时处理状态读取、版本兼容、重启、已读状态、七天节奏与回退情形，继续保留 R1 已修复的单次时间读取和有界旧格式迁移。

手动入口、自动入口和 UI 对“没有模型”的提示也需同步，避免底层能降级而按钮仍被禁用。

### 5.3 扩展固定路径范围

`UpstreamReview.cs:484–491` 当前识别协议/协作、插件/推理、构建/依赖和 docs/README。应增加许可证、配置 schema、迁移和 changelog 的明确规则，例如 `LICENSE`、`NOTICE`、`CHANGELOG.md`、`config/schema.json`、`migrations/`，同时保留文件数、字节上限和截断声明。

不要混淆报告范围与源码导入保护：`tools/upstream/upstream_lib.py:592–639` 已有许可证/NOTICE、构建系统、包管理器、MaiBot Host/SDK 兼容保护，不应为这些已有保护开重复修复。

### 5.4 测试入口

- `panel/tests/CoreChecks/UpstreamReviewChecks.cs`：无模型、provider failure、超时、非法结果、模型停用、规则风险不可降级、来源缺失、并发与持久化。
- `panel/tests/suite.mjs`：降级报告的说明、风险和证据展示；无模型仍能检查。
- `panel/tests/suite_api.py`：实际手动入口不再因缺少模型而拒绝规则检查。

现有 CoreChecks 中“无模型不取证”与“provider failure 不产生报告”的断言属于旧语义，需替换为新的规则结果断言，同时继续证明 API 零调用、无凭据泄漏、严格来源、七天 cadence 和跨进程 lease。不能只删除这些断言。

## 6. Markdown 周报、条件 issue 与通知

在已有发布器上补充以下行为：

1. 固定 ISO 周命名的 `docs/upstream-reports/YYYY-Www.md`，每个上游包含摘要、影响范围、风险及理由、原始链接和具体建议验证项。
2. 确认无影响时写一行“本周无影响”；缺少证据不能走该分支。
3. 仅潜在影响时创建/更新 issue；以固定周和报告标记去重。
4. 规则报告、可选模型摘要和 issue 使用同一证据基线；模型输出不能指定写入路径、issue 目标或仓库。
5. 无模型与模型错误仍完成有界规则报告。
6. 复用现有 PotentialImpact/Unread 提醒语义，并按最新要求接入弹幕提示。

应明确 Markdown 存储在 main 还是报告 notes 的固定目录。当前 `publish_report` 每次从可信 main tree 叠加一个 JSON；新增历史 Markdown 时需要防止下周覆盖丢失历史报告，同时保留 notes 历史、可信主树和非强制并发保护。

对应测试入口：`tools/upstream/tests/test_workflow.py`、`test_manage.py`，以及当前包含 notes 发布测试的 `test_cleanup_branches.py`。新增测试应覆盖无模型、模型错误、无影响不建 issue、同周不重复建 issue、历史 Markdown 保留、来源缺失不标无影响。

## 7. 执行顺序建议

1. 先暂停自动删除并记录策略决定，避免新修复 PR 合并后违反 F3。
2. 修复 D5 规则降级及其状态/入口/UI 联动；使用真实失败回归验证，不重复修复 R1–R4。
3. 补固定路径、Markdown 周报、条件 issue 和通知。
4. 对照精确 candidate/merge status 顺序启用并验证 F4；遇权限不足或保护拒绝如实记录，不绕过。
5. 最后形成待删分支清单及 archive tags，提交用户确认后再执行删除。

本文件是基线审计，以上待办尚不能勾选为完成。
