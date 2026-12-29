using System.ComponentModel;
using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace QPet;

// The panel only accepts an operation, never a repository, executable or script.
// The independent worker owns the transaction and its final activation evidence.
internal sealed class LocalUpstreamUpdate : IDisposable
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);
    private static readonly Regex JobIdPattern = new("^[a-f0-9]{32}$", RegexOptions.CultureInvariant);
    private static readonly Regex CommitPattern = new("^[a-fA-F0-9]{40}$", RegexOptions.CultureInvariant);
    private static readonly Regex HashPattern = new("^[a-f0-9]{64}$", RegexOptions.CultureInvariant);
    private static readonly TimeSpan JobLimit = TimeSpan.FromSeconds(7200);
    private const string ReportName = "local-upstream-update.json";
    private const string JobName = "local-upstream-update-panel.json";
    private const string InvalidInstallation = "本地更新的安装位置或运行目录绑定无效，请先用当前项目的安装入口修复。";
    private static readonly Dictionary<string, string> Stages = new(StringComparer.Ordinal)
    {
        ["queued"] = "更新任务已接纳，正在启动独立更新进程。",
        ["validating"] = "正在核对当前安装和个人数据目录。",
        ["checking"] = "正在检查上游版本与更新条件。",
        ["preparing"] = "正在准备独立的更新目录。",
        ["building"] = "正在从源码构建新版本。",
        ["testing"] = "正在验证新版本的真实运行时。",
        ["quiescing"] = "正在安全停止受管组件。",
        ["copying"] = "正在保留并迁移当前个人设置与组件数据。",
        ["configuring"] = "正在绑定新版本的运行路径。",
        ["activating"] = "正在切换并验证新的组件运行版本。",
        ["verifying"] = "正在检查切换后的组件健康状态。",
        ["restarting"] = "正在恢复桌面与受管组件。",
        ["rollback"] = "正在恢复上一代运行版本。",
        ["recovery"] = "正在核对中断任务的恢复状态。",
        ["done"] = "更新任务已结束。"
    };
    private static readonly Dictionary<string, string> Errors = new(StringComparer.Ordinal)
    {
        ["invalid_installation"] = InvalidInstallation,
        ["update_busy"] = "已有组件安装、启动、停止或更新操作正在进行，请完成后重试。",
        ["source_invalid"] = "更新源码未通过完整性或来源校验。",
        ["upstream_blocked"] = "上游更新尚未满足执行条件。",
        ["check_failed"] = "本次上游检查未完成，请稍后重新检查。",
        ["prepare_failed"] = "更新准备失败，详情保留在本机任务报告中。",
        ["build_failed"] = "新版本源码构建失败，未确认激活成功。",
        ["test_failed"] = "新版本验证未通过，未确认激活成功。",
        ["data_copy_failed"] = "个人设置或组件数据迁移未完成。",
        ["configuration_failed"] = "新版本与已有个人文件或本地修改存在冲突，或运行路径绑定未完成；已停止自动切换，请保留旧代并查看本机报告。",
        ["stop_failed"] = "受管组件尚未安全停止，更新没有继续切换。",
        ["health_failed"] = "切换后的健康检查未通过，请核对恢复或回滚结果。",
        ["activation_failed"] = "新版本激活未获确认，请核对恢复或回滚结果。",
        ["rollback_failed"] = "回滚尚未确认完成，保留目录和报告以便恢复。",
        ["timeout"] = "更新超过两小时期限，请核对独立进程的恢复结果。",
        ["interrupted"] = "更新进程已中断且没有完整结果；不会自动重放更新。",
        ["launch_failed"] = "无法启动本地更新进程，任务未确认执行。",
        ["state_invalid"] = "本地更新记录无法安全读取，请保留报告并修复安装。",
        ["preview_required"] = "请先检查并查看更新预览，再确认同一份计划。",
        ["plan_invalid"] = "更新计划无效，请重新检查并生成预览。",
        ["plan_changed"] = "预览后候选版本、验证结果或本机源码已变化，请重新检查；当前组件未切换。",
        ["plan_expired"] = "更新预览已过期，请重新检查并查看新计划。",
        ["plan_too_large"] = "本次源码改动超出可审核预览范围，请先查看仓库变更。",
        ["advanced_confirmation_required"] = "高级模式需要再次确认从上游源码构建。",
        ["updater_unsupported"] = "控制源码不支持当前更新预览协议，请运行当前版本的 Install-QPetSuite.cmd 修复更新入口。",
        ["program_bootstrap_required"] = "当前安装、历史程序或 Codex 绑定尚未满足安全启动协议，或个人数据位于其他目录。请先关闭旧客户端并用当前安装器修复／重绑，审核归档不兼容的旧程序，再使用整套更新。",
        ["source_modified"] = "本机有新增或修改的源码，整套更新已停止。请先保留并审核这些改动，再重新预览。",
        ["recovery_required"] = "已有中断的切换事务需要先恢复，请保留当前目录并使用“恢复中断更新”。",
        ["internal_error"] = "更新未完成，详情保留在本机任务报告中。"
    };
    private readonly string anchor;
    private readonly string home;
    private readonly Func<ProcessStartInfo, Task<WorkerIdentity>> launch;
    private readonly Func<WorkerIdentity, WorkerState> inspect;
    private readonly Func<DateTimeOffset> now;
    private readonly bool supported;
    private readonly SemaphoreSlim starts = new(1, 1);
    private string StateDirectory => Path.Combine(anchor, "state");
    private string ReportFile => Path.Combine(StateDirectory, ReportName);
    private string JobFile => Path.Combine(StateDirectory, JobName);

    internal enum WorkerState { Gone, Running, Unknown }
    internal sealed record WorkerIdentity(int Pid, DateTimeOffset? StartedAt, string Executable);
    private sealed record Job(string JobId, string Action, string AnchorRoot, string QpetHome,
        DateTimeOffset StartedAt, DateTimeOffset DeadlineAt, WorkerIdentity? Worker = null,
        string Status = "queued", string ErrorCode = "", string Mode = "stable", string PlanId = "", string PlanHash = "");
    private sealed record Installation(string ActiveRoot, string Script, string Executable);
    internal sealed record FileChange(string Path, string Status);
    internal sealed record ComponentVersion(string Id, string FromVersion, string ToVersion, string FromCommit, string ToCommit);
    internal sealed record ReleasePlan(string Tag, string Commit, string Name, string Url, long Size, string Sha256);
    internal sealed record UpdatePlan(string PlanId, string PlanHash, string Mode, string CandidateCommit,
        DateTimeOffset ExpiresAt, string Risk, FileChange[] Changes, ComponentVersion[] Versions, string ValidationUrl,
        string Scope, ReleasePlan? Release);
    internal sealed record Snapshot
    {
        public bool Available { get; init; }
        public bool Running { get; init; }
        public string Status { get; init; } = "idle";
        public string Stage { get; init; } = "";
        public string Message { get; init; } = "尚未执行本地更新。";
        public string JobId { get; init; } = "";
        public string Action { get; init; } = "";
        public DateTimeOffset? StartedAt { get; init; }
        public DateTimeOffset? FinishedAt { get; init; }
        public bool RollbackAvailable { get; init; }
        public bool RestartRequired { get; init; }
        public string ErrorCode { get; init; } = "";
        public string FromCommit { get; init; } = "";
        public string ToCommit { get; init; } = "";
        public string[] Conflicts { get; init; } = [];
        public string DataPolicy { get; init; } = "";
        public bool RetainedNewerData { get; init; }
        public bool AutoRolledBack { get; init; }
        public bool RecoveryRequired { get; init; }
        public UpdatePlan? Preview { get; init; }
        public string ReportPath => "state/" + ReportName;
    }

    internal LocalUpstreamUpdate(string suiteRoot, string qpetHome,
        Func<ProcessStartInfo, Task<WorkerIdentity>>? launcher = null,
        Func<WorkerIdentity, WorkerState>? inspector = null,
        Func<DateTimeOffset>? clock = null, bool? supportedPlatform = null)
    {
        anchor = ResolveAnchor(suiteRoot);
        home = CompanionSuite.AbsoluteDirectory(qpetHome);
        launch = launcher ?? LaunchWorker;
        inspect = inspector ?? InspectWorker;
        now = clock ?? (() => DateTimeOffset.UtcNow);
        supported = supportedPlatform ?? OperatingSystem.IsWindows();
    }

    private static bool SamePath(string left, string right) => string.Equals(left, right,
        OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal);
    private static string Text(JsonNode? value) => value is JsonValue item && item.TryGetValue<string>(out var text) ? text : "";
    private static bool Flag(JsonNode? value) => value is JsonValue item && item.TryGetValue<bool>(out var flag) && flag;
    private static DateTimeOffset? Date(JsonNode? value) => DateTimeOffset.TryParse(Text(value), out var date) ? date : null;
    private static bool Schema(JsonObject value) => value["schemaVersion"] is JsonValue item && item.TryGetValue<int>(out var version) && version == 1;
    private static string Commit(JsonNode? value) => CommitPattern.IsMatch(Text(value)) ? Text(value).ToLowerInvariant() : "";
    private static string DirectoryPath(JsonNode? value) => CompanionSuite.AbsoluteDirectory(Text(value));

    // Validate every existing path component, including the final file. A link
    // must not turn a fixed report or generation path into a different location.
    private static void NoLinks(string path)
    {
        var current = Path.GetPathRoot(path)!;
        foreach (var part in path[current.Length..].Split([Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar], StringSplitOptions.RemoveEmptyEntries))
        {
            current = Path.Combine(current, part);
            try
            {
                if ((File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0)
                    throw new SuiteOperationException(InvalidInstallation);
            }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
        }
    }

    private static JsonObject? Read(string path, int limit = 256 * 1024)
    {
        NoLinks(path);
        try
        {
            using var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
            var buffer = new byte[limit + 1];
            var size = file.ReadAtLeast(buffer, buffer.Length, false);
            if (size > limit) throw new InvalidDataException("Metadata exceeds its bounded size.");
            return JsonNode.Parse(buffer.AsSpan(0, size)) as JsonObject ?? throw new InvalidDataException("Metadata is not an object.");
        }
        catch (FileNotFoundException) { return null; }
        catch (DirectoryNotFoundException) { return null; }
    }

    private static void ValidateGeneration(string anchorRoot, string activeRoot, string generation, string qpetHome)
    {
        if (!JobIdPattern.IsMatch(generation) ||
            !SamePath(activeRoot, Path.Combine(anchorRoot, "updates", generation, "suite")))
            throw new SuiteOperationException(InvalidInstallation);
        NoLinks(activeRoot);
        var owner = Read(Path.Combine(activeRoot, "state", "local-upstream-owner.json"));
        var installation = Read(Path.Combine(activeRoot, "state", "install.json"));
        if (owner is null || installation is null || !Schema(owner) ||
            !SamePath(DirectoryPath(owner["anchorRoot"]), anchorRoot) || Text(owner["generation"]) != generation ||
            !SamePath(DirectoryPath(installation["localUpdateRoot"]), anchorRoot) ||
            !SamePath(DirectoryPath(installation["root"]), activeRoot) ||
            !SamePath(DirectoryPath(installation["qpetHome"]), qpetHome))
            throw new SuiteOperationException(InvalidInstallation);
    }

    internal static string ResolveAnchor(string configuredRoot)
    {
        try
        {
            var root = CompanionSuite.AbsoluteDirectory(configuredRoot);
            NoLinks(root);
            var installation = Read(Path.Combine(root, "state", "install.json"));
            if (installation?["localUpdateRoot"] is null) return root;
            var origin = DirectoryPath(installation["localUpdateRoot"]);
            if (SamePath(origin, root)) return root;
            var original = Read(Path.Combine(origin, "state", "install.json"));
            if (original is null || !SamePath(DirectoryPath(original["root"]), origin))
                throw new SuiteOperationException(InvalidInstallation);
            var generation = Path.GetFileName(Path.GetDirectoryName(root)) ?? "";
            ValidateGeneration(origin, root, generation, DirectoryPath(original["qpetHome"]));
            return origin;
        }
        catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException or JsonException or ArgumentException or InvalidOperationException)
        { throw new SuiteOperationException(InvalidInstallation); }
    }

    internal static string ResolveActive(string anchorRoot)
    {
        try
        {
            var root = ResolveAnchor(anchorRoot);
            var pointer = Read(Path.Combine(root, "state", "local-upstream-active.json"));
            if (pointer is null) return root;
            var original = Read(Path.Combine(root, "state", "install.json"));
            if (original is null || !Schema(pointer) || !SamePath(DirectoryPath(pointer["anchorRoot"]), root) ||
                !SamePath(DirectoryPath(original["root"]), root) ||
                !SamePath(DirectoryPath(pointer["qpetHome"]), DirectoryPath(original["qpetHome"])))
                throw new SuiteOperationException(InvalidInstallation);
            var active = DirectoryPath(pointer["activeRoot"]);
            ValidateGeneration(root, active, Text(pointer["generation"]), DirectoryPath(pointer["qpetHome"]));
            var previous = DirectoryPath(pointer["previousRoot"]);
            if (!SamePath(previous, root))
                ValidateGeneration(root, previous, Path.GetFileName(Path.GetDirectoryName(previous)) ?? "", DirectoryPath(pointer["qpetHome"]));
            if (Date(pointer["activatedAt"]) is null || Commit(pointer["sourceCommit"]).Length == 0)
                throw new SuiteOperationException(InvalidInstallation);
            return active;
        }
        catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException or JsonException or ArgumentException or InvalidOperationException)
        { throw new SuiteOperationException(InvalidInstallation); }
    }

    private Installation Binding(bool requireWhole = false)
    {
        var active = ResolveActive(anchor);
        var installation = Read(Path.Combine(active, "state", "install.json"));
        var owner = Read(Path.Combine(active, "state", "owner.json"));
        if (installation is null || !Schema(installation) || Text(installation["sourceMode"]) != "Vendor" ||
            owner is null || !Schema(owner) || Text(owner["application"]) != "Q-PET Suite" ||
            !SamePath(DirectoryPath(installation["root"]), active) ||
            !SamePath(DirectoryPath(installation["qpetHome"]), home) ||
            File.Exists(Path.Combine(anchor, "state", "relocation-pending.json")) ||
            File.Exists(Path.Combine(active, "state", "relocation-pending.json")))
            throw new SuiteOperationException(InvalidInstallation);
        NoLinks(home);
        // A repository fallback bootstraps installations made before this
        // controller was copied. Both paths come from installed metadata only.
        var scripts = new List<string>();
        var repository = Text(installation["repository"]);
        if (Path.IsPathFullyQualified(repository))
        {
            var candidate = Path.Combine(CompanionSuite.AbsoluteDirectory(repository), "tools", "Update-QPetSuite.ps1");
            NoLinks(candidate);
            scripts.Add(candidate);
        }
        scripts.Add(Path.Combine(anchor, "control", "tools", "Update-QPetSuite.ps1"));
        // A rollback may select a historical source checkout. The live panel
        // must never send preview/confirmation flags to its older wrapper or
        // silently invoke the legacy immediate-update command.
        var script = scripts.FirstOrDefault(script => SupportsPlanProtocol(script, requireWhole));
        if (script is null) throw new SuiteOperationException(Errors["updater_unsupported"]);
        var executable = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),
            "WindowsPowerShell", "v1.0", "powershell.exe");
        return new(active, script, executable);
    }

    private static bool SupportsPlanProtocol(string script, bool requireWhole = false)
    {
        NoLinks(script);
        var worker = Path.Combine(Path.GetDirectoryName(script)!, "upstream", "local_update.py");
        NoLinks(worker);
        if (!File.Exists(script) || !File.Exists(worker) || new FileInfo(worker).Length > 1024 * 1024) return false;
        var code = File.ReadAllText(worker);
        return Regex.IsMatch(code, @"^PLAN_PROTOCOL[ \t]*=[ \t]*1[ \t]*(?:#[^\r\n]*)?\r?$", RegexOptions.Multiline | RegexOptions.CultureInvariant) &&
            (!requireWhole || Regex.IsMatch(code, @"^WHOLE_SUITE_PROTOCOL[ \t]*=[ \t]*1[ \t]*(?:#[^\r\n]*)?\r?$", RegexOptions.Multiline | RegexOptions.CultureInvariant));
    }

    private bool MaintenanceRequiresWhole(string action, string activeRoot)
    {
        if (action is not ("recover" or "rollback")) return false;
        try
        {
            if (!SamePath(ResolveActive(anchor), activeRoot)) throw new SuiteOperationException(InvalidInstallation);
            var required = false;
            void IncludeInstallation(string root)
            {
                if (!SamePath(root, anchor))
                    ValidateGeneration(anchor, root, Path.GetFileName(Path.GetDirectoryName(root)) ?? "", home);
                var installed = Read(Path.Combine(root, "state", "install.json"));
                if (installed is null || !Schema(installed) || !SamePath(DirectoryPath(installed["root"]), root) ||
                    !SamePath(DirectoryPath(installed["qpetHome"]), home))
                    throw new SuiteOperationException(InvalidInstallation);
                if (installed.ContainsKey("wholeSuiteProgram"))
                {
                    if (!JobIdPattern.IsMatch(Text(installed["wholeSuiteProgram"])))
                        throw new SuiteOperationException(InvalidInstallation);
                    required = true;
                }
            }
            IncludeInstallation(activeRoot);
            var pointer = Read(Path.Combine(StateDirectory, "local-upstream-active.json"));
            if (pointer is not null)
            {
                if (!Schema(pointer) || !SamePath(DirectoryPath(pointer["anchorRoot"]), anchor) ||
                    !SamePath(DirectoryPath(pointer["qpetHome"]), home) || !SamePath(DirectoryPath(pointer["activeRoot"]), activeRoot))
                    throw new SuiteOperationException(InvalidInstallation);
                IncludeInstallation(DirectoryPath(pointer["previousRoot"]));
            }
            // The first program switch can die before publishing an active
            // pointer. Its durable journal is still authoritative for which
            // recovery protocol is needed; a report mode alone is insufficient.
            var journal = Read(Path.Combine(StateDirectory, "local-upstream-transaction.json"));
            if (journal is not null)
            {
                if (!Schema(journal) || !JobIdPattern.IsMatch(Text(journal["jobId"])) ||
                    !SamePath(DirectoryPath(journal["qpetHome"]), home) || Text(journal["phase"]) is not
                        ("quiescing" or "copying" or "activating" or "published" or "verified" or "completed" or "recovered"))
                    throw new SuiteOperationException(InvalidInstallation);
                var oldRoot = DirectoryPath(journal["oldRoot"]);
                var nextRoot = DirectoryPath(journal["nextRoot"]);
                if (!SamePath(activeRoot, oldRoot) && !SamePath(activeRoot, nextRoot))
                    throw new SuiteOperationException(InvalidInstallation);
                IncludeInstallation(oldRoot);
                IncludeInstallation(nextRoot);
                if (journal["oldProgram"] is not null || journal["nextProgram"] is not null)
                {
                    foreach (var key in new[] { "oldProgram", "nextProgram" })
                        if (Text(journal[key]) != "legacy" && !JobIdPattern.IsMatch(Text(journal[key])))
                            throw new SuiteOperationException(InvalidInstallation);
                    required = true;
                }
            }
            return required;
        }
        catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException or JsonException or ArgumentException or InvalidOperationException)
        { throw new SuiteOperationException(InvalidInstallation); }
    }

    private Job? ReadJob()
    {
        var value = Read(JobFile, 32 * 1024);
        if (value is null) return null;
        var job = value.Deserialize<Job>(Json) ?? throw new InvalidDataException("Invalid updater job.");
        if (!JobIdPattern.IsMatch(job.JobId) || job.Action is not ("update" or "rollback" or "preview" or "recover") ||
            !SamePath(CompanionSuite.AbsoluteDirectory(job.AnchorRoot), anchor) ||
            !SamePath(CompanionSuite.AbsoluteDirectory(job.QpetHome), home) ||
            job.DeadlineAt - job.StartedAt != JobLimit || job.StartedAt > now().AddMinutes(1) ||
            job.Status is not ("queued" or "running" or "failed"))
            throw new InvalidDataException("Invalid updater job binding.");
        return job;
    }

    private WorkerState Worker(Job? job)
    {
        if (job?.Worker is null) return WorkerState.Gone;
        try { return inspect(job.Worker); }
        catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException or InvalidOperationException or Win32Exception)
        { return WorkerState.Unknown; }
    }

    private WorkerState ReportWorker(JsonObject report, string activeRoot)
    {
        if (report["workerPid"] is not JsonValue number || !number.TryGetValue<int>(out var pid) || pid <= 0 ||
            Date(report["workerStartedAt"]) is not { } started)
            return WorkerState.Unknown;
        var roots = new HashSet<string>(OperatingSystem.IsWindows() ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal) { anchor, activeRoot };
        void IncludeGeneration(string generation)
        {
            if (!JobIdPattern.IsMatch(generation)) return;
            var candidate = Path.Combine(anchor, "updates", generation, "suite");
            try { ValidateGeneration(anchor, candidate, generation, home); roots.Add(candidate); }
            catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException or JsonException or ArgumentException or InvalidOperationException) { }
        }
        IncludeGeneration(Text(report["jobId"]));
        IncludeGeneration(Text(report["fromGeneration"]));
        var pointer = Read(Path.Combine(anchor, "state", "local-upstream-active.json"));
        if (pointer is not null)
        {
            _ = ResolveActive(anchor);
            var previous = DirectoryPath(pointer["previousRoot"]);
            if (SamePath(previous, anchor)) roots.Add(anchor);
            else IncludeGeneration(Path.GetFileName(Path.GetDirectoryName(previous)) ?? "");
        }
        var observed = WorkerState.Gone;
        var examined = false;
        foreach (var root in roots)
        {
            try
            {
                var installation = Read(Path.Combine(root, "state", "install.json"));
                var executable = Text(installation?["paths"]?["python"]);
                if (!Path.IsPathFullyQualified(executable) ||
                    !Path.GetFileName(executable).Equals("python.exe", StringComparison.OrdinalIgnoreCase)) continue;
                executable = Path.GetFullPath(executable);
                var relative = Path.GetRelativePath(root, executable);
                if (Path.IsPathFullyQualified(relative) || relative == ".." || relative.StartsWith(".." + Path.DirectorySeparatorChar, StringComparison.Ordinal)) continue;
                NoLinks(executable);
                examined = true;
                var state = inspect(new(pid, started, executable));
                if (state == WorkerState.Running) return state;
                if (state == WorkerState.Unknown) observed = state;
            }
            catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException or JsonException or ArgumentException or InvalidOperationException or Win32Exception)
            { observed = WorkerState.Unknown; }
        }
        return examined ? observed : WorkerState.Unknown;
    }

    internal Snapshot Get()
    {
        if (!supported) return new() { Status = "unavailable", ErrorCode = "unsupported_platform", Message = "本地源码更新需要 Windows。" };
        Installation installation;
        try { installation = Binding(); }
        catch (SuiteOperationException error) when (error.Message == Errors["updater_unsupported"])
        { return new() { Status = "unavailable", ErrorCode = "updater_unsupported", Message = Errors["updater_unsupported"] }; }
        catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException or JsonException or ArgumentException or InvalidOperationException)
        { return new() { Status = "unavailable", ErrorCode = "invalid_installation", Message = InvalidInstallation }; }
        Job? job;
        try { job = ReadJob(); }
        catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException or JsonException or ArgumentException or InvalidOperationException)
        { return new() { Available = true, Status = "interrupted", ErrorCode = "state_invalid", Message = Errors["state_invalid"] }; }
        var worker = Worker(job);
        var starting = worker == WorkerState.Gone && job is { Status: "running" } &&
            now() - job.StartedAt < TimeSpan.FromSeconds(30);
        var running = worker is WorkerState.Running or WorkerState.Unknown ||
            job is { Worker: null, Status: "queued" } && now() < job.DeadlineAt || starting;
        var fallback = new Snapshot
        {
            Available = true, Running = running, JobId = job?.JobId ?? "", Action = job?.Action ?? "",
            StartedAt = job?.StartedAt, Status = job is null ? "idle" : running ? "running" : job.Status == "failed" ? "failed" : "interrupted",
            Stage = running ? job?.Worker is null || starting ? "queued" : "validating" : "",
            ErrorCode = job is null || running ? "" : job.Status == "failed" ? "launch_failed" : "interrupted",
            Message = job is null ? "尚未执行本地更新。" : running ? Stages[job?.Worker is null || starting ? "queued" : "validating"] :
                Errors[job.Status == "failed" ? "launch_failed" : "interrupted"]
        };
        try
        {
            var report = Read(ReportFile, 8 * 1024 * 1024);
            if (report is null) return Deadline(fallback, job);
            var id = Text(report["jobId"]);
            var action = Text(report["action"]);
            var status = Text(report["status"]);
            var stage = Text(report["stage"]);
            if (!Schema(report) || !JobIdPattern.IsMatch(id) || action is not ("update" or "rollback" or "preview" or "recover") ||
                status is not ("queued" or "running" or "conflict" or "failed" or "completed" or "rolled_back" or "recovered" or "no_updates" or "preview_ready") ||
                !Stages.ContainsKey(stage) || Date(report["startedAt"]) is null)
                throw new InvalidDataException("Invalid updater report.");
            if (job is not null && id != job.JobId)
            {
                // Another entry point or an older panel may have recorded a
                // different job. Its still-owned supervisor takes precedence
                // over a newer launcher record; never unlock live mutations.
                if (report["workerPid"] is null ||
                    ReportWorker(report, installation.ActiveRoot) == WorkerState.Gone)
                    return Deadline(fallback, job);
                job = null;
                fallback = fallback with { Running = true };
            }
            if (job is not null && action != job.Action)
                throw new InvalidDataException("Invalid updater report.");
            if (status is "completed" or "rolled_back" && (!Flag(report["activated"]) || !Flag(report["healthVerified"])) ||
                status == "no_updates" && !Flag(report["checkVerified"]) ||
                status == "recovered" && (action != "recover" || !Flag(report["recoveryVerified"])) ||
                status == "preview_ready" && (action != "preview" || !Flag(report["checkVerified"])))
                return fallback with { Status = "interrupted", Stage = "recovery", ErrorCode = "interrupted", Message = Errors["interrupted"] };
            var terminal = status is "conflict" or "failed" or "completed" or "rolled_back" or "recovered" or "no_updates" or "preview_ready";
            if (report["workerPid"] is not null)
            {
                // The PowerShell launcher may exit before its independent
                // supervisor. Only a bound Python image and matching creation
                // time can extend the accepted job's ownership.
                worker = ReportWorker(report, installation.ActiveRoot);
                running = worker is WorkerState.Running or WorkerState.Unknown;
            }
            var errorCode = Text(report["errorCode"]);
            if (!Errors.ContainsKey(errorCode)) errorCode = status == "failed" ? "internal_error" : "";
            var message = status switch
            {
                "completed" => "新版本已完成激活和健康检查。",
                "rolled_back" => "已恢复上一代运行版本并通过健康检查。",
                "recovered" => "中断的更新事务已恢复；当前组件版本已保留，未开始新的构建。",
                "no_updates" => "已完成上游检查，当前没有需要应用的更新。",
                "preview_ready" => "更新预览已就绪。请核对版本、风险及文件清单；确认后才会构建和切换组件。",
                "conflict" => "本地改动与更新源码存在冲突，已停止自动更新并保留冲突报告。",
                "failed" => Errors[errorCode],
                _ => Stages[stage]
            };
            var snapshot = fallback with
            {
                JobId = id, Action = action, Status = status, Stage = stage, Message = message,
                Running = terminal ? worker is WorkerState.Running or WorkerState.Unknown :
                    report["workerPid"] is not null ? running : running || job is null,
                StartedAt = Date(report["startedAt"]) ?? job?.StartedAt, FinishedAt = terminal ? Date(report["finishedAt"]) : null,
                RollbackAvailable = Flag(report["rollbackAvailable"]), RestartRequired = Flag(report["restartRequired"]),
                ErrorCode = errorCode, FromCommit = Commit(report["fromCommit"]), ToCommit = Commit(report["toCommit"]),
                Conflicts = (report["conflicts"] as JsonArray)?.Select(item => item is JsonObject obj ? Text(obj["path"]) : Text(item))
                    .Where(SafeConflictPath).Distinct(StringComparer.Ordinal).Take(64).ToArray() ?? [],
                DataPolicy = Text(report["dataPolicy"]) is "preserve-current-data" or "previous-generation-snapshot" ? Text(report["dataPolicy"]) : "",
                RetainedNewerData = Flag(report["retainedNewerData"]),
                AutoRolledBack = Flag(report["autoRolledBack"]),
                RecoveryRequired = Flag(report["recoveryRequired"]),
                Preview = status == "preview_ready" ? ReadPreview(report["preview"] as JsonObject) : null
            };
            if (!terminal && !snapshot.Running)
                return snapshot with { Status = "interrupted", Stage = "recovery", ErrorCode = "interrupted", Message = Errors["interrupted"] };
            return terminal ? snapshot : Deadline(snapshot, job, Date(report["deadlineAt"]));
        }
        catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException or JsonException or ArgumentException or InvalidOperationException)
        { return fallback with { ErrorCode = "state_invalid", Message = Errors["state_invalid"] }; }
    }

    private Snapshot Deadline(Snapshot snapshot, Job? job, DateTimeOffset? reportedDeadline = null)
    {
        var maximum = job?.DeadlineAt ?? snapshot.StartedAt + JobLimit;
        var deadline = reportedDeadline is { } reported && maximum is { } limit && reported < limit ? reported : maximum;
        return deadline is { } at && now() >= at
            ? snapshot with { Status = "interrupted", Stage = "recovery", ErrorCode = "timeout", Message = Errors["timeout"] } : snapshot;
    }

    private static bool SafeConflictPath(string path) => path.Length is > 0 and <= 240 && !Path.IsPathFullyQualified(path) &&
        !path.Any(c => char.IsControl(c) || c is '\\' or ':') && path.Split('/').All(part => part is not ("" or "." or "..")) &&
        (new[] { "vendor/", "panel/", "tools/", "integrations/", "deploy/", "contracts/", "third_party/" }.Any(prefix => path.StartsWith(prefix, StringComparison.Ordinal)) ||
            path is "README.md" or "COOPERATION.md" or "CAPABILITIES.md" or "SHA256SUMS.txt");

    private static bool SafePlanPath(string path) => path.Length is > 0 and <= 1024 && !Path.IsPathFullyQualified(path) &&
        !path.Any(c => char.IsControl(c) || c is '\\' or ':') && path.Split('/').All(part => part is not ("" or "." or ".."));

    private static UpdatePlan ReadPreview(JsonObject? value)
    {
        if (value is null || !JobIdPattern.IsMatch(Text(value["planId"])) || !HashPattern.IsMatch(Text(value["planHash"])) ||
            Text(value["mode"]) is not ("stable" or "advanced" or "whole" or "whole-release") || Commit(value["candidateCommit"]).Length == 0 ||
            Date(value["expiresAt"]) is not { } expires || Text(value["risk"]) is not ("low" or "medium" or "high") ||
            Text(value["scope"]) != (Text(value["mode"]) is "whole" or "whole-release" ? "qpet-program-and-upstream-components" : "upstream-components-and-controller") ||
            value["changes"] is not JsonArray { Count: <= 10000 } changes ||
            (changes.Count == 0 && Text(value["mode"]) is not ("whole" or "whole-release")) || value["versions"] is not JsonArray { Count: 6 } versions)
            throw new InvalidDataException("Invalid update preview.");
        var files = new List<FileChange>();
        foreach (var item in changes)
        {
            if (item is not JsonObject row || !SafePlanPath(Text(row["path"])) || Text(row["status"]) is not ("added" or "removed" or "modified"))
                throw new InvalidDataException("Invalid update file list.");
            files.Add(new(Text(row["path"]), Text(row["status"])));
        }
        var ids = new HashSet<string>(["llbot", "ntqq", "onebot11", "astrbot", "maibot", "maiOneBot"], StringComparer.Ordinal);
        var components = new List<ComponentVersion>();
        foreach (var item in versions)
        {
            if (item is not JsonObject row || !ids.Remove(Text(row["id"])) ||
                !Regex.IsMatch(Text(row["fromVersion"]), "^[0-9A-Za-z][0-9A-Za-z.+_-]{0,79}$", RegexOptions.CultureInvariant) ||
                !Regex.IsMatch(Text(row["toVersion"]), "^[0-9A-Za-z][0-9A-Za-z.+_-]{0,79}$", RegexOptions.CultureInvariant) ||
                Commit(row["fromCommit"]).Length == 0 || Commit(row["toCommit"]).Length == 0)
                throw new InvalidDataException("Invalid update version list.");
            components.Add(new(Text(row["id"]), Text(row["fromVersion"]), Text(row["toVersion"]), Commit(row["fromCommit"]), Commit(row["toCommit"])));
        }
        var validationUrl = "";
        if (Text(value["mode"]) is "stable" or "whole" or "whole-release")
        {
            if (value["validation"] is not JsonObject proof || Commit(proof["commit"]) != Commit(value["candidateCommit"]) ||
                proof["runId"] is not JsonValue run || !run.TryGetValue<long>(out var runId) || runId <= 0)
                throw new InvalidDataException("Missing stable update validation.");
            validationUrl = $"https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/{runId}";
        }
        ReleasePlan? release = null;
        if (Text(value["mode"]) == "whole-release")
        {
            if (value["release"] is not JsonObject selected ||
                !Regex.IsMatch(Text(selected["tag"]), "^q-pet-suite-[0-9]{4}\\.[0-9]{2}\\.[0-9]{2}-[a-f0-9]{7,12}(\\.[1-9][0-9]{0,2})?$", RegexOptions.CultureInvariant) ||
                Commit(selected["commit"]) != Commit(value["candidateCommit"]) ||
                selected["size"] is not JsonValue bytes || !bytes.TryGetValue<long>(out var size) || size is <= 0 or > 1073741824 ||
                !HashPattern.IsMatch(Text(selected["sha256"])))
                throw new InvalidDataException("Invalid suite release preview.");
            var tag = Text(selected["tag"]);
            var name = $"Q-PET-Suite-{tag}-Windows-x64.zip";
            var url = $"https://github.com/48ytw4q7zg-sudo/Q-PET/releases/download/{tag}/{name}";
            if (Text(selected["name"]) != name || Text(selected["url"]) != url ||
                !Commit(value["candidateCommit"]).StartsWith(tag.Split('-')[4].Split('.')[0], StringComparison.Ordinal))
                throw new InvalidDataException("Invalid suite release locator.");
            release = new(tag, Commit(selected["commit"]), name, url, size, Text(selected["sha256"]));
        }
        else if (Text(value["mode"]) == "whole" && value["release"] is not null)
            throw new InvalidDataException("Main source plans cannot claim a published release.");
        return new(Text(value["planId"]), Text(value["planHash"]), Text(value["mode"]), Commit(value["candidateCommit"]),
            expires, Text(value["risk"]), files.ToArray(), components.ToArray(), validationUrl, Text(value["scope"]), release);
    }

    private string ValidateConfirmation(string planId, string planHash, bool confirmAdvanced, string active)
    {
        if (!JobIdPattern.IsMatch(planId) || !HashPattern.IsMatch(planHash))
            throw new SuiteOperationException(Errors["preview_required"]);
        try
        {
            var folder = Path.Combine(anchor, "updates", planId);
            var value = Read(Path.Combine(folder, "plan.json"), 8 * 1024 * 1024);
            if (value is null || !Schema(value) || Text(value["planId"]) != planId || Text(value["planHash"]) != planHash ||
                !SamePath(DirectoryPath(value["anchorRoot"]), anchor) || !SamePath(DirectoryPath(value["qpetHome"]), home) ||
                !SamePath(DirectoryPath(value["activeRoot"]), active) || File.Exists(Path.Combine(folder, "plan-consumed.json")))
                throw new SuiteOperationException(Errors["plan_invalid"]);
            var preview = ReadPreview(value);
            if (Date(value["createdAt"]) is not { } created || created > now() || preview.ExpiresAt - created != TimeSpan.FromHours(24) || now() >= preview.ExpiresAt)
                throw new SuiteOperationException(Errors["plan_expired"]);
            if (preview.Mode == "advanced" && !confirmAdvanced)
                throw new SuiteOperationException(Errors["advanced_confirmation_required"]);
            return preview.Mode;
        }
        catch (SuiteOperationException) { throw; }
        catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException or JsonException or ArgumentException or InvalidOperationException)
        { throw new SuiteOperationException(Errors["plan_invalid"]); }
    }

    internal void AssertIdle()
    {
        if (Get().Running) throw new SuiteOperationException(Errors["update_busy"]);
    }

    internal Task<Snapshot> PreviewAsync(string mode, CancellationToken ct) => BeginAsync("preview", ct, mode);
    internal Task<Snapshot> ConfirmAsync(string planId, string planHash, bool confirmAdvanced, CancellationToken ct) =>
        BeginAsync("update", ct, planId: planId, planHash: planHash, confirmAdvanced: confirmAdvanced);
    internal Task<Snapshot> RollbackAsync(CancellationToken ct) => BeginAsync("rollback", ct);
    internal Task<Snapshot> RecoverAsync(CancellationToken ct) => BeginAsync("recover", ct);

    private async Task<Snapshot> BeginAsync(string action, CancellationToken ct, string mode = "stable", string planId = "", string planHash = "", bool confirmAdvanced = false)
    {
        await starts.WaitAsync(ct);
        try
        {
            var current = Get();
            if (!current.Available) throw new SuiteOperationException(current.Message);
            if (current.Running)
                return current.Action == action ? current : throw new SuiteOperationException(Errors["update_busy"]);
            if (current.ErrorCode == "state_invalid") throw new SuiteOperationException(current.Message);
            if (action == "preview" && mode is not ("stable" or "advanced" or "whole" or "whole-release")) throw new SuiteOperationException(Errors["plan_invalid"]);
            if (action == "preview" && current.RecoveryRequired) throw new SuiteOperationException(Errors["recovery_required"]);
            if (action == "recover" && !current.RecoveryRequired)
                throw new SuiteOperationException("当前没有需要恢复的中断更新。");
            if (action == "rollback" && !current.RollbackAvailable)
                throw new SuiteOperationException("当前没有经过确认的可回滚版本。");
            var installation = Binding();
            if (action == "update") mode = ValidateConfirmation(planId, planHash, confirmAdvanced, installation.ActiveRoot);
            if (mode is "whole" or "whole-release" || MaintenanceRequiresWhole(action, installation.ActiveRoot))
                installation = Binding(requireWhole: true);
            var lockPath = Path.Combine(StateDirectory, "local-upstream-update-panel.lock");
            NoLinks(lockPath);
            FileStream starter;
            try { starter = new FileStream(lockPath, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None); }
            catch (IOException)
            {
                current = Get();
                if (current.Running && current.Action == action) return current;
                throw new SuiteOperationException(Errors["update_busy"]);
            }
            using (starter)
            {
                current = Get();
                if (current.Running)
                    return current.Action == action ? current : throw new SuiteOperationException(Errors["update_busy"]);
                ct.ThrowIfCancellationRequested();
                var at = now();
                if (action == "update")
                {
                    mode = ValidateConfirmation(planId, planHash, confirmAdvanced, installation.ActiveRoot);
                }
                if (mode is "whole" or "whole-release" || MaintenanceRequiresWhole(action, installation.ActiveRoot))
                    installation = Binding(requireWhole: true);
                var job = new Job(Guid.NewGuid().ToString("N"), action, anchor, home, at, at + JobLimit, Mode: mode, PlanId: planId, PlanHash: planHash);
                Save(job);
                // Once accepted, browser cancellation or panel shutdown must not
                // terminate a transaction that may be switching its own build.
                WorkerIdentity? accepted = null;
                try
                {
                    var start = new ProcessStartInfo(installation.Executable)
                    {
                        UseShellExecute = true, WindowStyle = ProcessWindowStyle.Hidden,
                        WorkingDirectory = anchor
                    };
                    foreach (var arg in new[] { "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                        installation.Script, "-Root", anchor, "-QPetHome", home, "-JobId", job.JobId }) start.ArgumentList.Add(arg);
                    if (action == "rollback") start.ArgumentList.Add("-Rollback");
                    if (action == "recover") start.ArgumentList.Add("-RecoverPending");
                    if (action == "preview")
                        foreach (var arg in new[] { "-Preview", "-Mode", mode }) start.ArgumentList.Add(arg);
                    if (action == "update")
                    {
                        foreach (var arg in new[] { "-PlanId", planId, "-PlanHash", planHash }) start.ArgumentList.Add(arg);
                        if (mode == "advanced") start.ArgumentList.Add("-ConfirmAdvanced");
                    }
                    accepted = await launch(start);
                    if (accepted.Pid <= 0) throw new InvalidOperationException("Worker did not return a process identity.");
                }
                catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException or InvalidOperationException or Win32Exception or ArgumentException)
                { accepted = null; Save(job with { Status = "failed", ErrorCode = "launch_failed" }); }
                // A persistence failure after Process.Start must not overwrite
                // the accepted job with a false "not started" record.
                if (accepted is not null) Save(job with { Worker = accepted, Status = "running" });
            }
            return Get();
        }
        finally { starts.Release(); }
    }

    private void Save(Job job)
    {
        NoLinks(JobFile);
        var temporary = JobFile + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            File.WriteAllText(temporary, JsonSerializer.Serialize(job, Json), new UTF8Encoding(false));
            File.Move(temporary, JobFile, true);
        }
        catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException)
        { throw new SuiteOperationException("无法保存本地更新任务记录，操作未获确认。"); }
        finally { if (File.Exists(temporary)) File.Delete(temporary); }
    }

    public void Dispose() => starts.Dispose();

    private static Task<WorkerIdentity> LaunchWorker(ProcessStartInfo start)
    {
        using var process = Process.Start(start) ?? throw new InvalidOperationException("Worker could not start.");
        DateTimeOffset? started = null;
        try { started = process.StartTime.ToUniversalTime(); }
        catch (Exception error) when (error is InvalidOperationException or Win32Exception) { }
        return Task.FromResult(new WorkerIdentity(process.Id, started, start.FileName));
    }

    internal static WorkerState InspectWorker(WorkerIdentity identity)
    {
        if (identity.Pid <= 0 || !Path.IsPathFullyQualified(identity.Executable)) return WorkerState.Gone;
        try
        {
            using var process = Process.GetProcessById(identity.Pid);
            if (process.HasExited) return WorkerState.Gone;
            if (identity.StartedAt is null) return WorkerState.Unknown;
            // Python reports microsecond UTC timestamps while Windows stores
            // FILETIME ticks. Allow only the sub-millisecond encoding boundary.
            if ((process.StartTime.ToUniversalTime() - identity.StartedAt.Value.UtcDateTime).Duration() > TimeSpan.FromMilliseconds(1))
                return WorkerState.Gone;
            if (process.MainModule?.FileName is not { } executable) return WorkerState.Unknown;
            return SamePath(executable, identity.Executable) ? WorkerState.Running : WorkerState.Gone;
        }
        catch (ArgumentException) { return WorkerState.Gone; }
        catch (InvalidOperationException) { return WorkerState.Gone; }
        catch (Win32Exception) { return WorkerState.Unknown; }
    }
}
