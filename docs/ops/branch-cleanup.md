# 分支归档与明确确认后删除

## 操作边界

`main` 是唯一默认分支。自动 push、PR 合并、上游维护结束事件只生成计划，任务令牌仅有仓库内容与 PR 读取权限；它们不能归档或删除分支。上游维护的合并步骤同样只提供后续清理计划。

实际删除必须分成三个独立步骤：**生成计划 → 创建并核验归档标签 → Q 确认精确清单后执行删除**。本文件描述流程，本身不构成任何分支的删除授权。不要把“已经合并”或一次旧确认当作后续新分支的授权。

只接受同时满足以下条件的分支：

- 完整提交历史已经成为确认时 `main` 的祖先；不会依靠时间戳、名字或相似 diff 判断。
- 不是 `main`，没有保护，没有任何开放 PR 引用它的 head 或 base。
- 当前分支 SHA、当前 `main` SHA 与确认文件完全一致。
- 已存在 `archive/<YYYY-MM-DD>/<原分支名>` 标签，而且读取结果直接指向被确认的同一个 commit SHA。

旧 `automation/upstream-status` 分支也遵守同一规则。报告迁入 notes 不等于已合入 main，不能据此自动删除其独有历史。清理程序不改写 notes、不迁移报告、不删除或改写任何标签，包括 release 标签。

## 1. 生成只读计划

打开 GitHub → **Actions → Clean merged branches → Run workflow**，分支选 `main`、`operation` 选 `plan`。自动事件也会生成相同计划。

运行摘要包含：

- 所有分支的保留理由；
- `mainCommit`；
- 待清理分支的 `name`、`sha` 与 `archiveTag`；
- `confirmationSha256`，即规范化 JSON 的 SHA-256。

从 artifact `branch-cleanup-plan` 下载 `cleanup-plan.json`。日期使用新加坡时间。计划内容、`main` 或分支有变化时重新生成并重新审核，不手工替换 SHA 后沿用旧确认。

## 2. 创建归档标签

检查计划后再次运行该 workflow，选择 `archive`，将完整 `cleanup-plan.json` 内容填入 `confirmation_plan`，摘要给出的 SHA-256 填入 `confirmation_sha256`。

这一步只创建标签，绝不删除分支。程序先检查整个清单，再对每个分支重新核验条件、调用 create-only API，并读回标签的完整 ref、object type 和 SHA。已存在且目标相同的标签可复用；目标不同、创建失败或读回失败都会停止，不会覆盖标签。

保存归档成功的运行链接，向 Q 展示**同一个 JSON 清单及摘要 SHA-256**，附上每个标签链接，并请求最终删除确认。未经这个确认，停在此处。

## 3. 执行已确认的删除

只有 Q 确认该精确清单后，才手动选择 `apply`，再次填写同一 JSON 与同一 SHA-256。工作流必须从 `main` 手动运行；自动事件即使误传 `--apply` 也会被程序拒绝。

开始删除前会检查全部目标与全部归档；任一条件不满足，整个批次在首个删除前停止。删除前还会逐项复核，并使用 Git 的精确分支 SHA lease。并发新提交会使删除失败，保留新提交。删除失败或条件变化后，不继续删除后续分支。

批次不是跨分支事务：如果前几项已成功、后续遇到并发变化，已删除项仍可从归档恢复；剩余项保留。查看运行摘要中的每项状态，然后重新生成计划。不要盲目重试旧授权。

## 命令行等价入口

先设置具有必要仓库权限的 `GH_TOKEN`，不要把令牌写进命令、清单或 Git。计划可保存到已忽略的 `.runtime` 目录：

```powershell
New-Item -ItemType Directory -Force .runtime/branch-cleanup | Out-Null
python tools/upstream/cleanup_branches.py --repo . --plan-output .runtime/branch-cleanup/cleanup-plan.json
```

归档和最终删除分开执行，`<摘要中的SHA-256>` 替换为生成器输出；最终删除命令须等 Q 确认后再运行：

```powershell
python tools/upstream/cleanup_branches.py --repo . --archive --confirmation-file .runtime/branch-cleanup/cleanup-plan.json --confirm-plan-sha256 <摘要中的SHA-256>
python tools/upstream/cleanup_branches.py --repo . --apply --confirmation-file .runtime/branch-cleanup/cleanup-plan.json --confirm-plan-sha256 <摘要中的SHA-256>
```

单独 `--apply`、没有确认文件、SHA-256 不匹配、重复 JSON 键、无效日期、计划包含 `main` 或改用了 release 标签都会拒绝操作。

## 回滚：从归档恢复分支

删除不会丢弃对应归档标签。先核对清单里的标签仍指向原 SHA，再在 GitHub 新建同名分支并选择该标签；如果同名分支已存在，保留现状，不覆盖。

命令行可使用 create-only GitHub refs API（示例值需替换为原清单中的实际值）：

```powershell
gh api repos/48ytw4q7zg-sudo/Q-PET/git/ref/tags/archive/<YYYY-MM-DD>/<分支名>
gh api --method POST repos/48ytw4q7zg-sudo/Q-PET/git/refs -f ref=refs/heads/<分支名> -f sha=<清单中的完整SHA>
```

创建成功后读回 `refs/heads/<分支名>` 验证完整 SHA。不 force push、不覆盖现存分支、不删除归档或发布标签；恢复只是把已有 commit 重新挂到 branch ref。

## 验证

```text
python -m unittest tools.upstream.tests.test_cleanup_branches
```

测试使用隔离的真实 Git bare remote，覆盖：无确认不得删除、自动事件不得写入、清单哈希、归档存在与完整 SHA 读回、标签冲突不可覆盖、整个批次预检、开放 PR/保护/main 变化、真实并发 push lease，以及独有报告历史不得被清理例外绕过。
