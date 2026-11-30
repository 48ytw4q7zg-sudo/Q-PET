using System.Net;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace QPet;

// GitHub metadata only. This service never reads provider credentials, invokes a
// model, runs git, installs packages, or changes a running companion process.
internal sealed class UpstreamMaintenance(string suiteRoot, HttpMessageHandler? handler = null,
    Func<DateTimeOffset>? now = null) : IDisposable
{
    private const string Project = "48ytw4q7zg-sudo/Q-PET";
    private const string ReportPath = "third_party/upstream-status.json";
    private const string StatusRef = "refs/notes/qpet-upstream-status";
    private const string StatusBranch = "automation/upstream-status";
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);
    private static readonly TimeSpan CacheDuration = TimeSpan.FromMinutes(15);
    private static readonly Regex StableTag = new("^v?(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)$", RegexOptions.CultureInvariant);
    private static readonly Dictionary<string, (string Name, string Repository)> Sources = new(StringComparer.Ordinal)
    {
        ["llbot"] = ("LLBot", "LuckyLilliaDev/LuckyLilliaBot"),
        ["ntqq"] = ("NTQQ", "LuckyLilliaDev/lucky-lillia-plugin-ntqq-protocol"),
        ["onebot11"] = ("OneBot11", "LuckyLilliaDev/lucky-lillia-plugin-onebot11"),
        ["astrbot"] = ("AstrBot", "AstrBotDevs/AstrBot"),
        ["maibot"] = ("MaiBot", "Mai-with-u/MaiBot"),
        ["maiOneBot"] = ("MaiBot OneBot 适配器", "Mai-with-u/MaiBot-SnowLuma-Adapter"),
    };
    private readonly string root = Path.GetFullPath(suiteRoot);
    private readonly HttpClient http = new(handler ?? new SocketsHttpHandler
    {
        AllowAutoRedirect = false, UseCookies = false, ConnectTimeout = TimeSpan.FromSeconds(8),
    }) { Timeout = Timeout.InfiniteTimeSpan };
    private readonly SemaphoreSlim operation = new(1, 1);
    private readonly SemaphoreSlim requests = new(5, 5);
    private DateTimeOffset Now => (now ?? (() => DateTimeOffset.UtcNow))();
    private string CacheFile => Path.Combine(root, "state", "upstream-check.json");

    internal sealed class Component
    {
        public string Id { get; set; } = "";
        public string Name { get; set; } = "";
        public string Repository { get; set; } = "";
        public string InstalledVersion { get; set; } = "";
        public string InstalledCommit { get; set; } = "";
        public string BundledVersion { get; set; } = "";
        public string BundledCommit { get; set; } = "";
        public string LatestVersion { get; set; } = "";
        public string LatestCommit { get; set; } = "";
        public string LatestUrl { get; set; } = "";
        public string CandidateSource { get; set; } = "";
        public string ReportCandidateVersion { get; set; } = "";
        public string ReportCandidateCommit { get; set; } = "";
        public string Status { get; set; } = "unverified";
        public string Error { get; set; } = "";
    }
    internal sealed record CheckRun(string Status, string Conclusion, string Commit, DateTimeOffset? At, string Url);
    internal sealed record PullRequest(int Number, string Commit, string Url);
    internal sealed record ReportStatus(string AttemptStatus, DateTimeOffset? AttemptAt, DateTimeOffset? SuccessAt, string Stage, string Source, string Commit = "");
    internal sealed class Snapshot
    {
        public bool Available { get; set; }
        public bool Enabled { get; set; }
        public bool AutoMerge { get; set; }
        public bool ReadOnly => true;
        public string Repository { get; set; } = Project;
        public string Schedule { get; set; } = "17 3 * * 1";
        public string Timezone { get; set; } = "UTC";
        public string WorkflowUrl => $"https://github.com/{Project}/actions/workflows/upstream.yml";
        public string ReportUrl => $"https://github.com/{Project}/blob/{(Regex.IsMatch(Report?.Commit ?? "", "^[a-f0-9]{40}$") ? Report!.Commit : Report?.Source == "automation-status-branch" ? StatusBranch : "main")}/{ReportPath}";
        public string PullsUrl => $"https://github.com/{Project}/pulls";
        public string InstalledAt { get; set; } = "";
        public string InstalledCommit { get; set; } = "";
        public bool? InstalledDirty { get; set; }
        public string BuildId { get; set; } = "";
        public string LastAttemptStatus { get; set; } = "never";
        public DateTimeOffset? LastAttemptAt { get; set; }
        public DateTimeOffset? LastSuccessAt { get; set; }
        public DateTimeOffset? NextCheckAt { get; set; }
        public bool Stale { get; set; } = true;
        public bool FromCache { get; set; }
        public string Error { get; set; } = "";
        public string MainCommit { get; set; } = "";
        public string LatestTestedCommit { get; set; } = "";
        public string LatestTestedUrl { get; set; } = "";
        public CheckRun? MainCheck { get; set; }
        public string MainValidationSource { get; set; } = "";
        public string AutomationState { get; set; } = "unknown";
        public CheckRun? AutomationRun { get; set; }
        public ReportStatus? Report { get; set; }
        public Component[] Components { get; set; } = [];
        public PullRequest[] UpdatePullRequests { get; set; } = [];
    }

    private static string Text(JsonNode? node) => node is JsonValue value && value.TryGetValue<string>(out var text) ? text : "";
    private static bool Flag(JsonNode? node) => node is JsonValue value && value.TryGetValue<bool>(out var flag) && flag;
    private static bool OptionalFixed(JsonObject value, string key, string expected) =>
        !value.TryGetPropertyValue(key, out var node) || node is JsonValue item && item.TryGetValue<string>(out var text) && text == expected;
    private static string Sha(JsonNode? node) => Regex.IsMatch(Text(node), "^[a-fA-F0-9]{40}$") ? Text(node).ToLowerInvariant() : "";
    private static string Version(JsonNode? node)
    {
        var text = Text(node);
        return text.Length <= 80 && StableTag.IsMatch(text) && System.Version.TryParse(text.TrimStart('v'), out _)
            ? text.TrimStart('v') : "";
    }
    private static DateTimeOffset? Date(JsonNode? node) => DateTimeOffset.TryParse(Text(node), out var at) ? at : null;
    private static JsonObject? ReadLocal(string file)
    {
        if (!File.Exists(file)) return null;
        if (new FileInfo(file).Length > 512 * 1024) throw new InvalidDataException("上游维护元数据过大。");
        return JsonNode.Parse(File.ReadAllBytes(file)) as JsonObject ?? throw new InvalidDataException("上游维护元数据格式无效。");
    }

    private (Snapshot Snapshot, JsonObject? Policy) LocalState()
    {
        var result = new Snapshot();
        try
        {
            var installation = ReadLocal(Path.Combine(root, "state", "install.json"));
            string? repository = null;
            var recorded = Text(installation?["repository"]);
            if (Path.IsPathFullyQualified(recorded) && Directory.Exists(recorded)) repository = Path.GetFullPath(recorded);
            string Resolve(string relative)
            {
                var controlled = Path.Combine(root, "control", relative);
                return File.Exists(controlled) || repository is null ? controlled : Path.Combine(repository, relative);
            }
            var policy = ReadLocal(Resolve("deploy/upstream-policy.json"));
            var manifest = ReadLocal(Resolve("deploy/components.lock.json"));
            if (policy is null || manifest is null)
            {
                result.Error = "当前安装还没有上游维护策略，请更新仓库后重新运行 Install-QPetSuite.cmd。";
                return (result, null);
            }
            if (policy["schemaVersion"] is not JsonValue schema || !schema.TryGetValue<int>(out var schemaVersion) || schemaVersion != 1 ||
                Text(policy["repository"]) != Project || Text(policy["defaultBranch"]) != "main" ||
                Text(policy["workflow"]) != "suite.yml" || Text(policy["reportPath"]) != ReportPath ||
                !OptionalFixed(policy, "statusRef", StatusRef) ||
                !(OptionalFixed(policy, "statusBranch", StatusBranch) || OptionalFixed(policy, "statusBranch", "")) ||
                Text(policy["channel"]) != "stable" || Text(policy["schedule"]?["timezone"]) != "UTC")
                throw new InvalidDataException("上游维护策略不受当前面板支持。");
            foreach (var (id, source) in Sources)
            {
                if (Text(policy["components"]?[id]?["repository"]) != source.Repository ||
                    Text(manifest["components"]?[id]?["repository"]).TrimEnd('/') != "https://github.com/" + source.Repository ||
                    Text(policy["components"]?[id]?["strategy"]) is not ("github-releases" or "npm-tags"))
                    throw new InvalidDataException("上游维护来源与安装锁不一致。");
            }
            result.Available = true;
            result.Enabled = Flag(policy["enabled"]);
            result.AutoMerge = Flag(policy["autoMerge"]);
            result.Schedule = Text(policy["schedule"]?["cron"]);
            result.InstalledAt = Date(installation?["installedAt"])?.ToString("O") ?? "";
            result.InstalledCommit = Sha(installation?["repositoryCommit"]);
            result.InstalledDirty = installation?["repositoryDirty"] is JsonValue dirty && dirty.TryGetValue<bool>(out var value) ? value : null;
            var build = Text(installation?["sourceBuild"]?["buildId"]);
            result.BuildId = Regex.IsMatch(build, "^[a-fA-F0-9]{64}$") ? build : "";
            result.Components = Sources.Select(item => new Component
            {
                Id = item.Key, Name = item.Value.Name, Repository = item.Value.Repository,
                InstalledVersion = Version(installation?["versions"]?[item.Key]),
                InstalledCommit = Sha(installation?["sourceBuild"]?["sources"]?[item.Key]?["upstreamCommit"]),
                BundledVersion = Version(manifest["components"]?[item.Key]?["version"]),
                BundledCommit = Sha(manifest["components"]?[item.Key]?["sourceCommit"]),
            }).ToArray();
            var report = ReadLocal(Resolve(ReportPath));
            if (report is not null) ApplyReport(result, report, "installed-seed");
            return (result, policy);
        }
        catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException or JsonException or ArgumentException or InvalidOperationException)
        {
            result.Available = false;
            result.Error = "无法读取可信的安装版本或上游维护策略，请重新运行当前仓库的安装入口。";
            return (result, null);
        }
    }

    internal Snapshot Get()
    {
        var (state, _) = LocalState();
        if (!state.Available) return state;
        try
        {
            var file = ReadLocal(CacheFile);
            var cache = file?.Deserialize<Snapshot>(Json);
            if (cache is not null && cache.Repository == Project && cache.LastAttemptAt <= Now)
            {
                state.LastAttemptAt = cache.LastAttemptAt; state.LastAttemptStatus = cache.LastAttemptStatus;
                state.LastSuccessAt = cache.LastSuccessAt; state.NextCheckAt = cache.LastAttemptAt + CacheDuration;
                state.Error = cache.Error; state.MainCommit = cache.MainCommit; state.MainCheck = cache.MainCheck;
                state.MainValidationSource = cache.MainValidationSource;
                state.LatestTestedCommit = cache.LatestTestedCommit; state.LatestTestedUrl = cache.LatestTestedUrl;
                state.AutomationState = cache.AutomationState; state.AutomationRun = cache.AutomationRun;
                state.UpdatePullRequests = cache.UpdatePullRequests ?? []; state.Report = cache.Report;
                foreach (var row in state.Components)
                {
                    var old = (cache.Components ?? []).FirstOrDefault(x => x is not null && x.Id == row.Id && x.Repository == row.Repository);
                    if (old is null) continue;
                    row.LatestVersion = old.LatestVersion; row.LatestCommit = old.LatestCommit; row.LatestUrl = old.LatestUrl;
                    row.CandidateSource = old.CandidateSource; row.Status = old.Status == "failed" ? "failed" : ComponentStatus(row); row.Error = old.Error;
                    row.ReportCandidateVersion = old.ReportCandidateVersion; row.ReportCandidateCommit = old.ReportCandidateCommit;
                }
                state.Stale = cache.LastAttemptStatus != "ok" || !cache.LastSuccessAt.HasValue || Now - cache.LastSuccessAt.Value >= CacheDuration;
            }
        }
        catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException or JsonException or InvalidOperationException)
        { state.Error = "之前的检查缓存无法读取；请重新检查，当前安装未改变。"; }
        return state;
    }

    internal async Task<Snapshot> CheckAsync(CancellationToken ct)
    {
        await operation.WaitAsync(ct);
        try
        {
            var (local, policy) = LocalState();
            if (!local.Available || policy is null) return local;
            var state = Get();
            if (state.NextCheckAt > Now) { state.FromCache = true; return state; }
            var priorSuccess = state.LastSuccessAt;
            state.LastAttemptAt = Now; state.NextCheckAt = Now + CacheDuration;
            state.LastAttemptStatus = "checking"; state.Error = ""; state.FromCache = false;
            using var deadline = CancellationTokenSource.CreateLinkedTokenSource(ct);
            deadline.CancelAfter(TimeSpan.FromSeconds(45));
            var failures = new System.Collections.Concurrent.ConcurrentBag<string>();
            async Task Observe(Func<Task> action)
            {
                try { await action(); }
                catch (OperationCanceledException) when (!ct.IsCancellationRequested) { failures.Add("GitHub 检查超时。"); }
                catch (Exception error) when (error is HttpRequestException or IOException or InvalidDataException or JsonException or InvalidOperationException or FormatException)
                { failures.Add(error is SuiteOperationException or ApiFailure ? error.Message : "GitHub 返回的数据无效或连接未完成。"); }
            }
            var jobs = state.Components.Select(row => Observe(async () =>
            {
                try { await CheckComponentAsync(row, Text(policy["components"]?[row.Id]?["strategy"]), deadline.Token); }
                catch { row.Status = "failed"; row.Error = "本次未取得该组件的新信息；旧版本信息只作参考。"; throw; }
            })).ToList();
            jobs.Add(Observe(async () => await CheckProjectAsync(state, deadline.Token)));
            jobs.Add(Observe(async () => await CheckAutomationAsync(state, deadline.Token)));
            jobs.Add(Observe(async () => await CheckPullsAsync(state, deadline.Token)));
            await Task.WhenAll(jobs);
            state.LastAttemptStatus = failures.IsEmpty ? "ok" : "failed";
            state.Stale = !failures.IsEmpty;
            state.Error = string.Join(" ", failures.Distinct().Take(3));
            state.LastSuccessAt = failures.IsEmpty ? state.LastAttemptAt : priorSuccess;
            Save(state);
            return state;
        }
        finally { operation.Release(); }
    }

    private async Task<JsonNode> GetApiAsync(string repository, string suffix, CancellationToken ct)
    {
        if (repository != Project && !Sources.Values.Any(value => value.Repository == repository))
            throw new InvalidDataException("未授权的 GitHub 来源。");
        var uri = new Uri("https://api.github.com/repos/" + repository + suffix);
        if (uri.Scheme != "https" || uri.Host != "api.github.com" || uri.Port != 443 || uri.UserInfo.Length != 0)
            throw new InvalidDataException("GitHub API 地址无效。");
        await requests.WaitAsync(ct);
        try
        {
            using var request = new HttpRequestMessage(HttpMethod.Get, uri);
            request.Headers.UserAgent.ParseAdd("Q-PET-Upstream-Metadata/1.0");
            request.Headers.Accept.ParseAdd("application/vnd.github+json");
            request.Headers.Add("X-GitHub-Api-Version", "2022-11-28");
            using var response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, ct);
            if (!response.IsSuccessStatusCode)
                throw new ApiFailure((int)response.StatusCode, (int)response.StatusCode switch
                {
                    403 or 429 => "GitHub 检查被限流或拒绝访问，请稍后重试；无需模型 API Key。",
                    404 => "GitHub 尚无对应报告、工作流或版本记录。",
                    >= 300 and < 400 => "GitHub API 返回跳转，已停止该请求。",
                    _ => "GitHub 检查返回 HTTP " + (int)response.StatusCode + "。",
                });
            if (response.Content.Headers.ContentLength > 2 * 1024 * 1024) throw new InvalidDataException("GitHub 响应过大。");
            await using var stream = await response.Content.ReadAsStreamAsync(ct);
            var bytes = new byte[2 * 1024 * 1024 + 1];
            var length = await stream.ReadAtLeastAsync(bytes, bytes.Length, false, ct);
            if (length == bytes.Length) throw new InvalidDataException("GitHub 响应过大。");
            return JsonNode.Parse(bytes.AsSpan(0, length)) ?? throw new JsonException();
        }
        finally { requests.Release(); }
    }

    private sealed class ApiFailure(int status, string message) : IOException(message)
    { internal int Status { get; } = status; }

    private async Task CheckComponentAsync(Component row, string strategy, CancellationToken ct)
    {
        var tags = strategy == "npm-tags";
        var entries = await GetApiAsync(row.Repository, tags ? "/tags?per_page=100" : "/releases?per_page=100", ct) as JsonArray
            ?? throw new JsonException();
        var candidates = entries.OfType<JsonObject>().Where(item => tags || !Flag(item["draft"]) && !Flag(item["prerelease"]))
            .Select(item => new { Item = item, Tag = Text(item[tags ? "name" : "tag_name"]), Version = Version(item[tags ? "name" : "tag_name"]) })
            .Where(item => item.Version.Length > 0).OrderByDescending(item => System.Version.Parse(item.Version)).ToArray();
        if (candidates.Length == 0) throw new SuiteOperationException("本次版本列表内没有可确认的稳定版本，未把测试版当作正式更新。");
        var candidate = candidates[0];
        row.LatestVersion = candidate.Version;
        row.LatestCommit = Sha(candidate.Item[tags ? "commit" : "target_commitish"] is JsonObject commit ? commit["sha"] : candidate.Item["target_commitish"]);
        row.LatestUrl = "https://github.com/" + row.Repository + (tags ? "/tree/" : "/releases/tag/") + Uri.EscapeDataString(candidate.Tag);
        row.CandidateSource = tags ? "github-tag-reference" : "github-stable-release";
        row.Status = ComponentStatus(row);
        row.Error = "";
    }

    private static string ComponentStatus(Component row) =>
        !System.Version.TryParse(row.InstalledVersion, out var installed) || !System.Version.TryParse(row.LatestVersion, out var latest) ? "unverified" :
        latest > installed ? "available" : latest == installed ? "current" : "installed-newer";

    private static CheckRun? Run(JsonObject? run)
    {
        if (run is null || !long.TryParse(Text(run["id"]) is { Length: > 0 } id ? id : run["id"]?.ToJsonString(), out var number) || number <= 0) return null;
        var status = Text(run["status"]);
        var conclusion = Text(run["conclusion"]);
        return new(status is "queued" or "in_progress" or "completed" or "waiting" or "requested" or "pending" ? status : "unknown",
            conclusion is "success" or "failure" or "cancelled" or "timed_out" or "neutral" or "skipped" or "action_required" ? conclusion : "",
            Sha(run["head_sha"]), Date(run["updated_at"]), $"https://github.com/{Project}/actions/runs/{number}");
    }

    private async Task CheckProjectAsync(Snapshot state, CancellationToken ct)
    {
        var main = await GetApiAsync(Project, "/commits/main", ct);
        var sha = Sha(main["sha"]);
        if (sha.Length == 0) throw new JsonException();
        state.MainCommit = sha;
        // The next request can fail after main advances. Keep historical tested
        // versions, but never attach the old main's proof to the new commit.
        if (state.MainCheck?.Commit != sha)
        {
            state.MainCheck = null;
            state.MainValidationSource = "";
        }
        var workflow = await GetApiAsync(Project, "/actions/workflows/suite.yml/runs?branch=main&per_page=30", ct);
        var runs = workflow["workflow_runs"] as JsonArray ?? throw new JsonException();
        var entries = runs.OfType<JsonObject>().Where(item => Text(item["head_branch"]) == "main")
            .Select(Run).Where(item => item is not null).Cast<CheckRun>().ToArray();
        state.MainCheck = entries.FirstOrDefault(item => item.Commit == sha);
        state.MainValidationSource = state.MainCheck is null ? "" : "suite-workflow";
        var tested = entries.FirstOrDefault(item => item.Status == "completed" && item.Conclusion == "success");
        state.LatestTestedCommit = tested?.Commit ?? "";
        state.LatestTestedUrl = tested?.Url ?? "";
        // A reusable upstream validation run belongs to its parent workflow's
        // base SHA. The finalizer instead attests the exact candidate/merge SHA
        // through this narrowly named status after all validation jobs pass.
        var combined = await GetApiAsync(Project, "/commits/" + sha + "/status", ct);
        if (Sha(combined["sha"]) != sha) throw new SuiteOperationException("GitHub 提交状态与当前 main 不一致，未接受该验证结果。");
        var statuses = combined["statuses"] as JsonArray ?? throw new JsonException();
        var attestation = statuses.OfType<JsonObject>().FirstOrDefault(item => Text(item["context"]) == "qpet/upstream-integration");
        if (attestation is not null && Text(attestation["state"]) == "success" &&
            TryIntegrationRunUrl(Text(attestation["target_url"]), out var verificationUrl) &&
            state.MainCheck is not { Status: "completed", Conclusion: "success" })
        {
            state.MainCheck = new("completed", "success", sha, Date(attestation["updated_at"]), verificationUrl);
            state.MainValidationSource = "upstream-integration";
            state.LatestTestedCommit = sha;
            state.LatestTestedUrl = verificationUrl;
        }
        JsonNode? statusReference;
        try { statusReference = await GetApiAsync(Project, "/git/ref/" + StatusRef[5..], ct); }
        catch (ApiFailure error) when (error.Status == 404)
        { statusReference = null; }
        JsonNode content;
        string reportSource;
        string reportCommit;
        if (statusReference is not null)
        {
            reportCommit = Sha(statusReference["object"]?["sha"]);
            if (Text(statusReference["ref"]) != StatusRef || Text(statusReference["object"]?["type"]) != "commit" || reportCommit.Length == 0)
                throw new JsonException();
            // The ref is fixed and the content request is pinned to the returned
            // commit. Never follow an API-provided URL or hide damaged notes by
            // replacing them with an old branch or bundled seed.
            content = await GetApiAsync(Project, "/contents/" + ReportPath + "?ref=" + reportCommit, ct);
            reportSource = "automation-status-notes";
        }
        else
        {
            reportSource = "automation-status-branch";
            reportCommit = "";
            try { content = await GetApiAsync(Project, "/contents/" + ReportPath + "?ref=" + Uri.EscapeDataString(StatusBranch), ct); }
            catch (ApiFailure error) when (error.Status == 404)
            {
                content = await GetApiAsync(Project, "/contents/" + ReportPath + "?ref=" + sha, ct);
                reportSource = "main-seed";
                reportCommit = sha;
            }
        }
        if (Text(content["encoding"]) != "base64") throw new JsonException();
        var bytes = Convert.FromBase64String(Text(content["content"]));
        if (bytes.Length > 256 * 1024) throw new InvalidDataException("上游报告过大。");
        ApplyReport(state, JsonNode.Parse(bytes) as JsonObject ?? throw new JsonException(), reportSource, reportCommit);
    }

    private static bool TryIntegrationRunUrl(string value, out string url)
    {
        url = "";
        if (!Uri.TryCreate(value, UriKind.Absolute, out var target) || target.Scheme != "https" || target.Host != "github.com" ||
            target.Port != 443 || target.UserInfo.Length != 0 || target.Query.Length != 0 || target.Fragment.Length != 0) return false;
        var match = Regex.Match(target.AbsolutePath, "^/" + Regex.Escape(Project) + "/actions/runs/([1-9][0-9]*)$", RegexOptions.CultureInvariant);
        if (!match.Success || !long.TryParse(match.Groups[1].Value, out var number)) return false;
        url = $"https://github.com/{Project}/actions/runs/{number}";
        return true;
    }

    private async Task CheckAutomationAsync(Snapshot state, CancellationToken ct)
    {
        var workflow = await GetApiAsync(Project, "/actions/workflows/upstream.yml", ct);
        var status = Text(workflow["state"]);
        state.AutomationState = status is "active" or "disabled_manually" or "disabled_inactivity" or "disabled_fork" or "deleted" ? status : "unknown";
        var runs = (await GetApiAsync(Project, "/actions/workflows/upstream.yml/runs?per_page=10", ct))["workflow_runs"] as JsonArray ?? throw new JsonException();
        state.AutomationRun = Run(runs.OfType<JsonObject>().FirstOrDefault());
    }

    private async Task CheckPullsAsync(Snapshot state, CancellationToken ct)
    {
        var pulls = await GetApiAsync(Project, "/pulls?state=open&base=main&per_page=100", ct) as JsonArray ?? throw new JsonException();
        state.UpdatePullRequests = pulls.OfType<JsonObject>()
            .Where(item => Text(item["head"]?["ref"]).StartsWith("automation/upstream-", StringComparison.Ordinal) && Text(item["head"]?["repo"]?["full_name"]) == Project)
            .Select(item => new { Number = int.TryParse(item["number"]?.ToJsonString(), out var number) ? number : 0, Commit = Sha(item["head"]?["sha"]) })
            .Where(item => item.Number > 0).Take(20)
            .Select(item => new PullRequest(item.Number, item.Commit, $"https://github.com/{Project}/pull/{item.Number}")).ToArray();
    }

    private static void ApplyReport(Snapshot state, JsonObject report, string source, string commit = "")
    {
        if (report["schemaVersion"] is not JsonValue schema || !schema.TryGetValue<int>(out var version) || version != 1)
            throw new JsonException();
        var status = Text(report["lastAttempt"]?["status"]);
        var stage = Text(report["stage"]?["status"]);
        state.Report = new(status is "ok" or "failed" or "blocked" or "disabled" ? status : "unknown", Date(report["lastAttempt"]?["at"]),
            Date(report["lastSuccess"]?["checkedAt"]), stage is "prepared" or "ready" or "blocked" or "unchanged" or "updated" or "failed" or
                "testing" or "merged" or "awaiting_review" or "validation_failed" or "merge_blocked" or "identity_changed" or
                "main_updated_pending_pr" or "needs_revalidation" ? stage : "", source, commit);
        var rows = report["lastSuccess"]?["components"] as JsonArray;
        if (rows is null) return;
        foreach (var row in state.Components)
        {
            var saved = rows.OfType<JsonObject>().FirstOrDefault(item => Text(item["id"]) == row.Id);
            if (saved is null) continue;
            row.ReportCandidateVersion = Version(saved["candidateVersion"]);
            row.ReportCandidateCommit = Sha(saved["candidateCommit"]);
        }
    }

    private void Save(Snapshot state)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(CacheFile)!);
        var temporary = CacheFile + ".tmp";
        try { File.WriteAllBytes(temporary, JsonSerializer.SerializeToUtf8Bytes(state, Json)); File.Move(temporary, CacheFile, true); }
        finally { File.Delete(temporary); }
    }
    public void Dispose() { http.Dispose(); operation.Dispose(); requests.Dispose(); }
}
