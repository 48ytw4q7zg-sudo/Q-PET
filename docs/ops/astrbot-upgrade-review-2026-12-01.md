# 上游只读证据补充（2026-12-01）

此证据来自只读审查；审查时没有修改 Q-PET 工作树、上游锁、Page 或远端，没有导入 Beta，也未执行 Beta 的代码。本文和证据清单随后纳入维护 PR，供后续检查复用。Q-PET 插件审查基线为 `bf1062e7bd0d5219f1b9eb0f5f9be64cd4576d29`（本地文档覆盖修复未改这些插件）。以下是完整变更路径库存与有限集成路径源码审查，不是全代码语义审查或兼容性验收。

## 1. 官方最新基线

| 来源 | 当前默认分支 SHA | 与既有 Page 的关系 |
| --- | --- | --- |
| [LLBot main](https://github.com/LuckyLilliaDev/LuckyLilliaBot/commit/42edd25a4cd06efcc2f51af020be81f038ea4ece) | `42edd25a4cd06efcc2f51af020be81f038ea4ece` | 未变；与 Q-PET 9.0.8 锁一致 |
| [MaiBot main](https://github.com/Mai-with-u/MaiBot/commit/8bcdd666dc6e490b41cadf0dd31532882bdea623) | `8bcdd666dc6e490b41cadf0dd31532882bdea623` | 未变；与 Q-PET 1.4.9 锁一致 |
| [AstrBot master](https://github.com/AstrBotDevs/AstrBot/commit/1ee44623e106a69d77be2a93d45b8ad7e18a6524) | `1ee44623e106a69d77be2a93d45b8ad7e18a6524` | 未变；不是当前安装锁 |
| [LLBot 官方文档](https://github.com/LuckyLilliaDev/LuckyLilliaDoc/commit/b84f4fde7797a006f986dcfda03c109acbfedb4e) | `b84f4fde7797a006f986dcfda03c109acbfedb4e` | 未变 |
| [MaiBot 官方文档](https://github.com/Mai-with-u/docs/commit/a15387dc54183d0cb202469833dda3fa77d8182f) | `a15387dc54183d0cb202469833dda3fa77d8182f` | 未变 |

LLBot 最新 release 为 [v9.0.8](https://github.com/LuckyLilliaDev/LuckyLilliaBot/releases/tag/v9.0.8)，MaiBot 为 [v1.4.9](https://github.com/Mai-with-u/MaiBot/releases/tag/v1.4.9)。AstrBot 锁定 [v4.29.4 / 6133541](https://github.com/AstrBotDevs/AstrBot/commit/61335414433db721b3f7ecc93f90deafe0a59d78)。[v4.30.0-beta.2](https://github.com/AstrBotDevs/AstrBot/releases/tag/v4.30.0-beta.2) 指向 `6ee16ac19fdf3f181ac1a0ec83416108f1b74d81`，GitHub prerelease=false，但标签和正文明确 Beta，仍排除稳定更新。

## 2. 补齐文件库存覆盖

通过独立 bare/blob:none Git 仓库取得三个精确 commit 的完整 tree，以 `git diff --name-status --no-renames BASE HEAD` 比较。计数单位是变更路径；重命名没有合并为单一记录，而按旧路径删除和新路径新增计数。

| 比较 | 变更路径总数 | 修改 | 新增 | 删除 |
| --- | ---: | ---: | ---: | ---: |
| 锁定 6133541 → Beta 6ee16ac | 900 | 522 | 300 | 78 |
| 锁定 6133541 → master 1ee4462 | 1013 | 613 | 319 | 81 |
| Beta 6ee16ac → master 1ee4462 | 306 | 284 | 19 | 3 |

锁定→Beta 的主要库存：Python core 296、HTTP/dashboard backend 25、前端 212、文档 163、tests 142、.github 15，余项为其他根路径。锁定→master 对应为 331、34、241、182、158、16。

精确 Git tree：

- 61335414433db721b3f7ecc93f90deafe0a59d78 → `dc0c2b9904afb6e921e83671deb0c8e0843bfef7`
- 6ee16ac19fdf3f181ac1a0ec83416108f1b74d81 → `6ac80511268e40a36a7b8bd79d801898e2b6bc95`
- 1ee44623e106a69d77be2a93d45b8ad7e18a6524 → `b333a8297ba71e6be9be811754896e28c003f23d`

完整清单：[astrbot-changed-paths.json](evidence/astrbot-changed-paths.json)，SHA-256 `366c738aedbbdb58e384c80d59830fc1d4b3665efd0afae8e10195a0aa472168`。额外清单：[astrbot-beta2-to-master-paths.txt](evidence/astrbot-beta2-to-master-paths.txt)。

官方差异入口：[锁→Beta](https://github.com/AstrBotDevs/AstrBot/compare/61335414433db721b3f7ecc93f90deafe0a59d78...6ee16ac19fdf3f181ac1a0ec83416108f1b74d81)、[锁→master](https://github.com/AstrBotDevs/AstrBot/compare/61335414433db721b3f7ecc93f90deafe0a59d78...1ee44623e106a69d77be2a93d45b8ad7e18a6524)。REST 锁→Beta compare 返回 300 个文件、ahead_by=138；本地 tree 库存不受该返回上限影响。**这只关闭“文件路径列表不全”这一层缺口；全量补丁、依赖、迁移和运行兼容性仍未验证。**

## 3. 六文件补丁重放探测

使用 [Q-PET 当前插件](https://github.com/48ytw4q7zg-sudo/Q-PET/tree/bf1062e7bd0d5219f1b9eb0f5f9be64cd4576d29/integrations/astrbot_plugin_qpet) 和同提交的 vendor 文件，只在临时目录执行：

```bash
git merge-file -p --diff3 QPET_PATCHED_FILE UPSTREAM_4_29_4_FILE UPSTREAM_BETA2_FILE
```

所有下载文本先按原始字节核对 Git blob SHA：`SHA1(b"blob " + ascii(byte_count) + b"\0" + content)`，12 个上游文件均匹配 GitHub 返回的 blob SHA。输出只写入临时 `merge-probe/`，未覆盖任何项目文件。完整三方 blob 和结果保存在 [astrbot-bridge-probe-evidence.json](evidence/astrbot-bridge-probe-evidence.json)。

| 文件（均位于 astrbot/） | 锁版官方 blob | Beta 官方 blob | 精确字节探测 |
| --- | --- | --- | --- |
| core/platform/sources/webchat/webchat_adapter.py | `79ec12233d73d2335d5b19f21fa791e72edcc01a` | `fc53d8f54b81051b6cd62ea50c862d512e25d834` | 1 处冲突，exit 1 |
| core/pipeline/process_stage/stage.py | `4298c5d570a36a65dd3aa77aae6be13aaa61272e` | `a1b04d2cbb6716f536d2639dfc97ee1f767af891` | exit 0，AST 可解析 |
| core/pipeline/result_decorate/stage.py | `892095e25825b2395131046b37cadfb4172469eb` | `64a1985ad340c6537f7e836e9eaa55c303aab8c4` | exit 0，AST 可解析 |
| core/pipeline/respond/stage.py | `fa90ec70e41f02e13487b4a49b7430181146579e` | `5c055cb8b6da0d65c0394d60ee997c381457c9df` | exit 0，AST 可解析 |
| core/star/filter/command.py | `abf339fda7f0740f542a91cd4adb859d5ef6ed5f` | `7b5c9263e1e43cbe902865b37e6e0f6ded5bc801` | exit 0，AST 可解析 |
| core/star/filter/command_group.py | `2e0641362e7d7dcdcec9b5a9cf0e629ca44455e8` | `c372349aec9af0417fc6e816403fd858ca92261d` | exit 0，AST 可解析 |

每行官方源可按 https://github.com/AstrBotDevs/AstrBot/blob/6ee16ac19fdf3f181ac1a0ec83416108f1b74d81/ 加上完整路径复核。关键冲突原文件：[官方锁版 WebChat](https://github.com/AstrBotDevs/AstrBot/blob/61335414433db721b3f7ecc93f90deafe0a59d78/astrbot/core/platform/sources/webchat/webchat_adapter.py)、[官方 Beta WebChat](https://github.com/AstrBotDevs/AstrBot/blob/6ee16ac19fdf3f181ac1a0ec83416108f1b74d81/astrbot/core/platform/sources/webchat/webchat_adapter.py)。

### 唯一冲突的实际意义

Q-PET 在 `_extract_conversation_id` 前插入 owner/session-prefix 限定的 `register_session_delivery_observer` 和 `_notify_late_delivery`。Beta 将该会话解析函数改为 async，并通过数据库区分 owner/session 中的分隔符，调用方改为 await；双方修改同一段，因此产生真实文本冲突。

Q-PET 的 `integrations/astrbot_plugin_qpet/main.py::_refresh_registration` 直接 import 并注册这个本地扩展。盲选上游整段会丢失该扩展，插件注册将失败；盲选旧同步函数又会与新版 await 调用及数据库会话解析不匹配。因此未来候选应保留受限 observer，同时接纳新版异步解析和会话归属规则，并验证延迟回传、隔离与去重。当前运行的 4.29.4 锁未更改，不能把此升级冲突写成当前安装已故障。

另外五个文件文本合并与 AST 检查只证明未遇到文本冲突/语法错误，不证明运行契约已满足。

## 4. 已知 API 改动与当前桥的关系

- 发布说明中的 `Context.locale → await get_locale`、`AgentRun.session → await get_session`、`astrbot.api.chatui → interactive_ui` 没有在当前 Q-PET 插件中找到直接调用，因此不能直接登记为当前插件必然崩溃。
- Q-PET 实际使用的 `Context.add_llm_tools`、`get_event_queue`、`FunctionTool.call(context, **kwargs)` 和 `context.context.event.get_session_id()` 在 Beta 仍有相应入口；`AstrAgentContext` 原导入路径保留兼容 re-export。新的权限、runtime 和事件生命周期仍需实际验证。
- [Beta OpenAPI schema](https://github.com/AstrBotDevs/AstrBot/blob/6ee16ac19fdf3f181ac1a0ec83416108f1b74d81/astrbot/dashboard/schemas.py) 仍接受 Q-PET 使用的 `username/session_id/config_id/flags`；[接口说明](https://github.com/AstrBotDevs/AstrBot/blob/6ee16ac19fdf3f181ac1a0ec83416108f1b74d81/docs/zh/dev/openapi.md) 仍列出 chat/file。当前 Q-PET 专用 Key 的 chat/file scopes 并未因新增 chat:admin 就自动缺少权限；不应擅自增加 admin。
- Beta 明确迁移对话数据库、Agent 配置和会话设置。Q-PET updater 的备份回退必须在隔离旧数据副本验证，不能因入口名称保留而认定升级安全。

## 5. 下一步验收（本轮未执行）

在解决冲突的隔离候选、安装其 wheel 和真实依赖后，使用该候选 Python，**不要传 --source 指回当前锁版 vendor**：

```text
<CANDIDATE_PYTHON> integrations/tests/astrbot_runtime_checks.py -v
python tools/suite/tests/smoke_astrbot_runtime.py --python <CANDIDATE_PYTHON>
```

优先已有契约名：

- `ActualAstrBotTests.test_real_cron_after_sse_close_returns_once_to_qpet`
- `test_other_astr_users_and_non_qpet_sessions_are_not_forwarded`
- `test_passive_websocket_subscriber_does_not_consume_late_callback`
- `test_real_function_tool_requires_host_owner_scope_and_enabled_reader`
- `test_authorized_qq_event_uses_native_filter_and_pipeline_without_a_second_agent`
- `test_native_plain_reply_survives_actual_decoration_and_respond`
- `test_native_streaming_plain_reply_is_one_complete_delivery`

还须完整 Windows 源码安装、MaiBot→AstrBot SSE/取消/工具回执与实际组合链；备份旧数据库后升级、验证新数据，再回退并确认旧代使用旧快照、新数据仍保留。建议追加含分隔符的会话归属、并发中断/取消后的无重复投递场景。未完成前 UP-ASTR-001 保持高风险升级前待验证，稳定锁继续 4.29.4。
