# Q-PET maintenance state

## Goal

One integrated source installation; weekly upstream evidence and optional model summaries; previewed safe updates preserving all personal settings; reviewed PRs and one protected main branch. Follow the user's six-round maximum; stop only for a concrete license conflict, final branch deletion confirmation, or an observed access blocker.

## Current integration — parallel PRs #18 and #19

- Preserved the complete #13/#15/#17/#18 merge history, personal-setting compatibility changes, license notices and detailed baseline audits.
- Kept #19's rules-first report, summary-only schema, bounded model input and durable 30-minute source retry. Added #18's optional v1-compatible rules result, read acknowledgements and fixed desktop bubble without interrupting chat/media.
- Added independent regressions for renamed sensitive paths, license directories, migrations, deleted build files, major releases and diverged history. Prior classifications remain readable. A direct-rule state from the parallel candidate migrates under the existing lease without repeating collection or billing.
- The legacy downgrade display cache is retained when it fits. If keeping both an old model result and a fresh rule result would exceed the old reader's 512 KiB limit, the obsolete display cache is evicted; the fresh report, settings, acknowledgement and attempt schedule remain readable. This overflow was reproduced before its fix.
- Kept #14's exact-head archive/confirmation cleanup with the policy enabled for manual plans. Automatic events have no write authority; the former policy-disable test now asserts that behavior.
- Validation: full CoreChecks **628 assertions**, Node frontend/desktop **62 tests**, branch cleanup **30 tests**, configuration **42 tests**, real configuration update preservation **5 tests**, and clean whitespace checks passed locally. The earlier v1 compatibility regression was observed failing before the integration fix.
- The actual HTTP harness could not start its Unix named-pipe client in this environment: `SocketException (13): Permission denied` before HTTP assertions. The production asset route and HTTP regression are included; Windows/Linux CI must complete that gate. No test or protection was weakened.
- Pending in the parent integration: recompute the resource checksum ledger; integrate the separately reviewed stable update preview and recovery UI; complete exact-head CI and repository publication. No branch was deleted and no LICENSE was changed.

## Round 1 — baseline audit

- Completed: live repository/PR/CI inventory, attached history comparison, actual R1–R4 identification, settings read, license and data boundary audit.
- Baseline: `6cf5e1e96dd5264c06d3a00acc3847ec82e80ff9`; 12 merged PRs, no open PR, only main; existing CI green.
- Actions create/approve permission already enabled; main protection absent.
- Verified existing updater regressions: 35 run, 33 pass, 2 Windows-specific skips.
- Next three objectives: rules-only report fallback; explicit archive/confirmation cleanup; stable update preview with preserved settings.

## Decisions

- Keep the existing `vendor/`, `deploy/components.lock.json`, `third_party/upstream-snapshots.json` and patch export/replay architecture; do not create duplicate competing lock files.
- Existing R1–R4 fixes remain in place and are revalidated; new fixes get focused regression tests.
- Keep original license files. Q-PET license and character redistribution authorization remain undeclared/uncertain; no new offline bundle or relicensing.
- No branch deletion before Q confirms the concrete exact-SHA plan. New fix branches will remain until that confirmation.
- Model text is untrusted optional summary, never update authorization or compatibility proof.

## Blockers / limitations

- Local environment lacks .NET and Windows PowerShell at audit time; Python/Node tests can run locally, full cross-platform source validation is required in GitHub Actions.
- Github App administration endpoint is unavailable; authenticated browser UI is available for settings.
- Actual user QQ login, paid API behavior and native Windows desktop interaction require the user's own account environment; CI uses controlled providers and real component processes.

## Acceptance tracking

R1–R4 regression coverage exists. Report fallback, weekly markdown archive, stable update preview and new deletion safeguards require implementation. Complete Windows source CI must pass for each final candidate; do not equate pending or skipped checks with success.

## 并行审计记录（保留原历史）

以下为 PR #13–#18 的并行审计与当时状态，作为历史证据保留；最终整合验证以本文件后续更新及当前 CI 为准。

# Q-PET 维护状态

日期：2026-11-30（Asia/Singapore）。基线：`main@6cf5e1e96dd5264c06d3a00acc3847ec82e80ff9`。

## 目标

一次安装获得已需组件能力；每周有证据的上游规则/可选模型报告；更新保留个人设置并可回滚；主分支经 CI 验证；删除前归档并等待明确确认。

## 轮次与完成证据

最多 6 轮，每轮最多 3 个目标；同一问题连续两轮不收敛或整轮没有新验收进展即停止并记录根因。

### 第 1 轮：审计、删除策略、操作计划（进行中）

- 只读审计完成，见 `docs/ops/audit.md` 及三个细分审计。
- 已核实只有 main、PR #1–#12 均已合并、R1–R4 基线已修、Actions 创建 PR 许可已开、默认只读、仓库自动删头分支关闭。
- 操作/恢复方案先写入 `docs/ops/change-plan.md`；暂停自动删除的新测试先失败（complete != disabled），策略置 false 后 `python -B -m unittest tools.upstream.tests.test_cleanup_branches -v` 全部 15 项通过。[PR #13](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/13)，head cc518eca9f33a216ab5f3133681769a701ab4ecd，CI 46444978296 运行中。

### 第 2 轮：个人设置、套件扩展、规则报告（进行中）

- B2 同 schema 扩展配置修复完成：先复现未知字段拒绝升级及未来 schema 被 patch 降级，再分离磁盘兼容与递归 API 白名单；配置测试 42 通过，本机事务 35 项中 33 通过、2 项 Linux 平台跳过。公开状态不泄露私有扩展；原 require_preserved 继续生效。[PR #15](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/15)，head 26ff120f6476b3abce10d762bc691b032f08a82b，CI进行中。
- B1 真实 PetStore/SocialEngine/Live2D/记忆往返先复现 31 项失败，修复后 51 assertions 通过；包含实际 PanelService 状态/设置/动作序列化的私有扩展隔离、API白名单、未来schema拒写。[PR #17](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/17)，head a207be7c572005af3f8f48ab9b5fef5de37de7f4，CI进行中。
- D5 无模型规则报告先复现失败，修复后独立 76 assertions 通过；完整 CoreChecks 在最终3个追加断言前为 592 assertions 通过。UI无Key状态先红后绿，Node 62 项全通过。已接入规则优先、模型失败降级、v1状态兼容和不打断聊天的桌宠提醒。

## 确认的缺口 / 阻塞

- 设置封闭类型在真实面板保存时丢未知字段；suite 同 schema 扩展字段会拒绝升级。
- 无 Key/模型失败不生成规则报告；风险依赖模型；缺周 Markdown/条件 issue。
- 本机更新直接上游构建且 SkipQPet；缺稳定通道、预览、二次确认和备份保留策略。
- 新的 GPLv2-only 与 v3 单一作品合并方案被许可不兼容阻断；保留独立组件技术边界。
- Q-PET 自有代码/AstrBot 桥授权、角色素材再分发依据未闭环；不能自行更改 LICENSE 或发布新的整包。
- 新建工作分支删除须先 archive tag，再请用户确认；当前没有待删除分支。

## 下一步

完成本轮删除策略回归并通过 CI；并行安排设置保留和规则周报的独立小修。验收记录写实际结果，不用计划或 fixture 冒充真实运行。

## 决策日志

- 采用仓库真实 `vendor/` 与锁文件事实，不为命名偏好重拷上游源码。
- 对旧 R1–R4 保留回归，不重新引入失败或重复开 PR。
- 用户最新 F3 优先于旧自动删除策略；所有本轮工作分支合并后暂留。
- 不新增授权、不重写上游许可证；技术安全修复继续，许可选择集中在最后给权利人决定。
