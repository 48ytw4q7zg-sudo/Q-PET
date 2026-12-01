# Q-PET 安装验收后续审计 — 2026-12-01

> 以下是 PR #30 文档覆盖修复发布前的审计快照，不是最终合并状态。后续整合保留该 PR 及 #28/#29 的正常历史，并纳入逐来源通知恢复、桌宠持久领取、GET/HEAD 方法边界与固定工具链。最新候选和验收门槛见 [STATE.md](../agent/STATE.md) 与 [执行计划](change-plan.md)；下方“仍在实现”“运行中”和旧分支数量仅描述当时观察。

本次续接既有安装验收和周报工作，不重建已存在的项目空间、周报或集成架构。所有时间按 Asia/Singapore；初始只读审计固定 main `de6b914578fd31c49605c0952c9271c7c89acbe1`，PR #28 `bf1062e7bd0d5219f1b9eb0f5f9be64cd4576d29`，PR #29 `928cef8b101037acb0d1c941f1a4a6a7c9c6277f`。本文件记录本次新增检查，历史 [审计](audit-2026-12-01.md) 与 [变更及恢复计划](change-plan.md) 继续保留。

## 阶段 A — 当前只读审计

- 默认分支仍为 main，远端共 17 个分支。14 个历史工作分支均已是 main 祖先，且已有 `archive/2026-12-01/<branch>` 精确 commit 标签。PR #28 分支相对 main ahead 6 / behind 0，PR #29 ahead 2 / behind 0；#28 已包含 #29 最新提交。最终删除清单必须在最终合并后重新固定，当前没有执行删除。
- 当前开放 PR 只有 [#28](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/28)、[#29](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/29)。已关闭未合并的 #19/#20/#21/#22/#26 其精确 head 全在 main 的祖先链，保留有价值的代码与审查选择，不机械重合并被替代实现。
- #28 和 #29 的完整 suite 分别为 [46549237445](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46549237445)、[46548773154](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46548773154)，初读仍在运行。旧成功、取消的旧候选和独立证明工作流本身成功均不能代替目标 head 的五作业及两个实际状态。
- 五份 workflow 已读取：suite、suite-attest、upstream、release-package、cleanup-merged-branches。仓库周检为周一 03:17 UTC，即新加坡 11:17；现有 Page 自动任务也已启用并绑定正确页面。
- main 的公开分支记录为 `protected=false`，rulesets 为空。GitHub App 对 protection administration 返回 403，Actions permissions endpoint 不在连接器支持范围；本机 gh 未登录。既有页面记录 Actions 创建 PR 开关已启用、严格保护保存仍待 GitHub Confirm access。本次不得把历史 UI 记录当成本次新保存。
- 公开发行包仍为 11 月 30 日的旧源码基线，不能声称最新 main 已包含在既有 ZIP。新离线统一分发继续受既有许可未决项约束。

## 原始四项审查风险

确切来源仍为 [PR #10 review 6109207455](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/10#pullrequestreview-6109207455)，原修复由 #11/#12 及后续整合保留。

| 风险 | 现有保护与验证入口 | 本轮处理 |
| --- | --- | --- |
| R1 周报两次取时导致重启丢状态 | `UpstreamReviewChecks` 推进时钟、有界迁移、暂停/已读/冷却持久化 | 保留并复跑，不制造同义修复 |
| R2 旧代进程导致更新/回退假成功 | `test_local_update.py` 与 Windows `smoke_local_update.py` 的代次、进程来源及锁 | 保留完整 Windows 门禁 |
| R3 新受管文件覆盖私人插件文件 | managed/private collision 测试 | 保留拒绝切换及原文件保护 |
| R4 用户修改/删除受管文件被恢复覆盖 | deleted managed plugin/LLBot 测试 | 保留拒绝切换及原删除状态 |

## 本轮最多三个修复目标

1. **完成既有指南候选验收。** `INSTALL-WINDOWS.md` 和 `UPSTREAM-UPDATES.md` 的真实按钮、whole/stable/advanced/whole-release、24 小时计划、恢复、旧绑定与外置数据边界已和 UI/服务端核对一致。#28 的只读 `-Plan` 诊断不读取配置正文，不泄漏私有路径。等待完整精确 head 验证后普通合并。
2. **桌宠跨周实质影响去重。** 新规则报告每次生成 Guid，未读只比较 report ID，且会重置已读 ID；相同风险下周或手动重查重复提醒。先添加真实状态重启/跨周失败测试，再添加持久影响指纹；报告身份与影响身份分开，保留风险升级和恢复后复发通知。
3. **独立文档成功基线不前移越过失败区间。** `_source` 使用上一报告的 head 作为比较点，即使上一轮 compare 失败。已复现 W48 b → W49 a compare 失败 → W50 a 恢复却不再比较 b...a，误报 identical/low。先真实 collect/validate 链路失败测试，再修复失败/截断时的持久基线。

## 数据、许可与集成边界

沿用 [数据清单](data-storage-audit.md)、[许可矩阵](license-audit.md)、[第三方声明](../../THIRD_PARTY_NOTICES.md)。统一配置在活动套件 `config/suite.json`，Q-PET 个人设置/CC Switch 导入/记忆/语音/用量在稳定个人目录；QQ 登录、组件数据库和插件按既有事务保留。Windows 凭据管理器、外部资源与原始 CC Switch 数据库不是普通文件备份的一部分。当前整套更新拒绝不同的外置 `Q_PET_DATA_DIR`，不伪称支持。

继续既有 `vendor/` + `deploy/components.lock.json` + `third_party/upstream-snapshots.json` + 补丁导出/重放及独立进程接口。LLBot GPL-2.0-only 与 v3 单一作品合并路线维持停止；Q-PET 根许可、桥接/素材及 NTQQ 原生资源授权仍待闭环。不修改 LICENSE，不跨组件复制代码，不新发布未经授权的离线整包。报告/通知/数据保护修复不扩大既有分发范围。

## 执行与恢复计划

- 每项新增生产修复先红测、再最小修复、再绿测，独立复审后提交 GitHub 小 PR。完整 CI 及独立来源证明通过后才普通 merge，绑定预期 head，不强推或绕过检查。
- 合并回归使用普通 revert PR 并经过同样验证；保留所有报告、配置与历史，不对用户数据做恢复实验。
- main 保护使用既定严格 `qpet/upstream-integration` 等效独立门、审查讨论解决、禁止绕过/强推/删除。设置工具缺权限时用已授权 UI；若身份验证阻塞，保留待办，不绕过。
- 归档只建立不可变保留点，不能视为删除同意。最终精确清单、tag 和摘要必须交 Q 确认后才删除分支；不删除 release tags、notes 或 main。
- 完成后更新既有周报页面和修复台账；现有每周任务已覆盖目标，保持同一任务，不重复创建。

## 验证状态

文档基线修复已完成：四个新增测试在旧实现产生 11 项断言失败，覆盖 compare/tip/固定文档失败、300 文件截断、八条摘要上限、缺失/过长补丁及分叉/未知提交关系。修复后 `python3 -m unittest tools.upstream.tests.test_weekly_report -q` 为 42/42 通过；完整 upstream suite 267 项中 265 通过、两项 Windows 限定跳过。独立复审再将原规则替回，九种恢复场景全部重新失败，确认用例实际捕获遗漏区间。没有改变 JSON/rulesVersion，也没有把 300 文件上限的缺口改写为完整。

PR #28 的两个系统 check 和两个实际 MaiBot job 已 success；完整 Windows 源码安装仍运行。#29 的 Windows lifecycle fixture 在 finally 删除临时目录时遇到占用，其 lifecycle 代码与 main 相同，#28 仅在别处增加安装诊断断言；不能声称这项旧竞态已修复。只合并通过完整独立验证的候选，未通过的旧 head 不作为通过证据。

本轮浏览器再次读回 Actions 创建/批准 PR 开关为已启用、默认工作流令牌为只读；Branches 页面没有保护规则。尚未保存新的保护配置。桌宠语义去重仍在实现；后续远端完整 CI、合并、真实 QQ/付费模型和用户电脑验收分别记录，不相互替代。

## 并发候选整合

首次 PR #30 发布后，另一轮维护将已审桌宠持久化通知完整发布为 PR #29 `3829ca444d40bfde2fbf9a2d9ba80bafb2a10c3e`，并保留 #28 `bf1062e` 的父历史，#28 已转草稿。本轮停止重复桌宠实现，对新候选继续独立复审。将 #29 普通合并至 #30，仅解决状态记录和资源清单冲突；桌宠生产、测试、API 与前端文件逐 blob 保持 #29 的内容，文档覆盖修复仍是独立增量。最终以包含所有应保留改动的精确候选及其完整 CI 为准；可先完成 #29 再重新验证剩余增量，也可在所有审查和精确门禁满足时整体验收 #30，不允许通过强推或忽略基线变化收敛。


## PR #31 合并复核补充

本轮普通合并保留 #30 `8b5c576`、#29 `bed70d6` 与 #31 `9b1868d` 的真实父历史。当前通知实现保留 #31 的逐来源语义判断、缺失／截断证据的保守识别与持久恢复边界，同时保留 #29 的多来源排列回归和 #30 的全部文档覆盖回归。#29 的 GET／HEAD 明确返回 405 修复已吸收；旧精确 head 的失败运行不能用作通过证据。另以真实收集复现文档仓非 Markdown 补丁缺失或达到 400 字符时下一周误清风险，补充基线保留检查；源码、请求防护与完整集成 CI 仍须以最终候选为准。
