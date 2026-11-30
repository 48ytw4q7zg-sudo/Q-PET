# Q-PET 维护状态

日期：2026-12-01（Asia/Singapore；本轮于 11 月 30 日开始）。基线：`main@6cf5e1e96dd5264c06d3a00acc3847ec82e80ff9`。

## 目标

一次安装获得已需组件能力；每周有证据的上游规则/可选模型报告；更新保留个人设置并可回滚；主分支经 CI 验证；删除前归档并等待明确确认。

## 轮次与完成证据

最多 6 轮，每轮最多 3 个目标；同一问题连续两轮不收敛或整轮没有新验收进展即停止并记录根因。

### 第 1 轮：审计、删除策略、操作计划（完成）

- 只读审计完成，见 `docs/ops/audit.md` 及三个细分审计。
- 已核实只有 main、PR #1–#12 均已合并、R1–R4 基线已修、Actions 创建 PR 许可已开、默认只读、仓库自动删头分支关闭。
- 操作/恢复方案先写入 `docs/ops/change-plan.md`；暂停自动删除的新测试先失败（complete != disabled），策略置 false 后 15 项通过。[PR #13](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/13) 在完整 CI [46444978296](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46444978296) 五项作业成功后合并为 068b4b5468961b4fe4be2a6a7338cf1d3b4dd71b。

### 第 2 轮：个人设置、套件扩展、规则报告（完成）

- B2 同 schema 扩展配置修复完成：先复现未知字段拒绝升级及未来 schema 被 patch 降级，再分离磁盘兼容与递归 API 白名单；配置测试 42 通过，本机事务 35 项中 33 通过、2 项 Linux 平台跳过。公开状态不泄露私有扩展；原 require_preserved 继续生效。[PR #15](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/15)，head 26ff120f6476b3abce10d762bc691b032f08a82b，CI进行中。
- B1 真实 PetStore/SocialEngine/Live2D/记忆往返先复现 31 项失败，修复后 51 assertions 通过；包含实际 PanelService 状态/设置/动作序列化的私有扩展隔离、API白名单、未来schema拒写。[PR #17](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/17)，head a207be7c572005af3f8f48ab9b5fef5de37de7f4，完整 CI [46447316181](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46447316181) 已成功，等待前置 PR 合并。
- D5 无模型规则报告先复现失败，修复后独立 76 assertions 通过；完整 CoreChecks 在最终3个追加断言前为 592 assertions 通过。UI无Key状态先红后绿，Node 62 项全通过。已接入规则优先、模型失败降级、v1状态兼容和不打断聊天的桌宠提醒。
- #15、#17、#18 均在精确 head 完整五作业 CI 成功且无未解决 thread 后合并；main 当前包含 1198a8dc1ab4092e06f3324ebcc3d69d6bb47ba0。分支保留，未删除。

### 第 3 轮：周归档、条件通知、分支确认控制（进行中）

- D3/D4 增加 6 个源码仓库、2 个独立文档仓库的固定来源检查；API 解析默认分支后固定提交，不猜分支名。带 beta 后缀的错误稳定标记仍归预览；300 文件截断和取证失败明确为未知。
- 无模型 Key 生成规则 JSON 与 `docs/upstream-reports/YYYY-Www.md`，按 Asia/Singapore 周边界编号。notes 历史仅继承校验过的周 Markdown；其余源码/workflow 仍取当前 main。
- 仅潜在影响或证据缺口开 issue；同周同内容不重复，变化更新原 issue，写入回执丢失时先读回核实。58 项周报、发布和分支 fixture 回归通过；尚待新 workflow 的真实运行验证。
- 另外收到 #14、#16、#19、#20、#21。逐个审查，不盲合并重复更新器；#14/#16 的原精确 head 完整 CI 已成功，但与本轮 main 的冲突需先解决再验证。
- 整合 #14/#16/#22 的归档确认控制：自动事件没有写权限；手工 archive/apply 要完整规范化清单及 SHA-256，删除还要精确现存归档、整批预检与逐项 lease。`cleanupMergedBranches=true` 仅启用这个新控制器，不恢复旧自动删除。
- 吸收 #22 的独立通知职责：发布失败仍输出已保存的不可变 report commit，通知 job 仅有 contents:read/issue:write。先复现同周重复检查丢失文档比较起点、失败报告不能通知，再修复。周报/发布/分支回归 75 项全绿。
- 吸收 #19 的 UTF-8 输入预算、依赖路径和注入样式标记，并保留本轮旧面板状态兼容；11 类模型失败重启不重复请求。专项 92 assertions 通过；当前共享树完整 CoreChecks 644 assertions 通过。

### 第 4 轮：稳定预览、整套代际、数据保留（准备 CI）

- 默认稳定候选要求固定 Q-PET 仓库精确 SHA 的五个 CI 作业及关键步骤全部成功；高级候选固定后再次确认。预览到期、替换或源内容变化拒绝应用。
- 程序与组件共用一个指针，旧入口跟随已验证程序代际；停止走现有进程的受限正常退出通道，启动核对完整哈希，失败恢复原版本。
- 备份 H 及明确外置的 D；未知配置字段保持，默认保留 3 份且保护独有/被修改/未完成快照。59 项 Python 事务/来源测试中 57 通过、2 Windows 限定；69 项 Node 和完整 CoreChecks 644 项通过。
- 本机 HTTP CLI 因环境禁止 Unix named-pipe socket（SocketException 13）在处理请求前中止；保留原 HTTP CI 门禁，没有跳过。Windows 实际程序代际安装/回滚尚待 CI。
- 更新操作说明见 `docs/ops/local-update.md`；源码提交前再次通过 644 项完整 CoreChecks、69 项 Node、59 项 Python（2 项 Windows 限定跳过）。已将程序代际 Node/PowerShell 检查接入完整 CI，原 Windows 源码更新 smoke 现在默认验证本体与组件共同切换。

### 第 5 轮：组件回复、文档信号、安全边界（准备最终 CI）

1. #21 原生插件功能保留，并先以真实 AstrBot SDK 复现 6 个回复管线失败；修复后 11 项实际 SDK 测试通过，保留用户全局设置、安全检查和原插件钩子。74 项独立 QQ/socket/echo 审查通过。最后审查 #24 又复现 CC Switch 选择与重导入丢未知扩展、公开模型投影暴露扩展的 24 项失败；限定修复后真实 SQLite 导入与设置专项 83 assertions 通过，保留同 provider/model/cost 未知字段并阻止未来 schema 写入。
2. 独立文档周报信号接入本机风险和已读提醒；默认仓库和不可变 notes SHA 绑定，模型不能降低风险。先复现文档变化遗漏，再通过文档高风险、模型下调、ack/restart、404 证据缺口、SG 周界和 512 KiB 双报告回归。#19 历史完整保留，仅吸收兼容实现；独立周报审查 105 assertions 通过。固定周报链接和先显示官方影响的 UI 已接入。
3. 当前树发现一个上游生产模板内的凭据样式默认值，未验证可用性，已清空并增加无原值重放记录与 build/merge 拒绝重新引入检查；已有用户 API 设置未改。扫描 6,694 文件后剩余 107 个规则命中均完成分类，历史仍含旧值。独立 CI 证明器只运行可信 main，绑定实际五 job checkout；分支保护采用五项 CI 与非作者批准，不能把同名 Actions status 当作不可伪造签名。

本轮共享树 691 项完整 CoreChecks、71 项 Node、43 项配置及 11 项实际 AstrBot SDK 测试通过；之后新增固定链接回归另已通过。Windows CI 暴露的周归档测试夹具字节改写已先复现，再改为二进制 stdin/stdout；生产哈希校验保持。#23/#22/#20 新头四项作业已通过，等待完整 Windows 安装作业。新增 controller 模块导致的安装夹具缺件也先红后绿修正。

收取 CC Switch 修复后的最终共享树完整 CoreChecks **723 assertions** 通过；Node **72 项**通过；源码/config/redaction **55 项**、上游 **187 项（2 项平台限定跳过）**、打包 **30 项（3 项平台限定跳过）**通过。随后收取的 issue 身份修复单独 **17 项**通过，并保留原八来源和归档规则。完整工具链及全部依赖逐字节可复现尚未完成，不能从单次 Windows CI 推导；边界见 `docs/ops/build-reproducibility.md`。

### 第 6 轮：最终验收与归档（最终集成入口）

以 #24 的最终完整集成为 main 入口，保留 #14–#23 所有采用/替代候选的完整父历史，避免把已被更好实现取代的文件重新覆盖。每个 PR 仍有明确审查结论；最终精确 head 必须通过全部五项 CI 后才合入。随后手工 dispatch 无 Key 周报并读回 archive/issue；核实 main 全量 CI，启用已计划保护；只创建已经合入分支的 archive tag，最终删除清单交 Q 确认。最新执行结果、固定 run 和 tag 清单记录在 [最终 PR #24](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/24) 的检查与收尾审查中，避免将本文件尚未完成的步骤写成成功。许可/素材仍未获权利人决定时不发布新整包，不扩大到 GPLv2-only 与 v3 单一作品。

### 第 6 轮的真实运行反馈

- 最终候选 `efd2339ffd5abaf96ff05d8ab68bc69a09c85637` 的手动周报 [46470001117](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46470001117) 成功，实际输出 8 来源、`model requests=0`，发布 [2026-W49](https://github.com/48ytw4q7zg-sudo/Q-PET/blob/02b9139e430c9e3cfce51131fd9a12768a7386b8/docs/upstream-reports/2026-W49.md) 及条件提醒 [#25](https://github.com/48ytw4q7zg-sudo/Q-PET/issues/25)。此运行是只检查，未执行候选构建或合并。
- 实际报告复核先发现下一次继承历史会把转义的 README 链接误判为活动链接。新增字面链接、反斜杠奇偶、嵌套活动链接及真实 Git 连续发布/跨周保留回归，先复现失败后修复；81 项 weekly/workflow/cleanup 测试通过，原公开报告可直接通过历史校验。下一精确 head 仍须连续两次真实发布验证。
- 首页与维护指南已按真实稳定/高级预览按钮、整程序代际、无 Key 规则报告、七天尝试周期、手动冷却、原生 QQ 事件权限和默认人工审查同步，保留安装/排障与数据说明。
- #23/#22 的完整五项 CI 均成功。#20 [46463494387](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46463494387) 已通过真实本体与组件更新/回滚，随后在 Windows 目录搬迁命令处失败；修复和新精确 head 的实际搬迁验收仍须完成，不能把前一步成功当作整项完成。 候选 SDK 的共享编译器会残留，搬迁命令也可在已有目标下嵌套目录；先用实际编译属性和真实目录复现，再限定本次 publish 禁用后台编译服务、以同父目录的原子 rename 正反移动。30 项 PowerShell 断言及安装边界通过；Windows 独占目录句柄和隐藏只读 Git 元数据回归保留在新 CI，Linux 本地没有冒充其通过。
- #19 的 Ubuntu 实际 MaiBot job 在启动前因临时端口重复退出；后来的绿色运行使用相同 smoke blob，不能视为修复。确定性重用端口 fixture 先复现，再改为同时预留全部回环端口，配置/探测完成、真实 Host 启动边界才释放；失败和提前返回均释放。5 项专项及 60 项 suite tests 通过，原真实 Host/Planner/工具/网关验证全部保留。

### 第 6 轮的最终收取与连续归档证据

- `ef2f40c2019b8a1703d8ae8e21b9f042a6ef30b2` 上连续两次真实无 Key 检查 [46476321266](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46476321266) 和 [46478103070](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46478103070) 均成功。八来源规则报告归档为 `92cbb25a8e287fb0a7b0f6f6995d99d670f7d0ef` 和 `ae5461acafb76fafd642e4490de31b1bdcd917f8`；后者父提交恰为前者，证明历史可连续继承。两次通知均读回 `unchanged issue 25`，没有重复开 issue；检查模式未执行候选导入、构建或合并。[最新固定周报](https://github.com/48ytw4q7zg-sudo/Q-PET/blob/ae5461acafb76fafd642e4490de31b1bdcd917f8/docs/upstream-reports/2026-W49.md) 保留高风险及资料截断，不把未知写成无影响。
- 并行 PR #26/#27 再次按固定 head 审查，结论见 `docs/ops/pr-reconciliation.md`。限定吸收真实 CC Switch `list` 子进程不读 stdin 引起的 broken pipe 修复，保留 `resolve` 完整输入、超时及固定错误。实际 Python/SQLite 复现先失败，修复后设置专项 86 assertions 通过。
- 补当前 Singapore ISO 周、收集期间跨周、已保存的逐组件风险，以及恰好 40 位 SHA 的身份校验；尾随换行、旧周缓存、跨周收集均有先失败的回归。最终完整 CoreChecks **746 assertions**、周报专项 **113 assertions** 通过，构建 **0 warnings / 0 errors**；原七天 claim、离线静默、旧状态兼容和 512 KiB 上限保持。
- 实际 AstrBot `RespondStage` 增加 2000 字符边界、累计超限、后续 Image/CQ 片段发送前拒绝回归，原 11 项仍保留，实际固定 SDK **15 项全部通过**。本次未改 vendor 或绕过真实响应管线。
- `ef2f40c…` 的 Windows 通用检查暴露目录锁 fixture 只申请元数据访问、实际不阻止 rename。改为真实 `FILE_LIST_DIRECTORY` 句柄且不共享删除，要求 IOException 的 Win32 错误 32；没有改生产搬迁逻辑或放宽断言。Linux PowerShell **30 项通过**；Windows 的完整 **33 项**必须在下一精确 head 的 CI 重新取得，不能提前认定通过。
- 备份回收先以真实目录复现检查后新增文件、已知成员/保留副本/owner 变化、未知空目录被递归删除。改为只逐项删除仍被清单和冗余副本证明的成员，目录仅在为空时移除；未知内容及部分清理保留并报告保护状态，不删除代际、源码或外置数据目录。新增 **10 项**回归及原 `test_local_update*.py` **42 项（2 项 Windows 限定跳过）**通过；默认保留 3 份、独有旧数据与失败回滚继续有效。
- `deploy/release-request.json` 与当前 main 无差异，且没有创建发行 tag；最终代码合并不会借本轮发布意图文件请求新的整包。GUI 新鲜 renderer 启动、实际画面/登录重启、真实 QQ 登录与付费模型仍不在已完成证据中。新精确 head 的完整五项 CI 和 main 实际状态继续以最终 PR 收尾记录为准。

## 确认的缺口 / 阻塞

- 设置保留、规则报告与周归档的修复已分别落地，完整发布状态以对应 PR/CI 为准。
- 稳定通道、预览、二次确认、程序与组件单指针、备份保留策略已进入新候选；真实 Windows 代际切换/回滚尚待新 CI 最终证据。
- 新的 GPLv2-only 与 v3 单一作品合并方案被许可不兼容阻断；保留独立组件技术边界。
- Q-PET 自有代码/AstrBot 桥授权、角色素材再分发依据未闭环；不能自行更改 LICENSE 或发布新的整包。
- 新建工作分支删除须先 archive tag，再请用户确认；合并完成后统一生成精确清单。

## 下一步

完成本轮最后的 CI、真实周报 dispatch、主分支保护与归档；验收记录写实际结果，不用计划或 fixture 冒充真实运行。删除分支、选择本项目许可证与确认素材分发权留给 Q 的明确决定。

## 决策日志

- 采用仓库真实 `vendor/` 与锁文件事实，不为命名偏好重拷上游源码。
- 对旧 R1–R4 保留回归，不重新引入失败或重复开 PR。
- 用户最新 F3 优先于旧自动删除策略；所有本轮工作分支合并后暂留。
- 不新增授权、不重写上游许可证；技术安全修复继续，许可选择集中在最后给权利人决定。
