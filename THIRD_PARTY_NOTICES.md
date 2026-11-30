# 第三方组件、许可与来源索引

核对日期：2026-11-30。代码基线：`6cf5e1e96dd5264c06d3a00acc3847ec82e80ff9`。

本文件汇总仓库中已经存在的第三方许可、署名和来源。它不是 Q-PET 的根许可证，不修改任何上游 LICENSE，也不为 Q-PET 自有代码、第三方角色、二进制或服务访问增加授权。各原文及其适用范围仍然有效。

目前尚有自有代码许可、AstrBot 桥、角色素材及原生依赖等未决项。完整事实与边界见 [许可证审计](docs/ops/license-audit.md)。本索引不是全部传递依赖的完整清单，不能作为许可验收已闭环的证明。

## 1. 六份固定上游源码

| 组件 | 固定版本与源码提交 | 原始许可与本地原文 | 原始来源 |
| --- | --- | --- | --- |
| LLBot core / plugin-sdk | release `9.0.8`；`42edd25a4cd06efcc2f51af020be81f038ea4ece` | 原声明 `GPL-2.0`（SPDX 旧标识，GPL-2.0-only）；[core LICENSE](vendor/llbot-core/LICENSE)、[SDK LICENSE](vendor/llbot-core/packages/plugin-sdk/LICENSE)、[GPLv2 副本](third_party/licenses/GPL-2.0.txt) | [固定提交](https://github.com/LuckyLilliaDev/LuckyLilliaBot/tree/42edd25a4cd06efcc2f51af020be81f038ea4ece)、[包声明](https://github.com/LuckyLilliaDev/LuckyLilliaBot/blob/42edd25a4cd06efcc2f51af020be81f038ea4ece/package.json)；该 package 版本原文为 `8.0.0` |
| NTQQ 协议插件源码 | `1.0.6`；`ac7b1d6f12028f99a850c202c60adeded76d9a5d` | 原声明 `GPL-2.0`；[LICENSE](vendor/llbot-ntqq/LICENSE) | [固定提交](https://github.com/LuckyLilliaDev/lucky-lillia-plugin-ntqq-protocol/tree/ac7b1d6f12028f99a850c202c60adeded76d9a5d)、[包声明](https://github.com/LuckyLilliaDev/lucky-lillia-plugin-ntqq-protocol/blob/ac7b1d6f12028f99a850c202c60adeded76d9a5d/package.json) |
| LLBot OneBot11 插件 | `1.0.4`；`e2b5d593071ab93a6e0a9494306f63b1ace5202d` | 原声明 `GPL-2.0`；[LICENSE](vendor/llbot-onebot11/LICENSE) | [固定提交](https://github.com/LuckyLilliaDev/lucky-lillia-plugin-onebot11/tree/e2b5d593071ab93a6e0a9494306f63b1ace5202d)、[包声明](https://github.com/LuckyLilliaDev/lucky-lillia-plugin-onebot11/blob/e2b5d593071ab93a6e0a9494306f63b1ace5202d/package.json) |
| AstrBot 主程序 | `4.29.4`；`61335414433db721b3f7ecc93f90deafe0a59d78` | `AGPL-3.0-or-later`；[LICENSE](vendor/astrbot/LICENSE)、[AGPLv3 副本](third_party/licenses/AGPL-3.0.txt)、[FIRST_NOTICE](vendor/astrbot/FIRST_NOTICE.md) | [固定提交](https://github.com/AstrBotDevs/AstrBot/tree/61335414433db721b3f7ecc93f90deafe0a59d78)、[包声明](https://github.com/AstrBotDevs/AstrBot/blob/61335414433db721b3f7ecc93f90deafe0a59d78/pyproject.toml) |
| MaiBot 主程序 | `1.4.9`；`8bcdd666dc6e490b41cadf0dd31532882bdea623` | 原声明 `GPL-3.0`；[LICENSE](vendor/maibot/LICENSE)、[GPLv3 副本](third_party/licenses/GPL-3.0.txt) | [固定提交](https://github.com/Mai-with-u/MaiBot/tree/8bcdd666dc6e490b41cadf0dd31532882bdea623)、[README 声明](https://github.com/Mai-with-u/MaiBot/blob/8bcdd666dc6e490b41cadf0dd31532882bdea623/README.md) |
| MaiBot OneBot 适配器 | `1.3.3`；`bc3e98d1bae330d8e6ef633ad4bf14b3d727b883` | 原文 `GPL-v3.0-or-later`；[本地 manifest](vendor/maibot-onebot/_manifest.json)、[声明副本](third_party/licenses/MaiBot-OneBot-manifest.json)、[GPLv3 文本](third_party/licenses/GPL-3.0.txt)；该快照无独立 LICENSE | [固定提交](https://github.com/Mai-with-u/MaiBot-SnowLuma-Adapter/tree/bc3e98d1bae330d8e6ef633ad4bf14b3d727b883)、[manifest](https://github.com/Mai-with-u/MaiBot-SnowLuma-Adapter/blob/bc3e98d1bae330d8e6ef633ad4bf14b3d727b883/_manifest.json) |

上述主许可证不能替代下列子目录许可，也不覆盖第三方角色或所有下载二进制。GPL-2.0 标识含义参见 [SPDX 官方记录](https://spdx.org/licenses/GPL-2.0.html)；本清单保留上游声明原文。

## 2. 子组件、素材和数据的独立声明

| 范围 | 已记录的声明 | 必须保留的原文 |
| --- | --- | --- |
| AstrBot Dashboard | MIT；CodedThemes | [LICENSE](vendor/astrbot/dashboard/LICENSE) |
| MaiBot Dashboard | AGPLv3 | [LICENSE](vendor/maibot/dashboard/LICENSE) |
| MaiBot A_memorix | 默认 AGPLv3；A_Dawn 于 2026-03-18 为 MaiBot 项目语境提供额外 GPLv3 权限 | [默认 LICENSE](vendor/maibot/src/A_memorix/LICENSE)、[特殊授权](vendor/maibot/src/A_memorix/LICENSE-MAIBOT-GPL.md)；不得将特殊范围泛化到任意 Q-PET 模块 |
| LLBot core 的 image-size | MIT；Aditya Yadav | [LICENSE](vendor/llbot-core/src/common/image-size/LICENSE) |
| NTQQ 的 image-size | MIT；Aditya Yadav | [LICENSE](vendor/llbot-ntqq/src/support/image-size/LICENSE) |
| NTQQ Dashboard 图标 | Apache-2.0；Bjorn Lammers、Meier Lukas、Thomas Camlong、Homarr Labs | [许可与署名](vendor/llbot-ntqq/assets/LICENSE-dashboard-icons.txt) |
| MaiBot llm_models | MIT；Mai.To.The.Gate | [LICENSE](vendor/maibot/src/llm_models/LICENSE) |
| MaiBot desktop_pet | MIT；SengokuCola | [LICENSE](vendor/maibot/src/desktop_pet/LICENSE) |
| MaiBot QQ 官方适配器 | MIT | [LICENSE](vendor/maibot/src/plugins/built_in/qq_official_adapter/LICENSE) |
| MaiBot微信适配器 | MIT | [LICENSE](vendor/maibot/src/plugins/built_in/weixin_clawbot_adapter/LICENSE) |
| MaiBot Telegram 适配器 | MIT | [LICENSE](vendor/maibot/src/plugins/built_in/telegram_adapter/LICENSE) |
| MaiBot 错别字词表 | Apache-2.0；原 NOTICE 记录 pycorrector、CSC 数据来源、固定修订及派生过程 | [LICENSE](vendor/maibot/src/plugins/built_in/chinese_typo/typo_words.LICENSE)、[NOTICE](vendor/maibot/src/plugins/built_in/chinese_typo/typo_words.NOTICE) |
| PixiJS 6.5.10 | MIT | [LICENSE](panel/www/vendor/pixi.js-LICENSE.txt) |
| pixi-live2d-display 0.4.0 | MIT | [LICENSE](panel/www/vendor/pixi-live2d-display-LICENSE.txt) |
| Real-ESRGAN | BSD-3-Clause；模型、权重来源及散列另见 CREDITS | [许可副本](sources/Real-ESRGAN-LICENSE.txt)、[历史源码许可](process/history/realesrgan/LICENSE)、[来源记录](CREDITS.md) |

## 3. 安装时取得的运行时和二进制

来源、固定下载地址和 SHA-256 见 [components.lock.json](deploy/components.lock.json) 与 [UPSTREAMS.md](third_party/UPSTREAMS.md)。安装和再分发时应保留实际官方包中的全部许可、版权和 NOTICE；本文件没有替未核验的文件授予权利。

| 范围 | 当前记录 | 边界 |
| --- | --- | --- |
| uv 0.13.10 | MIT OR Apache-2.0，见 [来源记录](third_party/UPSTREAMS.md) | 直接取得官方包；保留包内许可 |
| MinGit 2.56.1 | [官方许可副本](third_party/licenses/MinGit-2.56.1-LICENSE.txt) | Git 主体和整包内其他软件各有条款；不能只用一个 GPL 标签概括整包 |
| FFmpeg/ffprobe 9.1 essentials | [官方许可副本](third_party/licenses/FFmpeg-9.1-LICENSE.txt)，来源记录为该 GPLv3 构建 | 保留实际包的许可、README 和声明；别的 FFmpeg 构建可能使用不同配置与条件 |
| LLBot Desktop 可选发行包 | 锁文件记录 `NOASSERTION` | 默认 vendor 模式不使用；来源记录未确认整个启动器包许可，不能把 LLBot core GPL 赋给整包 |
| NTQQ 原生生产资源 | 固定官方包与散列；源码快照排除 `native/production` | 安装构建时从官方包恢复；哈希校验不证明全部原生源码公开或再分发条件已完整核实 |
| Node、Python、.NET、Electron 及构建工具 | 锁文件、安装来源及各发行包原声明 | 它们与传递依赖不因纳入 Q-PET 安装流程而改用 Q-PET 或某个 bot 的许可 |
| QQ 客户端、LLBot Auth Token 和账号服务 | 由各自提供者及用户取得 | 源码许可不授予账号、服务访问权或腾讯客户端再分发权 |

当前套件包括官方预编译依赖，不能把“本地构建 vendor 源码”表述为“全部运行内容均由本仓库源码重建”。

## 4. Q-PET 自有代码、桥接插件与角色

- Q-PET 基线根目录没有覆盖自有代码的 LICENSE。本索引不填补或替权利人选择这份许可。
- [MaiBot 桥 manifest](integrations/maibot-qpet-bridge/_manifest.json) 已声明 `GPL-3.0-or-later`，保留该声明。
- [AstrBot 桥 metadata](integrations/astrbot_plugin_qpet/metadata.yaml) 未提供独立许可声明；该插件的授权范围仍待明确。
- [CREDITS.md](CREDITS.md) 保存角色、参考实现、Live2D、模型、图像和语音的署名与来源，并明确记录基础角色的公开再分发及商用授权尚未核实。代码许可不替代角色素材授权。
- Live2D Cubism Core、样例、Windows 音色以及用户提供的资源按各自条款处理。公开可见、署名或生成衍生图不自动增加第三方权利。

## 5. 对应源码与修改记录

本仓库 vendor 目录含已固定的上游源码和 Q-PET 本地修改。来源基线见 [UPSTREAMS.md](third_party/UPSTREAMS.md)，逐树及差异记录见 [upstream-snapshots.json](third_party/upstream-snapshots.json)，修改目的与验证见 [PATCHES.md](third_party/PATCHES.md)。原始上游 SHA 不等于修改后构建物的完整源码身份。

分发具体构建物时，应按实际适用的 GPL/AGPL 条款提供对应修改版本、必要构建材料和许可信息，并核对面向适用远程用户的源码入口。本文件本身不证明该发行物、所有传递依赖和全部素材的条件已满足。
