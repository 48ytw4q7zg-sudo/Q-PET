# 本地集成改动记录

原始上游版本和提交见 [UPSTREAMS.md](UPSTREAMS.md) 与 `deploy/components.lock.json`。`sourceCommit` 始终标识导入基线，不能用它代替本地修改后的源码指纹。实际构建会记录每份源码 SHA-256 与完整 buildId。

## MaiBot 宿主可信工具上下文

- 文件：`vendor/maibot/src/plugin_runtime/component_query.py`。
- 用途：为 `qpet_lookup` 工具执行加入由宿主生成并覆盖的 `_qpet_context`，包括当前 stream/session 与 tool call 身份；不接受模型传入的同名身份字段。
- 消费方：`integrations/maibot-qpet-bridge/plugin.py` 的 `qpet_lookup`。
- 原因：查询内容可以由模型决定，读取哪个会话和回复哪个群必须来自真实宿主上下文。
- 验证：真实 SDK 插件测试用恶意的跨会话输入检查覆盖行为，Q-PET 接口再次检查该 stream 是否已经由可信入站绑定。

## MaiBot 受管会话的主动调度

- 文件：`vendor/maibot/src/maisaka/reasoning_engine.py`。
- 改动：仅对 `chat_stream.scope == "qpet-cooperation"` 的会话，忽略自身静默查看信号，以及没有新消息时的等待超时唤醒；普通消息、带待处理消息的续聊和 Q-PET 明确的主动任务继续进入原有 Maisaka 流程。
- 文件：`vendor/maibot/src/plugin_runtime/capabilities/core.py`。
- 改动：仅对同一受管范围，`maisaka.proactive.trigger` 要求调用者为 `qpet.cooperation-bridge`。其他插件仍可在其独立会话中使用上游主动 API。
- 原因：统一页面的允许时段、空闲与冷却设置由 Q-PET 执行，MaiBot 的另一套静默定时器不能绕过这些设置。
- 验证：固定源码的调度入口测试与真实 SDK 主动调用测试；桌面和 QQ 均使用同一受管范围标识。

## MaiBot 延迟工具的参数 Schema

- 文件：`vendor/maibot/src/maisaka/chat_loop_service.py`。
- 改动：工具清单查询和延迟工具 Schema 恢复使用宿主已经登记的真实会话，保留平台、群与用户范围；找不到会话时继续采用没有平台权限的上下文。
- 原因：Windows 真实 Host/Planner 测试发现，`tool_search` 能发现 `qpet_lookup`，随后恢复 Schema 的代码却遗漏平台。受平台限制的工具因此被排除，参数过滤器把模型的必填 `query` 清空，插件最终收到缺少参数的调用。修复没有取消平台检查，也没有为缺失查询伪造默认内容。
- 验证：`check_maibot_host_contract.py` 使用实际安装的 Host、组件注册表、参数过滤器和 Runner RPC 信封，检查正确平台保留 `query`、不相关平台拒绝、模型伪造身份被移除，以及真实 Runner 将调用传入插件；完整运行仍由真实 MaiBot 和三进程协作 smoke 验证。

## AstrBot 受管 WebChat 会话的延迟消息

- 文件：`vendor/astrbot/astrbot/core/platform/sources/webchat/webchat_adapter.py`。
- 改动：增加可注销的会话发送观察器。只有明确登记的 API Key 身份和会话前缀匹配、且该会话没有活动 SSE 请求队列时才调用；原生聊天用户、其他 Key、普通请求中的流式回复继续使用上游路径。被动 WebSocket 订阅不阻止延迟投递。
- 消费方：`integrations/astrbot_plugin_qpet`，只登记 Q-PET 自己的 `api_key:<keyId>` 与 `qpet-` 会话；以固定投递 ID 回调 Q-PET，再由 Q-PET 的已持久化会话映射与出站记录检查授权和实际发送结果。
- 持久化：待发送消息存于 AstrBot 私有 `data/plugin_data/qpet_deliveries`。断线后先查同一投递 ID 的回执；已发送不重发，结果不确定保留 `uncertain`，不会重新运行模型或工具。令牌仍只从私有统一配置读取，不进入队列文件。
- 媒体：只提交限量内联数据。公开媒体经逐次 DNS/重定向校验下载，本地媒体必须位于受管 attachments、webchat/imgs 或 temp 目录，禁止借助上游任意路径转换函数读取配置；停用语音输出时明确记录失败。文件能否最终送达由 Q-PET 所在渠道决定，不能把无发送回执的操作记成成功。
- 验证：`integrations/tests/astrbot_runtime_checks.py` 使用实际 AstrBot Context、CronJobManager、CronMessageEvent、WebChatAdapter、FunctionTool 与 SQLite，验证 SSE 关闭后定时结果返回、活动 SSE 不重复回调、其他身份不受影响、被动订阅与受限媒体；`test_astrbot_services.py` 验证真实 HTTP 回执丢失、重启、相同 ID、未知与不确定结果。

## AstrBot 原生 QQ 插件桥接的 Agent 隔离

- 文件：`vendor/astrbot/astrbot/core/pipeline/process_stage/stage.py`。仅由本地受限桥接创建的原生事件声明 `qpet_native_plugins_only`；这些事件执行原生插件处理器，不进入第二条默认或插件触发的 Agent 流程。正常 WebChat / 单独 AstrBot 入口不受影响。
- 验证：真实 pinned Python 运行时测试检查 AIOCQHTTP 筛选、事件类型、原生处理流水线和禁止跨会话/管理动作；Q-PET 借助独立测试端验证授权与发送回执。

## MaiBot 的标准 OpenAI 兼容语音模型

- 文件：`vendor/maibot/src/llm_models/model_client/openai_client.py`。
- 改动：保留 DeepSeek 与 Step 原有专用协议，为用户在统一页面明确指定的其他 TTS 模型使用标准 `/audio/speech` 请求，携带完整模型 ID、音色与 `response_format=wav`；普通聊天模型不会自动分配到 TTS 任务。
- 验证：回复必须具有兼容的音频类型、实际 RIFF/WAVE 文件头与完整长度，JSON 错误或截断音频不会作为语音发送。`check_maibot_host_contract.py` 在真实本地 MaiBot wheel 的 OpenAI 客户端与真实 OpenAI SDK 上运行本机 HTTP 测试，覆盖标准语音模型、原有厂商分支及错误媒体。

## MaiBot 文件网关的实际附件元数据

- 文件：`vendor/maibot/src/platform_io/drivers/plugin_driver.py`。
- 改动：宿主按真实会话执行 `ensure(file_ref, session_id)` 后，将已落盘附件的实际 `size` 与 `sha256` 注入网关负载，并保留调用者指定的显示名称；下载票据仍由宿主按同一会话签发。
- 原因：通过 custom file_ref 或转发发送尚未下载的远端附件时，旧组件中的大小可能为 0 或平台声明值。仅注入下载 URL 会使 Q-PET 将有效文件判为大小不符；应在宿主完成下载后更新权威元数据，不能取消接收端的长度和摘要校验。
- 验证：`check_maibot_host_contract.py` 使用实际 Host 文件服务、SQLite 存储、插件驱动与本机 HTTP 下载，将旧大小为 0 的远端附件投递到网关，检查实际大小、SHA-256、显示名称及下载票据，并验证换到未授权会话后不会再次调用网关。

## 构建与分发

- LLBot 的源码构建使用 `patches/llbot/dependencies/` 中两份经过真实包管理器生成的锁及输入契约。原 `vendor/llbot-core/yarn.lock` 的 root workspace 含 7 项已删除依赖；WebUI 原本没有独立锁。`llbot_dependencies.py` 在独立 staging 覆盖修正的根锁并加入 FE 锁，保留 vendor manifest、脚本和配置原字节。core 安装显式 skip-build，避免原 postinstall 的松散 npm 安装；随后由构建器用固定 npm ci 安装 FE，再执行原 SDK、builtin、Vite 构建。任何受管输入变化都会阻止沿用旧契约；不将生成后的锁继续称为原始上游文件。NTQQ/OneBot 的现有 npm 锁与共享 SDK 策略保留。实际负例、构建和回滚边界见 [LLBot 依赖审计](../docs/ops/llbot-dependency-locks.md)。

- 对固定原始 Git 树的完整性复核发现，早期导入遗漏了 LLBot `packages/plugin-sdk/bin/luckylillia-plugin.mjs`、AstrBot `AGENTS.md` 和 `dashboard/src/assets/mdi-subset` 的 CSS、WOFF、WOFF2。现已按锁定提交恢复原始字节；这些是原始源码/资源，不是新写的替代实现。维护器对已经逐文件验证的 vendor 快照显式纳入 Git，避免根目录的 `bin/` 等忽略规则再次漏掉上游文件。
- `third_party/upstream-snapshots.json` 记录所标明提交的原始来源、逐树指纹和当时的本地差异。自动维护每次以实际当前 Q-PET 提交作为三方合并的本地一侧，并刷新差异记录；它不会把旧快照中的删除直接套用到当前源码。
- `vendor/llbot-core/.gitattributes`、`vendor/maibot/.gitattributes` 与嵌套的 `vendor/maibot/src/A_memorix/.gitattributes` 在末尾追加 Q-PET 的 `* -text`，保持固定 Git blob 的原始字节。新上游对 BAT、CMD、PowerShell 指定的 `eol=crlf` 会覆盖仓库根规则，使已记录为 LF 的 5 个脚本在 Linux 和 Windows 的全新检出中变成 CRLF；嵌套目录的旧文本归一化也不能改变原始内容。这些属性调整属于明确记录的 Q-PET 集成补丁，官方提交、原始树及来源摘要保持原身份。
- 维护器不仅检查暂存 blob，还把每个受管组件的精确路径用真实 `git checkout-index` 导出到临时目录，分别在 `core.autocrlf=false/true` 下核对原始字节、可执行模式与符号链接或 Windows 占位文本。检出阶段发生换行改写时即阻止候选并删除临时 worktree；不会放宽资源校验或改成仅核验 index。真实属性回归覆盖上述 5 个脚本路径及嵌套目录原有 LF/CRLF 内容。
- NTQQ 快照不包含 `native/production`；按固定官方发布包哈希恢复到 `.runtime/build` 的副本，在原生检查通过后构建。不会以空模块替代。
- OneBot11 构建通过上游 `scripts/use-ntqq.mjs` 指向本次本地 NTQQ 构建，不使用另一份宿主 SDK 单例。
- AstrBot 的 Dashboard 先构建并复制到其 Python 包目录，再打包 wheel；MaiBot Dashboard 用其上游包结构构建独立 wheel，与本地主程序一起安装。
- 构建目录和运行配置与 `vendor/` 分开。上游许可证、版权、NOTICE 和来源标识随源码保留。
- 默认不使用 LLBot Desktop 启动器，使用受管 Node 运行本地核心；旧 Release 模式为单独兼容路径，不支持依赖本地宿主补丁的完整协作模式。

新增桥接插件由 Q-PET 集成维护；其声明保留各自适用许可。后续修改上游业务代码时在本文件追加文件、原因及对应验证，不要把改动后的源码继续称为未修改上游。


## Credential-free distribution defaults

The maintenance audit removed a credential-like `defaultApiKey` from the MaiBot dashboard provider template. New configurations require the user's own locally saved key; existing personal configuration files are untouched. AstrBot's recorded KOOK webhook fixtures now use the explicit synthetic value `fixture-token-00`. No original credential was exercised or copied into a report.

Regression: `python -m unittest discover -s tools/upstream/tests -p test_no_bundled_credentials.py`. These changes are local source patches retained by the existing snapshot/diff replay mechanism. Earlier public history is preserved; this cleanup does not claim to revoke any historical upstream credential.

The MaiBot template redaction also has a value-free replay rule at `patches/maibot/redactions.json`. `tools/source_redactions.py` sanitizes the pinned base and incoming public template before the three-way merge, preserves unrelated source changes, and rejects an ambiguous selector. Source build planning and staging reject a reintroduced nonempty default before copying files. The rule stores only file hashes and a fixed provider/field selector, never the removed value; it does not read or edit user credentials. Installed controllers include this helper. Regression: `tools/suite/tests/test_source_redactions.py` exercises the actual source stager and Git three-way merge with synthetic data.

## AstrBot 原生 QQ 桥接的纯文本响应

- 文件：`vendor/astrbot/astrbot/core/pipeline/result_decorate/stage.py`、`respond/stage.py`。对 `qpet_native_plugins_only` 的非流式回复保留内容安全、插件装饰 hooks 与文本前缀，跳过会产生媒体、转发、提及、引用的内置装饰，并将纯文本链一次发送。普通 AstrBot 事件及全局用户配置不变；桥接的 2000 字上限、CQ 拒绝与单次回执约束继续生效。
- 原生流式回复单独关闭实时分段，沿用上游适配器汇总消息链后发送的路径；完整链通过纯文本、CQ 与 2000 字校验后才提交一次 HTTP 回执请求，避免后段被拒绝时前段已经发出。该补丁没有改变上游流式结果提前跳过装饰检查的行为，也没有新增逐片段内容检查或缓冲大小限制。
- 验证：`integrations/tests/astrbot_runtime_checks.py` 通过真实 `ResultDecorateStage` → `RespondStage` → 本机 HTTP bridge 验证默认长文本阈值、提及、引用、分段、前缀、长度边界、hooks 与内容安全，并比较全局配置未被改写；另验证两段流式 Plain 拼接为单次完整投递，累计超 2000 字、含非 Plain 或 CQ 的流在任何 HTTP 投递前被拒绝。
