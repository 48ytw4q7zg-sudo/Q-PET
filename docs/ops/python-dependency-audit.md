# Python 依赖与可复现构建审计

基线为 [PR #33](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/33) 合并后的 `b30d21b7e011168464c4bc5f0e8b55e6f4b1f16f`。本轮复用 LLBot 冻结安装、固定工具链、源码构建与升级事务，补齐 Python 依赖、构建后端和解释器缓存身份；第三方清单与发行可信锚见 [SBOM 与发行校验](sbom-release-audit.md)。当前候选的精确 CI 结果以对应 Actions run、attempt 和导出的审计 JSON 为准；下述本地执行不能代替后续远程提交验证。

## 锁定范围

| 组件 | 上游直接声明 | Windows x64 运行闭包 | Linux x86_64 运行闭包 | Python | 后端 |
| --- | ---: | ---: | ---: | --- | --- |
| AstrBot 4.29.4 | 65 条，包含 Python 条件项 | 153 个 registry 分发 | 150 个 registry 分发 | 3.12.16 | hatchling 1.33.0 |
| MaiBot 1.4.9 | 50 条，另外合并已有 SDK/OneBot 直接附加要求 | 101 个 registry 分发 | 95 个 registry 分发 | 3.13.18 | setuptools 84.2.1 |
| 本地 Dashboard 1.10.9 | 0 个 Python 运行依赖 | 0 | 0 | 3.13.18 | setuptools 84.2.1 / wheel 0.48.0 |

MaiBot 的 registry 闭包计数包含一份 Dashboard，生产安装将它替换为同版本本地 wheel。加入本地核心 wheel 后，AstrBot 为 Windows 154 / Linux 151 个受管分发；MaiBot 为 Windows 102 / Linux 96 个。额外私人插件不在这份 core runtime 锁中，也不会因为锁内缺少它们而被卸载。dev 可选组不属于运行锁。固定版本与哈希来自 uv 0.13.10 的实际解析，首次全量锁定不能声明与所有历史无锁安装等价。

完整后端闭包共 8 包：`hatchling==1.33.0`、`setuptools==84.2.1`、`wheel==0.48.0`、`packaging==26.4`、`pathspec==1.1.1`、`pluggy==1.7.0`、`tomlkit==0.15.3`、`trove-classifiers==2026.9.21.13`。每个分发均有审定 SHA-256，见 [build-constraints.lock.txt](../../patches/python/build-constraints.lock.txt)。

## 生产行为

锁与 receipt 放在 [patches/python](../../patches/python/README.md)，保留 `vendor/` 原字节和所有组件版本。`python_dependencies.py` 在执行之前核对原始 manifest、Hatchling hook、Dashboard package、OneBot manifest、附加要求、固定 Python/uv 与全部锁。任何漂移都要求显式刷新和评审；安装器不会自动更新 receipt。

三个生产 wheel 入口仍使用固定 `uv build`，统一经过 `Invoke-QPetSuiteFrozenWheelBuild`：`--build-constraints`、`--require-hashes` 和 `--require-build-hashes` 一并启用，隔离 `UV_*`、`PIP_*`、外部 Python 覆盖与用户配置，禁止复用未经本次下载哈希校验的构建缓存。构建时间戳使用 `SOURCE_DATE_EPOCH=946684800`。构建前、构建后、成功记录之前均核对原始 proof；Python 锁、验证器、安装/构建代码进入 buildId。

实测固定 uv 0.13.10 的 `tool install --with-requirements` 会忽略 requirements 中故意错误的 wheel 哈希。因此 Vendor 路径改为既有 `runtime/uv-tools/<component>` 下的受管 venv，使用 `uv pip install --require-hashes --require-build-hashes --no-deps --reinstall -r <完整物化锁>`。本地核心和 Dashboard 的名称、版本、文件哈希进入物化锁；安装前后核对这些字节并在成功后发布入口和 marker。生产 Vendor 不会回退到 registry Dashboard。

不会使用 `pip sync` 或清空已有环境。额外插件分发、`instances/` 下的配置、数据库、历史与私人插件保留。复用既有环境前校验锁内所有版本、Python 版本、入口哈希与 `pip check`；这项复用检查只证明受管包版本和依赖兼容，**不声称整个 site-packages 都经过逐文件身份验证**。插件若与受管核心版本冲突会明确阻止成功，不会自动删除插件。

旧 `SourceMode=Release` 兼容安装保留，未纳入本次 Vendor 运行依赖冻结证明。既有快速 MaiBot CI 使用带哈希的固定 published Dashboard；完整 Windows suite 继续构建并安装真实本地 Dashboard。

## 解释器缓存身份

`QPetPythonIdentity.ps1` 绑定固定 uv archive、固定 Python 下载 URL/摘要、补丁版本、平台及完整目录树。每项记录相对路径、类型、长度、SHA-256，额外文件和空目录也会造成集合差异；链接和 reparse point 被拒绝。缓存解释器被执行之前先验树。旧无 receipt 缓存先与独立临时目录中由固定 uv 安装的干净分发比较，不能从待验证缓存自行生成可信收据；拒绝时保留原目录及用户数据。

收据位于 `state/python-identities/`，是本地完整性证据，**不是外部签名或对已攻陷主机的证明**。构建记录保存两份解释器指纹；最终写入 build.json 前再核对。安装器及运行环境禁止生成字节码，隔离探针使用 `-I -B`。在 GitHub Actions 中通过 runner 的 `GITHUB_ENV` 固定后续步骤的无字节码策略，避免下一步正常校验修改已封存解释器；可信 `suite.yml` 原字节保持不变。

普通更新继续使用现有全新代次及回退事务。同目录手动重装若发现 venv 指向不同 base 会停止，应走既有更新或搬迁修复流程，不能通过删私人目录来绕过。

## 稳定工作项

| ID | 记录范围 |
| --- | --- |
| OPS-PY-001 | AstrBot 直接、传递运行依赖 |
| OPS-PY-002 | MaiBot 运行闭包与 SDK/OneBot 直接附加依赖 |
| OPS-PY-003 | Dashboard 本地 wheel、零 Python 运行依赖 |
| OPS-PY-004 | AstrBot Hatchling 后端 |
| OPS-PY-005 | MaiBot / Dashboard Setuptools 后端 |
| OPS-PY-006 | 三个构建入口、proof 与缓存成功记录 |
| OPS-PY-007 | 完整 Python 解释器文件身份 |
| OPS-PY-008 | 精确候选 Windows/Linux 与完整 Windows suite |
| OPS-PY-009 | 两次 wheel 哈希及源码指纹对照 |
| OPS-PY-010 | 上游漂移、重新锁定与个人插件兼容 |
| OPS-PY-011 | 全项目位级复现及用户真实环境，另行待验 |

每条记录由报告工具输出组件、文件位置、当前约束、目标值、直接/传递依赖、后端、Python 版本、缓存身份、补丁、命令、实际结果、证据和下一动作。状态为：已验证、部分验证、仅文档支持、无法确认、阻塞、过期。报告关联的 source buildId 不一致时保留历史并标过期，不能用旧 main 的成功关闭新任务。

## 已执行的本地证据与边界

Linux 原生 packaging 审计以精确 uv 0.13.10 和 Python 3.12.16 / 3.13.18 完成 23 个步骤：三类 wheel 各构建两次、真实错误构建哈希拒绝且无 wheel、两套完整依赖与本地 wheel 哈希安装、锁内版本检查、`pip check`、真实错误运行哈希拒绝。安全执行的 `applicationRuntimeSmoke=not-run`。报告记录实际 dirty 工作区来源，不把它写成最终远程提交结果。

| wheel | 两次相同的 SHA-256（仅此 Linux packaging fixture） |
| --- | --- |
| AstrBot | `bab83bf4dc3d3fe8517b633325c908759957910cd055b321fda8e60a47d264c5` |
| MaiBot | `7a8d8f2da40e7d606faa7cc2e937a179515b81e5b25d352eac23d7e958aaba20` |
| Dashboard | `4bd2fcb1cbc862fdaba9f036574c2594c4754783554f1616c81ca49fc3d9e4bb` |

上述两份前端为显式静态 CI fixture，证明 Python 包装范围，不是完整产品前端哈希、跨 OS 位级一致或用户 QQ/模型验收。完整前端与运行链仍由现有 Windows source-install gate 验证。当前候选需要自己的完整 CI 和独立证明，不借用 PR #33 的成功。

首轮本地新增依赖及审计执行负例测试 28 项通过；Python 源码构建与证据归因相关测试 128 项通过；上游维护 300 项中 298 通过、2 项 Windows 限定跳过。后续 PowerShell Linux 回归覆盖解释器真实文件及字节码负例 31 条、新 Python 构建/安装边界 82 条及既有 LLBot 99 条；子进程替身用例与真实下载/构建分开记录。跳过不算通过。

候选 `4d251eb565e04955c7905201fcb8f1461c91d393` 的远程 [Python audit run 46621060720](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46621060720) attempt 1 已在 Windows、Linux 各完成同一组 23 步，两个作业均成功。该证据绑定 buildId `4a80522892680826d9f9f440efc666cc08f569c97aef568d66b2e28f50bf8ce6`、依赖指纹 `d14e070dfac8be1ce8837463eb5deaff72a04813561603bd5abd7f0209fce169` 和 harness SHA-256 `69191b317f095fda3f03c671670cc0e72cc3741cba092b294816a103d2c1db5a`。这是该精确候选的历史结果；后续提交须重新绑定自己的 CI 和完整 suite。

| wheel | Windows 两次相同的 SHA-256 |
| --- | --- |
| AstrBot | `e285def9950a2a17911499440bed67c82c5f4dc50561685c5831f3f43b10fde1` |
| MaiBot | `3cd54e84569118a977f28fcf4a0ced3a8686b5f0ab8bf5901c4d36be3e0cb1e8` |
| Dashboard | `f2fd089d8f7c07c005a200a4662980ae90e5ca8ab0665b37bad592deb17db526` |

Linux 的对应哈希与上表较早的 Linux 结果一致。**两个平台各自重复一致，但 Windows 与 Linux 之间的 wheel 字节不相同**；不把平台内复现扩展为跨平台位级复现。

同一候选的完整 suite 曾发现 Windows 生命周期测试夹具漏复制新增的 `QPetPythonIdentity.ps1`。修复补齐夹具文件，保留原生命周期断言；生产安装已复制该模块，不以删除测试绕过失败。报告读取作业级结果时，即使其他作业仍在运行，也立即把受影响的完整 suite 项标为阻塞；独立且已成功的 Python packaging 项保留其实际范围。后续修复和新提交的最终通过以最新 run / attempt 为准。

该候选的完整 Windows source-install 作业在完成真实前端/核心构建、LLBot 插件验证、AstrBot Agent、MaiBot 运行链、桌面链和代次更新/回退后，最终搬迁重装被完整 Python 文件集合校验拒绝。旧日志没有记录新增路径，不能据此确定每个 Windows 差异文件。针对生产入口的复查发现，Panel 的配置与 CC Switch 子进程使用 `-I`，会忽略 `PYTHONDONTWRITEBYTECODE`；现统一使用 `-I -B`。在固定 Linux CPython 3.13.18 完整副本上，原 `-I` 调用实际产生 68 个新增文件/目录项；从修复后 C# 提取的启动参数执行配置与 provider 读取后，4761 个文件/目录项及整体指纹保持一致。新的诊断同时列出首个异常路径和集合计数，不排除 `__pycache__`，不放宽身份要求。该 Linux 复现支持此修复的机制；最终 Windows 搬迁结果必须由修复提交的完整 CI 重新确认。

早期扩展审计调用了既有 AstrBot runtime smoke，触发上游 `api.soulter.top` 端点发现请求；自动审批因未确立第三方接收数据及授权而阻止继续执行。保留中断记录，不将该次整体运行计为通过。随后删去新增审计中的应用启动步骤，重新完整执行依赖/打包/metadata/pip-check 范围。用户实际 QQ、模型、重启自启动均未执行。

## 持续工作流与可复制命令

以下从仓库根目录运行，`uv --version` 必须是 `0.13.10`。新版 audit workflow 在 Windows/Linux 上传 evidence.json 与日志，即使失败也保留；归档保留 30 天，长期维护应保存报告及其日志摘要。

```powershell
python tools/suite/python_dependencies.py plan .
python tools/suite/python_dependencies.py matrix .
pwsh -NoProfile -File tools/tests/python-identity.tests.ps1
pwsh -NoProfile -File tools/tests/python-build.tests.ps1
python tools/suite/python_build_audit.py --uv uv --output .runtime/python-audit/evidence.json --install
python tools/suite/python_audit_report.py --evidence .runtime/python-audit/evidence.json --output .runtime/python-audit/audit.json --markdown .runtime/python-audit/audit.md
```

完整 Windows 安装继续使用：

```powershell
.\tools\Install-QPetSuite.ps1 -Root "$PWD\.runtime\suite" -QPetHome "$PWD\.runtime\qpet" -SourceMode Vendor -NoStart
```

上游输入确有更新时，先预览差异，再显式刷新，不在普通安装时解析新锁：

```powershell
python tools/suite/refresh_python_locks.py . --uv uv
git diff -- patches/python
python tools/suite/python_dependencies.py plan .
```

默认尽量保留现有兼容版本；明确升级依赖才加入 `--upgrade`。新增后端、额外运行依赖、平台/Python 变更要分别审查，并跑双平台包装、完整 Windows 安装、插件兼容、代次升级/回退和搬迁。Sites 审计台使用可导入/导出的证据快照，GitHub 是任务、补丁、测试的版本记录；它不会声称后台已经自动执行新测试。

官方语义参照：[uv build constraints](https://docs.astral.sh/uv/concepts/projects/build/)、[uv compile](https://docs.astral.sh/uv/pip/compile/)。`--require-hashes` 并不重新鉴定所有已有安装或历史 wheel 缓存，因此本轮同时限定 fresh downloads、受管输入和实际复用检查范围。
