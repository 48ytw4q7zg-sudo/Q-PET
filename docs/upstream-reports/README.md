# 每周上游报告

工作流 `Maintain integrated upstream sources` 在每周一 11:17（Asia/Singapore，UTC 03:17）运行，也支持手动检查。GitHub 调度可能延迟。规则报告不依赖模型 Key；应用内可用已保存的模型 API 补充摘要，风险和验证项仍由规则决定。

覆盖 LLBot、NTQQ、OneBot11、AstrBot、MaiBot、MaiBot OneBot 适配器，以及 LLBot/MaiBot 的独立文档仓库。每项记录固定来源、release/tag、默认分支的精确提交、关注路径、影响范围、风险理由、原始链接和具体验证项。未知、截断或离线不会写成兼容成功。

每周文件名为 `YYYY-Www.md`，按 Asia/Singapore 的 ISO 周编号。自动工作流把文件与 JSON 写入仓库的 `refs/notes/qpet-upstream-status`，保留历史周报，不为每份报告新建源代码分支。工作流摘要和条件提醒 issue 提供该不可变报告提交的直接链接。当前目录的 README 是主分支入口；具体周报查看这些报告链接。

有潜在影响或证据缺口时，同一周使用一个提醒 issue；内容不变不重复创建，内容变化更新原 issue。模型与上游文本不得决定风险等级、执行命令或选择更新来源。规则报告本身不代表构建、契约测试或本机升级已通过。

旧的六来源 Markdown 仍按原 UTC 周键校验并保留原始字节；新报告按新加坡时间编号。旧通知标记会迁移到同一个可信机器人 issue，新旧标记对应多个 issue 时停止写入。正文格式、Git blob 哈希、机器人固定身份和来源链接均须核验。

维护者可在 Actions 手动运行 `check` 查看报告，或运行 `update` 准备源码候选。候选只有通过整套 Windows/Linux 安装、运行和契约检查才可合入；更新到用户本机仍需在应用中检查并确认预览。
