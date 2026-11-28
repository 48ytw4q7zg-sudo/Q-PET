from pathlib import Path

repo=Path(__file__).resolve().parents[1]/'Q-pet'
def rewrite(path,func):
    p=repo/path;p.write_text(func(p.read_text('utf-8')),encoding='utf-8',newline='\n')
def readme(text):
    lines=text.splitlines()
    for i,line in enumerate(lines):
        if 'Python 和 Rust 用于开发复验' in line:
            lines[i]=line.replace('Python 和 Rust 用于开发复验、重建素材。','一键导入及使用 CC Switch 接口需要 Python 3.11 或更新版本。角色素材已预制，日常运行无需 PyTorch。')
        elif '点击对话栏的 **设置**' in line:
            lines[i]=line.replace('点击对话栏的 **设置**，或右键托盘图标选 **Agent、记忆与启动设置**','左击角色头部或右击角色，选择 **设置**，也可从托盘打开 **伙伴、记忆与启动设置**')
        elif '安装器自动匹配本机 pi' in line:
            lines[i]=line[:line.index('**获取模型列表**')]+'从本机 CC Switch 一键导入 Codex、pi、Claude 的服务配置，按来源切换。后端按已选配置取凭据、刷新模型并测试真实回答 |'
        elif '可见时最高 24 FPS' in line:
            lines[i]=line.replace('可见时最高 24 FPS，减少动效时最高 8 FPS，隐藏时暂停绘制','动作切换经过至少 30 个连续合成步骤，随显示器刷新。空闲降频，隐藏时暂停，开启减少动效可关闭过渡')
        elif line.startswith('随库预设 '):
            lines[i]='进入 **连接与记忆 → 一键导入 CC Switch 配置 → 使用所选接口**。三个来源的配置一次列出。选定接口后，可直接用原有模型，也可点 **获取模型列表**。选中模型后点 **测试所选模型回答**，启用实时模型并保存，可在对话中使用。首次导入优先采用已有 pi 配置中的 **glm-5.4**。只有你点测试或实际交谈时才请求回答。'
        elif 'ZIP' in line and ('配置' in line or 'Secret' in line) and ('Secret' in line or '模型元数据' in line):
            lines[i]='Q-PET 从本机配置读取接口信息。新安装从空接口目录开始。CC Switch 持有凭据，浏览器和 Git 仓库只接触公开的程序与素材。'
        elif '模型选项为空' in line:
            lines[i]='- **模型选项为空。** 在「连接与记忆」先导入 CC Switch，再选可用接口并点「获取模型列表」。需原客户端登录的条目会显示原因。'
    text='\n'.join(lines)+'\n'
    target='## 三、上游分别做了什么，Q-PET 融合了什么'
    return text.replace(target,'''### D. 桌宠操作与画质

桌宠首次启动默认置顶，记住最后一次选择、位置和大小。按住角色可拖到屏幕任意位置或相邻显示器。滚轮缩放，角色菜单里也有大小滑块和拖动手柄。左击头部或右击角色可打开菜单，按 Esc 收起。系统托盘可以找回隐藏或移出视野的角色。Windows 安全桌面、锁屏和独占全屏由系统管理。

桌面分身与 Codex 内的本地面板共用 105 个高清姿势。73 帧来自原生角色与 16 向视线，32 帧来自八组互动。每个姿势有 384×416、960×1040、1920×2080 和 3840×4160 四档。素材由本机 PyTorch 和 Real-ESRGAN AnimeVideo V3 对已有角色超分，透明边缘与脚底位置保留。渲染器按角色的物理像素取最近的一档。Codex 自带浮宠继续使用宿主规定的 192×208 单格。超分方法、精确权重散列和预制结果均在仓库内。[超分构建脚本](tools/build-hd-poses.py) · [全部姿势清单](art/hd/poses.json)

进行中的 Codex、pi 和 Claude 本机任务按会话独立显示，桌宠最多显示两张任务卡，面板可查看完整的近期任务列表。可在设置里关闭任务感知。其他程序可把 JSONL 事件写入当前用户 Q-PET 数据目录的 activity 子目录，字段为 sessionId、agent、title、phase、tool 和 ISO 8601 timestamp。状态取 working、waiting、completed 或 failed。卡片读取本地日志，任务列表不进入对话模型。

'''+target)
def social(t):
    t=t.replace('同一个 Anthropic Messages 代理','选定接口')
    begin=t.index('使用 \x60anthropic-messages\x60')
    end=t.index('## 模拟复验',begin)
    t=t[:begin]+'''在「连接与记忆」点 **一键导入 CC Switch 配置**。Q-PET 只读当前用户的 CC Switch 数据库，按 Codex、pi、Claude 列出每个服务商。配置中的模型、上下文长度、输出上限、推理映射、输入类型和费率在本机解析。启用的 pi 配置有 glm-5.4 时优先选用它。只有原客户端能管理的 OAuth 登录项或不支持的协议会附上原因。

选中服务后点 **使用所选接口**。可使用导入的模型，也可点击 **获取模型列表** 动态刷新。**测试所选模型回答** 向已选模型发送一道简单算术题，测试结果带有模型名和它的实际回答。这个入口使用空记忆卡，测试结果不写入记忆或 QQ。日常启用时选好对话智能体和模型，再勾选「使用实时模型」并保存。

聊天支持 Anthropic Messages、OpenAI Responses 和 Chat Completions。所选接口会接收当前聊天范围必要的上下文。地址通常是本机代理，也可显式选用已导入的 HTTPS 服务。鉴权仅在本机后端解析。**清空本桌宠的接口配置** 可移除 Q-PET 的绑定、选项与模型目录缓存，关闭实时模型。CC Switch 的原始配置、记忆与养成进度独立保存。更新程序会保留现有绑定。新电脑需要先安装 Python 3.11 或更新版本，并准备好自己的 CC Switch 配置。

'''+t[end:]
    return t.replace('日常使用不依赖 Python','使用 CC Switch 接口时需要 Python 标准库')
rewrite('README.md',readme);rewrite('SOCIAL.md',social)
rewrite('CREDITS.md',lambda s:s+'''
## 高清姿势与桌面渲染

Q-PET 使用 Real-ESRGAN AnimeVideo V3 离线处理自有姿势。推理网络对应 Real-ESRGAN 提交 \x60a4abfb2979a7bbff3f69f58f58ae324608821e27\x60 的 SRVGGNetCompact，权重来自官方 v0.2.5.0 发布，SHA-256 为 \x60b8a8376811077954d82ca3fcf476f1ac3da3e8a68a4f4d71363008000a18b75d\x60。运行桌宠使用预制的透明 WebP。BSD-3-Clause 授权文本随源码提供，角色素材沿用本文件上方的署名和使用范围。[模型与发行记录](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0) · [上游许可证](sources/Real-ESRGAN-LICENSE.txt)
''')
