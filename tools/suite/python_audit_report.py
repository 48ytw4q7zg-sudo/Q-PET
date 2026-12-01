"""Export the evidence-backed Python audit desk snapshot; never runs tests.

The repository is the durable task record. Import this JSON into the private
Sites audit desk after each reviewed patch/CI run. Missing or stale evidence is
kept explicit; a successful historical run never passes a new source revision.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

import python_dependencies as dependencies
import source_build

REPO = Path(__file__).resolve().parents[2]
REPOSITORY = "48ytw4q7zg-sudo/Q-PET"
URL = "https://github.com/" + REPOSITORY
BASE = "b30d21b7e011168464c4bc5f0e8b55e6f4b1f16f"
STATUSES = ("已验证", "部分验证", "仅文档支持", "无法确认", "阻塞", "过期")
AUDIT_WORKFLOW = ".github/workflows/python-audit.yml"
SUITE_WORKFLOW = ".github/workflows/suite.yml"
ATTEST_WORKFLOW = ".github/workflows/suite-attest.yml"


def load(path: Path | None) -> dict:
    if path is None:
        return {}
    value = json.loads(path.read_text("utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("Evidence must be a JSON object")
    return value


def git(*arguments: str) -> str:
    return subprocess.check_output(["git", "-C", str(REPO), *arguments], text=True).strip()


def workflow_path(run: dict) -> str:
    value = run.get("workflowPath", run.get("path", ""))
    return value.split("@", 1)[0] if isinstance(value, str) else ""


def run_identity(run: dict) -> tuple[int, int]:
    try:
        identity = (int(run["id"]), int(run.get("attempt", run.get("run_attempt", 1))))
    except (KeyError, TypeError, ValueError):
        return (0, 0)
    return identity if min(identity) > 0 else (0, 0)


def latest_runs(runs: list, head: str, dirty: bool) -> dict[str, dict]:
    """A newer pending/retried workflow supersedes older success or failure."""
    result = {}
    if dirty:
        return result
    for run in runs:
        if not isinstance(run, dict):
            raise ValueError("Each CI run must be an object")
        path = workflow_path(run)
        if run.get("headSha", run.get("head_sha")) != head or not path or run_identity(run) == (0, 0):
            continue
        if path not in result or run_identity(run) > run_identity(result[path]):
            result[path] = run
    return result


def completed_success(run: dict | None) -> bool:
    return bool(run) and run.get("status") == "completed" and run.get("conclusion") == "success" and not known_failure(run)


def known_failure(run: dict | None) -> bool:
    """A finished failed job blocks its scope even while siblings still run."""
    if not run:
        return False
    failures = {"failure", "timed_out", "action_required", "startup_failure", "cancelled"}
    jobs = run.get("jobs", [])
    if not isinstance(jobs, list) or any(not isinstance(job, dict) for job in jobs):
        raise ValueError("CI jobs must be an array of objects")
    return run.get("conclusion") in failures or any(job.get("conclusion") in failures for job in jobs)


def attestation_result(attestation: dict, suite: dict | None, head: str,
                       tree: str, workflow_blob: str) -> tuple[bool, str]:
    """Check explicit status/controller/proof bindings from captured GitHub data.

    This exporter does not fetch or authenticate a caller's JSON. The caller
    supplies the independently retrieved GitHub status and controller proof;
    matching workflow display names alone never establish attestation.
    """
    if not isinstance(attestation, dict) or not attestation or not suite:
        return False, "缺少独立状态、controller 与 source proof 的明确证据"
    status = attestation.get("status", attestation)
    proof = attestation.get("proof", attestation)
    controller = attestation.get("controller", {})
    if not all(isinstance(item, dict) for item in (status, proof, controller)):
        return False, "独立证明的 status/proof/controller 格式无效"
    creator = status.get("creator")
    if isinstance(creator, dict):
        creator = creator.get("login")
    if (status.get("context") != "qpet/upstream-integration" or status.get("state") != "success"
            or creator != "github-actions[bot]"):
        return False, "独立 qpet 状态缺失、未成功或发布身份不匹配"
    # GitHub statuses do not always contain app_id. When captured from branch
    # protection separately, retain and validate it without inventing a value.
    app_id = status.get("appId", status.get("app_id", attestation.get("appId")))
    if app_id is not None and app_id != 15368:
        return False, "独立状态的已记录 GitHub App 来源不匹配"
    controller_id, _ = run_identity(controller)
    if (not controller_id or workflow_path(controller) != ATTEST_WORKFLOW
            or not completed_success(controller)
            or controller.get("repository") != REPOSITORY):
        return False, "独立 controller 路径、仓库或完成状态不匹配"
    expected_url = f"{URL}/actions/runs/{controller_id}"
    target_url = status.get("targetUrl", status.get("target_url", attestation.get("targetUrl", "")))
    if not isinstance(target_url, str) or not (target_url == expected_url or target_url.startswith(expected_url + "/")):
        return False, "qpet 状态没有指向已核对的独立 controller run"
    expected = {"source_head": head, "source_tree": tree, "source_run": run_identity(suite)[0],
                "source_attempt": run_identity(suite)[1], "workflow_blob": workflow_blob}
    aliases = {"source_head": "sourceHead", "source_tree": "sourceTree", "source_run": "sourceRun",
               "source_attempt": "sourceAttempt", "workflow_blob": "workflowBlob"}
    if any(proof.get(name, proof.get(aliases[name])) != value for name, value in expected.items()):
        return False, "独立 source proof 未绑定当前 head/tree、最新 suite run/attempt 或可信 workflow blob"
    if proof.get("state") != "success":
        return False, "独立 source proof 本身不是 success"
    return True, "独立 qpet 状态、GitHub Actions 发布身份、controller 路径与精确 source proof 一致"


def make_report(evidence: dict, ci: dict, pr_url: str | None = None) -> dict:
    head = git("rev-parse", "HEAD")
    dirty = bool(git("status", "--porcelain"))
    proof = dependencies.plan(REPO)
    plan = source_build.plan(REPO)
    raw_matrix = dependencies.matrix(REPO)
    observed_build = evidence.get("sourceBuildId", evidence.get("sourcePlan", {}).get("buildId"))
    harness_sha = hashlib.sha256((REPO / "tools/suite/python_build_audit.py").read_bytes()).hexdigest()
    observed_dependency = evidence.get("dependencyFingerprint", evidence.get("pythonDependencyProof", {}).get("fingerprint"))
    freshness_checks = {"buildId": observed_build == plan["buildId"],
                        "harnessSha256": evidence.get("harnessSha256") == harness_sha,
                        "dependencyFingerprint": observed_dependency == proof["fingerprint"]}
    fresh = bool(evidence) and all(freshness_checks.values())
    native_pass = fresh and evidence.get("result") == "passed"
    runs = ci.get("runs", [])
    if not isinstance(runs, list):
        raise ValueError("CI runs must be an array")
    selected = latest_runs(runs, head, dirty)
    audit_run, suite_run = selected.get(AUDIT_WORKFLOW), selected.get(SUITE_WORKFLOW)
    audit_success, suite_success = completed_success(audit_run), completed_success(suite_run)
    attested, attestation_reason = attestation_result(ci.get("attestation", {}), suite_run, head,
        git("rev-parse", "HEAD^{tree}"), git("rev-parse", f"HEAD:{SUITE_WORKFLOW}"))
    def scope_status(needs_suite: bool = False) -> str:
        if known_failure(audit_run) or (needs_suite and known_failure(suite_run)):
            return "阻塞"
        if audit_success and (suite_success or not needs_suite):
            return "已验证"
        if native_pass:
            return "部分验证"
        if evidence and not fresh:
            return "过期"
        if evidence.get("result") in {"failed", "blocked"}:
            return "阻塞"
        if audit_success or suite_success:
            return "部分验证"
        return "无法确认"
    status = scope_status()
    full_status = scope_status(True)
    acceptance_status = full_status if attested or full_status != "已验证" else "部分验证"
    def source(path):
        value = {"label": path, "path": path, "sourceDirty": dirty,
                 "sourceCommit": None if dirty else head, "basedOnCommit": head}
        if not dirty:
            value["url"] = f"{URL}/blob/{head}/{path}"
        return value
    evidence_links = [source("patches/python/lock-inputs.json"), source("docs/ops/python-dependency-audit.md")]
    evidence_links += [{"label": f"{run.get('name')} · attempt {run.get('attempt', 1)}", "url": run["url"]}
                       for run in runs if isinstance(run.get("url"), str)]
    if not evidence:
        native_result = "尚未提供本次原生执行证据；源码与锁已准备，不能据此宣称构建通过。"
    elif not fresh:
        mismatch = ", ".join(name for name, matched in freshness_checks.items() if not matched)
        native_result = f"保留的原生证据与当前 {mismatch} 不匹配，已标记过期；须重跑当前源码。"
    else:
        native_result = f"原生审计 result={evidence.get('result', 'unknown')}；平台 {evidence.get('platform', 'unknown')}。" + evidence.get("scope", "")
    ci_result = ("当前精确提交的 Python Windows/Linux CI、完整套件和独立 qpet 来源证明已成功。" if audit_success and suite_success and attested else
                 "当前精确提交仍须核对 Python Windows/Linux CI 和完整 Windows 安装/升级/回退/搬迁；旧 main 通过不计本次通过。")
    ci_result += " " + attestation_reason
    failed_jobs = [job.get("name", "未命名作业") for run in (audit_run, suite_run) if run
                   for job in run.get("jobs", []) if known_failure(job)]
    if failed_jobs:
        ci_result += " 已观察到失败作业：" + "；".join(failed_jobs) + "。整体运行尚未结束时也不得忽略已失败作业。"
    backend = proof["backendVersions"]
    tasks = []
    def task(task_id, title, component, priority, locations, before, target, *, direct=(), transitive=(),
             build_backend="", python="", identity="不适用：本项不是解释器缓存", patch="", commands=(),
             actual=None, task_status=None, impact="上游 manifest、解释器或 SDK 约束变化时先停止并审定重锁。", next_action=None):
        tasks.append({"id": task_id, "title": title, "component": component, "priority": priority,
                      "status": task_status or status, "fileLocations": list(locations), "currentConstraint": before,
                      "targetLock": target, "directDependencies": list(direct), "transitiveDependencies": list(transitive),
                      "buildBackend": build_backend, "pythonVersion": python, "cacheIdentity": identity,
                      "patch": patch, "testCommands": list(commands), "actualResult": actual or native_result + " " + ci_result,
                      "evidence": [source(path) for path in locations] + evidence_links,
                      "nextAction": next_action or "核对本候选的 CI 与原生证据，保留准确测试范围；失败先修复再重跑。",
                      "upstreamImpact": impact})
    for component, title, task_id in (("astrbot", "AstrBot", "OPS-PY-001"), ("maibot", "MaiBot", "OPS-PY-002")):
        matrix = raw_matrix[component]
        transitive = sorted({item["name"] for value in matrix["platforms"].values() for item in value["packages"] if not item["direct"]})
        counts = proof["packageCounts"][component]
        task(task_id, f"{title} 运行与传递依赖完整锁定", title, "P0", [f"vendor/{component}/pyproject.toml", *proof["runtimeLocks"][component].values(), "tools/suite/QPetPythonBuild.ps1"],
             f"{len(matrix['direct'])} 项上游直接声明含范围约束；旧 uv tool install 运行时解析，未强制全部哈希。",
             f"Windows {counts['windows']} / Linux {counts['linux']} 个 registry 分发均为 ==版本 + SHA-256；本地核心 wheel 另绑定哈希。",
             direct=matrix["direct"], transitive=transitive, build_backend=matrix["backend"]["build-backend"], python=proof["python"][component],
             patch="受管 venv + uv pip install --require-hashes --require-build-hashes --no-deps --reinstall；不使用 sync，不删除额外插件包；复用先核对锁内版本。",
             commands=[f"python tools/suite/python_dependencies.py plan .", "python tools/suite/python_build_audit.py --uv uv --output .runtime/python-audit/evidence.json --install"],
             task_status=full_status)
    task("OPS-PY-003", "Dashboard 的本地 wheel 与零运行依赖边界", "Dashboard", "P0",
         ["tools/suite/source_build.py", "vendor/maibot/dashboard/package.json", "tools/suite/python_dependencies.py"],
         "动态生成 pyproject；当前无 Python 运行依赖，构建依赖为 setuptools>=80.9.0 与 wheel。",
         f"本地 Dashboard {json.loads((REPO / 'vendor/maibot/dashboard/package.json').read_text())['version']} wheel + SHA-256；禁止 Vendor 回退到官方 wheel。",
         build_backend="setuptools.build_meta", python=proof["python"]["dashboard"],
         patch="物化 requirements 时替换 registry Dashboard；检查 Name/Version、dist/index.html 与无 Requires-Dist。",
         commands=["python -m unittest discover -s tools/suite/tests -p 'test_python_dependencies.py' -v"], task_status=full_status,
         impact="Dashboard 若新增 Python 运行依赖，现有物化器直接拒绝，须单独审计其闭包再更新。")
    task("OPS-PY-004", "AstrBot Hatchling 与传递构建依赖", "AstrBot", "P0",
         ["vendor/astrbot/pyproject.toml", dependencies.BUILD_CONSTRAINTS], "requires = [\"hatchling\"]",
         f"hatchling=={backend['hatchling']}；完整后端集合共 {len(backend)} 包带 SHA-256。",
         direct=["hatchling"], transitive=[name for name in backend if name not in {"hatchling", "setuptools", "wheel"}],
         build_backend="hatchling.build", python=proof["python"]["astrbot"],
         patch="保留 vendor 声明；用外部构建约束锁 + --require-hashes + --require-build-hashes 强制实际后端。",
         commands=["python tools/suite/python_build_audit.py --uv uv --output .runtime/python-audit/evidence.json"])
    task("OPS-PY-005", "MaiBot 与 Dashboard Setuptools 后端", "MaiBot / Dashboard", "P0",
         ["vendor/maibot/pyproject.toml", "tools/suite/source_build.py", dependencies.BUILD_CONSTRAINTS],
         "MaiBot setuptools>=80.9.0；Dashboard setuptools>=80.9.0 + wheel。",
         f"setuptools=={backend['setuptools']}；wheel=={backend['wheel']}；其余构建传递包同锁。",
         direct=["setuptools", "wheel"], transitive=[name for name in backend if name not in {"hatchling", "setuptools", "wheel"}],
         build_backend="setuptools.build_meta", python=proof["python"]["maibot"],
         patch="三个生产 wheel 入口统一经过 FrozenWheelBuild，禁止隐式后端升级。",
         commands=["pwsh -NoProfile -File tools/tests/python-build.tests.ps1"])
    task("OPS-PY-006", "三个 uv build 入口与缓存成功记录绑定", "跨组件", "P0",
         ["tools/suite/QPetSourceBuild.psm1", "tools/suite/QPetPythonBuild.ps1", "tools/suite/source_build.py"],
         "三个 wheel 入口调用 uv build，没有完整后端 hash gate；构建身份未含 Python 锁。",
         "buildId 纳入 Python receipt、锁、验证器、生产安装/构建代码；构建前后核对完整 proof。",
         build_backend="hatchling.build / setuptools.build_meta", python="3.12.16 / 3.13.18",
         patch="仍使用固定 uv 0.13.10；隔离 UV_*/PIP_*/PYTHON 覆盖、--no-config --no-cache、固定 SOURCE_DATE_EPOCH；失败不记录成功。",
         commands=["pwsh -NoProfile -File tools/tests/python-build.tests.ps1", "python tools/suite/source_build.py plan ."], task_status=full_status)
    task("OPS-PY-007", "同版本 Python 缓存的完整文件身份", "解释器缓存", "P0",
         ["tools/suite/QPetPythonIdentity.ps1", "tools/suite/QPetSuite.psm1", "panel/CompanionSuite.cs", "panel/Social/SwitchProviders.cs", "tools/tests/python-identity.tests.ps1"],
         "已有同版本缓存只核对路径与 --version，无法识别相同版本的 DLL/标准库替换。",
         "绑定固定 Python 下载/uv 归档 pin；相对路径、文件类型、长度、SHA-256 和精确文件/目录集合。",
         python="AstrBot 3.12.16 / MaiBot 3.13.18",
         identity="state/python-identities/*.json；拒绝缺失、新增、替换及链接。旧无收据缓存先与独立干净安装逐文件比较；收据不是外部签名。",
         patch="执行缓存解释器之前先验树；构建记录绑定两个运行时指纹；探针、Panel 配置和 CC Switch 的 -I 入口显式加 -B；列出首个异常路径，不放宽文件集合检查；不扫描或清理 instances。",
         commands=["pwsh -NoProfile -File tools/tests/python-identity.tests.ps1", "pwsh -NoProfile -File tools/tests/toolchain.tests.ps1"], task_status=full_status)
    task("OPS-PY-008", "Windows / Linux CI 与真实安装回归", "跨组件", "P0",
         [".github/workflows/python-audit.yml", ".github/workflows/suite.yml", "tools/suite/python_build_audit.py"],
         "PR #33 的成功证明仅适用于原 main/LLBot；不能验证本次 Python 修改。",
         "当前精确提交：双平台 Python gate + 完整 suite + 独立 qpet 状态来源证明。",
         patch="新增独立 Python matrix，不改 trusted suite.yml；现有 suite 继续验证本地前端、进程、升级、回退、个人数据和搬迁。",
         commands=["python tools/suite/python_build_audit.py --uv uv --output .runtime/python-audit/evidence.json --install", "pwsh -NoProfile -File tools/tests/suite-installer.tests.ps1"],
         actual=ci_result, task_status=acceptance_status,
         next_action="读取当前 head 的最终 attempt、两平台 Python job、完整 suite 五作业及独立证明；任何失败或缺证据均不关闭。")
    task("OPS-PY-009", "wheel 哈希与源码指纹对照", "跨组件", "P1",
         ["tools/suite/python_build_audit.py", "tools/suite/source_build.py"],
         "单次构建哈希不能证明第二次相同；全项目逐字节复现尚未确认。",
         "三种 Python wheel 各两次独立目录构建；记录 source buildId、依赖指纹、环境、命令、退出码与 SHA-256。",
         patch="Python packaging gate 使用明确标注的静态前端 fixture；其哈希不冒充生产完整前端产物。",
         commands=["python tools/suite/python_build_audit.py --uv uv --output .runtime/python-audit/evidence.json --install"],
         actual=native_result, task_status=status,
         impact="跨 OS 哈希相同、完整套件位级复现及离线重建仍需独立试验；不同平台 wheel 结果分别保留。")
    task("OPS-PY-010", "上游输入漂移、配置保留与私有插件待验", "跨组件", "P1",
         ["tools/suite/python_dependencies.py", "tools/suite/refresh_python_locks.py", "patches/python/lock-inputs.json"],
         "上游放宽/新增依赖或 Python patch 更新可能改变解析；旧无锁安装无法证明等价。",
         "显式重新解析与评审，不自动放行 receipt；只重装锁内分发，保留额外插件包与全部实例配置。",
         patch="输入 hash 变化立即停止；升级先预览锁差异和后端兼容，再跑双平台安装、插件和回退回归。",
         commands=["python tools/suite/refresh_python_locks.py --help", "python -m unittest discover -s tools/suite/tests -p 'test_python_dependencies.py' -v"],
         task_status="部分验证" if full_status == "已验证" else full_status,
         actual=("漂移门、锁内分发更新和配置/额外插件包保留机制已由当前 CI 范围验证；" if full_status == "已验证"
                 else native_result + " " + ci_result + " ") +
                "用户真实私有插件的加载、工具调用、依赖冲突与升级兼容矩阵尚未执行，不能据此宣称全部兼容。",
         impact="有冲突的个人插件依赖会在版本核验/pip check 中报告；不自动卸载用户插件来换取通过。")
    task("OPS-PY-011", "全项目位级复现与用户真实环境", "跨组件", "P2",
         ["docs/ops/build-reproducibility.md"], "尚无全项目两次完整发行逐文件对照，也未验收用户真实 QQ/模型。",
         "另外记录真实 QQ/模型、用户 Windows、完整前端/native 资产的约定验收。",
         patch="保留证据边界，不扩大 Python packaging gate 的成功范围。", task_status="无法确认",
         actual="本任务未执行真实 QQ 登录、付费模型或用户电脑整机重启，不能标记通过。",
         next_action="Python 本轮闭环后，再选择完整发行两次干净构建的明确输入和产物范围。")
    matrices = {}
    for component, label in (("astrbot", "AstrBot"), ("maibot", "MaiBot")):
        item = raw_matrix[component]
        declarations = {dependencies.canonical(re.match(r"[A-Za-z0-9_.-]+", value)[0]): value for value in item["direct"]}
        platforms = {platform: {package["name"]: package for package in value["packages"]} for platform, value in item["platforms"].items()}
        names = sorted(set(declarations) | set(platforms["windows"]) | set(platforms["linux"]))
        matrices[label] = [{"name": name, "constraint": declarations.get(name, "传递依赖 / Q-PET 适配器追加"),
                            "locked": " · ".join(f"{os_name}: {platforms[os_name].get(name, {}).get('version', '不适用')}" for os_name in dependencies.PLATFORMS),
                            "kind": "直接" if name in declarations else "传递 / 追加", "marker": declarations.get(name, "").partition(";")[2].strip() or "Windows x64 / Linux x86_64；精确 Python",
                            "status": status, "source": list(proof["runtimeLocks"][component].values()),
                            "sources": [source(path) for path in proof["runtimeLocks"][component].values()]} for name in names]
    matrices["Dashboard"] = [{"name": "Python runtime", "constraint": "无 Requires-Dist", "locked": "0 个直接 / 0 个传递运行依赖", "kind": "运行依赖", "marker": "本地 Dashboard wheel", "status": status, "source": ["tools/suite/source_build.py"], "sources": [source("tools/suite/source_build.py")]}]
    matrices["Dashboard"] += [{"name": name, "constraint": "setuptools>=80.9.0" if name == "setuptools" else "wheel", "locked": backend[name], "kind": "构建后端", "marker": "SHA-256 强制校验", "status": status, "source": [dependencies.BUILD_CONSTRAINTS], "sources": [source(dependencies.BUILD_CONSTRAINTS)]} for name in ("setuptools", "wheel")]
    checks = [{"id": item["id"], "title": item["title"], "component": item["component"], "status": item["status"], "detail": item["targetLock"] + " " + item["patch"]} for item in tasks if item["id"] in {"OPS-PY-003", "OPS-PY-004", "OPS-PY-005", "OPS-PY-006", "OPS-PY-007"}]
    tests = []
    for step in evidence.get("steps", []):
        observed = step.get("result")
        step_status = "过期" if not fresh else "已验证" if observed == "passed" else "阻塞" if observed == "failed" else "无法确认"
        tests.append({"name": step.get("name", step.get("id", "原生命令")), "platform": evidence.get("platform", "unknown"),
                      "command": subprocess.list2cmdline(step.get("command", [])) if isinstance(step.get("command"), list) else step.get("command", ""),
                      "result": f"exit={step.get('exitCode', 'unknown')}; {observed}; expected={step.get('expected', 'zero')}", "status": step_status,
                      "evidence": [{"label": step.get("log", "原始日志"), "path": step.get("log", "")}]})
    for run in runs:
        current = selected.get(workflow_path(run)) is run
        run_status = ("过期" if not current else "阻塞" if known_failure(run) else "已验证" if completed_success(run) else "无法确认")
        tests.append({"name": run.get("name", "GitHub Actions"), "platform": "GitHub Actions", "command": f"run {run.get('id')} / attempt {run.get('attempt', 1)}",
                      "result": f"{run.get('status')} / {run.get('conclusion')} · {run.get('headSha')}", "status": run_status,
                      "evidence": [{"label": "精确运行", "url": run.get("url", URL + "/actions")}]})
        for job in run.get("jobs", []):
            job_status = ("过期" if not current else "阻塞" if known_failure(job)
                          else "已验证" if completed_success(job) else "无法确认")
            tests.append({"name": job.get("name", "GitHub Actions job"), "platform": "GitHub Actions",
                          "command": f"run {run.get('id')} / attempt {run.get('attempt', 1)} / job {job.get('id')}",
                          "result": f"{job.get('status')} / {job.get('conclusion')} · {run.get('headSha')}",
                          "status": job_status,
                          "evidence": [{"label": "精确作业与步骤", "url": job.get("url", f"{URL}/actions/runs/{run.get('id')}/job/{job.get('id')}")}]})
    if not tests:
        tests.append({"name": "本候选执行证据尚未导入", "platform": "Windows / Linux", "command": "见执行命令", "result": "未执行或未提供结果，不算通过", "status": "无法确认", "evidence": []})
    origin = {"sourceCommit": None if dirty else head, "sourceDirty": dirty, "basedOnCommit": head,
              "sourceKind": "working-tree" if dirty else "git-commit"}
    hashes = [{"label": path, "path": path, "sha256": checksum, "kind": "审定依赖输入", "status": "已验证", **origin} for path, checksum in {**proof["inputs"], **proof["locks"]}.items()]
    hashes += [{"label": name, "path": value["directory"], "sha256": value["sha256"], "kind": "原始源码指纹", "status": "已验证", **origin} for name, value in plan["sources"].items() if name in {"astrbot", "maibot"}]
    for build in evidence.get("builds", []):
        for component, artifact in build.get("artifacts", {}).items():
            evidence_dirty = evidence.get("sourceDirty", evidence.get("gitDirty")) is not False
            evidence_head = evidence.get("sourceCommit", evidence.get("gitCommit", ""))
            hashes.append({"label": f"{component} · build {build.get('repeat')}", "path": artifact.get("path", ""), "sha256": artifact.get("sha256", ""), "kind": "Python wheel；静态前端 fixture", "status": "已验证" if fresh else "过期",
                           "sourceCommit": None if evidence_dirty else evidence_head, "basedOnCommit": evidence_head,
                           "sourceDirty": evidence_dirty, "sourceKind": "working-tree" if evidence_dirty else "git-commit"})
    commands = [
        {"label": "读取冻结输入与三组件矩阵", "shell": "Python", "code": "python tools/suite/python_dependencies.py plan .\npython tools/suite/python_dependencies.py matrix .", "note": "只读，不隐式刷新锁或访问个人配置。"},
        {"label": "Windows 完整 Vendor 构建与安装", "shell": "PowerShell", "code": ".\\tools\\Install-QPetSuite.ps1 -Root \"$PWD\\.runtime\\suite\" -QPetHome \"$PWD\\.runtime\\qpet\" -SourceMode Vendor -NoStart", "note": "从仓库根目录执行。沿用既有锁、生命周期 guard 和配置保留流程。"},
        {"label": "跨平台 Python 重复构建、哈希负例与安装", "shell": "Python / uv", "code": "uv --version\npython tools/suite/python_build_audit.py --uv uv --output .runtime/python-audit/evidence.json --install", "note": "必须 uv 0.13.10；测试需联网下载锁定分发，前端为明确标记的 packaging fixture。"},
        {"label": "完整文件身份与安装失败边界", "shell": "PowerShell", "code": "pwsh -NoProfile -File tools/tests/python-identity.tests.ps1\npwsh -NoProfile -File tools/tests/python-build.tests.ps1\npwsh -NoProfile -File tools/tests/suite-installer.tests.ps1", "note": "真实文件负例和模拟子进程边界；不可替代 Windows 全安装。"},
        {"label": "导出下一轮审计报告", "shell": "Python", "code": "python tools/suite/python_audit_report.py --evidence .runtime/python-audit/evidence.json --output .runtime/python-audit/audit.json --markdown .runtime/python-audit/audit.md", "note": "导入 audit.json 更新审计台当前会话；GitHub 是持续任务与补丁的版本记录。源指纹变化自动标过期。"},
        {"label": "最小补丁应用检查", "shell": "Git / PowerShell", "code": "git apply --check qpet-python-locking.patch\ngit apply qpet-python-locking.patch", "note": "仅用于 PR #33 基线的干净副本；已经应用本补丁的版本无需再次应用。"},
    ]
    upstream = [{"component": item["component"], "risk": item["title"], "trigger": item["currentConstraint"], "action": item["upstreamImpact"], "status": item["status"]} for item in tasks if item["id"] in {"OPS-PY-001", "OPS-PY-002", "OPS-PY-003", "OPS-PY-007", "OPS-PY-010", "OPS-PY-011"}]
    patches = [{"label": "三个 wheel 的冻结入口", "path": "tools/suite/QPetPythonBuild.ps1", "content": "uv --no-config --no-cache build --python <已锁版本> --wheel --build-constraints patches/python/build-constraints.lock.txt --require-hashes --require-build-hashes --index-url https://pypi.org/simple <暂存项目>", "status": status},
               {"label": "Vendor 运行环境哈希门", "path": "tools/suite/QPetPythonBuild.ps1", "content": "uv --no-config --no-cache pip install --python <受管venv> --require-hashes --require-build-hashes --no-deps --reinstall --build-constraints patches/python/build-constraints.lock.txt -r <含本地wheel哈希的物化锁>\nuv --no-config --no-cache pip check --python <受管venv>", "status": full_status}]
    return {"schemaVersion": 1, "meta": {"repository": REPOSITORY, "baselineCommit": BASE, "auditedCommit": head,
            "generatedAt": datetime.now(timezone.utc).isoformat(), "prUrl": pr_url or ci.get("prUrl", URL + "/pulls"), "baselinePrUrl": URL + "/pull/33",
            "siteSnapshotNote": "证据快照，非实时 GitHub。刷新重载已发布快照；新报告可导入或随下一次发布更新。",
            "sourceDirty": dirty, "sourceBuildId": plan["buildId"], "dependencyFingerprint": proof["fingerprint"], "evidenceFresh": fresh,
            "sourceKind": "working-tree" if dirty else "git-commit", "harnessSha256": harness_sha,
            "freshnessChecks": freshness_checks, "attestationVerified": attested, "attestationReason": attestation_reason,
            "selectedRuns": {path: {"id": run_identity(run)[0], "attempt": run_identity(run)[1]} for path, run in selected.items()},
            "ciEvidenceScope": "基于调用方提供的 GitHub API 与 controller proof 快照做一致性核对；本导出器不自行联网认证 JSON。",
            "statusDefinitions": dict(zip(STATUSES, ["约定范围实际通过", "仅部分平台/范围有执行证据", "仅有文档依据", "缺失可核对结果", "实际失败或门禁阻止", "证据与当前来源不匹配"]))},
            "baseline": {"title": "复用 PR #33 的 LLBot 冻结机制与固定工具链", "status": "已验证",
                         "sourceCommit": BASE, "runs": [URL + "/actions/runs/46581051005", URL + "/actions/runs/46585338839"],
                         "note": "历史基线证据仅证明该提交的 LLBot/Vendor 范围；不重复重锁 LLBot，不把旧成功计入新增 Python 项。"},
            "tasks": tasks, "matrices": matrices, "checks": checks, "tests": tests, "hashes": hashes,
            "commands": commands, "upstream": upstream, "patches": patches,
            "rawEvidence": evidence, "ciEvidence": ci}


def markdown(report: dict) -> str:
    meta = report["meta"]
    origin = (f"来源：基于 {meta['auditedCommit']} 的本地工作树（含未提交内容，不归属于该提交的 blob）" if meta["sourceDirty"]
              else f"来源：{URL}/tree/{meta['auditedCommit']}")
    out = ["# Q-PET Python 依赖与可复现构建审计报告", "", origin,
           f"生成时间：{meta['generatedAt']}（界面显示 Asia/Singapore）", f"构建输入指纹：`{meta['sourceBuildId']}`", "", meta["siteSnapshotNote"], "",
           "## 任务与验证范围", "", "| 稳定 ID | 组件 | 状态 | 项目 |", "| --- | --- | --- | --- |"]
    for task in report["tasks"]:
        out.append(f"| {task['id']} | {task['component']} | {task['status']} | {task['title']} |")
    for task in report["tasks"]:
        out += ["", f"## {task['id']} · {task['title']}", "", f"**{task['status']} / {task['priority']}**", "", task["actualResult"], "",
                f"当前约束：{task['currentConstraint']}", "", f"目标：{task['targetLock']}", "", f"补丁：{task['patch']}", "",
                f"后端：{task['buildBackend']}；Python：{task['pythonVersion']}", "", f"缓存身份：{task['cacheIdentity']}", "",
                "文件：" + ", ".join(task["fileLocations"]), "", "直接依赖：" + ", ".join(task["directDependencies"]), "",
                "传递依赖：" + ", ".join(task["transitiveDependencies"]), "", "```text", *task["testCommands"], "```", "",
                "上游影响：" + task["upstreamImpact"], "", "下一步：" + task["nextAction"]]
    def cell(value):
        if isinstance(value, list):
            value = "; ".join(str(item) for item in value)
        return str(value).replace("|", "\\|").replace("\n", "; ")
    out += ["", "## 三类完整依赖矩阵", ""]
    for component, rows in report["matrices"].items():
        out += [f"### {component}", "", "| 名称 | 当前约束 | 锁定值 | 类型 | 环境 | 状态 | 来源文件 |",
                "| --- | --- | --- | --- | --- | --- | --- |"]
        out += ["| " + " | ".join(cell(row.get(key, "")) for key in
                    ("name", "constraint", "locked", "kind", "marker", "status", "source")) + " |" for row in rows]
        out.append("")
    out += ["## 构建后端与缓存身份检查清单", "", "| 稳定 ID | 组件 | 状态 | 检查项 | 约束与补丁 |",
            "| --- | --- | --- | --- | --- |"]
    out += ["| " + " | ".join(cell(row.get(key, "")) for key in
                ("id", "component", "status", "title", "detail")) + " |" for row in report["checks"]]
    out += ["", "## 实际测试与未执行状态", "", "| 名称 | 平台 | 状态 | 实际结果 | 命令 | 证据 |",
            "| --- | --- | --- | --- | --- | --- |"]
    for row in report["tests"]:
        evidence = "; ".join(item.get("url", item.get("path", item.get("label", ""))) for item in row.get("evidence", []))
        out.append("| " + " | ".join(cell(row.get(key, "")) for key in
                   ("name", "platform", "status", "result", "command")) + " | " + cell(evidence) + " |")
    out += ["", "## 上游更新影响", "", "| 组件 | 风险项 | 触发条件 | 操作与兼容边界 | 状态 |",
            "| --- | --- | --- | --- | --- |"]
    out += ["| " + " | ".join(cell(row.get(key, "")) for key in
                ("component", "risk", "trigger", "action", "status")) + " |" for row in report["upstream"]]
    out += ["", "## 哈希对照", "", "| 对象 | 类型 | SHA-256 | 状态 |", "| --- | --- | --- | --- |"]
    out += [f"| {item['label']} | {item['kind']} | `{item['sha256']}` | {item['status']} |" for item in report["hashes"]]
    out += ["", "## 可复制执行命令", ""]
    for command in report["commands"]:
        out += [f"### {command['label']}", "", command["note"], "", "```text", command["code"], "```", ""]
    out += ["## 独立来源证明", "", meta["attestationReason"], "", meta["ciEvidenceScope"], "",
            "原始结构化执行证据、CI 快照与全部字段保存在同名 JSON，可在审计台导入并导出。", ""]
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--ci", type=Path)
    parser.add_argument("--pr-url")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--markdown", type=Path)
    args = parser.parse_args()
    report = make_report(load(args.evidence), load(args.ci), args.pr_url)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", "utf-8")
    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(markdown(report), "utf-8")
    print(json.dumps({"output": str(args.output), "tasks": len(report["tasks"]), "sourceCommit": report["meta"]["auditedCommit"], "evidenceFresh": report["meta"]["evidenceFresh"]}))


if __name__ == "__main__":
    main()
