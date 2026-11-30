# 并行 PR 的整合记录

本轮维护期间出现并行实现，必须按实际功能与验证选择，而非按提交时间取最新文件。

| PR | 原 head | 审查及整合方式 |
| --- | --- | --- |
| #14 | `57e399c0effea98d8da2aaf6d2942dc98d416987` | 保留完整归档/确认协议、create-only 标签和删除 lease。自动事件只读。保留本轮更完整审计。 |
| #16 | `d5f15e343229882463838f2c51688886d5c2c753` | 保留取消 finalize 自动清理的完整修改与回归。 |
| #19 | `388c2e404cc41a8ead1243efaa3b763b808a505a`，此前 `04176c69bc44ccf276a1a53a01f4e23372171023` | 此前 head 完整 CI 成功。保留与 #18 合并后的可选规则扩展、旧状态迁移、每周请求与 30 分钟离线重试、输入预算、模型仅摘要、路径风险和双报告大小界限。新增八来源官方周报投影、固定 notes SHA 归档链接和文档风险提醒已窄移植，并补当前 SGT 周、跨周取证与历史缓存篡改回归；不以另一状态实现覆盖原协议。 |
| #20 | `0d2b65faecab36007e018020ea439491ef7c3d40`，前次 `99ac0e28657bfbe5c7c06168319619e3f1679a99`，原始 `8612757374436d3b06eee129140cb494b4b5b668` | 原始程序事务与官方 release 核验历史经 `7e7ca47` 保留并接入同一预览；默认 whole 改为完整 CI 绿的当前 main 源码，不需新离线包。新版替代实现会退回无恢复入口、无生命周期启动租约、只查旧成功 CI、无控制器协议检测，明确不选这套平行更新器。选择性保留构建后重验与至少 3 份备份的冗余回收；外置数据目录对 whole 明确安全拒绝。最新增量仅修 Git blob 测试字节收发，已等价吸收并扩展 LF/CRLF/无末尾换行/UTF-8 身份回归。保留原提交历史，最终行为以统一事务及新增回归为准。 |
| #21 | `c738cef1eea26c6f693f7854675d14d6d52294ae`，此前 `f8b2f0a31032f7063493ea19d857a3b4ef4c89b3` | 此前精确 head 完整 CI 成功，受限原生事件和私有设置投影均保留；实际 ResultDecorate→Respond→HTTP 桥复现 Node/At/Reply/分段丢回复，补事件级回归和修正。最新独有流式条件已吸收：汇总后单次受限投递，四项新回归先失败、与原九项合计 13/13 通过；累计超长、媒体、CQ 在任何发送前拒绝。普通事件和全局用户偏好不变。合并带入的平行更新器按 #20 决策处理。 |
| #22 | `a572254104e41324dfd6ca6f162471b2161f124e`，此前 `3fd3e9c4667f6fa398fadf74ee2caae46916bbf9` | 普通 merge 保留原 #14/#16/#22 历史，吸收八来源与最小权限通知；保留本地更完整的报告实现、稳定预览、CI attestor 和原生事件。补旧 Markdown/issue 迁移、未知源码兜底、文档契约风险、可信通知基线与机器人固定身份，不整树覆盖并行成果。 |
| #23 | `9425cb8c0512c4b6d3ba9992ebf200854e2c5ac1`，此前 `5e42a239924d1630599418c93f6d4da1755f74e6` | 保留六源码和两个独立文档源、SGT 周边界、稳定/预览判定、逐 blob 历史验证与不确定 POST 回执对账；其原始实现的迁移和漏报问题由整合回归修复。 |
| #24 的并行更新 | `ef2f40c2019b8a1703d8ae8e21b9f042a6ef30b2`，此前 `efd2339ffd5abaf96ff05d8ab68bc69a09c85637` | 保留整段历史。吸收 value-free 凭据清理规则、三方合并重放、构建前拒绝重新引入、安装控制器依赖复制、三项设置投影断言及机器人 ID 的严格整数检查。其程序更新器仍与 #20 相同；另一 CI 证明器缺少最新 run 枚举、运行中撤旧绿灯和写后漂移撤回，因此保留已有 Source binding + attestor 完整合同，不能让两个工作流竞争同一个 context。独立文档周报的固定身份/链接与本地风险通知按窄变更整合，保留原离线重试、预算和状态迁移。最终整合使用独立分支，避免同一 PR 的并行写入互相覆盖。 |
| #26 | `fc4af94dc838bde95d8992204823e533260631ae`，初次审查 `eed1be9c87ca64260de0c58f868fa66b5f047eac` | 保留历史并窄吸收：whole 控制器能力、renderer/本次启动状态、严格 40 字符 SHA、安全转义链接归档、五 job 的稳定 main 源码绑定及机器人合并后的独立 main CI。新增 redaction 增量与当前生产代码完全相同；保留其两条构建回归、两个已复制控制器的字节断言和两种 issue marker 的非法 bot ID 回归。拒绝整套替换：其更新器删除程序租约与构建后计划重验，旧备份可用可变代际当证明并递归删除；周报放宽当前周；attestor 在撤旧前要求完整 merge 身份，会因 merge ref 暂不可用或 main 前进而留下旧成功。根分支保留各项较强合同和对应回归。 |

最终再次读取远端时，#22/#23 新 head 只增加 Git blob 字节回归，已由统一实现的 UTF-8、LF、CRLF 和末尾字节断言等价覆盖。#24 的 ef2 增量另外保留了真实 MaiBot 测试端口同时预留、逐 delimiter 的嵌套活动链接检查、候选构建禁用后台编译器和严格同父搬迁的修复；这些功能只移到当前实际入口，不引入其平行程序更新模块。其旧文档中的不同自动合并策略不覆盖本轮用户已授权、由独立完整验证约束的策略。新的精确 head 仍必须重新经过完整 CI。

选择替代实现不删除原历史。相关分支的最终 head、CI 和处理结果须在本轮结束时再次核对；表中原 head 不能当作后续新提交的审核结论。所有分支删除仍单独归档并等待用户确认。
## Final convergence evidence

PR #27 is the selected integration target. The updated #26 through
`fc4af94dc838bde95d8992204823e533260631ae` retains useful history and evidence,
but its old program-switch implementation is superseded: disposable real-code
reproductions confirmed linked legacy-archive deletion and switching after source
or CI changed during validation. PR #27's leases, path checks, final revalidation
and retained-backup-only cleanup address those cases; passing unrelated tests
did not override the findings.

The final combination keeps the newer update protocol and restores useful narrow
guards from both sides: independent immutable main/PR verification, early stale
head revocation, StageQPet capability before execution, actual desktop/panel
process assertions, strict versioned weekly history and all sixteen native
pipeline regressions. These changes were independently reviewed. The newer
`ef2f40c2019b8a1703d8ae8e21b9f042a6ef30b2` history is also retained: its port
reservation, no-persistent-compiler and atomic relocation corrections are applied
to the selected implementation instead of restoring its competing program module.

No previous green job proves this final tree. Complete Windows/Linux CI, main
proof and live reporting remain operational gates. All branch heads must be
read again after merge; archive exact eligible SHAs before asking Q to authorize
deletion. No branch deletion is authorized by this record.


The concurrent PR #27 advances through `433aab4` were merged with both parents retained, not replaced by a stale prepared tree. The recovery protocol now derives its requirements from validated installation records and the durable transaction journal; strict relocation and the nested-link archive regression are retained. PR #24 through `370b0ae1af4bf8115ca2959e5e76df3eec68698b` was independently reviewed by area: its CC Switch, native-event, week-boundary and per-file retention corrections are already covered. Its alternative mutable-live-data backup proof is not selected. History is retained without replacing stronger tested behavior.
