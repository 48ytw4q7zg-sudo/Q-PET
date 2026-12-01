# 上游组件、版本与许可

Q-PET 统一部署套件由 Q-PET 的安装、配置、启动和诊断代码，以及独立运行的上游组件组成。感谢 LuckyLilliaDev、AstrBotDevs、Mai-with-u 及各项目的贡献者。

用户从 Q-PET 的一个安装入口开始；本分支把锁定提交的源码快照保存在 `vendor/llbot-core`、`vendor/llbot-ntqq`、`vendor/llbot-onebot11`、`vendor/astrbot`、`vendor/maibot` 与 `vendor/maibot-onebot`。NTQQ 快照排除了 `native/production`，该原生包仍按锁定发布资源在安装时下载校验并补入构建副本。仓库同时保存集成代码、协作桥、固定来源和许可证文本。QQ 账号、LLBot 授权、模型服务凭据及运行数据由用户在本机配置。

## 锁定清单

机器可读清单为 [deploy/components.lock.json](../deploy/components.lock.json)，核对日期为 **2026-11-30**。直接组件使用固定下载 URL 和 SHA-256；源码定位到完整提交 SHA。

| 组件 | 固定版本 | 原始项目与作用 | 上游许可声明 |
| --- | --- | --- | --- |
| LLBot 核心 | v9.0.8 | [LuckyLilliaDev/LuckyLilliaBot](https://github.com/LuckyLilliaDev/LuckyLilliaBot)，QQ 协议宿主与插件管理 | 源码及 package.json 声明 GPL-2.0 |
| LLBot Desktop | 随 LLBot v9.0.8 Windows x64 Desktop 包提供 | [LuckyLilliaDev/LuckyLillia.Desktop](https://github.com/LuckyLilliaDev/LuckyLillia.Desktop)，官方桌面启动器 | 核对时未发现独立 LICENSE；整份桌面发行包标记为 NOASSERTION |
| NTQQ 协议插件 | 1.0.6 | [LuckyLilliaDev/lucky-lillia-plugin-ntqq-protocol](https://github.com/LuckyLilliaDev/lucky-lillia-plugin-ntqq-protocol)，账号登录和 QQ 客户端桥接 | GPL-2.0 |
| OneBot 11 插件 | 1.0.4 | [LuckyLilliaDev/lucky-lillia-plugin-onebot11](https://github.com/LuckyLilliaDev/lucky-lillia-plugin-onebot11)，正向及反向 WebSocket | GPL-2.0 |
| AstrBot | 4.29.4 | [AstrBotDevs/AstrBot](https://github.com/AstrBotDevs/AstrBot)，工具助手、插件和会话处理 | pyproject.toml 声明 AGPL-3.0-or-later |
| MaiBot | 1.4.9 | [Mai-with-u/MaiBot](https://github.com/Mai-with-u/MaiBot)，人设、自然接话和记忆 | README 声明 GPL-3.0，附 GPL v3 文本 |
| MaiBot OneBot 适配器 | 1.3.3 | [Mai-with-u/MaiBot-SnowLuma-Adapter](https://github.com/Mai-with-u/MaiBot-SnowLuma-Adapter)，MaiBot 内的 OneBot v11 连接器 | _manifest.json 声明 GPL-v3.0-or-later |
| uv | 0.13.10 | [astral-sh/uv](https://github.com/astral-sh/uv)，独立 Python 环境和包安装 | MIT OR Apache-2.0 |
| MinGit | 2.56.1 | [git-for-windows/git](https://github.com/git-for-windows/git/releases/tag/v2.56.1.windows.1)，插件安装、更新和源码构建使用的私有 Git | Git 为 GPL-2.0-only；保留完整发行包内的依赖许可 |
| FFmpeg / ffprobe | 9.1 essentials | [GyanD/codexffmpeg](https://github.com/GyanD/codexffmpeg/releases/tag/9.1)，为上游提供音视频转换和时长检测 | 此构建采用 GPL v3；保留发行包 LICENSE、README 和文档 |

许可证字段保留上游声明；对未给出统一授权声明的桌面发行包使用 NOASSERTION。LLBot 核心的 GPL 声明不能直接解释为 Desktop 启动器、QQ 客户端及所有原生二进制都采用同一许可证。

### 源码定位

- LLBot：[42edd25a4cd06efcc2f51af020be81f038ea4ece](https://github.com/LuckyLilliaDev/LuckyLilliaBot/tree/42edd25a4cd06efcc2f51af020be81f038ea4ece)
- NTQQ：[ac7b1d6f12028f99a850c202c60adeded76d9a5d](https://github.com/LuckyLilliaDev/lucky-lillia-plugin-ntqq-protocol/tree/ac7b1d6f12028f99a850c202c60adeded76d9a5d)
- OneBot 11：[e2b5d593071ab93a6e0a9494306f63b1ace5202d](https://github.com/LuckyLilliaDev/lucky-lillia-plugin-onebot11/tree/e2b5d593071ab93a6e0a9494306f63b1ace5202d)
- AstrBot：[61335414433db721b3f7ecc93f90deafe0a59d78](https://github.com/AstrBotDevs/AstrBot/tree/61335414433db721b3f7ecc93f90deafe0a59d78)
- MaiBot：[8bcdd666dc6e490b41cadf0dd31532882bdea623](https://github.com/Mai-with-u/MaiBot/tree/8bcdd666dc6e490b41cadf0dd31532882bdea623)
- MaiBot OneBot 适配器：[bc3e98d1bae330d8e6ef633ad4bf14b3d727b883](https://github.com/Mai-with-u/MaiBot-SnowLuma-Adapter/tree/bc3e98d1bae330d8e6ef633ad4bf14b3d727b883)

本地源码以以上固定提交为基础。集成实现位于 `panel/Integration`、`integrations`、`contracts`、`personas` 与安装/测试脚本；MaiBot 工具上下文的宿主注入补丁在 `vendor/maibot/src/plugin_runtime/component_query.py`，用于覆盖模型伪造的身份字段。源码构建中的其他最小补丁及用途记录在 [PATCHES.md](PATCHES.md)。修改后来源 SHA 仍指向原始上游，实际运行来源另记录本地源码指纹和 `buildId`。清单还保存 AstrBot、MaiBot 的同版本 PyPI 源码发行包 URL 和 SHA-256，便于核对已安装包的对应源码。版本号以发行标签或 PyPI 元数据为依据；某些上游 package.json 的版本号可能滞后于发行标签。

## 本仓库保留的许可材料

- [GPL v2 原文](licenses/GPL-2.0.txt)：与锁定的 LLBot 核心、NTQQ、OneBot 11 LICENSE 内容相同。
- [AGPL v3 原文](licenses/AGPL-3.0.txt)：来自锁定的 AstrBot LICENSE。
- [GPL v3 原文](licenses/GPL-3.0.txt)：来自锁定的 MaiBot LICENSE。
- [MaiBot OneBot 适配器的原始声明](licenses/MaiBot-OneBot-manifest.json)：保留作者、版本、许可、依赖和兼容范围。该快照没有单独的 LICENSE 文件，因此同时附上 GPL v3 标准文本并明确声明来源。
- [MinGit 2.56.1 原包 LICENSE.txt](licenses/MinGit-2.56.1-LICENSE.txt)：来自固定 Windows x64 ZIP，包含 Git 的原始许可说明；仓库文本副本仅将 CRLF 换行规范为 LF，实际安装包原样保留。
- [FFmpeg 9.1 原包 LICENSE](licenses/FFmpeg-9.1-LICENSE.txt)：来自固定 Gyan essentials ZIP，按原字节保留 GPL v3 文本。

安装器应保持所下载包中的 LICENSE、NOTICE、作者和版权声明完整。上游各自的许可证继续适用；本次集成不为原有 Q-PET、上游源码、角色素材或 QQ 客户端重新指定统一许可证。

## 分发方式和授权边界

### LLBot Desktop 与原生账号接入

默认 Vendor 模式直接构建 LLBot 核心，不使用 LLBot Desktop。NTQQ 官方原生资源以及可选 Release 模式的 LLBot Desktop 包由安装器直接从固定上游地址取得，原包与校验信息在本机留存。它们不作为 Q-PET 源文件或重新署名的二进制上传到本仓库。

NTQQ 1.0.6 的官方 QQ 客户端桥接和纯协议登录都需要有效的 **LLBot Auth Token**。这是上游服务的账号授权流程，复制公开源码不会自动获得授权。QQ 登录和扫码仍由用户在自己的机器上完成。

依据：

- [NTQQ 登录页面](https://github.com/LuckyLilliaDev/lucky-lillia-plugin-ntqq-protocol/blob/ac7b1d6f12028f99a850c202c60adeded76d9a5d/src/client/NTProtocolPage.tsx)
- [官方 QQ 客户端桥接实现](https://github.com/LuckyLilliaDev/lucky-lillia-plugin-ntqq-protocol/blob/ac7b1d6f12028f99a850c202c60adeded76d9a5d/src/qqProtocol/nativeQQ.ts)
- [Desktop 仓库文件列表](https://github.com/LuckyLilliaDev/LuckyLillia.Desktop)

LLBot Auth Token、LLBot WebUI 密码、OneBot Token 和模型 API Key 各有独立用途，不能互相代替。

### AstrBot 与 MaiBot

默认 Vendor 安装器构建本地前后端，安装生成的 AstrBot、MaiBot、MaiBot Dashboard wheel；可选 Release 模式安装对应官方发行包。各组件使用独立 Python 环境，配置和插件放在稳定的实例目录。它们通过本机协议与 Q-PET、LLBot 协作。后续修改、重新打包或对外提供上游程序时，应继续保留相应源码和许可信息，并按各上游实际许可证处理。

MaiBot 的用户协议和隐私说明由其首次启动流程提供，Q-PET 不替用户伪造已阅读或已接受状态。

### QQ、Live2D 与模型服务

- QQ 客户端来自腾讯官方渠道，由用户登录；本仓库不包含 QQ 登录凭据，也不把 QQ 客户端标记为开源组件。
- Live2D Cubism Core 与角色素材继续遵守原有 [CREDITS.md](../CREDITS.md) 的来源和使用范围。本次套件集成不会扩大素材授权。
- 模型服务账号、OAuth 凭据和 API Key 属于用户的本机配置；安装器不会将它们写入版本库。

### 私有 Git 与媒体工具

MinGit 与 FFmpeg 在 **2026-11-30** 核对并锁定。安装器从明确版本的上游 GitHub Release 下载 ZIP，先校验 SHA-256，再将完整目录部署到 `runtime/git/2.56.1` 和 `runtime/ffmpeg/9.1`。MinGit 的辅助程序、动态库与各依赖许可，以及 FFmpeg 的 `LICENSE`、`README.txt` 和文档均保留。它们不写入系统 PATH；套件受管子进程优先使用这些本地工具。仓库只记录下载信息、安装代码和许可材料，不把运行时二进制提交到 Git。

| 包 | SHA-256 | 核对来源 |
| --- | --- | --- |
| `MinGit-2.56.1-64-bit.zip` | `4a92850b6e917da4fd010669b614b55dccf5b0ec333a534cc4be4700dfefdafd` | [Git for Windows 2.56.1 发布页](https://github.com/git-for-windows/git/releases/tag/v2.56.1.windows.1)及该资产的 GitHub SHA-256 |
| `ffmpeg-9.1-essentials_build.zip` | `b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd` | [Gyan 固定版本校验文件](https://www.gyan.dev/ffmpeg/builds/packages/ffmpeg-9.1-essentials_build.zip.sha256)及该资产的 GitHub SHA-256 |

FFmpeg 官方只提供源码；[其下载页](https://ffmpeg.org/download.html)列出 Gyan Doshi 的 Windows 构建。这里采用该构建者的固定发行包，没有将第三方 Windows 构建误称为 FFmpeg 官方二进制。对应 FFmpeg 源码为 [74e4393595cf2b5857f0da925c4e0dd74ea306e5](https://github.com/FFmpeg/FFmpeg/tree/74e4393595cf2b5857f0da925c4e0dd74ea306e5)，构建内容及外部库见原包 README 和[构建者说明](https://www.gyan.dev/ffmpeg/builds/)。Git 源码为 [7bda9d349370004e1aec464249d784d18e58c001](https://github.com/git-for-windows/git/tree/7bda9d349370004e1aec464249d784d18e58c001)。

私有 Git 让从 ZIP 安装且未单独安装 Git 的电脑也能使用上游的 Git 插件安装路径；FFmpeg/ffprobe 供 AstrBot 等组件的媒体转换与检测调用。实际安装哪些插件、使用哪些模型及 QQ 账号，仍由用户选择。运行时中第三方依赖的各自声明继续适用。

## 一次安装与可复现范围

本清单锁定六个直接上游组件及 uv、MinGit、FFmpeg、Node.js 24.22.3、.NET SDK 10.0.404 的原始下载内容。Node 使用官方 SHA-256，.NET 使用官方 SHA-512；安装时直接使用锁定 URL 和摘要，不再读取最新版本索引。Node、.NET、uv 的完整受管文件收据用于复用校验，额外个人文件和其他版本目录均保留。CPython 固定为 3.12.16/3.13.18；由已校验的 uv 0.13.10 内置下载表验证新下载，锁文件记录对应的 20261124 构建、URL 和 SHA-256。已有同版本 Python 缓存仍只检查受管路径与实际版本，不能视为完整字节证明。

Python/npm 传递依赖、操作系统组件、上游授权服务和 QQ 登录状态不由这个文件完整锁定。因此这里描述的是统一安装、固定直接组件和可审计来源，不能据此宣称所有平台都能完全离线安装或逐字节重现全部依赖。

更新组件时应同时修改版本、固定源码提交、发行包 URL/哈希、许可声明和兼容性检查；不要只把 URL 改为 latest。

## 致谢

感谢：

- **LuckyLilliaDev / LuckyLilliaBot、LuckyLillia.Desktop、NTQQ 与 OneBot 11 插件贡献者**：提供 QQ 宿主、登录桥接、管理界面及消息协议接口。
- **AstrBotDevs / AstrBot 贡献者**：提供跨平台助手框架、插件生态、模型接入与 WebUI。
- **Mai-with-u / MaiBot 与 OneBot 适配器贡献者**：提供自然聊天、人设、记忆和平台适配能力。
- **Astral / uv 贡献者**：提供 Python 运行环境与包管理工具。
- **Git / Git for Windows 贡献者**：提供 MinGit 和插件源码获取能力。
- **FFmpeg 贡献者与 Gyan Doshi**：提供媒体工具源码及可审计的 Windows 构建。
- **Node.js、.NET、Electron、OneBot 规范及既有 Q-PET 素材、渲染依赖的贡献者**：提供应用赖以运行的基础能力。

各项目名称与标识归其原作者所有。本次集成由 Q-PET 仓库维护者独立维护；反馈问题时，请区分集成脚本的问题与上游程序的问题，并保留已脱敏的版本和错误信息。
