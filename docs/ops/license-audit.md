# A5 许可证、来源与分发边界审计

## 2026-12-01 主线复核范围

本次安装说明维护核对 `main` 的 `de6b914578fd31c49605c0952c9271c7c89acbe1`：六份源码仍由现有版本锁与快照清单管理；LLBot、AstrBot、MaiBot 保持独立进程，通过已有协议协作。重新读取固定上游提交中的 LLBot `package.json`、AstrBot `pyproject.toml`、MaiBot README 和 OneBot 适配器 manifest，声明与下表一致。下方 2026-11-30 的详细审计继续作为历史依据，本段不表示已重新审计所有传递依赖或二进制。

根 LICENSE、桥接代码明确许可、角色素材和原生资源的分发授权缺口仍未关闭。允许继续现有独立程序的技术修复与说明同步；不因此把不同许可的源码改为一个统一作品，不更改任何 LICENSE，也不发布新的完整离线整包。安装测试通过和下载哈希校验均不能替代这些授权。

## 原审计范围

- 审计日期：2026-11-30（UTC）。
- 代码基线：Q-PET `6cf5e1e96dd5264c06d3a00acc3847ec82e80ff9`。
- 范围：仓库内实际 LICENSE/NOTICE、包元数据、六份 vendor 快照、Q-PET 桥接插件、来源与修改记录、构建时取得的原生依赖，以及角色素材的已记录授权状态。
- 方法：读取本地固定代码；通过 GitHub 连接器回读下表所列固定上游提交；查阅 GNU、SPDX 和 GitHub 官方说明。未修改任何 LICENSE，也未替任何权利人授予新许可。
- 限制：本次不是所有传递依赖及每个发行二进制的完整审计，未证明每个 native 文件的授权与对应源码均已闭环。

## 1. 结论与阶段门槛

当前架构有“独立程序聚合”的技术依据：LLBot、AstrBot、MaiBot 分别运行，Q-PET 通过 OneBot v11、HTTP/JSON 和 SSE 协议调用它们。没有证据表明仅将这些组件安装在一起就产生不可调和的 GPL/AGPL 冲突。GPLv3 与 AGPLv3 也不是天然不兼容；两者第 13 节允许相应组合。[G1][G2]

不过，独立进程不能自动解决每种授权问题。是否构成一个结合作品还取决于接口和交换信息的语义；进程内的桥接插件、直接修改的宿主代码，以及独立素材均应分别处理。[G1]

**已确认不能按当前授权直接实施的路线**：将 LLBot 的 GPL-2.0-only 代码复制或链接进 GPLv3/AGPLv3 的单一作品，再统一按 v3 分发。上游包声明是 `GPL-2.0`；SPDX 对这一旧标识的正式含义是 GPLv2 only。没有发现 `or-later` 或相应链接例外授权。GPLv2-only 与 GPLv3 的这种组合不兼容。[G3][G4]

**尚未闭环的事项**：Q-PET 自有代码的全项目许可、AstrBot 桥接插件的明确授权、角色素材再分发权限、原生依赖的完整源码/授权证据、完整第三方及传递依赖清单。这些事实不能被改写为“Q-PET 已采用 MIT/GPL”或“许可验收全部通过”。

因此：

1. 停止跨 GPLv2-only 与 v3 的单一作品合并路线；不自行修改 LICENSE。
2. 保留既有独立程序和协议边界，可继续周报、更新事务、配置保留及测试等技术修复。
3. 暂缓新的统一许可、离线重打包和未经核实素材的扩大再分发决策。
4. 已新增的 [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md) 只是既有声明的索引，不代表授权缺口已解决，不能据此勾选全部许可验收项。

## 2. 主体与固定版本矩阵

| 范围 | 固定版本 / 提交 | 实际声明及证据 | 当前要求与审计状态 |
| --- | --- | --- | --- |
| Q-PET 自有代码 | `6cf5e1e96dd5264c06d3a00acc3847ec82e80ff9` | 基线根目录没有 LICENSE/COPYING；`panel/QPet.Panel.csproj` 和 `desktop/package.json` 未声明许可 | 未确定覆盖自有代码的全项目许可。公开可见不等于通用再分发授权；应由有权授权者决定。[G5] |
| LLBot core 与 plugin-sdk | 锁定 release `9.0.8`；`42edd25a4cd06efcc2f51af020be81f038ea4ece` | [上游 package.json](https://github.com/LuckyLilliaDev/LuckyLilliaBot/blob/42edd25a4cd06efcc2f51af020be81f038ea4ece/package.json) 原文 `GPL-2.0`；[本地 LICENSE](../../vendor/llbot-core/LICENSE)、[SDK LICENSE](../../vendor/llbot-core/packages/plugin-sdk/LICENSE) | 记录原文，审计规范化为 GPL-2.0-only。保留版权、许可和修改说明；分发构建物时满足对应源码要求。该固定提交的 package 版本仍为 `8.0.0`，与 release 标签差异是上游原状。 |
| LLBot NTQQ 插件源码 | `1.0.6`；`ac7b1d6f12028f99a850c202c60adeded76d9a5d` | [上游 package.json](https://github.com/LuckyLilliaDev/lucky-lillia-plugin-ntqq-protocol/blob/ac7b1d6f12028f99a850c202c60adeded76d9a5d/package.json) 为 `GPL-2.0`；[本地 LICENSE](../../vendor/llbot-ntqq/LICENSE) | 规范化 GPL-2.0-only。源码、Auth Token、QQ 账号和原生资源边界分开记录；保留子目录许可。原生资源不在本仓库源码快照内。 |
| LLBot OneBot11 插件 | `1.0.4`；`e2b5d593071ab93a6e0a9494306f63b1ace5202d` | [上游 package.json](https://github.com/LuckyLilliaDev/lucky-lillia-plugin-onebot11/blob/e2b5d593071ab93a6e0a9494306f63b1ace5202d/package.json) 为 `GPL-2.0`；[本地 LICENSE](../../vendor/llbot-onebot11/LICENSE) | 规范化 GPL-2.0-only。作为 LLBot 插件运行，通过 OneBot v11 与 Q-PET 通信；不把其实现并入 v3 单一作品。 |
| AstrBot 主程序 | `4.29.4`；`61335414433db721b3f7ecc93f90deafe0a59d78` | [上游 pyproject.toml](https://github.com/AstrBotDevs/AstrBot/blob/61335414433db721b3f7ecc93f90deafe0a59d78/pyproject.toml) 明确 `AGPL-3.0-or-later`；[本地 LICENSE](../../vendor/astrbot/LICENSE) | 本地宿主代码有修改。保留许可和修改说明；对应源码须对应修改版，不能仅指向未修改上游。远程交互需核对 AGPL 第 13 节。[G6] |
| AstrBot Dashboard | 同一 AstrBot 提交 | [固定上游 LICENSE](https://github.com/AstrBotDevs/AstrBot/blob/61335414433db721b3f7ecc93f90deafe0a59d78/dashboard/LICENSE)、[本地 LICENSE](../../vendor/astrbot/dashboard/LICENSE)：MIT，署名 CodedThemes | 保留 MIT 文本及版权；不能将所有 AstrBot 子目录一概重标为 AGPL。 |
| MaiBot 主程序 | `1.4.9`；`8bcdd666dc6e490b41cadf0dd31532882bdea623` | [固定上游 README](https://github.com/Mai-with-u/MaiBot/blob/8bcdd666dc6e490b41cadf0dd31532882bdea623/README.md) 声明 `GPL-3.0`；[本地 LICENSE](../../vendor/maibot/LICENSE) 为 GPLv3 | 保留原声明；该声明没有提供 `or-later`。本地宿主代码有修改，保留对应修改源码、许可和说明。 |
| MaiBot Dashboard | 同一 MaiBot 提交 | [固定上游 LICENSE](https://github.com/Mai-with-u/MaiBot/blob/8bcdd666dc6e490b41cadf0dd31532882bdea623/dashboard/LICENSE)、[本地 LICENSE](../../vendor/maibot/dashboard/LICENSE)：AGPLv3 | 这是独立子目录许可，不能只用 MaiBot 根 GPLv3 概括。 |
| MaiBot A_memorix | 同一 MaiBot 提交 | [本地默认 LICENSE](../../vendor/maibot/src/A_memorix/LICENSE)：AGPLv3；[固定上游特殊授权](https://github.com/Mai-with-u/MaiBot/blob/8bcdd666dc6e490b41cadf0dd31532882bdea623/src/A_memorix/LICENSE-MAIBOT-GPL.md) | A_Dawn 于 2026-03-18 给 MaiBot 项目语境额外 GPLv3 权限。保留两份声明；不把特殊授权扩展为 Q-PET 任意模块的授权。独立抽取时重新确定适用条款，不能忽略默认 AGPL。 |
| MaiBot OneBot 适配器 | `1.3.3`；`bc3e98d1bae330d8e6ef633ad4bf14b3d727b883` | [固定上游 manifest](https://github.com/Mai-with-u/MaiBot-SnowLuma-Adapter/blob/bc3e98d1bae330d8e6ef633ad4bf14b3d727b883/_manifest.json) 原文 `GPL-v3.0-or-later`；[本地 manifest](../../vendor/maibot-onebot/_manifest.json) | 快照没有单独 LICENSE。原 manifest 与 [GPLv3 文本](../../third_party/licenses/GPL-3.0.txt) 已保存；清单可规范化为 GPL-3.0-or-later，但应保留原始声明拼写。 |
| Q-PET MaiBot 桥 | `integrations/maibot-qpet-bridge` | [manifest](../../integrations/maibot-qpet-bridge/_manifest.json)：`GPL-3.0-or-later` | 已有明确声明；运行时使用实际 MaiBot SDK 和宿主能力。 |
| Q-PET AstrBot 桥 | `integrations/astrbot_plugin_qpet` | [metadata](../../integrations/astrbot_plugin_qpet/metadata.yaml)、[main.py](../../integrations/astrbot_plugin_qpet/main.py) 中未发现独立许可声明 | 插件直接导入 AstrBot 的 Star、FunctionTool 等 API。需权利人明确许可范围，不能以 Q-PET 外层是独立进程替代插件本身的判断，也不能擅自补 AGPL/MIT。 |
| 角色、姿势、Live2D 资源 | 见 [CREDITS.md](../../CREDITS.md) 的具体来源 | CREDITS 明确记录角色公开再分发与商用授权尚未核实；Live2D Core 按其单独 SDK 条款取得 | 素材不自动适用代码许可；署名和生成衍生姿势不替代基础角色权利。需要授权证据或权利清楚的替代/用户自备方案。 |
| 可选 LLBot Desktop 发行包 | 锁文件中的官方 Windows 包 | [components.lock.json](../../deploy/components.lock.json) 和 [UPSTREAMS.md](../../third_party/UPSTREAMS.md) 记录 `NOASSERTION` | 默认源码模式不使用该启动器。不能把 LLBot core 的 GPL 标签赋给整个 Desktop 包；保持官方直接取得边界。 |
| NTQQ 原生生产资源 | 固定官方 `1.0.6` 包及 SHA-256 | 本地快照排除 `native/production`；构建脚本下载该官方包恢复资源 | 本次没有证明全部 native 文件可以由公开源码重建或已满足所有再分发条件。下载哈希验证的是文件身份，不是授权。 |

`GPL-2.0` 的规范化不修改任何上游声明。GPLv2 标准文本中供作者选用的 `or-later` 模板并不是作者已经作出的许可选择。[G3]

## 3. 其他子目录与运行时声明

以下文件已实际读取，现有文件应随其对应代码或素材保留：

| 范围 | 声明 | 原文位置 |
| --- | --- | --- |
| LLBot core 的 image-size | MIT | [LICENSE](../../vendor/llbot-core/src/common/image-size/LICENSE) |
| NTQQ 的 image-size | MIT | [LICENSE](../../vendor/llbot-ntqq/src/support/image-size/LICENSE) |
| NTQQ Dashboard 图标 | Apache-2.0 | [LICENSE-dashboard-icons.txt](../../vendor/llbot-ntqq/assets/LICENSE-dashboard-icons.txt) |
| MaiBot llm_models | MIT | [LICENSE](../../vendor/maibot/src/llm_models/LICENSE) |
| MaiBot desktop_pet | MIT | [LICENSE](../../vendor/maibot/src/desktop_pet/LICENSE) |
| MaiBot QQ 官方适配器 | MIT | [LICENSE](../../vendor/maibot/src/plugins/built_in/qq_official_adapter/LICENSE) |
| MaiBot微信适配器 | MIT | [LICENSE](../../vendor/maibot/src/plugins/built_in/weixin_clawbot_adapter/LICENSE) |
| MaiBot Telegram 适配器 | MIT | [LICENSE](../../vendor/maibot/src/plugins/built_in/telegram_adapter/LICENSE) |
| MaiBot 错别字词表 | Apache-2.0，另有数据来源 NOTICE | [LICENSE](../../vendor/maibot/src/plugins/built_in/chinese_typo/typo_words.LICENSE)、[NOTICE](../../vendor/maibot/src/plugins/built_in/chinese_typo/typo_words.NOTICE) |
| PixiJS 6.5.10 | MIT | [LICENSE](../../panel/www/vendor/pixi.js-LICENSE.txt) |
| pixi-live2d-display 0.4.0 | MIT | [LICENSE](../../panel/www/vendor/pixi-live2d-display-LICENSE.txt) |
| Real-ESRGAN | BSD-3-Clause | [许可副本](../../sources/Real-ESRGAN-LICENSE.txt)、[历史源码许可](../../process/history/realesrgan/LICENSE) |
| MinGit 2.56.1 | 保留官方整包许可；Git 主体为 GPLv2 | [许可副本](../../third_party/licenses/MinGit-2.56.1-LICENSE.txt) |
| FFmpeg/ffprobe 9.1 essentials | 当前发行构建许可记录为 GPLv3 | [许可副本](../../third_party/licenses/FFmpeg-9.1-LICENSE.txt) |
| uv 0.13.10 | 来源记录为 MIT OR Apache-2.0 | [UPSTREAMS.md](../../third_party/UPSTREAMS.md)；安装时保留官方包声明 |

Node、Python、.NET、Electron、构建工具及传递依赖仍各有独立声明。上表与第三方索引不是完整 SBOM，也没有替未逐项核验的包作授权结论。角色与 Live2D、音色、QQ 客户端的边界按 CREDITS 单独处理。

## 4. 构建与接口的实际证据

### 4.1 独立程序和进程内插件

[integrations/README.md](../../integrations/README.md) 记录真实调用链与端口。LLBot 为独立 Node 程序；AstrBot 与 MaiBot 使用各自 Python 环境；Q-PET 用 OneBot v11 事件和本机 HTTP 服务传递消息、会话身份与回执。Q-PET MaiBot 桥使用 `maibot_sdk`；AstrBot 桥在 AstrBot 宿主内部注册真实工具。这支持分层审计，不能把所有组件仅因为安装到一个目录就统一重授权。

### 4.2 原生二进制边界

[upstream-snapshots.json](../../third_party/upstream-snapshots.json) 对 NTQQ 明确列出 `excludedPaths: ["native/production"]`。仓库中没有这个目录。[QPetSourceBuild.psm1](../../tools/suite/QPetSourceBuild.psm1) 下载锁定 `.tgz`，解包并将 `package/native/production` 复制到构建副本，再构建 NTQQ 和 OneBot11，随后把该资源复制到安装产物。

可确认的描述是“本地构建受管源码，并取得固定的官方预编译原生依赖”。不能据此宣称“全部运行内容都能由本仓库公开源码重建”。源码许可证也不提供 LLBot Auth Token、QQ 账号或第三方服务访问权。

### 4.3 已有修改与记录

[PATCHES.md](../../third_party/PATCHES.md) 与快照记录保存了来源 SHA、本地差异、用途及测试。AstrBot 的受管 WebChat 延迟消息、MaiBot 的可信工具上下文、调度、参数 Schema、语音和文件网关等均是本地修改，不能称作未修改上游。

目前修改说明没有一致呈现修改日期；部分源文件只有 Q-PET 注释。后续应以实际提交记录补全清楚的修改及日期说明。GPLv2 对修改文件、GPLv3/AGPLv3 对修改作品的要求应按各自条款落实，不能只凭存在一个快照时间戳宣称全部满足。[G2][G7]

本次没有核验出面向全部适用远程用户的“该修改版本对应源码”显著入口。AGPL 第 13 节要求按实际远程交互情况判断；即便服务监听回环地址，QQ 用户经桥接与修改后的程序交互，也不能仅用 localhost 排除该条款。公开仓库可用于提供源码，但链接应对应实际修改版本、包含必要构建脚本，并让适用用户能找到。[G6]

## 5. 可以完成的最小修补与待决事项

### 无需新增授权即可完成的文档和流程工作

1. 保留并链接实际 LICENSE/NOTICE、固定 SHA、原声明及对应源码记录。
2. 在第三方索引中补充 MaiBot Dashboard、A_memorix 和其他子目录范围。
3. 将修改版源码入口、实际修改日期和构建来源纳入发布清单。
4. 更新器对 LICENSE、NOTICE、特殊授权及依赖边界的变化要求人工审查；不能用自动摘要推导或替代新的许可。
5. 保留独立程序协议架构，避免跨 GPLv2-only 与 v3 的直接代码合并。

### 需要权利人决定或补充证据

| 待决事项 | 可选的最小方案 | 不能自行做的事 |
| --- | --- | --- |
| Q-PET 自有代码与 AstrBot 桥的明确许可 | 有权授权者选定适用许可，明确仅覆盖其有权授权的代码；vendor、素材和运行时继续按各自条款 | 不自动创建覆盖全仓的 MIT/GPL/AGPL LICENSE；不把作者未授予的权限补写成事实 |
| 角色素材公开再分发 | 提供授权证据，或选择权利清楚的替代资源/用户自行提供素材 | 不把署名、公开仓库、AI 生成衍生图或仓库维护者确认当成第三方角色授权 |
| 新的离线整包与 native 重新分发 | 先核对原始包许可、对应源码、打包保留内容及来源可用性 | 不因 SHA-256 一致便判定可重托管；不宣称完全源码可重建 |

这些待决项不要求修改或删除现有发布物来完成本次只读审计；任何后续发布处理另按明确授权及可回滚方案执行。

## 6. 官方依据

- **[G1]** GNU GPL FAQ：[Mere Aggregation](https://www.gnu.org/licenses/gpl-faq.html#MereAggregation)。聚合与结合作品需同时看通信机制和语义。
- **[G2]** GNU：[GPLv3 正文](https://www.gnu.org/licenses/gpl-3.0.en.html)，第 5、6、13 节分别涉及修改、非源码分发与 AGPL 组合。
- **[G3]** SPDX：[GPL-2.0 旧标识](https://spdx.org/licenses/GPL-2.0.html)。正式含义为 GPLv2 only，标识已弃用。
- **[G4]** GNU GPL FAQ：[GPLv2/GPLv3 compatibility](https://www.gnu.org/licenses/gpl-faq.html#v2v3Compatibility)。不能把 v2-only 自动升级为 v3。
- **[G5]** GitHub Docs：[Licensing a repository](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository)。公开仓库与通用许可的区别。
- **[G6]** GNU：[AGPLv3 正文](https://www.gnu.org/licenses/agpl-3.0.html)，第 13 节及对应源码定义。
- **[G7]** GNU：[GPLv2 正文](https://www.gnu.org/licenses/old-licenses/gpl-2.0.html)，第 2、3 节。

固定上游链接见矩阵；本地文件以本次审计基线为准。本文报告已读取的声明、技术边界和待决事项，不授予任何新权利，也不把未决项表示为合规已完成。
