# LLBot 源码依赖锁定与验收

审计基线：`128adb7d5c29bbd62e85931bf20109337a35b3c7`；日期：2026-12-01（Asia/Singapore）。本项接续已固定的构建工具链，只处理默认 Vendor 模式的 LLBot core、WebUI 和两个协议插件的依赖输入。它不改变组件版本、业务源码、OneBot 连接方向或用户实例数据。

## 已复现的问题

1. `QPetSourceBuild.psm1` 使用 `yarn install --no-immutable`，允许在临时构建目录改写根锁。构建编号记录安装前输入，不能证明安装时重新解析的依赖。
2. 根 `package.json` 的 `postinstall` 又运行独立 WebUI 的 `npm install`。WebUI 不属于 `packages/*` workspace，也没有自己的锁文件，因此根 Yarn 锁不能约束它。
3. 原根 Yarn 锁中的 workspace 仍有 7 项已不在 manifest 中的直接依赖：`@saltify/typeproto`、`fast-xml-parser`、`file-type`、`image-size`、`milkygen`、`sift`、`zod`。固定 Yarn 4.18.0 对原锁执行 immutable 安装实际以 `YN0028` 退出 1，且未改写原锁。
4. 原产物核验只检查清单中已有文件，加入一个未列出的缓存依赖文件仍可通过。纯构建缓存需要精确文件集合核验；已安装目录仍必须允许个人插件和数据，二者不能共用一条无条件拒绝新增文件的规则。

NTQQ 和 OneBot11 的构建及部署依赖原本已使用各自的 `npm ci`，继续保留其锁及共享 SDK/Cordis 对象策略。

## 冻结输入与构建流程

`patches/llbot/dependencies/` 保存修正的 `yarn.lock`、首次生成的 `webui.package-lock.json` 和 `lock-inputs.json`。上游 `vendor/` 文件保持原字节；只在独立构建副本应用两份锁。

输入契约绑定 core manifest、全部实际 workspace manifest、上游原锁、Yarn 配置、WebUI manifest，以及 NTQQ/OneBot 的 manifest 和锁。它同时绑定 Node 24.22.3、Yarn 4.18.0、npm 11.19.1。源输入、工作区成员或未审配置变化时，安装停止并要求重新生成、审查锁；不会在用户安装期间自动修正锁或回退到松散安装。

构建顺序是：

1. 在计划、缓存复用和 staging 时验证契约，生成参与 `buildId` 的依赖输入指纹。
2. 核对实际 Node/npm/Yarn 版本。Yarn 只读取临时随机文件名下、与已审 core 配置逐字节一致的副本，隔离上层目录与用户目录的 Yarn 配置；另外禁止隐式 `.env.yarn` 注入，npm 使用临时空 user/global 配置。所有进程环境覆盖均在结束时恢复，精确保留原来的缺失、空串和非空值，临时配置随即清理。在 core 执行 `yarn install --immutable --mode=skip-build`，明确跳过会调用无锁 npm 的根 postinstall。
3. 在 WebUI 目录使用受管 Node 的 npm CLI 执行 `npm ci --ignore-scripts --include=dev --include=optional --include=peer --no-audit --no-fund`。
4. 保留平台 optional 包，实际运行 esbuild，再执行原 `yarn build` 与 `yarn build-webui`。原 build 先编译 SDK；builtin CSS 构建也要使用已安装的 WebUI 依赖。不得用 `yarn rebuild` 补跑安装脚本，否则可能重新执行根 postinstall。
5. 继续原 NTQQ/OneBot 的锁定构建、本地 NTQQ 绑定和宿主共享模块检查。在依赖安装后及最终发布构建记录前核对所有受管输入字节。
6. 构建记录保存依赖证明。复用纯构建缓存时核对该证明、产物散列与完整文件集合；缺少证明、锁变动、文件缺失或额外依赖文件均不能当作已冻结的成功构建。已安装目录的个人文件保护逻辑不变。

对应实现：[依赖契约](../../tools/suite/llbot_dependencies.py)、[构建计划与 staging](../../tools/suite/source_build.py)、[源码构建器](../../tools/suite/QPetSourceBuild.psm1)。

## 真实锁生成记录

固定 Yarn 的官方包按 `components.lock.json` 中的 SHA-512 核验后使用；没有全局安装工具或修改用户包配置。core 从原锁执行真实 `install --mode=update-lockfile`，保留的 resolution/version 没有变化，没有新增 resolution，只去掉旧 workspace 依赖及 21 个无引用 resolution。锁项由 239 变为 218。

WebUI 原先无锁，使用全新目录、固定 npm、禁用安装脚本生成完整 v3 锁，包含 106 个 packages 项。其首次冻结的真实解析包括 React/React DOM 19.3.1、Vite 8.4.0、TypeScript 7.0.2、Tailwind 4.3.5；不能称为与旧无锁安装完全相同的依赖树。

| 文件 | SHA-256 |
| --- | --- |
| core 审定 Yarn 锁 | `6f736620d541f6c6377afc4dd53e2e61d77d0c26797f6925e058fce41e1d8509` |
| WebUI 审定 npm 锁 | `36a08082a4a77d8960fea2929ede1565ac37eb3e4ef06db607775a6f3ed0ad59` |

Yarn 4.18 对带平台条件的包不将 checksum 写入锁；本次没有伪造这些值。Linux 验证同时取得了固定 Windows x64 的 esbuild、Rolldown、TypeScript 和 Lightning CSS 包，但下载成功不能代替 Windows 原生执行。Windows 完整套件必须实际证明 frozen 安装后锁字节不变、编译和运行通过。

## 验证门槛

已执行的真实包管理器负例：原 stale Yarn 锁被 `YN0028` 拒绝；WebUI 将 React 声明临时改成 19.2.7 后，`npm ci` 以 `EUSAGE` 拒绝已锁的 19.3.1。两项失败都没有修改锁。测试结束恢复原输入。

锁生成后的 Linux 验证包括重复 immutable/ci 安装、实际完整 core 构建、SDK 编译及 WebUI TypeScript/Vite 构建；两份锁前后散列不变。最终生产函数 `Invoke-QPetSuiteLlbotFrozenBuild` 也在独立 staging 实际完成上述操作，生成五项必需产物，验证依赖指纹 `068bcd878222106c927e344cd5824a715913344652523d309dfd4a22f0a256cb`，清理临时配置并精确恢复环境；其父目录含 `enableNetwork:false` 的普通 Yarn 配置，未影响受管安装。

Python 源码构建测试共 85 项通过，其中本项新增 21 项。PowerShell 新增 LLBot 边界 99 项断言及完整安装器边界通过。上游维护回归 300 项（Linux 298 通过、2 项 Windows 专用跳过），套件发布等回归 30 项全部通过，包括实际 PowerShell 打包检查。独立复核先复现后关闭了硬链接 staging 回写 vendor、staging/祖先配置绕过、`.env.yarn` 重新注入环境，以及缺失环境变量被恢复为空串的问题。首次生产构建因测试工作区 ENOSPC 中断，清理本轮可重建产物后重试成功，未将中断算作成功。

候选自身仍须通过未削弱的完整 Windows suite 和独立来源证明；不得借用基线 128adb7 的成功关闭新修复。精确候选与合并后的 CI 链接、结论记录于本次 PR 和既有周报页面，避免为补记结果而反复改变已验收源码。

维护者本地回归入口：

```sh
python tools/suite/llbot_dependencies.py plan .
python -m unittest discover -s tools/suite/tests -p 'test_llbot_dependencies.py' -v
python -m unittest discover -s tools/suite/tests -p 'test_source_build.py' -v
```

PowerShell 安装器边界入口仍为 `tools/tests/suite-installer.tests.ps1`。完整 Windows 安装验证 core/SDK/WebUI/NTQQ/OneBot 真实产物、LLBot 管理端与模块导入，并继续 OneBot 回环契约、三组件协作、个人数据保留、失败回退和搬迁检查。

## 后续更新与回滚

正常上游业务代码更新若依赖输入未变，可以沿用此契约。任一 manifest、工作区、原锁或配置变化，需要在隔离副本中使用对应固定工具重新生成锁，审查版本与 integrity 差异、更新输入摘要，再通过候选完整验证。不要把 immutable 失败变成 `--no-immutable` 重试；也不要在安装时生成新锁作为成功条件。

本项变更只写源码、构建副本和构建记录。构建失败时不发布成功 build.json、不切换当前用户代次。仓库回滚通过普通 revert PR 撤回本项提交，并重新验证；不强推 main，不删除用户数据或已有个人扩展。分支删除仍独立等待用户对当时精确归档清单的确认；新的修复分支不属于此前 19 分支清单。

这项修复不宣称全部 Q-PET 依赖逐字节可复现。Python 传递依赖与构建后端、既有 Python 缓存身份、产物环境/时间戳以及两次干净构建的产物比较继续单列。旧 `SourceMode=Release` 的官方预编译核心和插件安装兼容路径也不属于此 Vendor 构建证明；不能将本项结论扩大为所有安装模式。

官方依据：[Yarn install](https://yarnpkg.com/cli/install/)、[Yarn 配置](https://yarnpkg.com/configuration/yarnrc)、[npm ci v11](https://docs.npmjs.com/cli/v11/commands/npm-ci/)。
