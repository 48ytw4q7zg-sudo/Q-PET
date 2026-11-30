# Q-PET Suite 新版一键安装发行包

四组件融合版使用 Vendor 源码模式：Q-PET 为统一桌宠与调度入口，LLBot 负责 QQ/OneBot v11，MaiBot 负责对话人格与主动交流，AstrBot 负责 Agent、工具和插件。六份上游源码已随仓库提交，无需用户另行克隆。

## 本地打包

在干净的 Git 工作区、仓库根目录执行：

~~~powershell
pwsh -NoProfile -ExecutionPolicy Bypass -File .\tools\New-QPetReleasePackage.ps1 -Version q-pet-suite-2026.11.30
~~~

默认输出到仓库同级 Q-PET-release 文件夹。也可指定 OutputDirectory。

脚本核对安装入口和六份 vendor 源码、运行 tools/file-checksums.py、按当前已提交的 Git HEAD 生成 ZIP、在 ZIP 内写入 manifest 和 START-HERE.txt、重新验证压缩包内容，并生成 SHA-256 校验文件和发布说明。它不会打入 .git、.runtime、API Key、QQ 登录状态、数据库或日志。工作区不干净时拒绝打包，避免混合提交版本。

这是完整源码一键安装包，不是离线预编译运行时。用户解压后双击 Install-QPetSuite.cmd，首次安装仍需联网下载/构建受管运行时和组件依赖；随后在统一组件页填写模型 API。QQ 登录为可选步骤。

## GitHub Actions

工作流位于 .github/workflows/release-package.yml。

- Actions → Q-PET Suite release package → Run workflow：执行 Windows Vendor 源码安装验证，生成 ZIP、manifest、SHA-256 和发布说明，作为 30 天 artifact 保存；不创建 Release。
- 推送新的 q-pet-suite-* 标签：先在 Windows runner 上安装并验证融合源码，再生成发行包并创建新的 GitHub Release。
- 旧版 q-pet-2026.11.29 不会被覆盖、删除或改写。

建议先手动运行工作流并确认源码构建成功，再创建唯一的新标签：

~~~powershell
git tag q-pet-suite-2026.11.30
git push origin q-pet-suite-2026.11.30
~~~

## 用户安装

1. 下载 Release 的 Q-PET-Suite-*.zip 并完整解压到可写目录（建议 D:\Q-PET）。
2. 进入 Q-PET-Suite 文件夹，双击 Install-QPetSuite.cmd。
3. 等待源码构建、受管运行时和依赖安装完成。
4. 在 Q-PET 统一组件页填写模型 API 根地址、API Key 和模型 ID。
5. 如需 QQ，打开 LLBot 管理页完成上游授权与登录；不需要 QQ 时可只用桌面 Agent。

详细说明见 INSTALL-WINDOWS.md。
