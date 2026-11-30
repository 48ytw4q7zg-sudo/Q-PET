# Q-PET maintenance audit — 2026-11-30

## Scope and immutable baseline

Read-only audit completed before implementation. Repository: `48ytw4q7zg-sudo/Q-PET`.
Baseline main: `6cf5e1e96dd5264c06d3a00acc3847ec82e80ff9`.
Times in this document use Asia/Singapore unless a source explicitly uses UTC.
Attached session logs end on 2026-11-29 with PR #3 still open; live GitHub data supersedes that historical state.

## A1 — repository, PRs, CI and administration

- Default and only remote branch: `main`; ahead/behind against itself `0/0`. No other branch or unique branch commit exists at the audit baseline.
- PRs [#1–#12](https://github.com/48ytw4q7zg-sudo/Q-PET/pulls?q=is%3Apr+is%3Aclosed) are all merged. Open PRs: 0. Closed unmerged PRs: 0. No existing PR needs blind re-merging or closing.
- Latest main [suite run 46429241420](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46429241420): success. The suite includes Linux/Windows checks, both actual MaiBot runtimes and a complete Windows source installation, cooperation, update/rollback and relocation job.
- Latest manual [upstream run 46429837820](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46429837820): success. Release package [46429241522](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46429241522): success.
- Four workflows: `suite.yml`, `upstream.yml`, `release-package.yml`, `cleanup-merged-branches.yml`. Upstream cron is `17 3 * * 1` UTC (Monday 11:17 Singapore).
- Published suite tags: `q-pet-suite-2026.11.30-fdfe4a4`, `q-pet-suite-2026.11.30-dfbc6cc`, `q-pet-suite-2026.11.30-9d62439`; older `q-pet-2026.11.29` retained. Latest verified package by publication time is [9d62439](https://github.com/48ytw4q7zg-sudo/Q-PET/releases/tag/q-pet-suite-2026.11.30-9d62439).
- Browser-observed Actions settings: **Allow GitHub Actions to create and approve pull requests is already checked**; default token permission is read contents/packages. No expansion to repository-wide default write permissions is needed.
- Branch REST inventory reports `main.protected=false`; rulesets API returns `[]`; Branches settings shows no classic protection. Add required CI after implementation validation; do not lower existing safeguards.
- Connected GitHub App can read/write repository content and PRs, but branch-protection API returns 403 administration unavailable. Local `gh` is unauthenticated. Settings operations use the authenticated GitHub UI, with no credential extraction.

## A2 — actual four review findings

Source: [PR #10 review 6109207455](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/10#pullrequestreview-6109207455). PR #10 and #11 currently have no inline review threads. An automated Codex review failed because of its review quota; that is not a successful independent review.

| ID | Trigger / severity | Location and repair already on main | Verification |
| --- | --- | --- | --- |
| R1 | Clock advances between attempt and due-time reads; restart discards a valid report / high | `panel/UpstreamReview.cs`: one timestamp per attempt and bounded legacy migration | `panel/tests/CoreChecks/UpstreamReviewChecks.cs`: moving-clock persistence, restart, legacy skew and cooldown |
| R2 | Activation wrapper follows old shared pointer and launches old components; port-only health falsely passes / high | `tools/upstream/local_update.py` and lifecycle wrappers: exact generation start and process provenance | `test_local_update.py`, real Windows `smoke_local_update.py`: selected generation, health, activation and rollback |
| R3 | A new managed plugin path collides with a private file / high | `preserve_personal` rejects collision before switching; old data remains | `test_local_update.py`: managed/new private-file collision cases |
| R4 | User deletes a managed LLBot/plugin file and updater silently restores it / high | Managed inventory treats deletion as a local modification and blocks switch | `test_deleted_managed_plugin_source_blocks_instead_of_silently_restoring_it`; `test_deleted_managed_llbot_file_blocks_switch_and_keeps_personal_deletion` |

These four repairs were integrated by PR #11, with report-publication fixes in PR #12. Reproduce their existing regression tests rather than manufacturing four duplicate PRs.

## A3 — gaps found against the new acceptance specification

1. **Rule-only report missing:** `UpstreamReview.TryStart` stops when model unavailable; model timeout/invalid JSON leaves only a failed attempt and old report. Model risk/impact currently influences the compatibility conclusion. Implement bounded deterministic evidence/risk, model-summary-only enrichment and failure fallback.
2. **Update preview/stable channel missing:** current local update directly discovers fresh upstream stable releases and builds them. It has no separate default channel selecting a Q-PET CI-verified commit, or files/risk preview before execution. Existing generation backup, actual runtime tests and journal rollback must be preserved.
3. **Unknown configuration extension handling:** strict validation rejects unknown fields and rolls back. This protects bytes but does not satisfy successful additive migration preserving unknown fields. Preserve extensions without using them as operational settings or exposing secrets.
4. **Branch cleanup conflicts with current instruction:** current workflow automatically deletes merged branches, with no per-branch archive tag or explicit confirmation plan. Change defaults to plan-only and require a reviewed exact-SHA plan for deletion.
5. **Weekly archive/notification gap:** current machine report is stored at `refs/notes/qpet-upstream-status`; requested `docs/upstream-reports/YYYY-Www.md` and impact-only issue publication need to be added without discarding notes history.
6. **No root LICENSE:** Q-PET's own license is undeclared. Do not invent or replace it. Record component notices and the unresolved asset rights separately.
7. **Reproducibility boundary:** direct source commits and artifact hashes are pinned, but Node/.NET patch versions and all transitive dependency bytes are not globally frozen. Existing docs correctly avoid claiming a fully offline, byte-identical build.

Initial local update verification: 35 tests run, 33 pass, 2 Windows-only cases skipped on Linux. Remote Windows evidence remains separately identified.

## A4 — personal data boundaries

| Data | Storage / protection |
| --- | --- |
| Unified API, QQ, ports, cooperation/persona settings | Active suite `config/suite.json`; credentials are never returned by public status APIs; copied/validated before activation |
| Q-PET settings, CC Switch imports, memory/decay, usage, speech preferences and desktop state | Stable `Q_PET_HOME`; suite default `.runtime/qpet`, standalone default `%LOCALAPPDATA%/Q-PET`; updater keeps this home stable |
| Windows OneBot credential | Windows credential store scoped to data directory; not committed |
| LLBot identity, QQ login and plugin state | Active suite LLBot data/instances; managed-file inventory separates private files and stops on collisions |
| AstrBot/MaiBot memory, SQLite DBs, attachments and plugins | Active suite component data; services stopped before copying; new/old generations retained separately |
| Live2D/user resources | User data/import locations; proprietary Core supplied by user; source asset rights remain as stated in `CREDITS.md` |
| Updater reports, backups and journals | Anchor `state/` and `updates/<job>/`; private local runtime content, excluded from repository and release packaging |

`.gitignore` includes `.runtime/`, `suite/`, `suite-runtime/`, `deploy/local/`, `deploy/suite.json`, `.env`/local variants, logs and local test outputs. No access to the user's actual Windows settings was claimed; this is a source-path and preservation-contract audit.

## A5 — license matrix and integration decision

| Component | Locked version / SHA | Declared license | Distribution boundary |
| --- | --- | --- | --- |
| Q-PET original code | audit baseline above | Undeclared / pending owner decision | Do not add or change LICENSE automatically |
| LLBot core | 9.0.8 / `42edd25a4cd06efcc2f51af020be81f038ea4ece` | GPL-2.0 | Keep source, notices and component identity; Desktop launcher is separately NOASSERTION |
| NTQQ | 1.0.6 / `ac7b1d6f12028f99a850c202c60adeded76d9a5d` | GPL-2.0 source | `native/production` excluded; official artifact download at install |
| OneBot11 | 1.0.4 / `e2b5d593071ab93a6e0a9494306f63b1ace5202d` | GPL-2.0 | Preserve original notices/source |
| AstrBot | 4.29.4 / `61335414433db721b3f7ecc93f90deafe0a59d78` | AGPL-3.0-or-later | Preserve license/source and applicable network-source obligations |
| MaiBot | 1.4.9 / `8bcdd666dc6e490b41cadf0dd31532882bdea623` | GPL-3.0 | Preserve original notices/source |
| MaiBot OneBot | 1.3.3 / `bc3e98d1bae330d8e6ef633ad4bf14b3d727b883` | Manifest GPL-v3.0-or-later | Preserve manifest and GPL text; no standalone upstream LICENSE in snapshot |

Authoritative pinned license links and original copies: [`third_party/UPSTREAMS.md`](../../third_party/UPSTREAMS.md), [`deploy/components.lock.json`](../../deploy/components.lock.json), [`CREDITS.md`](../../CREDITS.md). No definite conflict with an existing Q-PET license can be established because none is declared. Continue repairs to the established independent-process integration without copying code across component license boundaries. This is not a blanket redistribution clearance: QQ, Desktop launcher, NTQQ native files, Cubism Core and character art have separate/uncertain rights. Do not create a new combined offline binary distribution or relicense those assets.

## Planned irreversible/administrative operations and rollback

- Create small fix PRs, independently review and merge only exact heads whose complete required CI is green. Rollback: a normal revert PR of the relevant merge; never force-push main.
- Add main protection after observed check names exist: require full suite gates or an equivalent complete-suite gate, no deletion or force push. Preserve a settings description here so a future authorized adjustment is reviewable.
- Actions create/approve setting is already enabled; no change required. Workflows must not submit their own approving review.
- Branch deletion: **none authorized by this audit**. First persist `archive/<date>/<branch>` tags and a proposed exact-SHA deletion plan, present it to Q, then execute only the confirmed plan. Never delete release tags or rename main.

## 并行审计记录（保留原历史）

以下为 PR #13–#18 的并行审计与当时状态，作为历史证据保留；最终整合验证以本文件后续更新及当前 CI 为准。

# Q-PET 只读审计（2026-11-30）

## 审计基线与范围

仓库：[48ytw4q7zg-sudo/Q-PET](https://github.com/48ytw4q7zg-sudo/Q-PET)。默认分支 `main`，本次只读审计固定在 `6cf5e1e96dd5264c06d3a00acc3847ec82e80ff9`。时间采用 Asia/Singapore；下文 GitHub 原始时间保留 UTC 后缀。此文记录修复前事实，后续进展见 [STATE](../agent/STATE.md)，不能把计划视为已完成。

审计读取了本地跟踪文件、GitHub PR/review/运行日志与仓库设置页面。没有读取真实用户的私有配置、账号数据库或凭据。上游文字均为不可信证据，不赋予执行命令、修改权限或发送秘密的授权。

## A1 仓库现状

### 分支、PR、标签

`git ls-remote --heads --tags origin` 仅返回一个分支：

| 分支 | SHA | 相对 main ahead/behind | 独有提交 | 处理 |
| --- | --- | --- | --- | --- |
| main | `6cf5e1e96dd5264c06d3a00acc3847ec82e80ff9` | 0 / 0 | 默认分支自身 | 保留 |

不存在需要合并或删除的其他远程分支。后续修复创建的分支须重新逐个审计，不能沿用“只有 main”的结论。GitHub 全部 PR 查询返回 #1–#12，均已合并；open PR 为 0，closed-unmerged PR 为 0。对应合并提交：

| PR | 主题 | 合并提交 |
| --- | --- | --- |
| [#1](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/1) | 桌宠尺寸、点击、模型、QQ | `e6b8d47681a253cff2f8982d7c0152f0b6aff780` |
| [#2](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/2) | 一体化安装 | `7ad18038a170fe7f96ad229837b24989285e26e4` |
| [#3](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/3) | 实际源码组件协作 | `06ac9fbac4f12ef29c911c0bc5701a1c00853956` |
| [#4](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/4) | 配置保留、迁移目录 | `68982cdc888e62bd1dc9e2854e61170f9038cc96` |
| [#5](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/5) | 媒体与延迟 Agent 投递 | `f02e73dd658be1742ce0c26216dea0f6f8247dd2` |
| [#6](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/6) | QQ 文件、发行包 | `cfcac9a5faa9de2fd9a53d5a1ffb5260e5c36aaa` |
| [#7](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/7) | 上游维护 | `7b1b01659e28b0a1b3b000976081bf443319dc98` |
| [#8](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/8) | 上游删除文件的发布修复 | `a96387fa6eb2e9dc2d08a79f0dab2e153def0f9b` |
| [#9](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/9) | LLBot/NTQQ/MaiBot 上游升级 | `bff03077862e12533156c9fc22e826b3e1065656` |
| [#10](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/10) | 本机周报、更新和发行链路 | `547693e1062161f28e38289c18f4253182fa2fb1` |
| [#11](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/11) | 四项审查风险修复 | `f40102809828ec820e5cf4cbc2a85b9aa40dde9b` |
| [#12](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/12) | notes 报告发布、PR 创建恢复 | `0061d226ba832fccb8c76903042e3f4550632234` |

本次没有把历史已合并 PR 重新称为“待合并”。已有审查结论与最终验证见 [PR #12 最终审查](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/12#pullrequestreview-6113430933)。早期 Codex Review Summary 的失败是调用额度用尽，不能当作已完成的自动代码审查。

四个现存 release tags：

| 标签 | 指向提交 |
| --- | --- |
| q-pet-2026.11.29 | `d724dcb66f06f7d591d4ad9fc59bf600cad4980e` |
| q-pet-suite-2026.11.30-dfbc6cc | `dfbc6cc02cbe2eff5fdbe094ad145f986d108a98` |
| q-pet-suite-2026.11.30-fdfe4a4 | `fdfe4a4c10f494830347864d75df121db7bd1427` |
| q-pet-suite-2026.11.30-9d62439 | `9d62439d064474f0b80e761441ed23ae3d80ab51` |

最新既有发行是 [q-pet-suite-2026.11.30-9d62439](https://github.com/48ytw4q7zg-sudo/Q-PET/releases/tag/q-pet-suite-2026.11.30-9d62439)，源提交 `9d62439…` 与当前 main 只有 release-request 及对应资源哈希差异。本轮不会把未解决授权问题的新整包发行视为默认操作。

### 工作流、权限与最近验证

| 工作流 | 基线结果及意义 |
| --- | --- |
| `.github/workflows/suite.yml` | [46429241420](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46429241420)，精确 main SHA，5 个 job 成功；含 Windows 实际源码构建、安装、三组件运行、协议协作、本机更新与回滚、整目录迁移 |
| `.github/workflows/release-package.yml` | [46429241522](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46429241522)，3 job 成功；解包后无 `.git` 安装与真实协作验证通过 |
| `.github/workflows/upstream.yml` | [46429837820](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46429837820)，手动检查成功，6 个稳定版本均已安装，0 个更新；无候选时验证/合并按设计跳过 |
| `.github/workflows/cleanup-merged-branches.yml` | 当前策略 `cleanupMergedBranches=true` 会使自动事件直接删除符合条件的已合并分支；不满足最新 F3。新修复合并前须暂停这一入口 |

维护报告位于 `refs/notes/qpet-upstream-status`，当前 `c18a3a23f2d2ce1aa045946cafa1f332e24ed9cd`；父提交 `47107136fb1d52ef964464e7fa2632e43d420809`，历史保留。报告 tree 相对 main 只有固定 `third_party/upstream-status.json` 改动。未实际产生新候选，故不能据此声称“新 PR 创建已端到端复验”。

基线 Windows 日志记录 `actualWindowsInstall=true`、5 个 isolated runtime smokes、真实代际进程与锁、更新和回滚健康检查、4 个私有文件 sentinel 保留，以及整项目移动后真实链路成功。核心检查 Linux 526 / Windows 529，Node 60，配置 43，上游 111（平台跳过分别为 2 / 1），打包 30，SDK/插件 37，资源 6,660。没有真实 QQ 登录、付费模型或用户桌面 DPI/自启动实测。

GitHub 设置页面与 API 的交叉结果：

- `Allow GitHub Actions to create and approve pull requests` 已勾选；默认 token 仍为只读 contents/packages。
- Fork 工作流对首次贡献者需要批准。未降低此设置。
- `Automatically delete head branches` 未勾选。
- `main protected=false`、rulesets 为 `[]`；Branches 页面没有保护规则。连接器无 administration 权限，protection 专用 endpoint 返回 403；这不是绕过权限的理由。
- 上游工作流没有 approve-review 步骤；候选交由只读 reusable suite 精确 SHA 检查，finalize 运行受信任 base。当前是独立验证，不是创建/批准/合并三连。

## A2 真实 R1–R4

来源为 [PR #10 review 6109207455](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/10#pullrequestreview-6109207455)。四项均已在 #11/#12 与当前 main 修复，不能把历史风险重复当作尚未修复。

| 风险 | 位置 / 触发 | 严重度 | 当前修复与验证 |
| --- | --- | --- | --- |
| R1 周期间隔状态被判损坏 | `panel/UpstreamReview.cs`，两次时钟读取导致持久化间隔超过精确 7 天，重启失效 | 高：报告/调度失效 | 单次 attemptedAt；锁内迁移旧格式 <=1 秒偏差；CoreChecks 验证重启、paused、已读、冷却及损坏状态 |
| R2 回滚启动错误代际 | `tools/suite/Run-Component.ps1` 与 `local_runtime.ps1`，wrapper 跟随旧 active 指针，端口健康不能证明后端来源 | 高：假成功 / 半回滚 | IgnoreActivation；核验真实后端路径；`test_rollback_legacy_wrapper_uses_selected_root_and_failure_restores_newer_pointer`，Windows 实际代际验证 |
| R3 上游新文件覆盖个人插件 | `local_update.py:preserve_personal`，新托管文件/marker 与未知用户文件同名 | 高：用户数据丢失 | 冲突时中止；`test_new_managed_source_cannot_overwrite_existing_personal_plugin_data`、`test_new_management_marker_cannot_overwrite_unmanaged_personal_file` |
| R4 删除的 LLBot 托管文件未被视为本地改动 | 同上，本机已删除受管源码，升级恢复旧文件覆盖用户意图 | 中至高 | 修改与删除一并检测；保留插件/LLBot 删除和修改回归测试 |

历史 inline unresolved thread 查询为空；不要据此忽略 review 正文。现有生命周期锁和失败恢复日志亦应保留。

## A3 新要求暴露的真实缺口

1. **未知字段被真实面板重写丢失。** `SocialSettings` 在启动绑定套件后重写 `social/settings.json`，封闭类型未保存扩展字段；`PetStore` 也会在任意保存时丢弃未知 JSON。现有更新测试使用进程 fixture，不能覆盖此行为。
2. **套件扩展字段当前只能安全拒绝。** 旧值检查保证不丢设置，但 configure 白名单拒绝同 schema 未知字段，升级失败而非保留后成功。磁盘兼容应与 API 输入白名单分开。
3. **没有无 Key/模型失败的规则周报。** 手动入口拒绝无模型；自动入口直接返回；429/超时/非法 JSON 留下失败状态而非本周规则报告。持久化校验也要求 ModelAssisted=true。模型目前能决定风险，未满足规则主导。
4. **取证和发布范围不足。** 当前覆盖稳定 release、默认分支 compare 与 README，未完整跟踪独立文档仓库、迁移、schema、license/changelog；没有固定周 Markdown 归档、影响 issue 去重、与 Actions 报告联动的弹幕。
5. **本机按钮直接拉上游。** 没有 CI 已通过的稳定通道、预览文件/风险、绑定候选的高级二次确认、保留最近 N 份备份。`-SkipQPet` 路径只升级组件，不升级 Q-PET panel/desktop 本体。
6. **删除与保护。** 自动清理缺 archive tag 和确认；main 无保护。用户最新要求生效后，不可沿用旧自动删除授权。
7. **源码管理。** 现有 `vendor/` + `deploy/components.lock.json` + `third_party/upstream-snapshots.json` 已有固定 SHA、checksum、三方合并和冲突停止；本地差异记录在 PATCHES.md，尚非显式可重放的独立补丁文件。

完整根因和测试入口分别见 [数据审计](data-storage-audit.md)、[周报及策略审计](weekly-and-policy-audit.md)。

## A4 个人数据

详见 [存储位置完整表](data-storage-audit.md)。默认数据位于 `.runtime/qpet`、`.runtime/suite`（gitignored）或 `%LOCALAPPDATA%/Q-PET`。CC Switch 原库、外部模型凭据文件、Codex/pi/Claude 用量日志、用户指定的 Live2D 外部路径均不是套件拥有的文件；原位不触碰不等于已经备份。不得输出或提交内容。

现有备份覆盖 QPetHome 和套件私有实例，逐文件哈希，停机后复制，失败恢复旧代。`QPetHome` 同时含程序子目录和用户数据，尚非完全独立程序根。真实未知字段往返、外部资产和整个程序代际是新增验收范围。

## A5 许可证与分发决定

完整矩阵、固定上游 SHA 和原文见 [license-audit.md](license-audit.md) 与根 `THIRD_PARTY_NOTICES.md`。**未更改任何 LICENSE，未替权利人授予新许可。**

- LLBot core、NTQQ、OneBot 的 `GPL-2.0` 按 SPDX 原义为 GPL-2.0-only；不能直接与 GPLv3/AGPLv3 源码合成一个统一授权的程序。停止这条 C 阶段方案。
- 当前独立进程 + OneBot/HTTP 有聚合的技术依据，并非因共处安装目录就自动冲突；仍须遵守各自源码、修改说明和适用网络源码提供义务。
- AstrBot AGPL-3.0-or-later，Dashboard MIT；MaiBot 主体 GPLv3，Dashboard AGPLv3，A_memorix 的额外 GPL 授权仅限原文 MaiBot 项目语境。
- 根 Q-PET LICENSE 缺失、AstrBot 桥未有单独声明；素材 CREDITS 明示再分发授权未核实。这些不是可自行补成“全仓 AGPL”的空白。
- NTQQ native/production 不在公开 vendored 源码内，构建从官方固定哈希包取用。准确说法是“本地构建源码组件，使用部分官方预编译原生依赖”，不是“全部运行内容均由公开源码重建”。

继续非授权性质的设置/报告/更新安全修复；新的统一重授权、单进程混合和新的离线整包发布等待权利人决定。许可证验收尚未通过。

## 验收基线

| 验收项 | 当前状态 |
| --- | --- |
| R1–R4 复现/回归通过 | 已有，精确 main CI 通过 |
| 无 API Key 完整周报 + 手动 workflow | 版本检查已有；完整规则周报待修 |
| 设置保留 / 失败回滚 | 已有事务测试与 Windows 验证；真实未知字段和完整本体升级待补 |
| 三上游源码及 OneBot 正向 WS | 实际组件构建/协议/协作通过；NTQQ 原生依赖不是公开源码重建 |
| 干净 Windows 一次安装 | 基线 Windows runner 通过；用户真实 QQ/桌面环境未测 |
| 所有 PR/分支有结论 | 基线只有 main，所有 PR 已合并；新修复分支另行归档、删除前确认 |
| 许可矩阵 / THIRD_PARTY_NOTICES | 审计文档可完成；自有代码和素材授权仍待决定 |
| 密钥扫描 | 本轮尚未执行；不得把 .gitignore 当成扫描通过 |
