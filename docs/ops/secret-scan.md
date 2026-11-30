# 当前工作树秘密扫描与更新接口复核

## 结果

修复后的扫描没有留下未分类的生产凭据候选。初扫发现 MaiBot 的生产 provider 模板存在一个硬编码默认 API Key 候选；其可用性未经验证，现已清空该默认字段，并增加无原值的重放记录和构建拒绝检查。用户已保存的配置未改动。

**这个结论仅针对本次扫描的工作树。** 旧 Git 历史仍包含曾经提交的内容；本轮没有重写历史、验证凭据、调用相关服务、联系服务方或执行凭据轮换，不宣称旧值失效。

## 范围与实际扫描量

- 完成时间：`2026-11-30T16:25:37.314110+00:00`；扫描完成时 HEAD：`99ac0e28657bfbe5c7c06168319619e3f1679a99`。扫描对象包含当时尚未提交的源码。
- 通过 `git ls-files -z` 和 `git ls-files --others --exclude-standard -z` 枚举；实际读取 **6,694 个文件**：6,687 个 Git 已跟踪文件、7 个本轮新增未跟踪文件；未遗漏已列出的跟踪路径。
- 读取 **459,888,126 字节（438.58 MiB）**；其中 6,025 个文本文件、669 个二进制文件。
- 采用本地规则扫描：GitHub、AWS、Google、阿里云、腾讯云、Azure、模型 API、Slack、GitLab、npm、Hugging Face、Stripe、JWT、URL 内嵌认证信息、签名 URL、私钥标记，以及凭据字段的高熵字面量。格式规则也覆盖二进制中的可见文本；熵与字段分析用于文本。
- 不读取 Git 被忽略的用户配置、运行目录、环境变量值或认证会话；没有扫描 Git 历史、解包压缩素材、OCR 或远程验证。该范围不应被表述为所有位置的秘密清除证明。
- 复扫得到 **107 个规则命中、106 个文件行位置**；均已归类。多个规则可以命中同一位置，不能把命中数当作凭据数量。

## 已修复的生产模板候选

| 位置 | 初扫类别 | 明确测试 fixture | 处理及验证 |
| --- | --- | --- | --- |
| `vendor/maibot/dashboard/src/routes/config/providerTemplates.ts:57` | 模型 API Key 格式及高熵字段 | 否 | `mai_replier` 的 `defaultApiKey` 已改为空；不展示原值、不修改用户保存设置。 |

- `patches/maibot/redactions.json` 仅记录 provider、字段、文件定位、操作、基线提交和修改前后文件哈希，不含原值或带删除行的 unified diff。
- `tools/source_redactions.py` 只接受固定模板定位。`tools/upstream/manage.py` 在真实三方合并前重放上游 base/incoming 的脱敏操作，保留本地集成；定位变化或不明确时停止。
- `tools/suite/source_build.py` 的计划和暂存入口要求该默认字段已脱敏，并把规则与模块纳入构建输入哈希，避免复用脱敏前的构建缓存。
- 安装控制脚本的固定复制清单已包含 `tools/source_redactions.py`。实际调用 `Copy-QPetSuiteController` 到临时目录后，模块字节一致，安装副本的 `manage.py --help` 和 `source_build.py --help` 均成功，确认安装后不会因缺少新模块而无法运行。
- 最初两个测试分别证明原工作树仍有非空默认字段、真实 source stager 仍会复制该字段，均先失败；修复后六项脱敏测试、28 项上游维护测试、六项源码构建测试通过。

```text
python -m unittest discover -s tools/suite/tests -p test_source_redactions.py -v   # 6 passed
python -m unittest discover -s tools/upstream/tests -p test_manage.py            # 28 passed
python -m unittest discover -s tools/suite/tests -p test_source_build.py         # 6 passed
python tools/source_redactions.py --check .                                    # passed
```

## 剩余命中归类

| 规则 | 命中数 |
| --- | ---: |
| URL 用户信息段 | 9 |
| GitHub token 格式 | 1 |
| 高熵凭据字段赋值 | 82 |
| 模型 API Key 格式 | 9 |
| 私钥标记 | 6 |

没有发现云访问密钥、JWT、签名 URL 或可解析私钥材料的未解决命中。六个私钥标记命中均为上游脱敏测试中的合成输入，没有完整的私钥材料。GitHub 格式命中位于工作流测试夹具。

| 文件 | 行 | 类别 | 明确 fixture | 归类理由 |
| --- | --- | --- | --- | --- |
| `panel/tests/CoreChecks/CooperationMemoryChecks.cs` | 62, 66 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `panel/tests/CoreChecks/MediaChecks.cs` | 110 | URL 用户信息段 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `panel/tests/CoreChecks/MediaChecks.cs` | 23 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `panel/tests/CoreChecks/SuiteChecks.cs` | 24, 25, 26, 30, 136, 137, 138 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `panel/tests/CoreChecks/SuiteChecks.cs` | 56 | 模型 API Key 格式 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `panel/tests/suite_api.py` | 29 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `tools/suite/tests/smoke_astrbot_runtime.py` | 290 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `tools/suite/tests/test_configure.py` | 397 | URL 用户信息段 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `tools/suite/tests/test_configure.py` | 226, 738 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `tools/suite/tests/test_configure.py` | 78, 146, 151, 708, 736 | 模型 API Key 格式 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `tools/tests/suite-relocation.tests.ps1` | 42 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `tools/upstream/tests/test_local_update.py` | 100, 154, 235 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `tools/upstream/tests/test_local_update_preservation.py` | 90, 125, 221 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `tools/upstream/tests/test_weekly_report.py` | 109 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `tools/upstream/tests/test_workflow.py` | 139 | GitHub token 格式 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `tools/upstream/tests/test_workflow.py` | 77 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/astrbot/.github/workflows/sync-wiki.yml` | 53 | URL 用户信息段 | 否 | 环境变量引用；没有嵌入凭据值 |
| `vendor/astrbot/dashboard/src/i18n/locales/en-US/core/header.json` | 112, 114 | 高熵凭据字段赋值 | 否 | 界面翻译文案；字段名碰撞 |
| `vendor/astrbot/dashboard/src/i18n/locales/en-US/features/auth.json` | 28 | 高熵凭据字段赋值 | 否 | 界面翻译文案；字段名碰撞 |
| `vendor/astrbot/dashboard/src/i18n/locales/ru-RU/core/header.json` | 114 | 高熵凭据字段赋值 | 否 | 界面翻译文案；字段名碰撞 |
| `vendor/astrbot/dashboard/src/i18n/locales/ru-RU/features/auth.json` | 28 | 高熵凭据字段赋值 | 否 | 界面翻译文案；字段名碰撞 |
| `vendor/astrbot/dashboard/src/i18n/locales/ru-RU/features/provider.json` | 124 | 高熵凭据字段赋值 | 否 | 界面翻译文案；字段名碰撞 |
| `vendor/astrbot/dashboard/tests/httpAuth.test.mjs` | 95, 120, 161 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/astrbot/docs/en/use/mcp.md` | 74 | 高熵凭据字段赋值 | 否 | 文档配置占位符 |
| `vendor/astrbot/docs/zh/use/mcp.md` | 74 | 高熵凭据字段赋值 | 否 | 文档配置占位符 |
| `vendor/astrbot/tests/test_cli_init.py` | 46 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/astrbot/tests/test_computer_config.py` | 216, 312, 431 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/astrbot/tests/test_computer_config.py` | 216, 220 | 模型 API Key 格式 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/astrbot/tests/test_dashboard.py` | 1232, 1233, 1330, 1347, 1372, 1486 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/astrbot/tests/test_fastapi_v1_dashboard.py` | 4907, 4909, 4911, 4952 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/astrbot/tests/test_fastapi_v1_dashboard.py` | 4964 | 私钥标记 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/astrbot/tests/unit/test_config.py` | 412, 601 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/astrbot/tests/unit/test_diagnostic_redaction.py` | 111, 113 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/astrbot/tests/unit/test_diagnostic_redaction.py` | 46 | 模型 API Key 格式 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/astrbot/tests/unit/test_diagnostic_redaction.py` | 47, 152, 163, 254, 278 | 私钥标记 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/astrbot/tests/unit/test_web_search_tools.py` | 1663 | URL 用户信息段 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/astrbot/tests/unit/test_web_search_tools.py` | 169, 310, 373 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/llbot-core/test/unit/plugin/marketCatalog.test.ts` | 189, 281 | URL 用户信息段 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/llbot-core/test/unit/plugin/proxy.test.ts` | 111, 241 | URL 用户信息段 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/llbot-core/test/unit/plugin/proxy.test.ts` | 107 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/llbot-core/test/webqq-api-test/config/test.config.example.json` | 3 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/llbot-onebot11/test/unit/transports.integration.test.ts` | 98, 136, 162, 177, 204 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/maibot/dashboard/src/i18n/locales/en.json` | 1065, 1352 | 高熵凭据字段赋值 | 否 | 界面翻译文案；字段名碰撞 |
| `vendor/maibot/dashboard/src/i18n/locales/ja.json` | 1352 | 高熵凭据字段赋值 | 否 | 界面翻译文案；字段名碰撞 |
| `vendor/maibot/dashboard/src/i18n/locales/ko.json` | 1303 | 高熵凭据字段赋值 | 否 | 界面翻译文案；字段名碰撞 |
| `vendor/maibot/locales/en-US/startup.json` | 46 | 高熵凭据字段赋值 | 否 | 界面翻译文案；字段名碰撞 |
| `vendor/maibot/locales/ja-JP/startup.json` | 46 | 高熵凭据字段赋值 | 否 | 界面翻译文案；字段名碰撞 |
| `vendor/maibot/locales/ko/startup.json` | 46 | 高熵凭据字段赋值 | 否 | 界面翻译文案；字段名碰撞 |
| `vendor/maibot/locales/zh-CN/startup.json` | 46 | 高熵凭据字段赋值 | 否 | 界面翻译文案；字段名碰撞 |
| `vendor/maibot/pet-clients/desktop/scripts/smoke.cjs` | 19, 20 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/maibot/pytests/test_startup_file_recovery.py` | 117 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/maibot/pytests/webui/test_ai_help_diagnostics.py` | 20 | URL 用户信息段 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/maibot/pytests/webui/test_model_routes.py` | 178, 216, 262, 290 | 高熵凭据字段赋值 | 是 | 测试夹具：合成密钥、模拟鉴权、保留/脱敏断言 |
| `vendor/maibot/src/llm_models/model_client/openai_client.py` | 160 | 高熵凭据字段赋值 | 否 | 明确声明的 SDK 无鉴权占位值 |
| `vendor/maibot/src/plugin_runtime/host/capability_service.py` | 32 | 高熵凭据字段赋值 | 否 | Python 类型标注字符串 |
| `vendor/maibot/src/web_search/README.md` | 31, 44, 52 | 高熵凭据字段赋值 | 否 | 文档配置占位符 |

## 预览／应用接口与 H/D 分离复核

- `panel/Program.cs` 的预览接口只接收一个 `channel` 字段；应用接口要求三个固定字段、严格布尔值，以及规定长度的小写十六进制 ID/摘要。额外字段、自定义源码、可执行文件或命令都不能由请求传入。
- 新接口沿用 loopback、Host、Origin、`X-Q-Pet`、JSON 内容类型和 16 KiB 请求上限。没有新增可绕过这些检查的路由。
- `CompanionSuite` 将请求原样交给 `LocalUpstreamUpdate`；后者重新核对本地预览、期限和高级确认。Python 在应用前及构建完成后仍核对来源、文件、当前代际与 CI。前端检查不是唯一执行条件。
- `suite.mjs` 的预览内容通过 `textContent` 展示；高级模式要求复选框和再次确认，切换模式或候选后重置确认。修改浏览器请求不能替代后台的预览和来源核验。
- 生产构造显式传入 `AppPaths.Data` 与 `AppPaths.Home`：H 用于 `suite-location.json`、套件定位和更新目录绑定；D 继续用于 AgentTurn 的个人数据。后台外置 D 的备份和真实路径检查未被这一入口改动绕过。
- 对这三个新接入文件未发现真实绕过 blocker。完整 CoreChecks 的 644 断言结果由整体验证记录提供；Windows 原生 GUI 退出与整包升级仍以实际 Windows 验证结果为准。

## 最终冻结树复扫追加记录

本节追加最终复扫结果，保留上文初扫发现、处理过程和红→绿证据。使用同一份本地扫描器和相同规则，重新枚举所有 Git 已跟踪文件及未被忽略的新增文件；没有验证外部凭据。

| 项目 | 复扫结果 |
| --- | --- |
| 扫描完成时间 | `2026-11-30T17:00:39.635174+00:00` |
| 扫描时 HEAD | `388c2e404cc41a8ead1243efaa3b763b808a505a`；同时覆盖尚未提交的最终源码 |
| 实际文件数 | **6,699**：6,690 个已跟踪文件、9 个新增未跟踪文件 |
| 内容分类 | 6,030 个文本文件、669 个二进制文件 |
| 实际读取量 | **460,006,208 字节（438.70 MiB）** |
| 枚举完整性 | 没有缺失的已列举跟踪路径；没有读取符号链接目标 |
| 规则命中 | **108 个命中、107 个文件行位置**；高熵凭据字段 83、URL 用户信息段 9、模型 API Key 格式 9、GitHub token 格式 1、私钥标记 6 |

**没有发现新增生产凭据候选。** 比前次复扫增加的一个命中来自明确的 CC Switch 测试夹具；另外四个文件行位置变化属于上文已经归类的配置与周报测试。新增及更新定位如下，均不记录候选原值：

| 文件 | 当前行 | 类别 | 明确 fixture | 复核结论 |
| --- | --- | --- | --- | --- |
| `panel/tests/CoreChecks/SettingsPreservationChecks.cs` | 262 | 高熵凭据字段赋值 | 是 | 新增命中。`CheckSwitchAsync` 在临时 SQLite 数据库中构造合成 provider 设置，验证 CC Switch 选择、导入、未知字段保留与公开输出隔离；不是生产默认凭据。 |
| `tools/suite/tests/test_configure.py` | 725 | 模型 API Key 格式 | 是 | 既有第 708 行命中的新定位；验证不允许的输入字段被拒绝。 |
| `tools/suite/tests/test_configure.py` | 753 | 模型 API Key 格式 | 是 | 既有第 736 行命中的新定位；验证 CLI 输出不会包含合成敏感值。 |
| `tools/suite/tests/test_configure.py` | 755 | 高熵凭据字段赋值 | 是 | 既有第 738 行命中的新定位；验证错误输入不会被标准输出或错误输出回显。 |
| `tools/upstream/tests/test_weekly_report.py` | 110 | 高熵凭据字段赋值 | 是 | 既有第 109 行命中的新定位；通过临时环境变量夹具验证纯规则报告不依赖模型 Key。 |

其余命中的位置与归类没有变化。上文列明的范围限制继续适用：本次复扫不是 Git 历史或所有运行数据的扫描，没有重写历史、联系服务方或轮换凭据，也不据此宣称原候选已失效。统计对应追加本节前的扫描输入；本节只新增统计、路径、行号和分类说明。


## 第 6 轮真实运行修复后的复核

2026-12-01 01:35（Asia/Singapore），基于 `efd2339ffd5abaf96ff05d8ab68bc69a09c85637` 加已审核的待提交修复，重新读取 **6,700 个文件 / 460,039,301 bytes**（6,699 已跟踪、1 新回归文件；6,031 文本、669 二进制）。枚举文件无缺失。108 条规则命中的路径、类别、字段、长度与熵值集合与上次已分类结果一致，仅行号或暂存状态可变，没有新增生产凭据候选。新增内容为周报历史校验、Windows 构建/搬迁、MaiBot 夹具端口分配及使用说明。旧 Git 历史未改写；不宣称扫描能排除所有可能的秘密，也未验证或轮换已移除的旧默认值。

2026-12-01 02:15（Asia/Singapore），基于 `ef2f40c2019b8a1703d8ae8e21b9f042a6ef30b2` 加最后收取的 CC Switch 管道、周报身份、native 边界、Windows 锁 fixture 和受限备份清理修复，再次全量读取 **6,701 个文件 / 460,081,875 bytes**（6,700 已跟踪、1 新回归文件；6,032 文本、669 二进制）。枚举路径无缺失；规则命中仍为 **108 条**，不含原文的身份集合与已分类基线一致，没有新增生产凭据候选。本次统计对应追加本段前的输入；未扩展为历史扫描或外部凭据验证。
