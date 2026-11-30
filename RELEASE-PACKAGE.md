# Q-PET Suite 新版一键安装发行包

四组件融合版使用 Vendor 源码模式：Q-PET 为统一桌宠与调度入口，LLBot 负责 QQ/OneBot v11，MaiBot 负责对话人格与主动交流，AstrBot 负责 Agent、工具和插件。六份上游源码已随仓库提交，无需用户另行克隆。

## 本地打包

维护者需要 Git、Python 3.11 或更新版本，以及 Windows 自带的 PowerShell 5.1 或 PowerShell 7。在干净的 Git 工作区、仓库根目录执行：

~~~powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\New-QPetReleasePackage.ps1 -Version q-pet-suite-2026.11.30
~~~

默认输出到仓库同级 `Q-PET-release` 文件夹。也可指定 `-OutputDirectory D:\Q-PET-packages`。输出位置必须在仓库之外；同名产物已存在时脚本拒绝覆盖，应选择新版本或新目录。

脚本固定当前提交的完整 SHA，核对安装入口和六份 `vendor` 源码，运行 `tools/file-checksums.py`，再按该 SHA 生成 ZIP。包内的 `RELEASE-MANIFEST.json` 记录版本、源提交和安装方式；`START-HERE.txt` 给出安装入口。`tools/suite/release_package.py` 随后逐文件验证 ZIP 中的 `SHA256SUMS.txt`，并核对实际文件集合，拒绝缺失、篡改、重复路径或额外文件。只有通过验证才会生成对外的 SHA-256、manifest 和发布说明。

包内还包含 `RELEASE-GIT-INDEX.json`，逐项记录并校验源提交的 Git blob 与文件模式；Windows 解压后，即使没有 `.git`，本机更新器仍能正确重建可执行文件和符号链接的源码身份。

发行包只包含该提交的源码与生成的发行说明、清单；`.git` 和 `.runtime` 不得进入包。个人 API Key、QQ 登录状态、数据库和日志保存在本地 `.runtime`，不会跟随发行包分发。工作区存在未提交或未跟踪改动时拒绝打包，已忽略的 `.runtime` 不影响打包。

这是完整源码一键安装包，不是离线预编译运行时。用户解压后双击 Install-QPetSuite.cmd，首次安装仍需联网下载/构建受管运行时和组件依赖；随后在统一组件页填写模型 API。QQ 登录为可选步骤。

## GitHub Actions

工作流位于 .github/workflows/release-package.yml。

- 修改发行脚本、校验器、发行文档或此工作流的 PR：自动验证最终 ZIP 的解压安装，并上传同样的构建产物供下载检查。
- Actions → Q-PET Suite release package → Run workflow：生成 ZIP，核对 SHA-256，再将这个 ZIP 解压到不含 `.git` 的独立目录；从解压目录执行完整 Vendor 源码安装，验证真实安装产物、LLBot 管理与插件、Git/FFmpeg/ffprobe，以及 Q-PET → MaiBot → AstrBot → MaiBot → Q-PET 桌面协作。QQ 账号和真实模型服务不会在验证中启动。全部通过后，ZIP、manifest、SHA-256 和发布说明作为 30 天 artifact 保存；手动运行不创建 Release。
- 推送新的 `q-pet-suite-*` 标签：执行相同的最终 ZIP 解压安装验证，通过后才创建新的 GitHub Release 并上传这些产物。工作流使用 `--verify-tag`，不会悄悄创建或改写标签；已有同名 Release 会导致发布失败。
- 在 `main` 提交专用的 `deploy/release-request.json`：选择已合并、已验证的精确源提交，完成相同的 Windows ZIP 安装验证后，再创建唯一的新标签与 Release。该入口便于通过 GitHub 提交发行请求，无需在本机持有发布凭据。
- 旧版 q-pet-2026.11.29 不会被覆盖、删除或改写。

先确认 PR 的发行包检查通过；合并后手动运行工作流，确认 **目标提交** 的 ZIP 解压安装成功，再在该提交创建唯一的新标签。例如，确认当前工作区已经切换到要发布的提交之后：

~~~powershell
git tag q-pet-suite-2026.11.30
git push origin q-pet-suite-2026.11.30
~~~

`RELEASE-MANIFEST.json` 中的 `commit` 应与标签对应的提交一致。普通源码 PR 合并不会改写现有 Release；新版本标签或专用发行请求的发布任务成功后，Releases 页面才会出现新包。

### 通过已审查的 main 提交请求发行

先将发行入口和功能改动合入 `main`，确认完整安装与运行检查通过，然后单独提交以下文件。将源 SHA 替换为已经验证的完整提交，版本名末尾使用同一 SHA 的前 7 至 12 位；必要时可追加唯一的 `.1`、`.2` 后缀。

~~~json
{
  "schemaVersion": 1,
  "tag": "q-pet-suite-2026.11.30-源SHA前缀",
  "sourceCommit": "已验证的完整40位小写SHA"
}
~~~

请求只接受这三个字段。源提交必须已经属于 `main` 历史，并与当前 `main` 使用相同的发行工作流；请求变更、来源不符或同名标签／Release／草稿已存在时停止。计划与 Windows 构建任务使用只读权限，独立发布任务才获得仓库写权限。发布前重新核对请求、源码逐文件 Git blob 与模式、包内外 manifest 和四件资产摘要；上传后再次核对实际标签及资产。写入结果不明确时保留现场并停止，不盲目重试或覆盖旧发行。

## 上游维护后的发行包

[每周上游维护](UPSTREAM-UPDATES.md) 将兼容的稳定版源码、版本锁和集成补丁一起送入验证流程。仓库更新后，发行脚本仍固定所选提交并打包它的全部源码；安装器从同一份版本锁构建，统一组件页可分别查看本机已安装版本、仓库候选和实际验证结果。

上游检查报告和源码合并记录分别于正式发行记录保存。需要发行时，选择已经通过完整检查的提交，按上述流程生成并验证新包，再使用唯一的新标签发布。新版完整源码包同时携带项目内的模型周报、未读提醒和本机更新器；安装后可在 **统一组件 → 上游维护与版本 → 一键更新上游并构建** 直接更新六份受管理上游源码及其运行组件。更新器保留旧代与个人设置，验证成功后才切换。

首次安装和升级 Q-PET 自身界面／控制代码仍使用这个发行包与 `Install-QPetSuite.cmd`。本机上游更新器以已经安装的 Q-PET 集成代码为基线，自动合并上游源码；不会把尚未发布的默认分支观察或模型报告当成已经验证的安装包。

## 回归检查

`tools/tests/test_suite_release_package.py` 覆盖 ZIP 内容校验、文件篡改和遗漏、运行时文件混入、重复及越界路径、版本/提交不匹配。在安装了 PowerShell 的环境中还会建立独立 Git 样例仓库，实际执行打包脚本，验证忽略本地运行时、干净工作区要求、输出目录边界和同名产物保护。这些检查随 `suite.yml` 在 Ubuntu PowerShell 7 和 Windows PowerShell 5.1 中运行。

## 用户安装

1. 下载目标 Release 的 `Q-PET-Suite-*.zip` 及同名 `.sha256`。用 `Get-FileHash -Algorithm SHA256` 核对 ZIP 与 `.sha256` 中的值一致，再完整解压到可写目录（建议 `D:\Q-PET`）。
2. 进入 Q-PET-Suite 文件夹，双击 Install-QPetSuite.cmd。
3. 等待源码构建、受管运行时和依赖安装完成。
4. 在 Q-PET 统一组件页填写模型 API 根地址、API Key 和模型 ID。
5. 如需 QQ，打开 LLBot 管理页完成上游授权与登录；不需要 QQ 时可只用桌面 Agent。

详细说明见 INSTALL-WINDOWS.md。
