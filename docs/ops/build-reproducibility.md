# 源码构建证据与可复现边界

核对日期：2026-12-01（Asia/Singapore）。本文记录当前实现，不改变上游许可证、工具链选择或已发布产物。

## 当前能够验证的内容

六个业务源码快照在 [components.lock.json](../../deploy/components.lock.json) 与 [upstream-snapshots.json](../../third_party/upstream-snapshots.json) 中记录固定提交。安装器从这些受管理源码构建组件，保留集成补丁、校验下载文件哈希，并提供真实安装进程的冒烟检查。完整套件 CI 还包含 OneBot 与组件协作契约、个人数据保留、更新回滚和迁移检查。具体候选是否通过，须以该候选的实际 CI 结果为准。

源码树身份说明使用了什么输入，产物清单说明生成了什么文件；这两项检查都不能单独证明第二次干净构建会生成相同字节。当前实现仍有以下边界。

| 输入 | 当前边界与证据 |
| --- | --- |
| LLBot、NTQQ、OneBot11、AstrBot、MaiBot 与 MaiBot 适配器源码 | 上游提交固定，本地补丁另行记录。见[源码索引](../../third_party/UPSTREAMS.md)。 |
| MinGit、FFmpeg、uv、Yarn、pnpm 与 Bun | 现有锁文件和构建脚本记录固定版本及下载身份，下载校验不等于从源码重新构建这些工具。 |
| Electron | [桌面包配置](../../desktop/package.json)与 [npm 锁文件](../../desktop/package-lock.json)固定包版本；运行时本身仍使用官方预编译文件。 |
| Node 与 .NET SDK | 安装器从官方元数据选择 Node 24 LTS 和 .NET 10 的当前补丁版本，记录实际安装版本；仓库没有固定整个补丁与构建身份。见[运行时安装逻辑](../../tools/suite/QPetSuite.psm1)。 |
| Python | 构建脚本选择 3.12 或 3.13 系列，固定的 uv 版本及其下载目录会约束解析结果；本地已有解释器与解释器覆盖选项仍是额外输入，不能视为完整的 Python 构建身份锁定。 |
| Python 包与构建后端 | 并非所有传递包与构建后端都拥有完整的版本和哈希锁。固定业务源码提交不会自动固定这些独立发布的文件。 |
| LLBot 依赖安装 | 现有流程运行 `yarn install --no-immutable`。其 WebUI 的 npm 安装路径没有完整冻结的 WebUI 锁文件，仍可能产生解析差异。见[源码构建模块](../../tools/suite/QPetSourceBuild.psm1)及 [LLBot 包配置](../../vendor/llbot-core/package.json)。 |
| NTQQ 原生生产资源 | 公开源码快照排除 `native/production`。构建时从锁定 SHA-256 的官方归档恢复该目录，再复制到安装产物；Q-PET 没有从公开源码重建其中全部原生文件。 |

构建输入及产物清单的具体实现见 [source_build.py](../../tools/suite/source_build.py)。NTQQ 原生资源的身份与授权边界见[许可证审计](license-audit.md)；文件哈希只能验证身份，不能替代分发许可或完整对应源码。

## 尚未完成的验收

“固定完整工具链、冻结全部传递输入、获得逐字节可复现产物”的严格要求尚未完成。完成它需要审查并锁定 Windows 运行时补丁及构建身份、所有 Python 与构建依赖、WebUI 依赖图，以及影响产物的环境和时间戳；随后在两个干净环境执行构建并比较约定产物的逐文件清单。更改构建编号、只固定一个构建后端，或单次冒烟测试通过，都不能关闭这项验收。

将全部运行时内容作为一个新作品统一再分发，还涉及 [audit.md](audit.md) 与[许可证审计](license-audit.md)中尚未关闭的许可和原生源码问题。本轮保留独立进程集成，未变更根许可证、未作整体再分发授权结论，也未发布新的完整离线合并安装包。
