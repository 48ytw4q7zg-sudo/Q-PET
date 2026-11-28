# Q-PET

Q-PET 是 Codex 里的蓝发鲸鱼伙伴。工作时打开笔记，等待时捧起咖啡，验收时合掌微笑，任务受阻时睁大眼睛。移动鼠标时，角色有 16 个视线方向。

![Q-PET 的四种任务状态](previews/states.gif)

## 安装到 Codex

把 `pets/q-pet/` 整个目录复制到当前用户的 `~/.codex/pets/`。安装后的两个文件为 `~/.codex/pets/q-pet/pet.json` 和 `~/.codex/pets/q-pet/spritesheet.webp`。

本机 Windows 桌面端的入口是 **设置 → 迷你界面和智能伙伴 → 我的智能伙伴 → 刷新**。选中 **Q-PET**，点击 **显示迷你界面** 即可打开浮窗。按钮变为 **隐藏 Mini** 时，浮窗已打开。Windows 默认快捷键为 **Win + Alt + P**。 [OpenAI 宠物说明](https://learn.chatgpt.com/docs/pets)

## 动作资源

| 文件 | 内容 |
| --- | --- |
| `pets/q-pet/spritesheet.webp` | 1536 × 2288 无损透明图集。9 行状态动画共 57 格，另有 16 格视线姿势 |
| `art/gestures.webp` | 8 组动作，每组 4 个不同姿势，供查看和二次编排 |
| `previews/states.gif` | 从安装图集直接提取的工作、等待、验收和受阻动画 |
| `previews/actions.png` | 打盹、伸懒腰、喝咖啡、打开笔记、吃小鱼干、害羞微笑、玩魔方和惊讶回神 |

Codex 按宿主事件播放原生图集。下表按零起始行号列出四组已编入的姿势，每组使用动作素材中的四个原始帧。

| Codex 状态 | 安装图集行 | 动作素材行 | 动作 |
| --- | --- | --- | --- |
| 受阻 `failed` | 5 | 7 | 惊讶回神 |
| 等待 `waiting` | 6 | 2 | 喝咖啡 |
| 工作 `running` | 7 | 3 | 打开笔记 |
| 验收 `review` | 8 | 5 | 害羞微笑 |

其余四组姿势收在动作素材中，可供后续编排。 [全部动作预览](previews/actions.png) · [六个上游参考和素材署名](CREDITS.md)
