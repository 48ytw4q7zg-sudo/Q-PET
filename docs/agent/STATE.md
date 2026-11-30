# Q-PET 维护状态

日期：2026-11-30（Asia/Singapore）。基线：`main@6cf5e1e96dd5264c06d3a00acc3847ec82e80ff9`。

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

## 确认的缺口 / 阻塞

- 设置保留、规则报告与周归档的修复已分别落地，完整发布状态以对应 PR/CI 为准。
- 本机更新直接上游构建且 SkipQPet；缺稳定通道、预览、二次确认和备份保留策略。
- 新的 GPLv2-only 与 v3 单一作品合并方案被许可不兼容阻断；保留独立组件技术边界。
- Q-PET 自有代码/AstrBot 桥授权、角色素材再分发依据未闭环；不能自行更改 LICENSE 或发布新的整包。
- 新建工作分支删除须先 archive tag，再请用户确认；合并完成后统一生成精确清单。

## 下一步

完成当前 PR 的完整 CI 与依赖顺序合并；准备整套更新的不可变预览与单指针程序代际验证。验收记录写实际结果，不用计划或 fixture 冒充真实运行。

## 决策日志

- 采用仓库真实 `vendor/` 与锁文件事实，不为命名偏好重拷上游源码。
- 对旧 R1–R4 保留回归，不重新引入失败或重复开 PR。
- 用户最新 F3 优先于旧自动删除策略；所有本轮工作分支合并后暂留。
- 不新增授权、不重写上游许可证；技术安全修复继续，许可选择集中在最后给权利人决定。
