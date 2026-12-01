# SBOM 与发行包完整性审计

本工作流为 Q-PET 的提交源码和构建输入生成 CycloneDX 1.6 清单，并校验实际源码安装包及其解压目录。入口为 [release_sbom.py](../../tools/suite/release_sbom.py)，清单实现为 [sbom_inventory.py](../../tools/suite/sbom_inventory.py)，回归工作流为 [sbom-audit.yml](../../.github/workflows/sbom-audit.yml)。生成器读取指定完整 Git 提交的不可变快照，不执行其中的上游代码、不调用包管理器、不读取个人插件或配置，也不访问 registry。

本文件说明覆盖范围与验收方法。某次提交是否通过，须查看该提交的 Actions run、attempt、测试日志以及 ZIP/目录回执；新增工作流或文档本身不代表 Windows/Linux 已验证。

## 清单覆盖

| 范围 | 实际输入与记录 | 证据限制 |
| --- | --- | --- |
| 六份上游源码 | `llbot-core`、`llbot-ntqq`、`llbot-onebot11`、`astrbot`、`maibot`、`maibot-onebot`；组件锁、上游快照元数据、源码指纹、已记录本地修改 | 上游归档摘要和当前 vendored 源码指纹分别记录，不能互相替代 |
| 固定工具链与 Python | `deploy/components.lock.json`、既有 npm/LLBot manager receipt、Windows/Linux Python 版本 | 已记录归档的下载摘要不等于已安装完整目录身份；Linux 解释器归档摘要缺口明确列出 |
| LLBot JavaScript | 既有 Yarn overlay/workspaces、WebUI npm overlay、NTQQ 和 OneBot11 npm 锁 | 复用 PR #33 的冻结安装机制；Yarn cache checksum 只作为缓存格式身份，不称为 registry tarball SHA |
| AstrBot Python | Windows/Linux 两份精确运行闭包、原始直接声明、Python 版本、允许的分发 SHA-256 | uv `via` 注释可证明的关系进入图；无法确定的 marker/extra/关系保持缺口 |
| MaiBot Python 与本地 Dashboard | Windows/Linux 两份闭包、SDK/附加要求、本地 Dashboard wheel 的来源和替换规则 | 本地 Dashboard 的实际 wheel SHA 来自构建证据，不能用上游同版本 wheel 摘要代替 |
| Python 构建后端 | `patches/python/build-constraints.lock.txt` 中的精确后端与传递依赖 | 属于构建输入，不宣称某个已安装 site-packages 的逐文件身份 |
| AstrBot 前端 | `vendor/astrbot/dashboard/pnpm-lock.yaml` 的 package、snapshot、importer 与可解析依赖边 | 仅记录有证据的关系；未确定的 peer 绑定保持未知 |
| MaiBot 前端 | 实际生产入口使用的 `vendor/maibot/dashboard/bun.lock` | 同目录 npm/pnpm 锁仅保留为未选用输入证据，不混入生产依赖图 |
| Desktop 与 Panel | `desktop/package-lock.json` 的 npm 闭包；Panel 项目声明与框架引用 | Electron 下载的二进制、Chromium 通知和隐式 .NET framework 完整组件表需单独证据 |

`metadata.properties` 保存完整提交、Git 文件索引 SHA-256、源码 buildId、Python/LLBot 依赖指纹、每份已读取输入的 SHA-256、分类计数和覆盖缺口。组件按平台、环境和锁文件上下文区分；同名同版本在多个上下文中出现不等于存在多份不同物理文件。

清单的生命周期为 `pre-build`，`compositions.aggregate` 明确为 `incomplete`。未知许可证保留 `qpet:license:status=unknown`；输入提供的许可证声明标记为 `declared-not-legally-reviewed`，不会猜测 SPDX 标识或宣称法律审查已完成。固定工具归档内部原生依赖、完整已安装文件、动态下载、私人插件、账号数据与本地配置不在本清单中。没有输出依赖边表示缺少可证明关系，不能读作“没有依赖”。

## 校验依据与可信锚

`verify-release` 必须提供 `--repository` 或 `--sbom-sha256`。前者从调用者选定的可信 Git 仓库与完整提交重新生成文件索引；后者要求调用者事先从独立可信渠道批准 SBOM 字节摘要。只从待检 ZIP 和其中的元数据计算几个相互吻合的摘要，不能建立来源真实性。

校验会复用 [release_package.py](../../tools/suite/release_package.py) 的清单、Git blob、文件集合与链接检查，再从验证后的源码重建完整 SBOM 对象并逐项比较。它还将 `START-HERE.txt` 和 manifest 静态字段与已绑定源码中的 [打包模板](../../tools/New-QPetReleasePackage.ps1) 比较。分支名和创建时间仅作格式检查；若需核验原 ZIP 的全部字节，额外提供从可信渠道获得的 `--archive-sha256`。

ZIP 校验拒绝目录穿越、非规范名称、Windows 保留名、大小写别名、设备文件、额外文件或空目录及不安全链接。解压目录不会跟随符号链接或 junction；链接目标文本只有在与可信 Git 索引相符时才可接受。验证前会对 ZIP 建立临时快照；目录结果描述捕获的快照，验证时应停止对该目录的写入。

成功回执的范围为“提交源码完整性、模板绑定发行元数据、构建前 SBOM”。它不证明发布者签名、不做在线来源验证，也不代表漏洞扫描或完整产品许可证结论。解释器缓存完整目录身份和三份 wheel 的真实构建哈希继续由 [Python 审计](python-dependency-audit.md) 提供。

## 可复制的 PowerShell 命令

以下命令在 **Q-PET 仓库根目录的干净提交**执行，需要 Git、Python 3.11 或更新版本、PowerShell 7。打包脚本会拒绝未提交改动或过期源码校验清单。输出位于系统临时目录的独立新目录，不写入仓库，不覆盖既有发行文件。Linux 可以运行这组源码发行校验；生成的产品仍是 Windows x64 源码安装包。

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$commit = (& git rev-parse --verify 'HEAD^{commit}').Trim()
if ($LASTEXITCODE -ne 0) { throw 'Cannot resolve the full source commit' }
$version = 'q-pet-suite-ci-' + $commit.Substring(0,12)
$auditRoot = Join-Path ([IO.Path]::GetTempPath()) ('qpet-sbom-' + [guid]::NewGuid().ToString('N'))
$package = Join-Path $auditRoot 'package'
$evidence = Join-Path $auditRoot 'evidence'
$extracted = Join-Path $auditRoot 'extracted'
New-Item -ItemType Directory -Path $evidence -Force | Out-Null
$sbom = Join-Path $evidence 'Q-PET.sbom.cdx.json'

python -m unittest discover -s tools/suite/tests -p test_release_sbom.py -v 2>&1 |
    Tee-Object -FilePath (Join-Path $evidence 'tests.log')
if ($LASTEXITCODE -ne 0) { throw "SBOM tests failed: $LASTEXITCODE" }

python tools/suite/release_sbom.py generate --repository . --commit $commit --version $version --output $sbom
if ($LASTEXITCODE -ne 0) { throw "SBOM generation failed: $LASTEXITCODE" }

./tools/New-QPetReleasePackage.ps1 -Version $version -OutputDirectory $package
if ($LASTEXITCODE -ne 0) { throw "Release packaging failed: $LASTEXITCODE" }
$archive = Join-Path $package "Q-PET-Suite-$version-Windows-x64.zip"
$archiveSha = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
python tools/suite/release_sbom.py verify-release $archive --sbom $sbom --repository . --commit $commit --version $version --archive-sha256 $archiveSha --output (Join-Path $evidence 'zip-result.json')
if ($LASTEXITCODE -ne 0) { throw "ZIP verification failed: $LASTEXITCODE" }

# Only extract after the ZIP has passed path, link and source validation.
Expand-Archive -LiteralPath $archive -DestinationPath $extracted
python tools/suite/release_sbom.py verify-release (Join-Path $extracted 'Q-PET-Suite') --sbom $sbom --repository . --commit $commit --version $version --output (Join-Path $evidence 'directory-result.json')
if ($LASTEXITCODE -ne 0) { throw "Directory verification failed: $LASTEXITCODE" }

Get-FileHash -LiteralPath $archive, $sbom -Algorithm SHA256
Get-Content -LiteralPath (Join-Path $evidence 'zip-result.json')
Get-Content -LiteralPath (Join-Path $evidence 'directory-result.json')
Write-Host "Audit output: $auditRoot"
```

这组命令现场计算 `$archiveSha`，用于固定本次生成和后续检查的 ZIP 字节；来源可信锚仍是所选仓库提交。验证下载文件时，必须事先独立选择可信提交或批准 SBOM SHA。`--sbom-sha256` 可替代 `--repository`；不能将刚从未知 SBOM 自算的值称为独立批准。解压目录没有原 ZIP 的压缩字节身份，因此目录命令不接受 `--archive-sha256`。

## Windows/Linux CI 与证据

[sbom-audit.yml](../../.github/workflows/sbom-audit.yml) 在 pull request、main push 和手动触发时运行 Ubuntu/Windows 两个 job。权限为 `contents: read`，checkout 不保留凭据，checkout/setup-python/upload-artifact 固定 SHA 与既有 Python 审计一致。它不发布 release、不修改 trusted suite 或现有发行工作流。

每个 job 解析并核对完整 `HEAD`，采用 `q-pet-suite-ci-<12 位提交>` 版本；运行 `test_release_sbom.py`，从提交生成 SBOM，实际调用干净树打包脚本，再分别校验 ZIP 和 `Expand-Archive` 得到的 `Q-PET-Suite` 目录。每次 native 命令后立即检查退出码；失败不能被后续输出命令覆盖。仅前一步 ZIP 校验成功后才解压。

无论成功或失败，artifact 上传已产生的证据，保留 30 天：

| 文件 | 用途 |
| --- | --- |
| `audit-context.json` | 完整源码提交、版本、OS、Actions run ID 和 attempt |
| `Q-PET.sbom.cdx.json` | 从该提交生成的完整清单；计数以该文件为准 |
| `tests.log`、`generate.log`、`package.log` | 单元回归、清单生成和真实打包过程 |
| `zip-result.json`、`directory-result.json` | 实际执行的完整性校验结论、范围与限制 |
| `verify-zip.log`、`verify-directory.log` | 两种输入校验的标准输出与错误 |
| `artifact-manifest.json` | 实际 ZIP 文件名、长度、SHA-256 及 SBOM SHA-256 |
| 外侧 `*.manifest.json`、`*.sha256` | 既有打包器产生的发行元数据与 ZIP 摘要 |

完整 ZIP 不上传到此审计 artifact。证据文件未生成表示对应步骤没有形成该项结果，不能标记为通过。同一任务前一提交的绿色 CI 也不能替代本次 `HEAD`。这里的 SBOM 与证据是独立审计附件；现有正式发行仍保持 ZIP、manifest、SHA-256、release notes 四个资产的精确集合契约。

## 输入更新与回归流程

1. 先确认生产构建入口实际选择的包管理器和锁文件，检查 [组件锁](../../deploy/components.lock.json)、[上游快照](../../third_party/upstream-snapshots.json)、LLBot receipt 与 [Python 锁定说明](../../patches/python/README.md)。保留个人插件与配置；不要把本地安装状态补写进源码 SBOM。
2. 上游 manifest、版本、后端、Python 或包管理器发生变化时，按对应冻结锁流程明确刷新，评审直接/传递依赖差异、归档摘要、构建后端与许可证来源。新增格式或未解析关系应保持缺口并补解析/负例，不能为消除缺口捏造版本或依赖边。只有 wheel 构建执行之后，才记录该 wheel 的真实摘要。
3. 将审定代码、锁和说明纳入待提交文件，再运行 `python tools/file-checksums.py --write` 更新发行源码清单，复核 `git diff -- SHA256SUMS.txt`。按既有发行规则提交全部审定变更，确保打包工作树干净；不要在自动安装过程中隐式更新 receipt。
4. 对新完整提交运行上述命令及双平台 CI。涉及真实安装行为时，还须运行既有 Python wheel 审计和完整 Windows suite；SBOM 校验不替代这些回归。
5. 对比前后 SBOM 的版本、上下文、输入摘要、依赖边和覆盖缺口；同时检查源 buildId、Python/LLBot 指纹。保存新 commit、run/attempt、回执和 artifact 摘要；更新审计台快照，将旧提交证据标为过期或历史证据，未执行项继续保留“无法确认”或“阻塞”。

普通校验不会刷新锁、改写个人配置、运行来源不明的安装代码或改变上游更新策略。PR #33 已有的 LLBot 锁定与固定工具链作为本流程的输入继续复用。
