# 独立 CI 证明与主分支门禁

## 目的与权限边界

`Trusted suite attestation` 在 `Unified companion suite` 完成后执行，只运行默认分支的可信代码。它不 checkout、导入、执行 PR 代码，不下载候选构建产物，也不接收候选提供的脚本、任务名单或“通过”标记。

权限只含 `contents: read`、`actions: read`、`pull-requests: read` 和 `statuses: write`。只读 PR 权限用于重新确认当前 PR 的 head、base、合并状态及合成 merge commit。checkout 固定 Action SHA，并设置 `persist-credentials: false`；status token 只提供给证明步骤。

证明器默认 dry-run。GitHub 工作流使用 `--publish` 才向固定仓库 `48ytw4q7zg-sudo/Q-PET` 写固定 context `qpet/upstream-integration`。本次本地测试没有发送实际 status，也没有修改分支保护。

## “已经通过 CI”的精确定义

GitHub 的 `workflow_run.head_sha` 不能直接当作实际测试的 commit。例如 PR #15 的 run `46446172255` 元数据 head 为 `26ff120f6476b3abce10d762bc691b032f08a82b`，而 checkout 日志中的实际测试 commit 是 `5285479c68933f34133b59ff960258501e843286`，即把该 head 合入当时 main `cc518eca9f33a216ab5f3133681769a701ab4ecd` 的合成 merge。

证明必须同时满足：

1. 完成事件与重新读取的 run 在仓库 ID、run ID、workflow ID、路径、名称、event、attempt、head SHA、head branch 和结论上相符。只接受直接 `pull_request` 或 main 的 `push`，可复用上游验证的调用者由原有 finalize 另行处理。
2. 本机 checkout 是本次 `workflow_run` 提供的默认分支 SHA，且该 SHA 仍是当前 main。
3. PR 仍 open、未 merged，只有一个明确关联，head 和 base 均属于本仓库；fork 不进入自动证明。PR 当前 head 必须等于 run 的 head，base 必须是当前 main。
4. PR 的 `merge_commit_sha`、`refs/pull/N/merge` 和 Git commit 对象一致。merge commit 恰有两个父提交，顺序为 `[当前 main, 当前 PR head]`。
5. PR head、实际 merge 和可信 main 中 `.github/workflows/suite.yml` 的 Git blob 完全相同。PR 无法通过更改工作流、步骤条件或执行内容伪造独立绿灯。
6. 恰有五个预期 job，run、attempt、head 身份匹配，全部完成并成功。可信代码列举的关键步骤必须存在且成功；仅允许 Linux/Windows 对应的另一平台步骤按既定条件 skipped。新增的 program generation、真实安装、升级回滚和搬迁验证也在必须成功的步骤中。
7. 每个 job 的第一个执行步骤都是固定 SHA 的 checkout。只在其 API `started_at` / `completed_at` 时间窗以及下一个 `Run` 日志组之前解析唯一一次 `git log -1 --format=%H` 输出。五个 job 的该 SHA 必须等于上面的精确 merge SHA；push 则必须等于当前 main。
8. 发布前重新读取所有目标身份，并最后再确认 run attempt 未变化。

成功 PR 的 status 写在 **当前 PR head**，description 和证明输出注明实际测试的 merge 及 base。成功 main push 的 status 写在 **该 exact main SHA**。身份明确且仍有效但 CI 不通过时写 `failure`，撤销相同 head 上可能遗留的旧成功；过期 attempt、已关闭 PR、移动的 head/base 或身份无法确认时不写 status。

## 日志、网络与失败处理

每个 job 仅读取最多 1 MiB 的日志前缀；无法得到完整 checkout 段、缺失 SHA、重复 SHA 命令或超出步骤时间窗都会拒绝成功证明。候选代码随后打印类似 checkout 的文字，即使处于同一秒，也在下一个 `Run` 组之外，不会被采用。

GitHub API 不自动跟随重定向。日志下载仅接受 HTTPS 的 GitHub Actions/Azure 日志存储主机，创建新的无 `Authorization` 请求，且拒绝第二次跳转。日志内容、signed URL 和 token 不写入证明输出。API/日志限流、超时或无法读取时不会发布 success；status 写入结果未知时不自动重试。

## 保护设置与并发限制

本轮 main 保护采用**五项完整 suite 作业 + 至少一次非作者批准**，并且 **`strict: true`**（合并前分支必须包含当前 base）。新提交撤销旧批准，所有审查对话需解决。`qpet/upstream-integration` 是额外的精确 checkout 证明，不作为唯一强制来源签名；上游同步仍通过原有可信 finalize 的独立完整验证。仓库默认 `autoMerge=false`，自动准备代码与验证，随后等待审核；工作流没有自行批准 PR 的步骤。

REST 读取与写 status 之间不存在跨对象原子事务。证明器在写前重新检查身份，`strict: true` 则保证随后推进 main 时旧 base 的成功不能授权合并。不要用关闭 strict、删 required context、降低保护或强推来处理更新失败。身份过期时更新 PR 分支并重新运行完整 suite。

还应约束有权从其他工作流写同名 status 的人员和代码；这个 context 的名称本身不是来源签名。同仓 PR 新增另一项带 `statuses: write` 的工作流也能使用 GitHub Actions App 写同名 status，仅指定该 App 不能区分证明器与其他工作流。因此，保护应同时要求至少一次非作者批准（上游 bot PR 可以由用户批准）；需要纯自动的等效审批时，应使用候选工作流拿不到凭据的独立 GitHub App，或具有工作流身份约束的组织级 required workflow。本次没有创建该 App 或假设组织功能已存在。

### 自动创建 PR 后的真实检查

使用仓库 `GITHUB_TOKEN` 创建或更新 PR 时，当前 GitHub 会产生需要许可运行的 `pull_request` suite。维护者在 PR 的 **Approve workflows to run** 横幅允许后，才会运行五项普通 PR 检查；随后仍需非作者审查。已有 `validate / …` 可复用作业和 `qpet/upstream-integration` 提供候选验证证据，但不能冒充这五个 required check 名称。

不能改用 `workflow_dispatch` 来填 required checks：GitHub 明确指出此类工作流作业的成功结果不满足 PR 的 required status checks。也不创建同名虚假 check 或降低保护。若以后要求机器人 PR 的普通 CI 无需这一步许可，应单独配置仅限本仓库的 GitHub App installation token；本次没有增加 token、权限或自动批准流程。参见 [GITHUB_TOKEN 的触发规则](https://docs.github.com/en/actions/concepts/security/github_token#when-github_token-triggers-workflow-runs) 与 [required checks 事件限制](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks#checks-from-some-workflow-jobs-are-not-evaluated)。

现有上游 finalize 需要保留其可信 main 代码覆盖、完整独立 suite、精确候选/merge 身份验证及非 force 推送条件。仓库设置与维护代码变更仍须人工审查。不要把本证明器的独立执行与“任意 Actions context 均无法伪造”混为一谈。

## 合法工作流变更

工作流 blob 相等是安全边界，不能增加 `allow_workflow_change` 布尔开关来跳过。需要改变 `suite.yml` 的 PR 应先由人工审查新工作流，再由**可信 main 上的独立调用者**通过现有 reusable suite 的 `checkout_ref` 验证该精确候选。独立通道必须证明实际 checkout SHA、全部 jobs/steps、当前 head/base/merge 及新工作流的人工审查记录，最后才能为该 head 发同名 status。

本次只交付严格的自动证明器，没有实现上述人工审查证明通道，也没有授权临时关闭保护。因此不把它设置成会阻断所有合法工作流修改的必需 context；这类修改仍必须通过五项 CI 与非作者审核。若以后把本 context 升为强制项，应先实现受限的人工证明通道。本轮门禁及已审查的 suite 改动需先完整合入，再启用保护。后续 `workflow_dispatch` 通道应在可信 main 上运行并做精确身份绑定，不能执行 PR 自带的证明脚本或使用宽泛的绕过标志。

## 本地验证

```sh
python -m unittest tools.upstream.tests.test_ci_gate -v
```

测试覆盖：PR metadata head 与实际 merge 分离、main exact SHA、五 job 身份及关键步骤、平台 skip 白名单、候选工作流变更、fork/关闭/移动/重跑、失败撤旧绿灯、Linux/Windows checkout 格式、同秒后续伪造日志、截断/重复/错误时间窗、日志前缀上限、重定向不外传 token，以及发送结果未知不重试。

另已只读下载 PR #15 run `46446172255` 的五个实际 job 日志前缀，使用各自 API checkout 时间窗运行解析器；五者均得到 `5285479c68933f34133b59ff960258501e843286`。这项核验只验证解析真实 GitHub 日志的能力，没有给已经合并的 PR 补发 status。

官方语义与 API：

- [workflow_run 事件权限与默认分支上下文](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run)
- [pull_request 的合成 merge ref](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request)
- [Actions workflow jobs API](https://docs.github.com/en/rest/actions/workflow-jobs)
- [Actions workflow runs API](https://docs.github.com/en/rest/actions/workflow-runs)
- [受保护分支与 required status checks](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches#require-status-checks-before-merging)
