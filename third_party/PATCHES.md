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

## 构建与分发

- `vendor/maibot/src/A_memorix/.gitattributes` 为自动识别的文本指定 `eol=lf`。该子目录的上游属性覆盖根目录规则，Windows 的 `core.autocrlf=true` 原本会改写 155 个检出文件，导致同一源码的校验不一致。保留逐字节校验，并用真实 Git 检出回归测试确认 LF 与发布 ZIP 一致。
- NTQQ 快照不包含 `native/production`；按固定官方发布包哈希恢复到 `.runtime/build` 的副本，在原生检查通过后构建。不会以空模块替代。
- OneBot11 构建通过上游 `scripts/use-ntqq.mjs` 指向本次本地 NTQQ 构建，不使用另一份宿主 SDK 单例。
- AstrBot 的 Dashboard 先构建并复制到其 Python 包目录，再打包 wheel；MaiBot Dashboard 用其上游包结构构建独立 wheel，与本地主程序一起安装。
- 构建目录和运行配置与 `vendor/` 分开。上游许可证、版权、NOTICE 和来源标识随源码保留。
- 默认不使用 LLBot Desktop 启动器，使用受管 Node 运行本地核心；旧 Release 模式为单独兼容路径，不支持依赖本地宿主补丁的完整协作模式。

新增桥接插件由 Q-PET 集成维护；其声明保留各自适用许可。后续修改上游业务代码时在本文件追加文件、原因及对应验证，不要把改动后的源码继续称为未修改上游。
