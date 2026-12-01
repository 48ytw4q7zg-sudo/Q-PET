"""Bounded, evidence-only upstream reports; no model key or upstream execution.

Run after source preparation and before publication. The report's risk and
validation commands are determined by local rules, never by an upstream text
instruction, a model response or a release's potentially misleading flag.
"""
from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import threading
import unicodedata
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener


class EvidenceError(RuntimeError):
    """A bounded public diagnostic, without response bodies or credentials."""


SHA = re.compile(r"[0-9a-f]{40}\Z")
STABLE = re.compile(r"v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)\Z")
SEMVER = re.compile(r"v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([A-Za-z0-9.-]+))?(?:\+[A-Za-z0-9.-]+)?\Z")
RISKS = {"low", "medium", "high", "unknown"}
MAX_MARKDOWN = 128 * 1024
REPORT_PREFIX = "docs/upstream-reports/"
REPORT_TIMEZONE = dt.timezone(dt.timedelta(hours=8), "Asia/Singapore")
RULES_VERSION = 2
MISSING_BASELINE = "没有已验证的比较基线或默认分支提交；本次记录不能证明没有变化。"
DOCUMENT_PATTERNS = (
    ("protocol", r"onebot|websocket|鉴权|认证|心跳|重连|echo|authenticat|authoriz|api[ _-]?token|forward[ _-]?ws"),
    ("configuration", r"schema|migrat|configuration|配置|迁移|数据库"),
    ("license", r"licen[cs]e|copyright|copyleft|许可证|授权"),
    ("build", r"build|toolchain|dependenc|构建|编译|依赖"),
)
SOURCES = (
    {"id": "llbot", "name": "LLBot", "repository": "LuckyLilliaDev/LuckyLilliaBot", "kind": "component", "documents": ("README.md",)},
    {"id": "ntqq", "name": "LLBot NTQQ", "repository": "LuckyLilliaDev/lucky-lillia-plugin-ntqq-protocol", "kind": "component", "documents": ("README.md",)},
    {"id": "onebot11", "name": "LLBot OneBot11", "repository": "LuckyLilliaDev/lucky-lillia-plugin-onebot11", "kind": "component", "documents": ("README.md",)},
    {"id": "astrbot", "name": "AstrBot", "repository": "AstrBotDevs/AstrBot", "kind": "component", "documents": (
        "docs/zh/dev/openapi.md", "docs/zh/dev/openapi-scopes.md", "docs/zh/platform/aiocqhttp.md", "docs/zh/deploy/astrbot/package.md")},
    {"id": "maibot", "name": "MaiBot", "repository": "Mai-with-u/MaiBot", "kind": "component", "documents": ("README.md",)},
    {"id": "maiOneBot", "name": "MaiBot OneBot adapter", "repository": "Mai-with-u/MaiBot-SnowLuma-Adapter", "kind": "component", "documents": ("README.md",)},
    {"id": "llbot-docs", "name": "LLBot 独立文档", "repository": "LuckyLilliaDev/LuckyLilliaDoc", "kind": "documentation", "documents": (
        "content/docs/config.mdx", "content/docs/develop.mdx")},
    {"id": "maibot-docs", "name": "MaiBot 独立文档", "repository": "Mai-with-u/docs", "kind": "documentation", "documents": (
        "zh/develop/plugin/message-gateway.md", "zh/develop/plugin/tools.md", "zh/manual/deployment/uv-tool.md", "zh/manual/adapters/qq-local-client.md")},
)
SOURCE_BY_ID = {source["id"]: source for source in SOURCES}
REPOSITORIES = {source["repository"] for source in SOURCES}
CATEGORY_PATTERNS = (
    ("license", r"(^|/)(licen[cs]e|copying|copyright|notice)([./_-]|$)|(^|/)licenses?(/|$)"),
    ("configuration", r"(^|[/_.-])(config(uration)?|settings|schemas?|migrations?)([/_.-]|$)"),
    ("database", r"(^|[/_.-])(db|database|alembic|migrations?)([/_.-]|$)"),
    ("protocol", r"onebot|websocket|(^|[/_.-])ws([/_.-]|$)|protocol|gateway|openapi|scope|receipt|(^|/)(files?|media)(/|[.])"),
    ("cooperation", r"plugin|session|host|sdk|api|cooperat|agent|maisaka|planner|reasoning|chat_loop|desktop_pet"),
    ("build", r"build|package|lock|requirements|pyproject|dependencies|dependency|toolchain|(^|/)uv[.]|deploy|(^|/)docker"),
    ("documentation", r"(^|/)(docs?|documentation)(/|$)|(^|/)(readme|changelog|changes|history)([.]|$)|[.]mdx?$"),
)
MAPPINGS = {
    "license": "THIRD_PARTY_NOTICES.md、third_party/licenses/",
    "configuration": "tools/suite/configure.py、deploy/components.lock.json、用户设置迁移",
    "database": "vendor/astrbot/、vendor/maibot/、用户数据库备份与迁移",
    "protocol": "panel/Social/QqBridge.cs、panel/Integration/CooperationHost.cs",
    "cooperation": "panel/Integration/CooperationHost.cs、各组件协作插件",
    "build": "tools/suite/source_build.py、deploy/components.lock.json",
    "documentation": "UPSTREAM-UPDATES.md、组件部署与接口验证说明",
    "source": "对应 vendor 源码、integrations/ 调用方及本地源码构建",
}
CHECKS = (
    "dotnet run --project panel/tests/CoreChecks/CoreChecks.csproj -c Release --no-launch-profile（QqBridgeChecks、QqFileChecks、CooperationChecks）",
    "python -m unittest discover -s tools/suite/tests -p test_source_build.py",
    "python -m unittest discover -s tools/upstream/tests -p test_local_update_preservation.py",
    "tools/suite/tests/smoke_cooperative_runtime.py：在测试安装验证实际 Q-PET、MaiBot、AstrBot 协作链",
)


def clean(value, limit=1200):
    if not isinstance(value, str):
        return ""
    return "".join(character for character in value if (ord(character) >= 32 and ord(character) != 127 or character in "\n\t")
                   and unicodedata.category(character) != "Cf")[:limit]


def checked_sha(value):
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise EvidenceError("Official evidence did not identify an immutable commit.")
    return value


def valid_path(value):
    return (isinstance(value, str) and 0 < len(value) <= 1024 and not value.startswith("/") and "\\" not in value
            and all(ord(character) >= 32 and ord(character) != 127 for character in value)
            and all(part not in {"", ".", ".."} for part in value.split("/")))


def categories(path, rules_version=RULES_VERSION, *, extended_history=False):
    if not path:
        return []
    # The former extended v1 producer did not yet classify these build paths.
    # Preserve its recorded evidence instead of silently applying newer rules.
    return [name for name, pattern in CATEGORY_PATTERNS if re.search(
        pattern.replace("|dependencies|dependency|toolchain", "")
        if extended_history and rules_version == 1 and name == "build" else pattern,
        path, re.IGNORECASE)] or ["source"]


def report_path(week):
    if not isinstance(week, str) or not re.fullmatch(r"\d{4}-W\d{2}", week):
        raise EvidenceError("Invalid weekly report path.")
    try:
        dt.date.fromisocalendar(int(week[:4]), int(week[6:]), 1)
    except ValueError:
        raise EvidenceError("Invalid ISO report week.") from None
    return REPORT_PREFIX + week + ".md"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PublicClient:
    """Only fixed public GitHub repositories; no redirects or model API access."""
    def __init__(self, token=""):
        self.token, self.count = token, 0
        self.lock = threading.Lock()

    def get(self, repository, suffix):
        if repository not in REPOSITORIES or not isinstance(suffix, str) or (suffix and not suffix.startswith("/")):
            raise EvidenceError("Source is outside the reviewed upstream allowlist.")
        with self.lock:
            self.count += 1
            if self.count > 120:
                raise EvidenceError("The bounded weekly evidence request budget was exhausted.")
        headers = {"User-Agent": "Q-PET-weekly-rules/1.0", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        request = Request("https://api.github.com/repos/" + repository + suffix, headers=headers)
        try:
            with build_opener(ProxyHandler({}), HTTPSHandler(), NoRedirect()).open(request, timeout=15) as response:
                payload = response.read(2 * 1024 * 1024 + 1)
                if len(payload) > 2 * 1024 * 1024:
                    raise EvidenceError("Official evidence exceeded its bounded response size.")
                return json.loads(payload)
        except (OSError, HTTPException, ValueError, RecursionError):
            raise EvidenceError("Official evidence was unavailable, rate-limited or invalid.") from None


def _version(tag):
    matched = SEMVER.fullmatch(tag) if isinstance(tag, str) else None
    return tuple(map(int, matched.groups()[:3])) if matched else (-1, -1, -1)


def _complete_comparison(changes, uncertainty):
    files = changes.get("files", [])
    return (uncertainty == [] and changes.get("truncated") is False
            and changes.get("status") in {"ahead", "identical"}
            and isinstance(files, list) and len(files) <= 8
            and type(changes.get("relevantCount")) is int and changes["relevantCount"] == len(files)
            and type(changes.get("returnedFiles")) is int
            and changes["relevantCount"] <= changes["returnedFiles"] < 300
            and all(valid_path(item["path"]) and isinstance(item["patch"], str)
                    and item["patch"].strip() and len(item["patch"]) < 400 for item in files))


def _complete_patch_evidence(source):
    return (type(source.get("patchEvidenceVersion")) is int and source["patchEvidenceVersion"] == 1
            and _complete_comparison(source["changes"], source["uncertainty"]))


def _documentation_baseline(source, prior, *, same_week):
    baseline = prior.get("baseline", {}).get("commit", "")
    # Rechecks must retain this week's original interval. Across weeks, an
    # observed tip is only a new baseline after the entire source was covered;
    # otherwise retry from the last baseline, even if tip lookup succeeded.
    if same_week:
        return baseline
    head = prior.get("headCommit", "")
    documents = prior.get("documents", [])
    if (not head or len(documents) != len(source["documents"])
            or {item["path"] for item in documents} != set(source["documents"])):
        return baseline
    changes = prior.get("changes", {})
    uncertainty = prior.get("uncertainty", [])
    # Legacy reports only marked incomplete Markdown patches. A document
    # repository may also change source/configuration files, whose missing or
    # bounded excerpts cannot prove that the previous interval was covered.
    if any(not item["patch"].strip() or len(item["patch"]) >= 400 for item in changes.get("files", [])):
        return baseline
    # A short legacy excerpt may already have lost code-significant characters.
    # Only a loss-aware producer can prove the entire previous interval covered.
    if _complete_patch_evidence(prior):
        return head
    # First collection has no interval to compare. A complete immutable
    # document observation can seed the next week, while that first report
    # remains explicitly incomplete. Other failures cannot seed a baseline.
    if (not baseline and uncertainty == [MISSING_BASELINE]
            and changes.get("status") == "unavailable" and not changes.get("truncated", True)):
        return head
    return baseline


def _source(source, lock, previous, client, week):
    repository = source["repository"]
    project = "https://github.com/" + repository
    pinned = lock["components"].get(source["id"], {})
    prior = next((row for row in (previous or {}).get("sources", []) if row.get("id") == source["id"]), {})
    baseline = pinned.get("sourceCommit", "") if source["kind"] == "component" else _documentation_baseline(
        source, prior, same_week=bool(previous and previous.get("week") == week))
    row = {"id": source["id"], "name": source["name"], "repository": repository, "kind": source["kind"],
           "patchEvidenceVersion": 1,  # This producer records lossy patch sanitization as uncertainty.
           "baseline": {"commit": baseline, "version": pinned.get("version", ""), "origin": "integration-lock" if pinned else "previous-weekly-report"},
           "defaultBranch": "", "headCommit": "", "stable": None, "previews": [],
           "changes": {"status": "unavailable", "aheadBy": 0, "behindBy": 0, "returnedFiles": 0, "additions": 0, "deletions": 0,
                       "relevantCount": 0, "files": [], "truncated": False},
           "documents": [], "summary": "", "impactScope": [], "risk": "unknown", "potentialImpact": True,
           "uncertainty": [], "reasons": [], "validation": list(CHECKS), "links": [{"label": "官方仓库", "url": project}]}

    def attempt(label, action):
        try:
            return action()
        except (EvidenceError, OSError, ValueError, TypeError, KeyError, AttributeError):
            row["uncertainty"].append(label + "未取得完整证据；不据此宣称无影响。")
            return None

    def tip():
        metadata = client.get(repository, "")
        branch = metadata["default_branch"]
        if not isinstance(branch, str) or not branch or len(branch) > 200 or any(ord(character) < 32 for character in branch):
            raise EvidenceError("Invalid official default branch.")
        row["defaultBranch"] = branch
        row["headCommit"] = checked_sha(client.get(repository, "/commits/" + quote(branch, safe=""))["sha"])
        row["links"].append({"label": "默认分支不可变提交", "url": project + "/commit/" + row["headCommit"]})
    attempt("默认分支", tip)

    def release(item, kind):
        tag = item["tag_name"]
        if not isinstance(tag, str) or len(tag) > 100 or not SEMVER.fullmatch(tag):
            raise EvidenceError("Unsupported release tag observation.")
        commit = checked_sha(client.get(repository, "/commits/" + quote(tag, safe=""))["sha"])
        return {"version": tag.lstrip("v"), "tag": tag, "commit": commit, "kind": kind,
                "url": project + "/releases/tag/" + quote(tag, safe=""), "summary": clean(item.get("body"), 900)}

    def releases():
        values = client.get(repository, "/releases?per_page=30")
        if not isinstance(values, list) or len(values) > 30:
            raise EvidenceError("Invalid bounded release list.")
        if len(values) == 30:
            row["uncertainty"].append("发布列表只观察最近返回的 30 条；不能排除更早记录。")
        values = [item for item in values if isinstance(item, dict) and item.get("draft") is not True]
        stable = [item for item in values if item.get("prerelease") is not True and isinstance(item.get("tag_name"), str) and STABLE.fullmatch(item["tag_name"])]
        previews = [item for item in values if SEMVER.fullmatch(item.get("tag_name", "")) and
                    (item.get("prerelease") is True or not STABLE.fullmatch(item["tag_name"]))]
        if stable:
            row["stable"] = release(max(stable, key=lambda item: _version(item["tag_name"])), "stable-release")
        else:
            row["uncertainty"].append("本次发布列表没有确认稳定 release。")
        for item in sorted(previews, key=lambda item: (_version(item["tag_name"]), item["tag_name"]), reverse=True)[:3]:
            observed = attempt("预览发布提交", lambda: release(item, "preview-release"))
            if observed:
                row["previews"].append(observed)

    def tags():
        values = client.get(repository, "/tags?per_page=30")
        if not isinstance(values, list) or len(values) > 30:
            raise EvidenceError("Invalid bounded source tag list.")
        stable = [item for item in values if isinstance(item, dict) and isinstance(item.get("name"), str) and STABLE.fullmatch(item["name"])]
        if not stable:
            raise EvidenceError("No stable-shaped source tag was observed.")
        item = max(stable, key=lambda item: _version(item["name"]))
        row["stable"] = {"version": item["name"].lstrip("v"), "tag": item["name"], "commit": checked_sha(item["commit"]["sha"]),
                         "kind": "official-tag-observation", "url": project + "/tree/" + quote(item["name"], safe=""),
                         "summary": "仅为官方 GitHub 源码标签观察，不证明 npm 已发布稳定版本；更新候选仍由受管导入器验证。"}
        if len(values) == 30:
            row["uncertainty"].append("源码标签列表达到 30 条观察上限。")
    if source["kind"] == "component":
        attempt("官方版本", tags if source["id"] == "onebot11" else releases)

    head = row["headCommit"]
    if head and baseline == head:
        row["changes"]["status"] = "identical"
    elif head and baseline:
        def compare():
            checked_sha(baseline)
            comparison = client.get(repository, "/compare/" + baseline + "..." + head + "?per_page=10")
            files = comparison["files"]
            if not isinstance(files, list) or len(files) > 300:
                raise EvidenceError("Invalid bounded compare file list.")
            entries, added, deleted = [], 0, 0
            for item in files:
                path, previous_path = item.get("filename"), item.get("previous_filename", "")
                if not valid_path(path) or previous_path and not valid_path(previous_path):
                    raise EvidenceError("Invalid source path in comparison.")
                counts = [item.get(field, 0) for field in ("additions", "deletions")]
                if any(type(value) is not int or not 0 <= value <= 10 ** 8 for value in counts):
                    raise EvidenceError("Invalid source diff counts.")
                added += counts[0]
                deleted += counts[1]
                matches = list(dict.fromkeys(categories(path) + categories(previous_path)))
                patch = item.get("patch", "")
                sanitized_patch = clean(patch, len(patch)) if isinstance(patch, str) else ""
                # Removing code-significant characters can leave a short,
                # apparently complete excerpt. Keep the source head and the
                # previous baseline whenever sanitization loses evidence.
                if isinstance(patch, str) and sanitized_patch != patch:
                    reason = "差异补丁清理时移除了控制或格式字符；摘要不能证明完整的代码或文档变化。"
                    if reason not in row["uncertainty"]:
                        row["uncertainty"].append(reason)
                if "documentation" in matches and (not isinstance(patch, str) or not patch.strip() or len(patch) > 400):
                    reason = "文档差异缺少完整的有界补丁；不能只按文件后缀排除接口、配置或构建变化。"
                    if reason not in row["uncertainty"]:
                        row["uncertainty"].append(reason)
                if matches:
                    entries.append({"path": path, "previousPath": previous_path, "status": clean(item.get("status"), 30),
                                    "additions": counts[0], "deletions": counts[1], "categories": matches,
                                    "patch": sanitized_patch[:400]})
            order = {name: index for index, (name, _) in enumerate(CATEGORY_PATTERNS)}
            order["source"] = len(order)
            entries.sort(key=lambda item: (min(order[name] for name in item["categories"]), item["path"]))
            status = comparison.get("status", "unknown")
            if status not in {"ahead", "behind", "diverged", "identical"}:
                row["uncertainty"].append("比较没有确认提交关系。")
                status = "unknown"
            counts = [comparison.get(field, 0) for field in ("ahead_by", "behind_by")]
            if any(type(value) is not int or not 0 <= value <= 10 ** 8 for value in counts):
                raise EvidenceError("Invalid source commit counts.")
            row["changes"] = {"status": status, "aheadBy": counts[0], "behindBy": counts[1], "returnedFiles": len(files),
                              "additions": added, "deletions": deleted, "relevantCount": len(entries), "files": entries[:8],
                              "truncated": len(files) >= 300 or len(entries) > 8}
            if len(files) >= 300:
                row["uncertainty"].append("GitHub compare 返回 300 个文件，达到文件截断上限；缺失部分可能包含关键变化。")
            if len(entries) > 8:
                row["uncertainty"].append("关注文件超过八个，仅展示按风险优先排序的八个补丁摘要。")
            if status in {"behind", "diverged"}:
                row["uncertainty"].append("默认分支与本机基线并非直线推进，需要完整历史核对。")
            row["links"].append({"label": "代码与文档差异", "url": project + "/compare/" + baseline + "..." + head})
        attempt("代码/文档比较", compare)
    else:
        row["uncertainty"].append(MISSING_BASELINE)

    if head:
        for path in source["documents"]:
            def document(path=path):
                value = client.get(repository, "/contents/" + quote(path, safe="/") + "?ref=" + head)
                if value.get("encoding") != "base64" or value.get("path") != path:
                    raise EvidenceError("Documentation identity was not confirmed.")
                content = base64.b64decode(value["content"], validate=False)
                if len(content) > 256 * 1024:
                    raise EvidenceError("Documentation exceeded its bounded size.")
                url = project + "/blob/" + head + "/" + quote(path, safe="/")
                row["documents"].append({"path": path, "commit": head, "url": url, "excerpt": clean(content.decode("utf-8"), 700)})
                row["links"].append({"label": "文档：" + path, "url": url})
            attempt("固定文档 " + path, document)
    _assess(row)
    return row


def _assess(row, rules_version=RULES_VERSION, *, extended_history=False):
    matched = {name for item in row["changes"]["files"] for name in item["categories"]}
    documents = [item for item in row["changes"]["files"] if "documentation" in item["categories"]]
    document_patches = "\n".join(item["patch"] for item in documents)
    if rules_version >= 2 or not extended_history:
        for name, pattern in DOCUMENT_PATTERNS:
            if rules_version == 1:
                pattern = pattern.replace("|authenticat|authoriz", "").replace("|configuration", "")
            if re.search(pattern, document_patches, re.IGNORECASE):
                matched.add(name)
    # Extended history was emitted by the earlier eight-source collector. Its
    # exact source shape selects this frozen assessment; live collection never
    # uses it. Both historical formats are validated, never rewritten as v2.
    doc_contract = extended_history and any(item.get("documentRisk") == "contract" for item in documents)
    doc_unknown = extended_history and any(item.get("documentRisk") == "unknown" for item in documents)
    legacy_docs = extended_history and any("documentRisk" not in item for item in documents)
    unclassified = not extended_history and row["changes"]["returnedFiles"] > row["changes"]["relevantCount"]
    critical = bool(matched & {"license", "configuration", "database"})
    removed = any(item["status"] == "removed" for item in row["changes"]["files"])
    stable = row["stable"]
    newer = bool(stable and (extended_history or stable["kind"] == "stable-release")
                 and _version(stable["version"]) > _version(row["baseline"]["version"]))
    major = bool(newer and _version(stable["version"])[0] > _version(row["baseline"]["version"])[0])
    previews = [item for item in row["previews"] if not extended_history or
                item["tag"] + "@" + item["commit"] not in row["previewBaseline"]]
    reasons = row["reasons"]
    if "license" in matched:
        reasons.append("LICENSE/NOTICE 变化需要重新核对分发许可。")
    if matched & {"configuration", "database"}:
        reasons.append("配置 schema、数据库或迁移发生变化；先验证数据备份、只增迁移及失败恢复。")
    if matched & {"protocol", "cooperation"}:
        reasons.append("OneBot/接口/协作代码变化；需验证鉴权、WebSocket 心跳重连、echo/回执及组件协作。")
    if "build" in matched:
        reasons.append("工具链或依赖发生变化；需验证本地固定源码构建。")
    if "source" in matched:
        reasons.append("其他源码变化尚未经 Q-PET 契约测试确认。" if extended_history else
                       "其他源码变化尚未经 Q-PET 契约测试确认；需验证受管构建和调用方。")
    if doc_contract:
        reasons.append("文档提及 OneBot、构建或配置等契约变化，须核对原文并运行对应测试。")
    if doc_unknown:
        reasons.append("文档差异缺失或超出摘要上限，集成影响待确认。")
    if unclassified:
        reasons.append("存在关注路径规则未覆盖的变更；仍须审查源码与调用方，不能据此判定本周无影响。")
    if removed:
        reasons.append("关注范围文件被删除，调用方可能仍依赖旧接口。")
    if newer:
        reasons.append("稳定发布跨主版本，禁止未经审核直接切换。" if major else "有较新的稳定发布，仍须通过 Q-PET 集成验证。")
    if previews:
        reasons.append("观察到预览版；即使 GitHub prerelease=false，带预览后缀的标签也不进入稳定更新候选。")
    if row["uncertainty"]:
        reasons.append("证据存在缺口，不能判定完整兼容。")
    row["potentialImpact"] = bool((matched - {"documentation"} if extended_history else matched)
                                  or doc_contract or doc_unknown or legacy_docs or unclassified or newer or previews or row["uncertainty"])
    row["risk"] = ("high" if critical or removed or major else "unknown" if row["uncertainty"] or doc_unknown else
                   "medium" if matched - {"documentation"} or doc_contract or unclassified or newer or previews else "low")
    row["impactScope"] = ["vendor/、integrations/、组件源码契约测试" if extended_history and key == "source" else value
                          for key, value in MAPPINGS.items() if key in matched] or ["相关组件的部署、协议和源码构建说明"]
    if unclassified and "source" not in matched:
        row["impactScope"].append("对应 vendor 源码、integrations/ 调用方及本地源码构建")
    row["summary"] = ("本周无影响" if not row["potentialImpact"] else
                      f"规则观察返回 {row['changes']['returnedFiles']} 个变更文件，关注 {row['changes']['relevantCount']} 个；风险 {row['risk']}，尚未执行兼容性测试。")
    if not reasons:
        reasons.append("固定官方来源与关注路径在本次证据范围内未发现影响。")


def collect(lock, client, *, base_commit, previous=None, at=None):
    checked_sha(base_commit)
    if not isinstance(lock, dict) or not isinstance(lock.get("components"), dict):
        raise EvidenceError("Invalid integration lock for weekly reporting.")
    for source in SOURCES:
        if source["kind"] != "component":
            continue
        item = lock["components"].get(source["id"], {})
        if item.get("repository") != "https://github.com/" + source["repository"] or not STABLE.fullmatch(item.get("version", "")):
            raise EvidenceError("The weekly integration baseline differs from the fixed upstream identities.")
        checked_sha(item.get("sourceCommit"))
    if previous is not None:
        validate(previous)
    generated = (at or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    year, week, _ = generated.astimezone(REPORT_TIMEZONE).isocalendar()
    with ThreadPoolExecutor(max_workers=3) as workers:
        rows = list(workers.map(lambda source: _source(source, lock, previous, client, f"{year:04d}-W{week:02d}"), SOURCES))
    result = {"schemaVersion": 1, "rulesVersion": RULES_VERSION, "week": f"{year:04d}-W{week:02d}", "generatedAt": generated.isoformat(),
              "baseCommit": base_commit, "modelAssisted": False, "potentialImpact": any(row["potentialImpact"] for row in rows),
              "risk": "high" if any(row["risk"] == "high" for row in rows) else "unknown" if any(row["risk"] == "unknown" for row in rows)
                      else "medium" if any(row["risk"] == "medium" for row in rows) else "low",
              "complete": all(not row["uncertainty"] for row in rows), "sources": rows}
    validate(result)
    return result


def _text(value, maximum, empty=False):
    return isinstance(value, str) and len(value) <= maximum and (empty or bool(value.strip())) and clean(value, maximum) == value


def _official_url(url, repository=None):
    if not isinstance(url, str) or len(url) > 2000:
        return False
    parsed = urlsplit(url)
    allowed = [repository] if repository else REPOSITORIES
    return (parsed.scheme == "https" and parsed.netloc == "github.com" and not parsed.query and not parsed.fragment
            and any(parsed.path == "/" + item or parsed.path.startswith("/" + item + "/") for item in allowed)
            and "/../" not in parsed.path and "/./" not in parsed.path)


def _validate(value):
    expected = {"schemaVersion", "week", "generatedAt", "baseCommit", "modelAssisted", "potentialImpact", "risk", "complete", "sources"}
    if (not isinstance(value, dict) or not expected <= set(value) or set(value) - expected - {"rulesVersion"}
            or value["schemaVersion"] != 1 or value["modelAssisted"] is not False):
        raise EvidenceError("Invalid rules report schema.")
    rules_version = value.get("rulesVersion", 1)
    if type(rules_version) is not int or rules_version not in {1, RULES_VERSION}:
        raise EvidenceError("Unsupported weekly assessment rules.")
    report_path(value["week"])
    checked_sha(value["baseCommit"])
    try:
        generated = dt.datetime.fromisoformat(value["generatedAt"])
        year, week, _ = generated.astimezone(REPORT_TIMEZONE).isocalendar()
        if generated.tzinfo is None or value["week"] != f"{year:04d}-W{week:02d}":
            raise ValueError()
    except (TypeError, ValueError):
        raise EvidenceError("Invalid rules report generation time.") from None
    if (type(value["potentialImpact"]) is not bool or type(value["complete"]) is not bool or value["risk"] not in RISKS
            or not isinstance(value["sources"], list) or len(value["sources"]) != len(SOURCES)):
        raise EvidenceError("Invalid aggregate rules assessment.")
    seen = set()
    source_keys = {"id", "name", "repository", "kind", "baseline", "defaultBranch", "headCommit", "stable", "previews", "changes",
                   "documents", "summary", "impactScope", "risk", "potentialImpact", "uncertainty", "reasons", "validation", "links"}
    optional_keys = {"patchEvidenceVersion"}
    extended_keys = {"previewBaseline", "untrustedInstructionDetected"}
    extended_history = isinstance(value["sources"][0], dict) and set(value["sources"][0]) - optional_keys == source_keys | extended_keys
    for row in value["sources"]:
        if (not isinstance(row, dict) or set(row) - optional_keys != source_keys | (extended_keys if extended_history else set())
                or row.get("id") not in SOURCE_BY_ID or row["id"] in seen):
            raise EvidenceError("Invalid or repeated upstream report identity.")
        if "patchEvidenceVersion" in row and (type(row["patchEvidenceVersion"]) is not int or row["patchEvidenceVersion"] != 1):
            raise EvidenceError("Unsupported source patch evidence version.")
        seen.add(row["id"])
        if extended_history:
            if type(row["untrustedInstructionDetected"]) is not bool:
                raise EvidenceError("Invalid upstream instruction observation.")
            previews = row["previewBaseline"]
            if (not isinstance(previews, list) or len(previews) > 3 or any(not isinstance(item, str) for item in previews)
                    or len(set(previews)) != len(previews)
                    or any("@" not in item or not SEMVER.fullmatch(item.rsplit("@", 1)[0])
                           or not SHA.fullmatch(item.rsplit("@", 1)[1]) for item in previews)):
                raise EvidenceError("Invalid prior immutable preview observations.")
        source = SOURCE_BY_ID[row["id"]]
        if any(row[key] != source[key] for key in ("name", "repository", "kind")):
            raise EvidenceError("A rules report source differs from the fixed allowlist.")
        if (row["headCommit"] and not SHA.fullmatch(row["headCommit"])) or not _text(row["defaultBranch"], 200, empty=True):
            raise EvidenceError("Invalid source tip identity.")
        baseline = row["baseline"]
        if (not isinstance(baseline, dict) or set(baseline) != {"commit", "version", "origin"}
                or baseline["commit"] and not SHA.fullmatch(baseline["commit"]) or not _text(baseline["version"], 100, empty=True)
                or baseline["origin"] not in {"integration-lock", "previous-weekly-report"}):
            raise EvidenceError("Invalid report comparison baseline.")
        if type(row["potentialImpact"]) is not bool or row["risk"] not in RISKS or not _text(row["summary"], 1200):
            raise EvidenceError("Invalid source rules assessment.")
        for field, maximum in (("uncertainty", 16), ("reasons", 16), ("impactScope", 8), ("validation", 6)):
            entries = row[field]
            if not isinstance(entries, list) or len(entries) > maximum or any(not _text(text, 600) for text in entries):
                raise EvidenceError("Invalid bounded rules explanation.")
        if not row["impactScope"] or not row["reasons"] or not row["validation"]:
            raise EvidenceError("Rules impact and verification details are incomplete.")
        changes = row["changes"]
        if (not isinstance(changes, dict) or set(changes) != {"status", "aheadBy", "behindBy", "returnedFiles", "additions", "deletions", "relevantCount", "files", "truncated"}
                or changes["status"] not in {"ahead", "behind", "diverged", "identical", "unknown", "unavailable"}
                or type(changes["truncated"]) is not bool or not isinstance(changes["files"], list) or len(changes["files"]) > 8):
            raise EvidenceError("Invalid bounded diff statistics.")
        for field in ("aheadBy", "behindBy", "returnedFiles", "additions", "deletions", "relevantCount"):
            if type(changes[field]) is not int or not 0 <= changes[field] <= 3 * 10 ** 10:
                raise EvidenceError("Invalid diff count.")
        if changes["returnedFiles"] > 300 or changes["relevantCount"] > changes["returnedFiles"] or len(changes["files"]) > changes["relevantCount"]:
            raise EvidenceError("Inconsistent bounded diff counts.")
        for item in changes["files"]:
            required = {"path", "previousPath", "status", "additions", "deletions", "categories", "patch"}
            if (not isinstance(item, dict) or not required <= set(item)
                    or set(item) - required - ({"documentRisk"} if extended_history else set())
                    or not valid_path(item["path"]) or item["previousPath"] and not valid_path(item["previousPath"])
                    or not _text(item["status"], 30, empty=True) or not _text(item["patch"], 400, empty=True)
                    or item["categories"] != list(dict.fromkeys(
                        categories(item["path"], rules_version, extended_history=extended_history) +
                        categories(item["previousPath"], rules_version, extended_history=extended_history)))
                    or item.get("documentRisk", "none") not in {"none", "contract", "unknown"}
                    or item.get("documentRisk", "none") != "none" and "documentation" not in item["categories"]
                    or any(type(item[key]) is not int or not 0 <= item[key] <= 10 ** 8 for key in ("additions", "deletions"))):
                raise EvidenceError("Invalid source diff evidence.")
        if not isinstance(row["previews"], list) or len(row["previews"]) > 3:
            raise EvidenceError("Invalid preview observations.")
        for item in ([row["stable"]] if row["stable"] is not None else []) + row["previews"]:
            if (not isinstance(item, dict) or set(item) != {"version", "tag", "commit", "kind", "url", "summary"}
                    or not isinstance(item["tag"], str) or not SEMVER.fullmatch(item["tag"]) or item["version"] != item["tag"].lstrip("v")
                    or item["kind"] not in {"stable-release", "preview-release", "official-tag-observation"}
                    or item["kind"] != "preview-release" and not STABLE.fullmatch(item["tag"])
                    or not _text(item["summary"], 900, empty=True) or not _official_url(item["url"], row["repository"])):
                raise EvidenceError("Invalid immutable release evidence.")
            checked_sha(item["commit"])
        if not isinstance(row["documents"], list) or len(row["documents"]) > 6:
            raise EvidenceError("Invalid bounded document observations.")
        for item in row["documents"]:
            if (not isinstance(item, dict) or set(item) != {"path", "commit", "url", "excerpt"} or item["path"] not in source["documents"]
                    or item["commit"] != row["headCommit"] or not _text(item["excerpt"], 700, empty=True)
                    or item["url"] != "https://github.com/" + row["repository"] + "/blob/" + row["headCommit"] + "/" + quote(item["path"], safe="/")):
                raise EvidenceError("Invalid fixed document evidence.")
        if not isinstance(row["links"], list) or not 1 <= len(row["links"]) <= 12:
            raise EvidenceError("Invalid report source links.")
        for link in row["links"]:
            if not isinstance(link, dict) or set(link) != {"label", "url"} or not _text(link["label"], 1100) or not _official_url(link["url"], row["repository"]):
                raise EvidenceError("Untrusted report source link.")
        expected_row = {**row, "reasons": []}
        _assess(expected_row, rules_version, extended_history=extended_history)
        if any(expected_row[key] != row[key] for key in ("risk", "potentialImpact", "impactScope", "reasons", "summary")):
            raise EvidenceError("Report conclusions differ from the fixed rules.")
    overall = "high" if any(row["risk"] == "high" for row in value["sources"]) else "unknown" if any(row["risk"] == "unknown" for row in value["sources"]) else "medium" if any(row["risk"] == "medium" for row in value["sources"]) else "low"
    if (value["risk"] != overall or value["potentialImpact"] != any(row["potentialImpact"] for row in value["sources"])
            or value["complete"] != all(not row["uncertainty"] for row in value["sources"])):
        raise EvidenceError("Aggregate report conclusions differ from the fixed source assessments.")


def validate(value):
    try:
        _validate(value)
    except (TypeError, ValueError, KeyError, AttributeError, RecursionError):
        raise EvidenceError("The weekly report does not match its bounded JSON schema.") from None


def _md(value, maximum=1200):
    text = clean(value, maximum).replace("\n", " ").replace("\t", " ")
    for before, after in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"), ("\\", "\\\\"), ("`", "\\`"),
                          ("[", "\\["), ("]", "\\]"), ("|", "\\|"), ("*", "\\*"), ("_", "\\_")):
        text = text.replace(before, after)
    return text


def render(value):
    validate(value)
    lines = [f"<!-- qpet-upstream-weekly:v1 week={value['week']} -->", f"# Q-PET 上游周报 {value['week']}", "",
             f"生成时间：{value['generatedAt']}；周归属：Asia/Singapore（UTC+8）；Q-PET 基线：`{value['baseCommit']}`。", "",
             "模型辅助：否。报告由固定规则生成，无需模型 API Key。上游文字只作为不可信数据展示，未执行其中的命令或要求。", "",
             f"总体风险：**{value['risk']}**；潜在影响：{'有' if value['potentialImpact'] else '无'}；证据完整性：{'本次范围完整' if value['complete'] else '存在缺口'}。", "",
             "所有验证项均为建议，本次报告没有声称已执行构建、账号登录或兼容性测试。", ""]
    for row in value["sources"]:
        lines += ["## " + row["name"], ""]
        if not row["potentialImpact"]:
            lines += ["本周无影响（固定来源与本次关注范围）。[官方来源](https://github.com/" + row["repository"] + ")", ""]
            continue
        lines += ["**摘要：** " + _md(row["summary"]), "", "**风险与理由：** " + row["risk"] + "；" + " ".join(_md(reason) for reason in row["reasons"]), "",
                  "**Q-PET 影响范围：** " + "；".join(_md(scope) for scope in row["impactScope"]), "",
                  "比较基线：`" + row["baseline"]["commit"] + "`；官方默认分支：" + _md(row["defaultBranch"]) + "；不可变 tip：`" + row["headCommit"] + "`。", ""]
        changes = row["changes"]
        lines += [f"差异统计：ahead {changes['aheadBy']} / behind {changes['behindBy']}；返回 {changes['returnedFiles']} 个文件；+{changes['additions']} / -{changes['deletions']}；关注 {changes['relevantCount']} 个。", ""]
        if row["stable"]:
            stable = row["stable"]
            label = "稳定发布" if stable["kind"] == "stable-release" else "官方源码标签观察（不证明 npm 稳定发布）"
            lines += [label + "：[" + _md(stable["tag"]) + "](" + stable["url"] + ")，提交 `" + stable["commit"] + "`。 " + _md(stable["summary"], 900), ""]
        for preview in row["previews"]:
            lines += ["预览发布（不进入稳定候选）：[" + _md(preview["tag"]) + "](" + preview["url"] + ")；" + _md(preview["summary"], 900), ""]
        if changes["files"]:
            lines += ["| 关注路径 | 类型 | 增/删 | 规则类别 |", "| --- | --- | --- | --- |"]
            for item in changes["files"]:
                lines.append("| " + _md(item["path"]) + " | " + _md(item["status"]) + f" | +{item['additions']}/-{item['deletions']} | " + ", ".join(item["categories"]) + " |")
            lines.append("")
            for item in changes["files"]:
                if item["patch"]:
                    lines += ["补丁摘要（" + _md(item["path"]) + "）：" + _md(item["patch"], 400), ""]
        if row["uncertainty"]:
            lines += ["**证据限制：** " + " ".join(_md(reason) for reason in row["uncertainty"]), ""]
        lines += ["**原始链接：**", ""] + ["- [" + _md(link["label"]) + "](" + link["url"] + ")" for link in row["links"]] + [""]
        for item in row["documents"]:
            lines += ["文档观察（" + _md(item["path"]) + "，非已验证兼容结论）：" + _md(item["excerpt"], 700), ""]
        lines += ["**建议验证项：**", ""] + ["- " + _md(check, 600) for check in row["validation"]] + [""]
    text = "\n".join(lines).rstrip() + "\n"
    if len(text.encode("utf-8")) > MAX_MARKDOWN:
        raise EvidenceError("Weekly Markdown exceeded its publication budget.")
    return text


def _history_text(text, week):
    marker = f"<!-- qpet-upstream-weekly:v1 week={week} -->\n"
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_MARKDOWN:
        raise EvidenceError("Historical weekly Markdown identity or size is invalid.")
    if text.startswith(marker):
        body = text[len(marker):]
    else:
        # The previous six-source generator used a UTC ISO week and no HTML
        # marker. Retain verified bytes under that original week, without
        # relabelling them as the new Singapore-time report format.
        prefix = f"# Q-PET 上游周报 {week}\n\n检查时间（UTC）："
        try:
            if not text.startswith(prefix):
                raise ValueError()
            stamp = text[len(prefix):].split("\n", 1)[0]
            generated = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            year, number, _ = generated.isocalendar()
            expected = [source["id"] for source in SOURCES if source["kind"] == "component"]
            if (generated.utcoffset() != dt.timedelta(0) or week != f"{year:04d}-W{number:02d}"
                    or re.findall(r"^## ([A-Za-z0-9-]+)$", text, re.MULTILINE) != expected):
                raise ValueError()
        except (ValueError, TypeError):
            raise EvidenceError("Historical weekly Markdown identity or time is invalid.") from None
        body = text
    if "<" in body or ">" in body or "![" in body or "\0" in body:
        raise EvidenceError("Historical weekly Markdown contains unsafe active markup.")
    for match in re.finditer(r"\]\(", body):
        preceding = match.start() - 1
        while preceding >= 0 and body[preceding] == "\\":
            preceding -= 1
        # The renderer escapes upstream brackets. An odd backslash run
        # escapes the closing bracket, so this is literal text, not a link.
        # Even runs leave an active bracket and still require an approved URL.
        if (match.start() - 1 - preceding) % 2:
            continue
        # Inspect every delimiter so a quoted outer destination cannot consume
        # an active nested link before its own URL receives the allowlist check.
        closing = body.find(")", match.end())
        if closing >= 0 and not _official_url(body[match.end():closing]):
            raise EvidenceError("Historical weekly Markdown contains an unreviewed link.")


def history_entries(api, tree_sha):
    """Inherit only checked weekly blobs, never an old source/workflow tree."""
    if tree_sha is None:
        return []

    def entries(identity):
        value = api.request("GET", "/git/trees/" + checked_sha(identity))
        if not isinstance(value, dict) or value.get("sha") != identity or value.get("truncated") is not False or not isinstance(value.get("tree"), list):
            raise EvidenceError("Historical report directory could not be verified.")
        return value["tree"]

    directory = entries(tree_sha)
    for name in ("docs", "upstream-reports"):
        matches = [item for item in directory if item.get("path") == name]
        if not matches:
            return []
        if len(matches) != 1 or matches[0].get("type") != "tree" or matches[0].get("mode") != "040000":
            raise EvidenceError("Historical report directory is not a regular Git tree.")
        directory = entries(matches[0].get("sha"))
    result = []
    for item in directory:
        name = item.get("path", "")
        if not isinstance(name, str) or not re.fullmatch(r"\d{4}-W\d{2}[.]md", name):
            continue
        path = report_path(name[:-3])
        if item.get("type") != "blob" or item.get("mode") != "100644":
            raise EvidenceError("Historical report is not a regular Markdown blob.")
        blob = api.request("GET", "/git/blobs/" + checked_sha(item.get("sha")))
        if not isinstance(blob, dict) or blob.get("encoding") != "base64" or not isinstance(blob.get("content"), str):
            raise EvidenceError("Historical Markdown bytes could not be verified.")
        try:
            payload = base64.b64decode(blob["content"], validate=False)
            if len(payload) > MAX_MARKDOWN:
                raise EvidenceError("Historical Markdown exceeded its size budget.")
            identity = hashlib.sha1(b"blob " + str(len(payload)).encode("ascii") + b"\0" + payload).hexdigest()
            if identity != item["sha"]:
                raise EvidenceError("Historical Markdown does not match its immutable Git blob.")
            _history_text(payload.decode("utf-8"), name[:-3])
        except (ValueError, UnicodeError):
            raise EvidenceError("Historical Markdown encoding is invalid.") from None
        result.append({"path": path, "mode": "100644", "type": "blob", "sha": item["sha"]})
        if len(result) > 520:
            raise EvidenceError("Weekly history exceeded ten years; no history was silently dropped.")
    return result


def issue_marker(week):
    report_path(week)
    return "<!-- qpet-upstream-weekly-issue:v1 week=" + week + " -->"


def _find_issue(api, marker, *, include_previous=False):
    matches, previous = [], []
    found = re.fullmatch(r"<!-- qpet-upstream-weekly-issue:v1 week=(\d{4}-W\d{2}) -->", marker)
    if not found:
        raise EvidenceError("Invalid weekly issue marker.")
    markers = {marker, "<!-- qpet-upstream-weekly:" + found[1] + " -->"}
    for page in range(1, 11):
        values = api.request("GET", "/issues?" + urlencode({"state": "all", "per_page": 100, "page": page}))
        if not isinstance(values, list) or len(values) > 100:
            raise EvidenceError("Weekly issue inventory could not be verified.")
        for item in values:
            if (not isinstance(item, dict) or "pull_request" in item or not isinstance(item.get("user"), dict)
                    or item["user"].get("login") != "github-actions[bot]"
                    or not isinstance(item.get("body"), str) or not item["body"].splitlines()):
                continue
            first = item["body"].splitlines()[0]
            prior = re.fullmatch(r"<!-- qpet-upstream-weekly(?:-issue:v1 week=|:)(\d{4}-W\d{2}) -->", first)
            if first not in markers and not (include_previous and prior and prior[1] < found[1]):
                continue
            if (type(item["user"].get("id")) is not int or item["user"]["id"] != 41898282
                    or item["user"].get("type") != "Bot"):
                raise EvidenceError("Weekly issue bot identity could not be verified; no issue was changed.")
            if type(item.get("number")) is not int or item["number"] < 1:
                raise EvidenceError("Invalid existing weekly issue identity.")
            if first in markers:
                matches.append(item)
            else:
                report_path(prior[1])
                previous.append((prior[1], item))
        if len(values) < 100:
            if len(matches) > 1:
                raise EvidenceError("More than one bot issue has the same weekly identity; no issue was changed.")
            if matches:
                return matches[0]
            if previous:
                # Compare only the latest notice. An older matching impact
                # must not hide a later change followed by a reversion.
                latest = max(week for week, _ in previous)
                candidates = [item for week, item in previous if week == latest]
                if len(candidates) > 1:
                    raise EvidenceError("More than one bot issue has the same weekly identity; no issue was changed.")
                return candidates[0]
            return None
    raise EvidenceError("Weekly issue search exceeded its bounded pages; no duplicate was created.")


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _content_marker(value, week=None):
    stable = {key: item for key, item in value.items() if key not in {"generatedAt", "baseCommit"}}
    if week is not None:
        stable["week"] = week
    return "<!-- qpet-upstream-weekly-content:" + _digest(stable) + " -->"


def notification_impact(value):
    """Project observed impact, not weekly bookkeeping or presentation URLs.

    A head-only advance with the same complete evidence is not a new finding.
    Incomplete comparisons retain their head and coverage identity: unseen
    changes must never be assumed irrelevant merely because eight excerpts match.
    """
    sources = {}
    for row in value["sources"]:
        if not row["potentialImpact"]:
            continue
        observed = {key: row[key] for key in ("id", "repository", "kind", "stable", "previews",
                    "risk", "reasons", "impactScope", "uncertainty", "validation")}
        observed["baseline"] = {key: item for key, item in row["baseline"].items() if key != "commit"}
        observed["stable"] = ({key: item for key, item in row["stable"].items() if key != "url"}
                              if row["stable"] is not None else None)
        observed["previews"] = [{key: item for key, item in release.items() if key != "url"} for release in row["previews"]]
        observed["changes"] = {key: row["changes"][key] for key in ("status", "files", "truncated")}
        observed["documents"] = [{"path": item["path"], "excerpt": item["excerpt"]} for item in row["documents"]]
        if not _complete_patch_evidence(row):
            observed["headCommit"] = row["headCommit"]
            observed["baseline"]["commit"] = row["baseline"]["commit"]
            observed["coverage"] = {key: row["changes"][key] for key in ("returnedFiles", "relevantCount")}
        sources[row["id"]] = _digest(observed)
    return {"rulesVersion": value.get("rulesVersion", 1), "sources": sources}


def _new_impacts(current, previous):
    # Removing a settled documentation observation must not repeat every
    # unchanged component warning. Quiet observations are retained in notes so
    # a later recurrence can still be detected independently of old notices.
    return current["rulesVersion"] != previous["rulesVersion"] or any(
        previous["sources"].get(source) != digest for source, digest in current["sources"].items())


def _legacy_notice_impact(historical, current):
    # Recompute authenticated history with the producer-aware projection;
    # none of the old marker algorithms proved loss-aware patch collection.
    return _align_proven_interval(notification_impact(historical), current)


def _align_proven_interval(impact, current):
    if impact["rulesVersion"] != current.get("rulesVersion", 1):
        return impact
    eligible = [row for row in current["sources"] if row["potentialImpact"] and _complete_patch_evidence(row)
                and SHA.fullmatch(row["headCommit"]) and SHA.fullmatch(row["baseline"]["commit"])]
    if not eligible:
        return impact
    # An opaque digest retains head, baseline and coverage as well as all risk,
    # patch and validation evidence. Only an exact match to that same interval
    # may gain today's proof in memory; never rewrite the historical report.
    opaque = notification_impact({**current, "sources": [
        {key: item for key, item in row.items() if key != "patchEvidenceVersion"} for row in current["sources"]]})
    proven = notification_impact(current)
    aligned = dict(impact["sources"])
    for row in eligible:
        source = row["id"]
        if aligned.get(source) == opaque["sources"][source]:
            aligned[source] = proven["sources"][source]
    return {"rulesVersion": impact["rulesVersion"], "sources": aligned}


def _notice_impact(api, existing, value, previous):
    lines = existing["body"].splitlines()
    markers = [line for line in lines if line.startswith("<!-- qpet-upstream-impact:")]
    if markers:
        if len(markers) != 1 or len(markers[0]) > 4096 or not markers[0].endswith(" -->"):
            raise EvidenceError("Existing notification impact identity is invalid.")
        try:
            marker = re.fullmatch(r"<!-- qpet-upstream-impact:v([1-4]) (.+) -->", markers[0])
            if marker is None:
                raise ValueError()
            version, payload = marker.groups()
            # v1 and one v2 producer used a scalar digest. Both v2 shapes and
            # v3 must authenticate their original archive, not reuse its digest.
            if version in {"1", "2"} and re.fullmatch(r"sha256=[0-9a-f]{64}", payload):
                pass
            else:
                if version == "1":
                    raise ValueError()
                impact = json.loads(payload)
                if (not isinstance(impact, dict) or set(impact) != {"rulesVersion", "sources"}
                        or type(impact["rulesVersion"]) is not int or impact["rulesVersion"] not in {1, RULES_VERSION}
                        or not isinstance(impact["sources"], dict) or not set(impact["sources"]) <= set(SOURCE_BY_ID)
                        or any(not isinstance(item, str) or not re.fullmatch(r"[0-9a-f]{64}", item) for item in impact["sources"].values())):
                    raise ValueError()
                if version == "4":
                    return _align_proven_interval(impact, value)
        except (ValueError, TypeError, RecursionError):
            raise EvidenceError("Existing notification impact identity is invalid.") from None
    match = re.fullmatch(r"<!-- qpet-upstream-weekly(?:-issue:v1 week=|:)(\d{4}-W\d{2}) -->", lines[0])
    week = match[1]
    for candidate in (() if markers else (value, previous)):
        if candidate is not None and _content_marker(candidate, week) in lines:
            return _legacy_notice_impact(candidate, value)
    # Production notices predate per-source impact markers. Read only their
    # fixed-repository, immutable report and prove its old content digest before
    # adopting it. Never infer prior state from prose or an arbitrary URL.
    prefix = "[完整周报、原始链接与具体验证项](https://github.com/" + api.repository + "/blob/"
    links = [re.fullmatch(re.escape(prefix) + r"([0-9a-f]{40})/" + re.escape(report_path(week)) + r"\)", line)
             for line in lines if line.startswith(prefix)]
    if not links:
        return None
    if len(links) != 1 or links[0] is None:
        raise EvidenceError("Existing notification archive identity is invalid.")
    remote = api.request("GET", "/contents/third_party/upstream-status.json?ref=" + links[0][1])
    try:
        if (not isinstance(remote, dict) or remote.get("encoding") != "base64"
                or not isinstance(remote.get("content"), str) or len(remote["content"]) > 2 * 1024 * 1024):
            raise ValueError()
        payload = base64.b64decode(remote["content"])
        if len(payload) > 1024 * 1024:
            raise ValueError()
        report = json.loads(payload)
        if not isinstance(report, dict) or report.get("schemaVersion") != 1 or not isinstance(report.get("lastAttempt"), dict):
            raise ValueError()
        historical = report["weekly"]
        validate(historical)
        if (historical["week"] != week or _content_marker(historical) not in lines
                or dt.datetime.fromisoformat(historical["generatedAt"]) > dt.datetime.fromisoformat(value["generatedAt"])):
            raise ValueError()
        return _legacy_notice_impact(historical, value)
    except (ValueError, TypeError, KeyError, RecursionError):
        raise EvidenceError("Existing notification archive did not prove its original report.") from None


def validate_notification_state(value, state):
    """Notification continuity is separate from the versioned risk evidence."""
    if state is None:
        return None  # Historical notes have no continuity checkpoint.
    if (not isinstance(state, dict) or set(state) != {"schemaVersion", "lastClearAt"}
            or type(state["schemaVersion"]) is not int or state["schemaVersion"] != 1):
        raise EvidenceError("Invalid weekly notification continuity state.")
    stamp = state["lastClearAt"]
    if stamp is None:
        return None
    try:
        if not isinstance(stamp, str) or len(stamp) > 64:
            raise ValueError()
        cleared = dt.datetime.fromisoformat(stamp)
        if cleared.tzinfo is None or cleared > dt.datetime.fromisoformat(value["generatedAt"]):
            raise ValueError()
        return cleared
    except (ValueError, TypeError, KeyError):
        raise EvidenceError("Invalid weekly notification recovery time.") from None


def advance_notification_state(value, previous_report):
    """Persist a recovery boundary before the separate issue job can fail."""
    validate(value)
    previous_report = previous_report or {}
    cleared = validate_notification_state(value, previous_report.get("weeklyNotification"))
    previous = previous_report.get("weekly")
    if previous is not None:
        try:
            validate(previous)
        except EvidenceError:
            previous = None  # Keep the collector's existing invalid-history fallback.
    if previous is not None and not previous["potentialImpact"]:
        observed = dt.datetime.fromisoformat(previous["generatedAt"])
        cleared = max(cleared, observed) if cleared is not None else observed
    if not value["potentialImpact"]:
        cleared = dt.datetime.fromisoformat(value["generatedAt"])
    state = {"schemaVersion": 1, "lastClearAt": cleared.isoformat() if cleared is not None else None}
    validate_notification_state(value, state)
    return state


def validate_source_notification_state(value, state):
    """A bounded sibling checkpoint keeps the historical v1 state readable."""
    if state is None:
        return {}
    if (not isinstance(state, dict) or set(state) != {"schemaVersion", "clearedAtBySource"}
            or type(state["schemaVersion"]) is not int or state["schemaVersion"] != 1
            or not isinstance(state["clearedAtBySource"], dict)
            or not set(state["clearedAtBySource"]) <= set(SOURCE_BY_ID)):
        raise EvidenceError("Invalid source notification continuity state.")
    result = {}
    for source, stamp in state["clearedAtBySource"].items():
        cleared = validate_notification_state(value, {"schemaVersion": 1, "lastClearAt": stamp})
        if cleared is None:
            raise EvidenceError("Invalid source notification recovery time.")
        result[source] = cleared
    return result


def advance_source_notification_state(value, previous_report):
    """Retain each source's recovery through failed or retried notification jobs."""
    validate(value)
    previous_report = previous_report or {}
    cleared = validate_source_notification_state(value, previous_report.get("weeklySourceNotification"))
    previous = previous_report.get("weekly")
    if previous is not None:
        try:
            validate(previous)
        except EvidenceError:
            previous = None  # Preserve the collector's explicit invalid-baseline fallback.
    for observation in (previous, value):
        if observation is None:
            continue
        stamp = dt.datetime.fromisoformat(observation["generatedAt"])
        if stamp > dt.datetime.fromisoformat(value["generatedAt"]):
            raise EvidenceError("The preceding source observation is newer than this report.")
        for row in observation["sources"]:
            if not row["potentialImpact"]:
                cleared[row["id"]] = max(cleared.get(row["id"], stamp), stamp)
    return {"schemaVersion": 1, "clearedAtBySource": {source: stamp.isoformat() for source, stamp in cleared.items()}}


def _notice_after_recovery(api, existing, cleared, current):
    if cleared is None:
        return True
    lines = existing["body"].splitlines()
    prior = re.fullmatch(r"<!-- qpet-upstream-weekly(?:-issue:v1 week=|:)(\d{4}-W\d{2}) -->", lines[0])
    prefix = "[完整周报、原始链接与具体验证项](https://github.com/" + api.repository + "/blob/"
    suffix = "/" + report_path(prior[1]) + ")"
    links = [line[len(prefix):-len(suffix)] for line in lines if line.startswith(prefix) and line.endswith(suffix)]
    if len(links) != 1 or not SHA.fullmatch(links[0]):
        return False  # Missing immutable observation cannot suppress a recurrence.
    remote = api.request("GET", "/contents/third_party/upstream-status.json?ref=" + links[0])
    try:
        if (not isinstance(remote, dict) or remote.get("encoding") != "base64"
                or not isinstance(remote.get("content"), str) or len(remote["content"]) > 1500000):
            raise ValueError()
        payload = base64.b64decode(remote["content"], validate=False)
        if len(payload) > 1024 * 1024:
            raise ValueError()
        outer = json.loads(payload)
        if outer.get("schemaVersion") != 1 or not isinstance(outer.get("lastAttempt"), dict):
            raise ValueError()
        observed = outer["weekly"]
        validate(observed)
        stable = {key: item for key, item in observed.items() if key not in {"generatedAt", "baseCommit"}}
        digest = hashlib.sha256(json.dumps(stable, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        if observed["week"] != prior[1] or "<!-- qpet-upstream-weekly-content:" + digest + " -->" not in lines:
            raise ValueError()
        stamp = dt.datetime.fromisoformat(observed["generatedAt"])
        return cleared < stamp <= dt.datetime.fromisoformat(current["generatedAt"])
    except (ValueError, TypeError, KeyError, AttributeError):
        raise EvidenceError("The previous issue's immutable report could not be verified.") from None


def sync_issue(api, value, report_commit, *, previous=None, notification_state=None, source_notification_state=None):
    validate(value)
    cleared = validate_notification_state(value, notification_state)
    source_clears = validate_source_notification_state(value, source_notification_state)
    # Only recoveries of currently affected sources can require a new notice.
    # A quiet documentation source must not re-alert an unchanged component.
    active_clears = [source_clears[row["id"]] for row in value["sources"]
                     if row["potentialImpact"] and row["id"] in source_clears]
    if cleared is not None:
        active_clears.append(cleared)
    cleared = max(active_clears, default=None)
    if previous is not None:
        validate(previous)
        if dt.datetime.fromisoformat(previous["generatedAt"]) > dt.datetime.fromisoformat(value["generatedAt"]):
            raise EvidenceError("The preceding weekly observation is newer than this report.")
    if not value["potentialImpact"]:
        return {"status": "not-needed"}
    checked_sha(report_commit)
    marker = issue_marker(value["week"])
    fingerprint = _content_marker(value)
    impact = notification_impact(value)
    impact_marker = "<!-- qpet-upstream-impact:v4 " + json.dumps(impact, sort_keys=True, separators=(",", ":")) + " -->"
    observation_marker = "<!-- qpet-upstream-observation:v1 commit=" + report_commit + " -->"
    existing = _find_issue(api, marker, include_previous=True)
    if existing is not None:
        lines = existing["body"].splitlines()
        prior_impact = _notice_impact(api, existing, value, previous)
        recurring = previous is not None and _new_impacts(impact, _align_proven_interval(notification_impact(previous), value))
        already_notified = observation_marker in lines and fingerprint in lines
        if (already_notified or (not recurring and prior_impact is not None and not _new_impacts(impact, prior_impact)
                                and _notice_after_recovery(api, existing, cleared, value))):
            return {"status": "unchanged", "number": existing["number"], "url": f"https://github.com/{api.repository}/issues/{existing['number']}"}
        if lines[0] not in {marker, "<!-- qpet-upstream-weekly:" + value["week"] + " -->"}:
            existing = None  # Different impact: preserve the older weekly issue.
    link = "https://github.com/" + api.repository + "/blob/" + report_commit + "/" + report_path(value["week"])
    lines = [marker, fingerprint, impact_marker, observation_marker, "## Q-PET 上游兼容性提醒 " + value["week"], "", "固定规则发现潜在影响或证据缺口。总体风险：**" + value["risk"] + "**。", "",
             "[完整周报、原始链接与具体验证项](" + link + ")", "", "本报告未执行构建或兼容性测试；预览版不会进入稳定更新候选。", ""]
    for row in value["sources"]:
        if row["potentialImpact"]:
            lines += ["- **" + row["name"] + " / " + row["risk"] + "**：" + " ".join(_md(reason, 400) for reason in row["reasons"])]
    body = "\n".join(lines) + "\n"
    title = "Q-PET 上游周报 " + value["week"] + "：兼容性影响待验证"
    if existing is not None:
        if type(existing.get("number")) is not int or existing["number"] < 1:
            raise EvidenceError("Invalid existing weekly issue identity.")
        result = api.request("PATCH", "/issues/" + str(existing["number"]), {"title": title, "body": body})
        outcome = "updated"
    else:
        try:
            result = api.request("POST", "/issues", {"title": title, "body": body})
        except Exception as error:
            # A lost write acknowledgement is not permission to create twice.
            # Only an exact observed bot issue can resolve an uncertain write.
            if not getattr(error, "uncertain", False):
                raise
            result = _find_issue(api, marker)
            if result is None or fingerprint not in result.get("body", ""):
                raise error
        outcome = "created"
    if not isinstance(result, dict) or type(result.get("number")) is not int or result["number"] < 1:
        raise EvidenceError("GitHub did not confirm the weekly issue identity.")
    return {"status": outcome, "number": result["number"], "url": f"https://github.com/{api.repository}/issues/{result['number']}"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    try:
        try:
            from . import workflow
        except ImportError:
            import workflow
        root = args.repo.resolve()
        policy = workflow.policy_at(root)
        report = workflow.load_report(args.report)
        if not policy.get("enabled") or report.get("lastAttempt", {}).get("status") == "disabled":
            print("Weekly upstream reporting is disabled by repository policy; no sources or issues were contacted.")
            return 0
        previous = None
        previous_report = report
        token = os.environ.get("GH_TOKEN", "")
        if token:
            try:
                remote_previous = workflow.report_at(workflow.GitHub(policy["repository"], token), policy) or {}
                previous = remote_previous.get("weekly")
                if previous is not None:
                    validate(previous)
                if remote_previous:
                    previous_report = remote_previous
            except (workflow.WorkflowError, EvidenceError, ValueError):
                previous = None  # The initial documentation baseline remains explicitly unknown.
        lock = json.loads((root / "deploy/components.lock.json").read_text("utf-8-sig"))
        weekly = collect(lock, PublicClient(token), base_commit=workflow.git(root, "rev-parse", "HEAD"), previous=previous)
        report["weeklyNotification"] = advance_notification_state(weekly, previous_report)
        report["weeklySourceNotification"] = advance_source_notification_state(weekly, previous_report)
        report["weekly"] = weekly
        workflow.save_report(args.report, report)
        # This file is a deterministic build artifact, not a source-branch write.
        target = args.report.parent / report_path(weekly["week"])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(render(weekly), encoding="utf-8")
        print(f"Weekly rules report {weekly['week']}: {len(weekly['sources'])} sources, risk={weekly['risk']}, model requests=0.")
        return 0
    except (EvidenceError, OSError, ValueError, KeyError, TypeError) as error:
        print(str(error) if isinstance(error, EvidenceError) else "The weekly report could not be verified or saved.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
