# 源码构建证据与可复现边界

核对日期：2026-12-01（Asia/Singapore）。构建工具链已固定到精确版本，本轮继续冻结默认 Vendor 构建的 LLBot 依赖输入；不改变上游许可证或已发布产物。每项成功声明仍以其精确源码的实际验证为准。

## 当前能够验证的内容

六个业务源码快照在 [components.lock.json](../../deploy/components.lock.json) 与 [upstream-snapshots.json](../../third_party/upstream-snapshots.json) 中记录固定提交。安装器从这些受管理源码构建组件，保留集成补丁、校验下载文件哈希，并提供真实安装进程的冒烟检查。完整套件 CI 还包含 OneBot 与组件协作契约、个人数据保留、更新回滚和迁移检查。具体候选是否通过，须以该候选的实际 CI 结果为准。

源码树身份说明使用了什么输入，产物清单说明生成了什么文件；这两项检查都不能单独证明第二次干净构建会生成相同字节。当前实现仍有以下边界。

| 输入 | 当前边界与证据 |
| --- | --- |
| LLBot、NTQQ、OneBot11、AstrBot、MaiBot 与 MaiBot 适配器源码 | 上游提交固定，本地补丁另行记录。见[源码索引](../../third_party/UPSTREAMS.md)。 |
| MinGit、FFmpeg、uv、Yarn、pnpm 与 Bun | 现有锁文件和构建脚本记录固定版本及下载身份，下载校验不等于从源码重新构建这些工具。 |
| Electron | [桌面包配置](../../desktop/package.json)与 [npm 锁文件](../../desktop/package-lock.json)固定包版本；运行时本身仍使用官方预编译文件。 |
| Node 与 .NET SDK | 固定为 Node 24.22.3 与 .NET SDK 10.0.404，锁定 Windows x64 官方 ZIP 的 URL 和 SHA-256/SHA-512，构建前核对实际版本。复用时检查完整受管文件收据；旧无收据目录先逐文件对照已校验官方归档，不覆盖原文件，也不删除额外文件和其他版本。见[运行时安装逻辑](../../tools/suite/QPetSuite.psm1)。 |
| Python | AstrBot 固定 3.12.16，MaiBot 固定 3.13.18。锁文件记录 uv 0.13.10 内置表中的 20261124 Windows x64 构建 URL/摘要；uv 二进制先按官方 ZIP/内容收据校验，新 Python 下载由该固定 uv 的内置表校验，并忽略本次引导的自定义下载表/镜像覆盖。基础解释器和已安装组件 venv 都检查私有路径及实际补丁版本，包括 Release 模式旧环境。本轮新增完整文件/目录身份收据，复用前检查路径、类型、长度与 SHA-256；旧缓存先与固定 uv 的独立干净安装比对。候选实际验证状态见 [Python 审计](python-dependency-audit.md)。 |
| Python 包与构建后端 | 本轮为 AstrBot / MaiBot Windows 与 Linux core runtime 闭包及三个 wheel 后端新增版本/hash 锁；Dashboard 必须用本地 wheel。私人插件、dev 组与旧 Release 兼容路径另行跟踪。见 [Python 审计](python-dependency-audit.md)。 |
| LLBot 的 Vendor 依赖安装 | [构建覆盖层](../../patches/llbot/dependencies/lock-inputs.json)绑定原始 manifest、workspace、配置、原锁及两份审定锁；vendor 原字节保留。core 使用 `yarn install --immutable --mode=skip-build`，WebUI 使用独立 `npm ci --ignore-scripts`，随后显式构建 SDK、builtins 与 WebUI；不执行会松散安装 WebUI 的根 postinstall。NTQQ/OneBot 原 npm 锁、部署与共享 SDK 策略保留。安装前后核对输入，构建缓存核对证明和完整产物集合。详见[LLBot 依赖审计与验证](llbot-dependency-locks.md)。 |
| NTQQ 原生生产资源 | 公开源码快照排除 `native/production`。构建时从锁定 SHA-256 的官方归档恢复该目录，再复制到安装产物；Q-PET 没有从公开源码重建其中全部原生文件。 |

构建输入及产物清单的具体实现见 [source_build.py](../../tools/suite/source_build.py)。NTQQ 原生资源的身份与授权边界见[许可证审计](license-audit.md)；文件哈希只能验证身份，不能替代分发许可或完整对应源码。

LLBot 根 Yarn 锁由固定 Yarn 4.18.0 实际修正，只去掉旧 workspace 的 7 项多余直接依赖及无引用传递项，没有改变保留项的版本。WebUI 原先无锁，本次首次用 npm 11.19.1 冻结其真实解析；不能据此声称与所有旧的无锁安装具有同一依赖树。Linux 上已验证旧锁和 manifest 不匹配的真实失败、重复冻结安装以及原 core/WebUI 构建；新候选还须通过自身 Windows 完整安装。Yarn 的平台条件包不在锁中写 checksum，未人工伪填；Windows 依赖必须由实际 Windows 构建验证。

## 固定版本的证据

这些版本已在 [主分支 de6b914 的完整 Windows 安装任务](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46494253694/job/142114836760)成功使用：日志记录 Node 24.22.3、.NET 10.0.404、CPython 3.12.16 与 3.13.18；该任务还完成源码构建、运行冒烟及切换/回退。选择这组版本保留已验证基线，没有把新的官方补丁当作自动批准。当前修改仍须通过自身精确提交的完整 Windows CI，旧提交成功不替代新提交验收。

官方来源：[Node SHA-256](https://nodejs.org/dist/v24.22.3/SHASUMS256.txt)、[.NET 10 发布元数据](https://builds.dotnet.microsoft.com/dotnet/release-metadata/10.0/releases.json)、[uv 0.13.10 固定提交的 Python 下载表](https://github.com/astral-sh/uv/blob/e3e7c1eacb980339352a5ad69affcd3b6c206c92/crates/uv-python-managed/download-metadata.json)。精确摘要保存在版本锁；安装不再从 Node/.NET 最新发布索引挑选版本。

通用 CI 保留主分支已信任的 `suite.yml`：辅助测试环境使用 .NET `10.0.x`、Node `24` 与 Python `3.13`，不宣称这些范围也是精确补丁锁。实际完整 Windows 套件由本次安装器读取版本锁，使用上表的精确工具链；MaiBot 后端使用固定 uv 安装的 3.13.18。新增工具链回归由原有安装器边界检查入口执行。独立证明要求候选 workflow 与可信 main 的文件身份相同；本次保留这道门槛，不同时改写验证自己所用的 workflow。

## 尚未完成的验收

构建工具链的精确版本和默认 Vendor 的 LLBot core/WebUI 依赖图已固定；“冻结全部传递输入、获得逐字节可复现产物”的严格要求尚未完成。本轮已实现 core Python 依赖、构建后端、解释器缓存文件身份与构建时间戳约束，并记录明确 fixture 前端范围的 Python wheel 两次构建对照。完整产品前端/native/发行包的两次干净环境逐文件对照仍未完成；各平台实际结果见本候选 CI 和审计 JSON。旧 `SourceMode=Release` 兼容路径不属于本次 Vendor 依赖证明。更改构建编号、只固定一个构建后端，或单次冒烟测试通过，都不能关闭完整复现验收。

将全部运行时内容作为一个新作品统一再分发，还涉及 [audit.md](audit.md) 与[许可证审计](license-audit.md)中尚未关闭的许可和原生源码问题。本轮保留独立进程集成，未变更根许可证、未作整体再分发授权结论，也未发布新的完整离线合并安装包。
