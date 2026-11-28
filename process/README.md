# Q-PET 制作与验收记录

## 素材从哪里来

Codex 原生角色的 73 个有效帧包含 16 向视线。八组互动各有四张姿势原稿。高清包为这 105 个姿势逐个保留透明通道、原始比例和脚底位置，并提供四档 WebP。桌宠运行时按实际绘制像素选档。原稿、姿势注册脚本、原生图集和 Cubism 网格工程均在仓库内。[动作原稿](../art/sources/poses/) · [视线原稿](../art/sources/gaze/) · [原生资源](../pets/q-pet/) · [模型工程](../tools/model/)

4K 重建使用两次本机 Real-ESRGAN AnimeVideo V3 推理。CPU 和 CUDA 可用时都能构建。权重从原作者发行页下载，脚本校验其 SHA-256。动态姿势另外使用 OpenCV 的双向稠密光流追踪，共用 1,221 个顶点与 2,304 个三角形。渲染器先移动网格上的头发、五官、手臂和道具，再合成颜色与透明度。显卡支持 BC3 时可直接读取预制纹理，减少第一次换动作时解码大图的等待。[超分脚本](../tools/build-hd-poses.py) · [位移构建](../tools/build-motion-grid.py) · [GPU 压缩](../tools/build-gpu-textures.py) · [全量高清资源](../art/hd/)

## 本机重建

开发机需有 Python、PyTorch、Pillow、NumPy、SciPy、OpenCV。导出视频另需 FFmpeg。运行已安装的桌宠只需安装说明中列出的依赖。

~~~powershell
python tools/fetch-hd-weights.py .cache/realesr-animevideov3.pth
python tools/build-hd-poses.py .cache/realesr-animevideov3.pth
python tools/build-motion-grid.py
python tools/build-gpu-textures.py
python tools/build-qq-stickers.py
python tools/verify-hd-poses.py
python tools/verify-motion-grid.py
python tools/export-motion.py previews/motion-4k60.mp4 --gesture coffee --preview previews/motion.webp
~~~

视频导出默认使用 NVIDIA HEVC 编码，也可指定 `--encoder libx265`。4K 演示包含从待机进入动作、动作内部关键姿势和回到待机的完整过程。[4K 60 FPS 样片](../previews/motion-4k60.mp4) · [浏览器预览](../previews/motion.webp) · [原图与 4K 面部对照](../previews/hd-comparison.png)

## 桌面、模型与 QQ 验收

在仓库根目录运行以下命令。`$licensedCore` 指向你本机获授权的官方 Cubism Web Core。测试使用临时的会话、模型凭据与 OneBot 网关；实机验证摘要单列在记录中。

~~~powershell
dotnet publish panel/QPet.Panel.csproj -c Release --no-self-contained -o panel/bin/verify
$dll = (Resolve-Path panel/bin/verify/QPet.Panel.dll).Path
node --test desktop/window-geometry.test.cjs
python panel/tests/desktop_window.py $dll --scratch panel/bin/window-test
python tools/verify-motion.py $dll --core $licensedCore --scratch panel/bin/motion-test
python panel/tests/tasks.py $dll --scratch panel/bin/task-test
python panel/tests/provider_import.py
python panel/tests/providers_e2e.py $dll --scratch panel/bin/provider-test
python panel/tests/qq_companion.py $dll --scratch panel/bin/qq-test
python panel/tests/social.py $dll --scratch panel/bin/social-test
python panel/tests/agents.py $dll --scratch panel/bin/agent-test --agent both
dotnet run --project panel/tests/CoreChecks/CoreChecks.csproj
python tools/file-checksums.py
~~~

窗口测试用四个合成会话复现任务卡、滚动长命令和完整列表，另加载 58 项验证面板。4K 测试在真实 Electron 和 WebGL 中检查 3840×4160 绘制缓冲区、显卡完成的帧数、姿势网格、透明度与连续切换。运行后在指定的临时目录生成截图和 JSON。发布校验表覆盖 Git 跟踪的程序、素材、测试和制作记录。[窗口测试](../panel/tests/desktop-window.cjs) · [4K 测试](../panel/tests/motion-4k.cjs) · [本次验收](verification.json) · [文件校验表](../SHA256SUMS.txt)

## 设计取舍与回退

- Windows 外观升级先复现原先小窗口截断右侧文字的问题。修复后，任务卡和角色各有独立宽度，调整窗口边界时保留角色锚点。大小滑块、滚轮、手柄、跨屏拖动及恢复旧配置共用当前屏幕上限。
- 单纯叠化曾经保住了角色的不透明度，肢体仍会跳姿势。新网格使用同一顶点对应所有姿势。快速连续操作等当前过渡到达端点再接下一个。减少动效开关仍可用。
- 模型导入使用 CC Switch 只读快照与逐项配置指纹。真实验证从空接口目录开始，经过导入、选中 pi 与 glm-5.4、获取模型列表、保存并回答测试题。接口失效时界面显示原因，清空和重装可再次导入。
- QQ 用各群独立的有界队列，授权群与本人私聊分别判断。一个群等待模型或发送回执时，另一群仍可接话。群主动话题只从那个群的近期卡提炼。最近卡、只读档案与外部发送分别验收。
- 更新可切回同一仓库的旧提交重新安装。个人养成、设置和记忆保存在本机数据目录。授权由上游管理的 Core 和服务凭据在本机配置。[上游与素材授权](../CREDITS.md)

## 过程档案

历史目录保存早期窗口复现、方向检查、语音测试、说明文件迁移脚本以及核对过的 Real-ESRGAN 源文件。历史脚本对应当时的工作目录与版本；当前版本的复验入口见上文。独立审查记录保留了各阶段的原始分工、模型、输入输出统计、失败和修订意见。[历史文件及散列](history/inventory.json) · [独立工程审查过程](review/lane-history.json) · [QQ 上游取证](qq-upstreams.json) · [完整测量](measurements/)
