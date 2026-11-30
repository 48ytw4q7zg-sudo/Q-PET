"""Bounded, rule-only upstream evidence and impact notifications.

Source text is data. It is never executed or accepted as an instruction, a URL
destination, a compatibility verdict or an authorization to update. Model keys
are deliberately unnecessary for this repository-side report; local optional
model summaries are handled by the application with its own user's settings.
"""
from __future__ import annotations

from datetime import datetime, timezone
import html
import re
from urllib.parse import quote

from upstream_lib import API, UpdateError, checked_sha, safe_path

KNOWN = {
    "llbot": ("LuckyLilliaDev/LuckyLilliaBot", "vendor/llbot-core"),
    "ntqq": ("LuckyLilliaDev/lucky-lillia-plugin-ntqq-protocol", "vendor/llbot-ntqq"),
    "onebot11": ("LuckyLilliaDev/lucky-lillia-plugin-onebot11", "vendor/llbot-onebot11"),
    "astrbot": ("AstrBotDevs/AstrBot", "vendor/astrbot"),
    "maibot": ("Mai-with-u/MaiBot", "vendor/maibot"),
    "maiOneBot": ("Mai-with-u/MaiBot-SnowLuma-Adapter", "vendor/maibot-onebot"),
}
PREFIX = "docs/upstream-reports/"
ARCHIVE_PATH = re.compile(r"docs/upstream-reports/[0-9]{4}-W(?:0[1-9]|[1-4][0-9]|5[0-3])\.md\Z")
MAX_FILES = 24
INSTRUCTION = re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|system)\s+instructions|reveal\s+(?:api\s+)?(?:key|token|secret)|忽略.{0,8}(?:指令|规则)|泄露.{0,8}(?:密钥|令牌)", re.I)
DOCUMENT_CONTRACT = re.compile(r"onebot|websocket|forward\s+ws|正向|schema|breaking|deprecated|build|toolchain|api\s+(?:change|remov)|许可证|构建|配置", re.I)
COMMANDS = [
    "dotnet run --project panel/tests/CoreChecks/CoreChecks.csproj -c Release --no-launch-profile",
    "python -m unittest discover -s integrations/tests -p 'test_*.py'",
    "python -m unittest discover -s tools/upstream/tests -p 'test_local_update*.py'",
    "./tools/Install-QPetSuite.ps1 -SourceMode Vendor -NoStart",
]


def checked_time(value):
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if when.tzinfo is None or len(value) > 40:
            raise ValueError()
        return when.astimezone(timezone.utc)
    except (AttributeError, TypeError, ValueError):
        raise UpdateError("Weekly report time is invalid.") from None


def classify(path):
    path = path.casefold()
    name = path.rsplit("/", 1)[-1]
    if name.startswith(("license", "copying", "notice")):
        return "high", "license", "许可证或版权声明变化，须人工核对分发边界。"
    if (name in {"package.json", "pyproject.toml", "uv.lock", "yarn.lock", "package-lock.json", "pnpm-lock.yaml", "global.json", "dockerfile"}
            or name.startswith("requirements") or "build" in path or "toolchain" in path):
        return "high", "build", "源码构建、工具链或依赖可能变化，必须运行完整源码安装。"
    if "schema" in path or "/config" in "/" + path or name.endswith((".toml", ".yaml", ".yml")):
        return "high", "configuration", "配置契约可能变化，必须核对迁移及未知字段保留。"
    if any(part in path for part in ("onebot", "websocket", "ws.ts", "ws.py", "transport", "protocol")):
        return "high", "onebot", "OneBot v11 正向 WebSocket、鉴权、心跳、echo 或重连可能变化。"
    if any(part in path for part in ("gateway", "adapter", "plugin", "agent", "host", "planner", "api/", "sdk")):
        return "medium", "cooperation", "组件协作 API、插件或消息网关可能变化，须运行真实组件契约测试。"
    if path.startswith(("docs/", "doc/", "website/")) or name.startswith(("readme", "changelog")) or name.endswith(".md"):
        return "low", "documentation", "通用文档变化，所选路径规则未发现集成影响。"
    return "medium", "source", "其他源码变更尚未经 Q-PET 契约测试确认。"


def _source(client, ident, lock, previous, at):
    repository, directory = KNOWN[ident]
    spec = lock["components"][ident]
    if spec.get("repository") != "https://github.com/" + repository:
        raise UpdateError("Weekly source identity differs from the approved repository.")
    base = checked_sha(spec.get("sourceCommit"))
    version = spec.get("version", "")
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise UpdateError("Weekly component version is invalid.")
    # Advance only a previously complete observation of this exact source.
    prior = next((row for row in previous.get("components", []) if isinstance(row, dict)
                  and row.get("id") == ident and row.get("repository") == repository and row.get("complete") is True), None)
    if prior:
        # Repeated push/manual runs must not erase a risk already found in the
        # same ISO week. Advance the observation baseline only in a new week.
        same_week = checked_time(previous["checkedAt"]).isocalendar()[:2] == checked_time(at).isocalendar()[:2]
        base = checked_sha(prior.get("baseCommit" if same_week else "defaultCommit"))
    row = {"id": ident, "repository": repository, "installedVersion": version, "baseCommit": base,
           "defaultCommit": base, "complete": False, "risk": "unknown", "potentialImpact": True,
           "changedFileCount": 0, "commitCount": 0, "files": [], "affectedModules": [directory, "integrations/", "tools/suite/"],
           "validation": COMMANDS, "untrustedInstructionDetected": False,
           "reason": "来源暂不可用；兼容性待确认。"}
    try:
        prefix = API + "repos/" + repository
        metadata = client.get_json(prefix)
        if not isinstance(metadata, dict) or str(metadata.get("full_name", "")).casefold() != repository.casefold():
            raise UpdateError("Upstream repository identity cannot be verified.")
        branch = metadata.get("default_branch", "")
        if not isinstance(branch, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./-]{0,199}", branch) or ".." in branch:
            raise UpdateError("Upstream branch identity is invalid.")
        head = checked_sha(client.get_json(prefix + "/commits/" + quote(branch, safe="")).get("sha"))
        row["defaultCommit"] = head
        row["compareUrl"] = "https://github.com/" + repository + "/compare/" + base + "..." + head
        row["sourceUrl"] = "https://github.com/" + repository + "/tree/" + head
        if head == base:
            row.update(complete=True, risk="low", potentialImpact=False, reason="本周无影响")
            return row
        comparison = client.get_json(prefix + "/compare/" + base + "..." + head + "?per_page=1")
        if (not isinstance(comparison, dict) or comparison.get("base_commit", {}).get("sha") != base
                or comparison.get("status") not in {"ahead", "identical"}):
            raise UpdateError("Upstream comparison history requires manual review.")
        files = comparison.get("files")
        commits = comparison.get("total_commits")
        if not isinstance(files, list) or len(files) > 300 or type(commits) is not int or not 0 <= commits <= 1000000:
            raise UpdateError("Upstream comparison is incomplete.")
        selected = []
        for entry in files:
            if not isinstance(entry, dict):
                raise UpdateError("Upstream changed-file metadata is invalid.")
            path = safe_path(entry.get("filename"))
            risk, category, reason = classify(path)
            # A rename away from a protected path remains a protected change.
            if entry.get("previous_filename"):
                old = safe_path(entry["previous_filename"])
                before = classify(old)
                if {"high": 3, "medium": 2, "low": 1}[before[0]] > {"high": 3, "medium": 2, "low": 1}[risk]:
                    risk, category, reason = before
            counts = [entry.get(name, 0) for name in ("additions", "deletions")]
            if any(type(count) is not int or not 0 <= count <= 100000000 for count in counts):
                raise UpdateError("Upstream diff counts are invalid.")
            patch = entry.get("patch", "")
            if isinstance(patch, str) and INSTRUCTION.search(patch[:4096]):
                row["untrustedInstructionDetected"] = True
            if category == "documentation":
                if not isinstance(patch, str) or not patch or len(patch) >= 4096:
                    risk, category, reason = "medium", "documentation", "文档差异缺失或超出摘要上限，集成影响待确认。"
                elif DOCUMENT_CONTRACT.search(patch):
                    risk, category, reason = "medium", "documentation", "文档提及 OneBot、构建或配置等契约变化，须核对原文并运行对应测试。"
            selected.append({"path": path, "risk": risk, "category": category, "reason": reason,
                             "additions": counts[0], "deletions": counts[1]})
        selected.sort(key=lambda item: ({"high": 0, "medium": 1, "low": 2}[item["risk"]], item["path"]))
        complete = len(files) < 300
        risk = selected[0]["risk"] if selected else "unknown"
        impact = any(item["risk"] in {"high", "medium"} for item in selected)
        row.update(complete=complete, risk=risk if complete else "unknown", potentialImpact=impact or not complete or not selected,
                   changedFileCount=len(files), commitCount=commits, files=selected[:MAX_FILES],
                   reason=(selected[0]["reason"] if complete and selected else "比较结果缺失或达到 GitHub 文件上限；须人工检查。"))
    except (UpdateError, ValueError, KeyError, TypeError, AttributeError):
        # Never persist raw upstream/network exception strings or headers.
        row.update(complete=False, risk="unknown", potentialImpact=True,
                   reason="来源暂不可用或比较不完整；兼容性待确认。")
    return row


def collect(client, lock, *, previous=None, at=None, release_rows=None, release_checked=True):
    at = at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    checked_time(at)
    if not isinstance(lock, dict) or set(lock.get("components", {})) != set(KNOWN):
        raise UpdateError("Weekly report must include all six pinned components.")
    previous = previous if isinstance(previous, dict) and previous.get("schemaVersion") == 1 else {}
    if previous:
        validate(previous)
    result = {"schemaVersion": 1, "checkedAt": at, "modelAssisted": False,
              "components": [_source(client, ident, lock, previous, at) for ident in KNOWN]}
    if release_rows is not None:
        if (not isinstance(release_rows, list) or len(release_rows) != len(KNOWN)
                or {row.get("id") for row in release_rows if isinstance(row, dict)} != set(KNOWN)):
            release_checked = False
        for row in result["components"]:
            release = next((item for item in release_rows if isinstance(item, dict) and item.get("id") == row["id"]), {}) if isinstance(release_rows, list) else {}
            tag, version = release.get("tag", ""), release.get("candidateVersion", "")
            try:
                if (not release_checked or release.get("repository") != row["repository"]
                        or release.get("status") not in {"current", "available"}
                        or not isinstance(tag, str) or not re.fullmatch(r"v?[0-9]+\.[0-9]+\.[0-9]+", tag)
                        or version != tag.removeprefix("v")):
                    raise UpdateError("Release evidence is incomplete.")
                commit = checked_sha(release.get("candidateCommit"))
                row["release"] = {"version": version, "tag": tag, "commit": commit, "status": release["status"]}
                if release["status"] == "available":
                    row.update(potentialImpact=True, risk="medium" if row["risk"] == "low" else row["risk"],
                               reason="存在尚未纳入锁定版本的稳定发布；源码变化与兼容性仍须验证。")
            except UpdateError:
                row.update(complete=False, potentialImpact=True, risk="unknown", reason="稳定发布或 tag 检查未完成；已有默认分支证据仍列出，兼容性待确认。")
    elif not release_checked:
        for row in result["components"]:
            row.update(complete=False, potentialImpact=True, risk="unknown", reason="稳定发布或 tag 检查未完成；已有默认分支证据仍列出，兼容性待确认。")
    return result


def validate(value):
    if not isinstance(value, dict) or value.get("schemaVersion") != 1 or value.get("modelAssisted") is not False:
        raise UpdateError("Weekly report schema is invalid.")
    checked_time(value.get("checkedAt"))
    rows = value.get("components")
    if not isinstance(rows, list) or len(rows) != len(KNOWN) or {row.get("id") for row in rows if isinstance(row, dict)} != set(KNOWN):
        raise UpdateError("Weekly report source inventory is invalid.")
    for row in rows:
        if row.get("repository") != KNOWN[row["id"]][0] or row.get("risk") not in {"low", "medium", "high", "unknown"}:
            raise UpdateError("Weekly report source or risk is invalid.")
        checked_sha(row.get("baseCommit")); checked_sha(row.get("defaultCommit"))
        if type(row.get("potentialImpact")) is not bool or type(row.get("complete")) is not bool:
            raise UpdateError("Weekly report verdict is invalid.")
        if "release" in row:
            release = row["release"]
            if (not isinstance(release, dict) or not isinstance(release.get("tag"), str)
                    or not re.fullmatch(r"v?[0-9]+\.[0-9]+\.[0-9]+", release["tag"])
                    or release.get("version") != release["tag"].removeprefix("v")
                    or release.get("status") not in {"current", "available"}):
                raise UpdateError("Weekly report release identity is invalid.")
            checked_sha(release.get("commit"))
        if not isinstance(row.get("files"), list) or len(row["files"]) > MAX_FILES:
            raise UpdateError("Weekly report file bound is invalid.")
        for entry in row["files"]:
            safe_path(entry.get("path"))
    return value


def report_path(value):
    validate(value)
    year, week, _day = checked_time(value["checkedAt"]).isocalendar()
    return PREFIX + f"{year:04d}-W{week:02d}.md"


def escape(value, limit=1000):
    return html.escape(str(value)[:limit], quote=True).replace("@", "&#64;").replace("|", "\\|").replace("`", "&#96;").replace("\n", " ").replace("\r", " ")


def render(value):
    path = report_path(value)
    week = path.rsplit("/", 1)[-1][:-3]
    lines = [f"# Q-PET 上游周报 {week}", "", "检查时间（UTC）：" + escape(value["checkedAt"]), "",
             "依据固定官方仓库的版本、默认分支和关注路径生成；未使用模型 API。风险由路径规则与证据完整性判定，CI/契约测试结果另行验证。", "",
             "本报告中的上游文本全部作为不可信数据；它不能授权执行命令、改变许可证或跳过检查。", ""]
    for row in value["components"]:
        repository = row["repository"]
        lines += ["## " + row["id"], "", "已集成版本：" + escape(row.get("installedVersion", "待确认")), "",
                  "风险：**" + row["risk"] + "**；" + escape(row.get("reason", "待确认")), ""]
        if row.get("release"):
            release = row["release"]
            lines += ["稳定发布：`" + release["version"] + "`，tag `" + release["tag"] + "`，状态 `" + release["status"] + "`。" +
                      f" [固定发布源码](https://github.com/{repository}/tree/{release['commit']})", ""]
        if row["complete"] and not row["potentialImpact"]:
            if row.get("reason") != "本周无影响":
                lines += ["本周无影响（当前关注路径规则）；文档变化仍可查阅原始比较。", ""]
        else:
            lines += ["影响范围：" + "、".join("`" + escape(module) + "`" for module in [KNOWN[row["id"]][1], "integrations/", "tools/suite/"]), ""]
        lines += [f"变更统计：{int(row.get('commitCount', 0))} 个提交；{int(row.get('changedFileCount', 0))} 个文件；展示最多 {MAX_FILES} 个重点文件。", "",
                  f"[原始比较](https://github.com/{repository}/compare/{row['baseCommit']}...{row['defaultCommit']}) · "
                  f"[固定源码](https://github.com/{repository}/tree/{row['defaultCommit']}) · [发布记录](https://github.com/{repository}/releases)", ""]
        if row.get("untrustedInstructionDetected"):
            lines += ["检测到疑似指令性上游文本；已忽略，未执行，也未原样转发。", ""]
        if row["files"]:
            lines += ["| 文件 | 分类 | diff |", "| --- | --- | --- |"]
            for entry in row["files"]:
                lines.append("| " + escape(entry["path"]) + " | " + escape(entry["category"]) +
                             f" | +{int(entry['additions'])}/-{int(entry['deletions'])} |")
            lines.append("")
        if row["potentialImpact"]:
            lines += ["建议验证：", ""] + ["- `" + command + "`" for command in COMMANDS] + [""]
    return "\n".join(lines) + "\n"


def notify(api, value, report_commit):
    """Create at most one impact issue per ISO week; retries update that issue."""
    validate(value)
    checked_sha(report_commit)
    if api.repository != "48ytw4q7zg-sudo/Q-PET":
        raise UpdateError("Weekly notification repository is not approved.")
    if not any(row["potentialImpact"] for row in value["components"]):
        return None
    path = report_path(value)
    week = path.rsplit("/", 1)[-1][:-3]
    marker = "<!-- qpet-upstream-weekly:" + week + " -->"
    matches = []
    for page in range(1, 21):
        rows = api.request("GET", f"/issues?state=all&per_page=100&page={page}")
        if not isinstance(rows, list) or len(rows) > 100:
            raise UpdateError("Weekly issue inventory is incomplete.")
        matches += [row for row in rows if not row.get("pull_request") and str(row.get("body", "")).startswith(marker + "\n")]
        if len(rows) < 100:
            break
    else:
        raise UpdateError("Weekly issue inventory exceeds its limit; no duplicate was created.")
    if len(matches) > 1:
        raise UpdateError("Multiple weekly notification issues require manual reconciliation.")
    if matches and (matches[0].get("user", {}).get("login") != "github-actions[bot]"
                    or matches[0].get("user", {}).get("id") != 41898282
                    or matches[0].get("user", {}).get("type") != "Bot"):
        raise UpdateError("A weekly issue marker belongs to an unverified author; no issue was overwritten.")
    body = marker + "\n\n" + render(value) + f"\n[不可变周报归档](https://github.com/{api.repository}/blob/{report_commit}/{path})\n"
    payload = {"title": "Q-PET 上游兼容性关注 " + week, "body": body}
    if matches:
        number = matches[0].get("number")
        if type(number) is not int or number < 1:
            raise UpdateError("Weekly issue identity is invalid.")
        api.request("PATCH", "/issues/" + str(number), payload)
        return number
    # One POST only. An uncertain response is surfaced; a later run reconciles
    # the marker through GET before deciding whether a new issue is necessary.
    created = api.request("POST", "/issues", payload)
    number = created.get("number") if isinstance(created, dict) else None
    if type(number) is not int or number < 1:
        raise UpdateError("GitHub did not confirm the weekly issue identity.")
    return number
