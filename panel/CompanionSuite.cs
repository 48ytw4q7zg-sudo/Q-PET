using System.Diagnostics;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using QPet.Social;

namespace QPet;

// Only fixed, non-sensitive messages may be supplied to this exception.
internal sealed class SuiteOperationException(string message) : IOException(message);

// This local control surface only invokes the installed, fixed suite entry points.
// Neither an executable, a script path, nor arbitrary command-line text comes from HTTP.
internal sealed class CompanionSuite(string dataDirectory, string? qpetHome = null,
    Func<string, UpstreamMaintenance>? upstreamFactory = null) : IDisposable
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);
    private static readonly JsonElement EmptyPatch = JsonSerializer.SerializeToElement(new { });
    private readonly SemaphoreSlim operation = new(1, 1);
    private static readonly string[] Components = ["All", "llbot", "astrbot", "maibot"];
    private readonly string dataRoot = Path.GetFullPath(dataDirectory);
    private readonly string homeRoot = Path.GetFullPath(qpetHome ?? dataDirectory);
    private readonly Dictionary<string, UpstreamMaintenance> upstreamControllers = new(StringComparer.OrdinalIgnoreCase);
    private readonly Dictionary<string, UpstreamReview> reviewControllers = new(StringComparer.OrdinalIgnoreCase);
    private readonly Dictionary<string, LocalUpstreamUpdate> updateControllers = new(StringComparer.OrdinalIgnoreCase);

    private UpstreamMaintenance Upstreams()
    {
        lock (upstreamControllers)
        {
            var root = Root;
            if (!upstreamControllers.TryGetValue(root, out var controller))
                upstreamControllers[root] = controller = upstreamFactory?.Invoke(root) ?? new UpstreamMaintenance(root);
            return controller;
        }
    }

    internal UpstreamMaintenance.Snapshot UpstreamState() => Upstreams().Get();
    internal Task<UpstreamMaintenance.Snapshot> CheckUpstreamsAsync(CancellationToken ct) => Upstreams().CheckAsync(ct);

    internal string AnchorRoot
    {
        get
        {
            var configured = Environment.GetEnvironmentVariable("Q_PET_SUITE_ROOT");
            if (!string.IsNullOrWhiteSpace(configured)) return LocalUpstreamUpdate.ResolveAnchor(AbsoluteDirectory(configured));
            var location = Path.Combine(homeRoot, "suite-location.json");
            if (File.Exists(location))
            {
                var value = ReadObject(location);
                if (value["root"]?.GetValue<string>() is { Length: > 0 } path)
                    return LocalUpstreamUpdate.ResolveAnchor(AbsoluteDirectory(path));
            }
            return Path.Combine(homeRoot, "suite");
        }
    }

    internal string Root => LocalUpstreamUpdate.ResolveActive(AnchorRoot);

    private LocalUpstreamUpdate Updates()
    {
        lock (updateControllers)
        {
            var anchor = AnchorRoot;
            if (!updateControllers.TryGetValue(anchor, out var controller))
                updateControllers[anchor] = controller = new LocalUpstreamUpdate(anchor, homeRoot);
            return controller;
        }
    }

    private bool ReviewModelReady()
    {
        try
        {
            if (!Installed || RelocationRequired) return false;
            var settings = ModelSettings(EmptyPatch);
            return settings.Enabled && LocalModel.UsableId(settings.Id);
        }
        catch (Exception error) when (error is IOException or InvalidDataException or JsonException or InvalidOperationException or ArgumentException or UnauthorizedAccessException)
        { return false; }
    }

    private UpstreamReview Reviews()
    {
        lock (reviewControllers)
        {
            var anchor = AnchorRoot;
            if (!reviewControllers.TryGetValue(anchor, out var controller))
                reviewControllers[anchor] = controller = new UpstreamReview(anchor, ReviewModelReady,
                    AnalyzeUpstreamChangesAsync, () => Upstreams().Get());
            return controller;
        }
    }

    internal UpstreamReview.Snapshot ReviewState() => Reviews().Get();
    internal LocalUpstreamUpdate.Snapshot UpdateState() => Updates().Get();

    internal async Task<UpstreamReview.Snapshot> StartReviewAsync(CancellationToken lifetimeToken, CancellationToken ct)
    {
        await operation.WaitAsync(ct);
        try
        {
            RequireInstalled();
            RequireNoUpdate();
            return Reviews().Start(manual: true, lifetimeToken);
        }
        finally { operation.Release(); }
    }

    internal UpstreamReview.Snapshot ConfigureReview(bool enabled)
    {
        RequireInstalled();
        RequireNoUpdate();
        return Reviews().SetEnabled(enabled);
    }

    internal UpstreamReview.Snapshot AcknowledgeReview(string? reportId)
    {
        RequireInstalled();
        RequireNoUpdate();
        return Reviews().MarkRead(reportId);
    }

    internal UpstreamReview.NoticeClaim ClaimReviewNotice(string reportId)
    {
        RequireInstalled();
        RequireNoUpdate();
        return Reviews().ClaimNotice(reportId);
    }

    internal Task<LocalUpstreamUpdate.Snapshot> PreviewUpdateAsync(string mode, CancellationToken ct) =>
        RunUpdateOperationAsync(() => Updates().PreviewAsync(mode, ct), ct);

    internal Task<LocalUpstreamUpdate.Snapshot> ConfirmUpdateAsync(string planId, string planHash, bool confirmAdvanced, CancellationToken ct) =>
        RunUpdateOperationAsync(() => Updates().ConfirmAsync(planId, planHash, confirmAdvanced, ct), ct);

    internal Task<LocalUpstreamUpdate.Snapshot> RollbackUpdateAsync(CancellationToken ct) =>
        RunUpdateOperationAsync(() => Updates().RollbackAsync(ct), ct);

    internal Task<LocalUpstreamUpdate.Snapshot> RecoverUpdateAsync(CancellationToken ct) =>
        RunUpdateOperationAsync(() => Updates().RecoverAsync(ct), ct);

    private async Task<LocalUpstreamUpdate.Snapshot> RunUpdateOperationAsync(Func<Task<LocalUpstreamUpdate.Snapshot>> start, CancellationToken ct)
    {
        await operation.WaitAsync(ct);
        try
        {
            RequireInstalled();
            if (Reviews().Get().Running) throw new SuiteOperationException("上游变更分析仍在运行，请等待报告完成后更新组件。");
            return await start();
        }
        finally { operation.Release(); }
    }

    private void RequireNoUpdate()
    {
        var update = Updates().Get();
        if (update.Running)
            throw new SuiteOperationException("本机更新任务仍在运行，请等待完成后再修改设置或启动、停止组件。");
        if (update.RecoveryRequired)
            throw new SuiteOperationException("上次更新尚需恢复，请保留运行目录并使用“恢复中断更新”后再修改设置。");
    }

    internal void TickMaintenance(CancellationToken lifetimeToken)
    {
        if (!operation.Wait(0)) return;
        try
        {
            var update = Updates().Get();
            if (Installed && !RelocationRequired && !update.Running && !update.RecoveryRequired) Reviews().Tick(lifetimeToken);
        }
        catch (Exception error) when (error is IOException or InvalidDataException or JsonException or InvalidOperationException or ArgumentException or UnauthorizedAccessException)
        { /* The maintenance panel reports invalid local state; chat remains available. */ }
        finally { operation.Release(); }
    }

    private int disposed;

    public void Dispose()
    {
        if (Interlocked.Exchange(ref disposed, 1) != 0) return;

        // Drain panel operations before disposing the cached controllers they use.
        operation.Wait();
        try
        {
            lock (reviewControllers)
                foreach (var controller in reviewControllers.Values) controller.Dispose();
            lock (upstreamControllers)
                foreach (var controller in upstreamControllers.Values) controller.Dispose();
            lock (updateControllers)
                foreach (var controller in updateControllers.Values) controller.Dispose();
        }
        finally
        {
            operation.Release();
            operation.Dispose();
        }
    }

    internal static string AbsoluteDirectory(string path)
    {
        if (!Path.IsPathFullyQualified(path) || path.IndexOfAny(['\r', '\n', '\0']) >= 0)
            throw new InvalidDataException("一体化安装目录无效，请重新运行安装入口。");
        return Path.TrimEndingDirectorySeparator(Path.GetFullPath(path));
    }

    internal static JsonObject ReadObject(string path)
    {
        if (new FileInfo(path).Length > 128 * 1024)
            throw new InvalidDataException("一体化配置文件过大。");
        return JsonNode.Parse(File.ReadAllBytes(path)) as JsonObject
            ?? throw new InvalidDataException("一体化配置格式无效。");
    }

    private string ConfigFile => Path.Combine(Root, "config", "suite.json");
    private string Script(string name) => Path.Combine(Root, "control", "tools", name);
    internal bool Installed => File.Exists(Path.Combine(Root, "state", "install.json"))
        && File.Exists(Script("Get-QPetSuiteStatus.ps1"));

    internal bool RelocationRequired
    {
        get
        {
            if (File.Exists(Path.Combine(Root, "state", "relocation-pending.json"))) return true;
            var file = Path.Combine(Root, "state", "install.json");
            if (!File.Exists(file)) return false;
            var recorded = ReadObject(file)["root"]?.GetValue<string>();
            return !string.IsNullOrWhiteSpace(recorded) && !string.Equals(AbsoluteDirectory(recorded), Root,
                OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal);
        }
    }

    private void RequireCurrentLocation()
    {
        if (RelocationRequired)
            throw new ArgumentException("项目目录已经移动或复制，请先在当前目录运行 Install-QPetSuite.cmd 修复运行路径，再使用统一组件。");
    }

    internal string? PythonExecutable()
    {
        try
        {
            if (RelocationRequired) return null;
            var state = Path.Combine(Root, "state", "install.json");
            if (!File.Exists(state)) return null;
            var path = ReadObject(state)["paths"]?["python"]?.GetValue<string>();
            return path is not null && Path.IsPathFullyQualified(path) && File.Exists(path) &&
                Path.GetFileName(path).Equals("python.exe", StringComparison.OrdinalIgnoreCase) ? path : null;
        }
        catch (Exception e) when (e is IOException or JsonException or UnauthorizedAccessException or InvalidOperationException or ArgumentException)
        { return null; }
    }

    // Explicit allowlist: secrets and future upstream configuration fields cannot leak
    // merely because a new property was added to suite.json.
    internal static object PublicConfiguration(JsonObject? value)
    {
        var qq = value?["qq"] as JsonObject;
        var model = value?["model"] as JsonObject;
        var ports = value?["ports"] as JsonObject;
        var cooperation = value?["cooperation"] as JsonObject;
        var capabilities = value?["capabilities"] as JsonObject;
        var persona = value?["persona"] as JsonObject;
        string Text(JsonObject? obj, string key, string fallback = "") =>
            obj?[key] is JsonValue field && field.TryGetValue<string>(out var text) ? text : fallback;
        bool Flag(JsonObject? obj, string key) => obj?[key] is JsonValue field && field.TryGetValue<bool>(out var flag) && flag;
        int Number(JsonObject? obj, string key, int fallback) =>
            obj?[key] is JsonValue field && field.TryGetValue<int>(out var number) ? number : fallback;
        string[] Groups(JsonObject? obj, string key) => (obj?[key] as JsonArray)?.OfType<JsonValue>()
            .Select(v => v.TryGetValue<string>(out var text) ? text : "")
            .Where(v => v.Length > 0).ToArray() ?? [];
        object Capability(string name)
        {
            var role = capabilities?[name] as JsonObject;
            return new { mode = Text(role, "mode", "native"), modelId = Text(role, "modelId"),
                voice = name == "tts" ? Text(role, "voice", "alloy") : null };
        }
        return new
        {
            schemaVersion = 1,
            qq = new { enabled = Flag(qq, "enabled"), botQQ = Text(qq, "botQQ"), ownerQQ = Text(qq, "ownerQQ"),
                qpetGroups = Groups(qq, "qpetGroups"), astrbotGroups = Groups(qq, "astrbotGroups"), maibotGroups = Groups(qq, "maibotGroups"),
                qqPath = Text(qq, "qqPath") },
            cooperation = new { enabled = Flag(cooperation, "enabled"), botQQ = Text(cooperation, "botQQ"),
                ownerQQ = Text(cooperation, "ownerQQ"), groups = Groups(cooperation, "groups"),
                dialogueAgent = Text(cooperation, "dialogueAgent", "maibot"), toolAgent = Text(cooperation, "toolAgent", "astrbot"),
                astrbotNativeEvents = Flag(cooperation, "astrbotNativeEvents"),
                astrbotAgentUrl = Text(cooperation, "astrbotAgentUrl"), astrbotConfigId = Text(cooperation, "astrbotConfigId", "default"),
                hasBridgeToken = Text(cooperation, "bridgeToken").Length > 0 },
            capabilities = new { vision = Capability("vision"), stt = Capability("stt"), tts = Capability("tts"), embedding = Capability("embedding"),
                urlReaderEnabled = capabilities?["urlReaderEnabled"] is null || Flag(capabilities, "urlReaderEnabled") },
            persona = new { mode = Text(persona, "mode", "native"), name = Text(persona, "name"), prompt = Text(persona, "prompt"), voice = Text(persona, "voice") },
            model = new { enabled = Flag(model, "enabled"), baseUrl = Text(model, "baseUrl", "http://127.0.0.1:8317/v1"),
                id = Text(model, "id", ""), maxTokens = Number(model, "maxTokens", 4096),
                agentBackend = Text(model, "agentBackend", "proxy"), allowEmptyApiKey = Flag(model, "allowEmptyApiKey"),
                apiKeyConfigured = Text(model, "apiKey").Length > 0 },
            ports = new { llbotWeb = Number(ports, "llbotWeb", 3080), onebot = Number(ports, "onebot", 6700),
                astrbotWeb = Number(ports, "astrbotWeb", 6185), astrbotWs = Number(ports, "astrbotWs", 6199),
                maibotWeb = Number(ports, "maibotWeb", 8001), qpetBridge = Number(ports, "qpetBridge", 17670),
                maiBridge = Number(ports, "maiBridge", 17671) },
            onebotTokenConfigured = Text(value, "onebotToken").Length > 0
        };
    }

    internal async Task<object> StateAsync(CancellationToken ct)
    {
        await operation.WaitAsync(ct);
        try { return await StateCoreAsync(ct); }
        finally { operation.Release(); }
    }

    private async Task<object> StateCoreAsync(CancellationToken ct)
    {
        var configuration = PublicConfiguration(File.Exists(ConfigFile) ? ReadObject(ConfigFile) : null);
        var agents = AgentTurn.Available();
        if (!OperatingSystem.IsWindows() || !Installed)
            return new { available = OperatingSystem.IsWindows(), installed = false, root = Root, configuration, agents,
                components = Array.Empty<object>(), message = "先运行仓库根目录的 Install-QPetSuite.cmd，完成后在这里填写统一配置。" };
        var result = await PowerShellAsync("Get-QPetSuiteStatus.ps1", ["-Json"], ct);
        using var parsed = JsonDocument.Parse(result);
        var capabilityState = await ReadCapabilitiesAsync(ct);
        return new { available = true, installed = true, root = Root, configuration, agents,
            status = parsed.RootElement.Clone(), capabilityState, message = "端口状态表示服务监听；能力配置不等于接口测试成功，可在下方测试当前 Agent。" };
    }

    private async Task<JsonElement> ReadCapabilitiesAsync(CancellationToken ct)
    {
        var fallback = JsonSerializer.SerializeToElement(new { observed = false, verification = "unavailable" }, Json);
        var python = PythonExecutable();
        var script = Path.Combine(Root, "control", "tools", "suite", "configure.py");
        if (python is null || !File.Exists(script)) return fallback;
        try
        {
            // Isolated Python ignores PYTHONDONTWRITEBYTECODE; keep the sealed
            // managed interpreter unchanged even when the desktop is launched directly.
            var result = await RunAsync(python, ["-I", "-B", "-X", "utf8", script, "--root", Root, "status"], null, TimeSpan.FromSeconds(15), ct);
            using var parsed = JsonDocument.Parse(result);
            return parsed.RootElement.TryGetProperty("capabilities", out var state) ? state.Clone() : fallback;
        }
        catch (Exception error) when (error is IOException or JsonException or InvalidDataException) { return fallback; }
    }

    internal async Task<object> AstrBotConfigurationsAsync(CancellationToken ct)
    {
        RequireCurrentLocation();
        if (!File.Exists(ConfigFile)) throw new SuiteOperationException("请先安装套件并保存统一设置。");
        var config = ReadObject(ConfigFile);
        var cooperation = config["cooperation"] as JsonObject;
        var port = config["ports"]?["astrbotWeb"]?.GetValue<int>() ?? 6185;
        if (port is < 1024 or > 65535) throw new SuiteOperationException("AstrBot 本机端口无效。");
        var origin = new Uri($"http://127.0.0.1:{port}/");
        var profiles = await AstrBotProfiles.ReadAsync(origin, cooperation?["astrbotApiKey"]?.GetValue<string>() ?? "", ct);
        return new { ok = true, profiles, selected = cooperation?["astrbotConfigId"]?.GetValue<string>() ?? "default",
            message = "列表来自运行中的 AstrBot。default 使用统一配置；其他配置保留其原生 Agent、插件与设置。选择后保存生效。" };
    }

    internal static (string Script, string[] Arguments) Command(string command, string component)
    {
        if (!Components.Contains(component, StringComparer.Ordinal))
            throw new ArgumentException("请选择 LLBot、AstrBot、MaiBot 或全部组件。");
        return command switch
        {
            "start" => ("Start-QPetSuite.ps1", ["-Component", component, "-Json"]),
            "stop" => ("Stop-QPetSuite.ps1", ["-Component", component, "-Json"]),
            "startup-on" when component == "All" => ("Set-QPetSuiteStartup.ps1", ["-Json"]),
            "startup-off" when component == "All" => ("Set-QPetSuiteStartup.ps1", ["-Disable", "-Json"]),
            _ => throw new ArgumentException("未知的一体化操作。")
        };
    }

    internal async Task<object> ActAsync(string command, string component, CancellationToken ct)
    {
        var action = Command(command, component);
        await operation.WaitAsync(ct);
        try
        {
            RequireInstalled();
            RequireNoUpdate();
            await PowerShellAsync(action.Script, action.Arguments, ct);
            return await StateCoreAsync(ct);
        }
        finally { operation.Release(); }
    }

    internal object Open(string component)
    {
        RequireInstalled();
        var ports=ReadObject(ConfigFile)["ports"]!.AsObject();
        var key=component switch { "llbot"=>"llbotWeb", "astrbot"=>"astrbotWeb", "maibot"=>"maibotWeb",
            _=>throw new ArgumentException("请选择一个组件管理页。") };
        var port=ports[key]!.GetValue<int>();
        if(port is <1024 or >65535)throw new InvalidDataException("组件管理端口无效。");
        using var opened=Process.Start(new ProcessStartInfo($"http://127.0.0.1:{port}/"){UseShellExecute=true});
        return new {opened=opened is not null};
    }

    internal async Task<object> ConfigureAsync(JsonElement patch, SocialEngine social, CancellationToken ct)
    {
        if (patch.ValueKind != JsonValueKind.Object) throw new ArgumentException("请填写一体化配置。");
        // The private file's complete content is never sent back to the browser.
        await operation.WaitAsync(ct);
        try
        {
            RequireInstalled();
            RequireNoUpdate();
            ValidateModelSelection(patch, ReadObject(ConfigFile));
            var settings = ModelSettings(patch, requireKey: false);
            if (settings.Enabled) RequireAgent(settings.Backend);
            var python = PythonExecutable();
            if (python is null)
                throw new SuiteOperationException("一体化 Python 运行时缺失，请重新运行安装入口修复。");
            var script = Path.Combine(Root, "control", "tools", "suite", "configure.py");
            if (!File.Exists(script)) throw new SuiteOperationException("一体化配置器缺失，请重新运行安装入口修复。");
            // Validate first, so an invalid form never stops healthy companions.
            await RunAsync(python, ["-I", "-B", "-X", "utf8", script, "--root", Root, "validate", "--stdin"],
                patch.GetRawText(), TimeSpan.FromSeconds(30), ct);
            await PowerShellAsync("Stop-QPetSuite.ps1", ["-Component", "All", "-Json"], ct);
            await RunAsync(python, ["-I", "-B", "-X", "utf8", script, "--root", Root, "apply", "--stdin"],
                patch.GetRawText(), TimeSpan.FromSeconds(45), ct);
            social.ApplySuite(ConfigFile);
            await PowerShellAsync("Start-QPetSuite.ps1", ["-Component", "All", "-Json"], ct);
            return await StateCoreAsync(ct);
        }
        finally { operation.Release(); }
    }

    internal static void ValidateModelSelection(JsonElement patch, JsonObject configuration)
    {
        var current = configuration["model"] as JsonObject;
        var enabled = current?["enabled"]?.GetValue<bool>() == true;
        var id = current?["id"]?.GetValue<string>() ?? "";
        if (patch.TryGetProperty("model", out var model) && model.ValueKind == JsonValueKind.Object)
        {
            if (model.TryGetProperty("enabled", out var e) && e.ValueKind is JsonValueKind.True or JsonValueKind.False)
                enabled = e.GetBoolean();
            if (model.TryGetProperty("id", out var selected) && selected.ValueKind == JsonValueKind.String)
                id = selected.GetString()!;
        }
        if (enabled && !LocalModel.UsableId(id))
            throw new ArgumentException("请填写有效的完整模型 ID，不要将 API Key 填入模型 ID。");
    }

    internal sealed record SuiteModelSettings(string BaseUrl, string Id, string Key, int MaxTokens, string Backend, bool Enabled);

    internal SuiteModelSettings ModelSettings(JsonElement patch, bool requireKey = true)
    {
        RequireCurrentLocation();
        if (patch.ValueKind != JsonValueKind.Object)
            throw new ArgumentException("请填写统一模型设置。");
        var original = File.Exists(ConfigFile) ? ReadObject(ConfigFile)["model"] as JsonObject : null;
        var model = (JsonObject?)original?.DeepClone() ?? new JsonObject();
        string Text(string name, string fallback = "") => model[name] is null ? fallback
            : model[name] is JsonValue value && value.TryGetValue<string>(out var text) ? text
            : throw new ArgumentException("模型文本设置格式不正确。");
        bool Flag(string name) => model[name] is null ? false
            : model[name] is JsonValue value && value.TryGetValue<bool>(out var flag) ? flag
            : throw new ArgumentException("模型开关设置格式不正确。");
        int Number(string name, int fallback) => model[name] is null ? fallback
            : model[name] is JsonValue value && value.TryGetValue<int>(out var number) ? number
            : throw new ArgumentException("模型预算必须是整数。");
        var suppliedKey = false;
        if (patch.TryGetProperty("model", out var selected))
        {
            if (selected.ValueKind != JsonValueKind.Object) throw new ArgumentException("模型设置必须是对象。");
            foreach (var field in selected.EnumerateObject())
            {
                if (field.Name == "apiKey" && field.Value.ValueKind == JsonValueKind.Null) continue;
                if (field.Name == "apiKey" && field.Value.ValueKind == JsonValueKind.String)
                {
                    var key = field.Value.GetString()!;
                    if (key.Length == 0) continue;
                    suppliedKey = true;
                }
                model[field.Name] = JsonNode.Parse(field.Value.GetRawText());
            }
        }
        if (Flag("clearApiKey")) model["apiKey"] = "";
        var address = Text("baseUrl", "http://127.0.0.1:8317/v1");
        // localhost is normalized without DNS, consistently with configure.py.
        if (Uri.TryCreate(address, UriKind.Absolute, out var candidate) && candidate.Host.Equals("localhost", StringComparison.OrdinalIgnoreCase))
            address = new UriBuilder(candidate) { Host = "127.0.0.1" }.Uri.ToString();
        if (!LocalModel.SuiteUri(address, out var uri))
            throw new ArgumentException("模型接口允许 HTTPS 或本机 HTTP，不能携带凭据、查询参数或片段。");
        var api = address.TrimEnd('/');
        if (uri.AbsolutePath.Trim('/').Length == 0) api += "/v1";
        if (new[] { "/models", "/chat/completions", "/responses" }.Any(suffix => api.EndsWith(suffix, StringComparison.Ordinal)))
            throw new ArgumentException("请填写 API 根地址（如 /v1），不要填写某个模型请求接口。");
        var id = Text("id");
        var credential = Text("apiKey");
        var budget = Number("maxTokens", 4096);
        var backend = Text("agentBackend", "proxy");
        if (id.Length > 0 && !LocalModel.UsableId(id)) throw new ArgumentException("请原样填写完整模型 ID，不要填写 API Key。");
        if (budget is < 256 or > 32768 || credential.Length > 4096 || credential.Any(c => c is < '!' or > '~'))
            throw new ArgumentException("生成预算或 API Key 格式不正确。");
        var enabled = Flag("enabled");
        if (credential.Length == 0 && (requireKey || enabled) &&
            (!Flag("allowEmptyApiKey") || !LocalModel.LocalUri(api, out _)))
            throw new ArgumentException("请填写 API Key；无鉴权本机服务需勾选允许空 Key。");
        if (!suppliedKey && credential.Length > 0 && original?["baseUrl"]?.GetValue<string>() is { } previous &&
            Uri.TryCreate(previous, UriKind.Absolute, out var oldUri) && oldUri.GetLeftPart(UriPartial.Authority) != uri.GetLeftPart(UriPartial.Authority))
            throw new ArgumentException("接口主机或端口已更换，请重新填写对应的 API Key，避免把旧密钥发送给其他服务。");
        if (backend is not ("proxy" or "pi" or "codex")) throw new ArgumentException("请选择有效的 Q-PET 模型路线。");
        return new(api, id, credential, budget, backend, enabled);
    }

    private static void RequireAgent(string backend)
    {
        var available = JsonSerializer.SerializeToElement(AgentTurn.Available(), Json);
        if (!available.TryGetProperty(backend, out var state) || state.ValueKind != JsonValueKind.True)
            throw new SuiteOperationException("所选 CLI Agent 尚未安装。可选择统一 API 直接运行，或安装相应 CLI 后刷新状态。");
    }

    private static HttpClient ModelClient() => new(new SocketsHttpHandler
    {
        UseProxy = false, UseCookies = false, AllowAutoRedirect = false, ConnectTimeout = TimeSpan.FromSeconds(8)
    }) { Timeout = Timeout.InfiniteTimeSpan };

    private static async Task<JsonDocument> ReadModelResponseAsync(HttpClient client, HttpRequestMessage request, CancellationToken ct)
    {
        using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, ct);
        if (!response.IsSuccessStatusCode)
            throw new SuiteOperationException((int)response.StatusCode switch
            {
                401 or 403 => "模型服务拒绝鉴权，请核对这个地址对应的 API Key。",
                404 => "模型接口不存在，请核对 API 根地址（通常包含 /v1）。",
                400 or 422 => "模型服务拒绝参数，请核对完整模型 ID、接口兼容性及生成预算。",
                429 => "模型服务限流或余额不足，请查看供应商控制台。",
                >= 300 and < 400 => "模型地址发生跳转；请直接填写最终 API 地址，凭据不会跟随跳转。",
                _ => $"模型服务返回 HTTP {(int)response.StatusCode}。"
            });
        await using var stream = await response.Content.ReadAsStreamAsync(ct);
        var bytes = new byte[1024 * 1024 + 1];
        var size = await stream.ReadAtLeastAsync(bytes, bytes.Length, false, ct);
        if (size == bytes.Length) throw new SuiteOperationException("模型响应超过 1 MiB，无法读取。");
        return JsonDocument.Parse(bytes.AsMemory(0, size));
    }

    private static HttpRequestMessage ModelRequest(HttpMethod method, SuiteModelSettings settings, string suffix)
    {
        var request = new HttpRequestMessage(method, settings.BaseUrl + suffix);
        if (settings.Key.Length > 0) request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", settings.Key);
        return request;
    }

    private async Task<string> AnalyzeUpstreamChangesAsync(UpstreamReview.Prompt prompt, CancellationToken ct)
    {
        var settings = ModelSettings(EmptyPatch);
        if (!settings.Enabled || !LocalModel.UsableId(settings.Id))
            throw new SuiteOperationException("模型 API 当前未启用，未发起变更分析请求。");
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(ct);
        limit.CancelAfter(TimeSpan.FromSeconds(90));
        using var client = ModelClient();
        try
        {
            using var request = ModelRequest(HttpMethod.Post, settings, "/chat/completions");
            // Public upstream evidence is data. No tools, file access or CLI agent
            // is attached to this request, and private configuration is excluded.
            request.Content = JsonContent.Create(new
            {
                model = settings.Id,
                messages = new[] { new { role = "system", content = prompt.System }, new { role = "user", content = prompt.User } },
                max_tokens = Math.Min(settings.MaxTokens, 8192), stream = false
            });
            using var response = await ReadModelResponseAsync(client, request, limit.Token);
            var reply = ProviderResponse.Parse("openai-completions", response.RootElement).Text;
            if (string.IsNullOrWhiteSpace(reply)) throw new SuiteOperationException("模型未返回完整的变更分析报告。");
            return settings.Key.Length == 0 ? reply : reply.Replace(settings.Key, "[已省略]", StringComparison.Ordinal);
        }
        catch (OperationCanceledException) when (!ct.IsCancellationRequested) { throw new SuiteOperationException("模型摘要超时，将使用本次规则报告。"); }
        catch (HttpRequestException) { throw new SuiteOperationException("无法连接已保存的模型 API，将使用本次规则报告。"); }
        catch (ProviderFailureException) { throw new SuiteOperationException("模型未返回可解析的最终分析内容。"); }
        catch (JsonException) { throw new SuiteOperationException("模型响应格式无效，将使用本次规则报告。"); }
    }

    internal async Task<object> GetModelsAsync(JsonElement patch, CancellationToken ct)
    {
        var settings = ModelSettings(patch);
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(ct);
        limit.CancelAfter(TimeSpan.FromSeconds(25));
        using var client = ModelClient();
        try
        {
            using var request = ModelRequest(HttpMethod.Get, settings, "/models");
            using var response = await ReadModelResponseAsync(client, request, limit.Token);
            if (response.RootElement.ValueKind != JsonValueKind.Object || !response.RootElement.TryGetProperty("data", out var data) || data.ValueKind != JsonValueKind.Array)
                throw new SuiteOperationException("服务未返回 OpenAI 兼容的模型列表；如服务不支持列表，可手动填写完整模型 ID。");
            var models = data.EnumerateArray().Where(row => row.ValueKind == JsonValueKind.Object && row.TryGetProperty("id", out var id) && id.ValueKind == JsonValueKind.String)
                .Select(row => row.GetProperty("id").GetString()!).Where(LocalModel.UsableId)
                .Where(id => settings.Key.Length == 0 || !id.Contains(settings.Key, StringComparison.Ordinal))
                .Distinct(StringComparer.Ordinal).Order(StringComparer.Ordinal).Take(2000).ToArray();
            if (models.Length == 0) throw new SuiteOperationException("模型列表为空；可手动填写供应商给出的完整模型 ID 后测试。");
            return new { ok = true, models, selected = settings.Id, message = $"已获取 {models.Length} 个模型。选择后保存即可生效。" };
        }
        catch (OperationCanceledException) when (!ct.IsCancellationRequested) { throw new SuiteOperationException("获取模型列表超时，请确认服务正在运行且地址可访问。"); }
        catch (HttpRequestException) { throw new SuiteOperationException("无法连接模型服务，请检查地址、网络或本机代理端口。"); }
        catch (JsonException) { throw new SuiteOperationException("模型服务返回的内容不是有效 JSON。"); }
    }

    internal async Task<object> TestModelAsync(JsonElement patch, CancellationToken ct)
    {
        var settings = ModelSettings(patch);
        if (!LocalModel.UsableId(settings.Id)) throw new ArgumentException("请先选择或填写完整模型 ID。");
        RequireAgent(settings.Backend);
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(ct);
        limit.CancelAfter(TimeSpan.FromSeconds(90));
        using var client = ModelClient();
        const string system = "这是用户主动请求的连接测试。请用简体中文简短回复，说明已收到测试。不要执行工具或操作。";
        const string input = "请只回答一句：模型连接成功。";
        try
        {
            async Task<ProviderReply> Generate(string message, CancellationToken token)
            {
                using var request = ModelRequest(HttpMethod.Post, settings, "/chat/completions");
                request.Content = JsonContent.Create(new { model = settings.Id, messages = new[] { new { role = "system", content = system }, new { role = "user", content = message } }, max_tokens = settings.MaxTokens, stream = false });
                using var response = await ReadModelResponseAsync(client, request, token);
                return ProviderResponse.Parse("openai-completions", response.RootElement);
            }
            var reply = settings.Backend == "proxy" ? (await Generate(input, limit.Token)).Text :
                await AgentTurn.RunAsync(dataRoot, settings.Backend, settings.Id, system, input, Generate, limit.Token, settings.MaxTokens);
            if (string.IsNullOrWhiteSpace(reply)) throw new SuiteOperationException("服务没有返回最终文字；请检查模型预算及接口协议。");
            if (settings.Key.Length > 0) reply = reply.Replace(settings.Key, "[已省略]", StringComparison.Ordinal);
            var preview = CompanionMemory.Sanitize(reply);
            return new { ok = true, model = settings.Id, agentBackend = settings.Backend, text = preview.Length > 1000 ? preview[..1000] : preview,
                message = "所选模型已完成真实请求；测试不会发送 QQ 消息。" };
        }
        catch (OperationCanceledException) when (!ct.IsCancellationRequested) { throw new SuiteOperationException("模型测试超时，请检查服务或调整预算后重试。"); }
        catch (HttpRequestException) { throw new SuiteOperationException("无法连接模型服务，请检查地址、网络或本机代理端口。"); }
        catch (AgentTurnException error) { throw new SuiteOperationException(error.Message); }
        catch (ProviderFailureException) { throw new SuiteOperationException("模型接口没有返回可用的最终文字，请核对模型、接口协议及预算。"); }
        catch (JsonException) { throw new SuiteOperationException("模型服务返回的内容不是有效 JSON。"); }
    }

    private void RequireInstalled()
    {
        if (!OperatingSystem.IsWindows()) throw new ArgumentException("一体化组件管理需要 Windows。");
        if (!Installed) throw new ArgumentException("请先运行 Install-QPetSuite.cmd 完成一体化安装。");
        RequireCurrentLocation();
    }

    private Task<string> PowerShellAsync(string script, string[] arguments, CancellationToken ct)
    {
        var executable = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),
            "WindowsPowerShell", "v1.0", "powershell.exe");
        if (!File.Exists(executable) || !File.Exists(Script(script)))
            throw new SuiteOperationException("一体化控制入口缺失，请重新运行安装入口修复。");
        return RunAsync(executable,
            ["-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", Script(script), "-Root", Root, .. arguments],
            null, TimeSpan.FromSeconds(90), ct);
    }

    private async Task<string> RunAsync(string executable, string[] arguments, string? input, TimeSpan limit, CancellationToken ct)
    {
        var start = new ProcessStartInfo(executable)
        {
            WorkingDirectory = Root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false), StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        foreach (var argument in arguments) start.ArgumentList.Add(argument);
        using var process = Process.Start(start) ?? throw new SuiteOperationException("无法启动一体化管理进程。");
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(ct);
        timeout.CancelAfter(limit);
        try
        {
            var stdout = ReadBoundedAsync(process.StandardOutput, timeout.Token);
            var stderr = ReadBoundedAsync(process.StandardError, timeout.Token);
            if (input is not null) await process.StandardInput.WriteAsync(input.AsMemory(), timeout.Token);
            process.StandardInput.Close();
            await process.WaitForExitAsync(timeout.Token);
            var text = await stdout;
            var errors = await stderr;
            if (process.ExitCode != 0)
            {
                // configure.py returns fixed validation messages, not raw user values.
                if (Path.GetFileName(executable).StartsWith("python", StringComparison.OrdinalIgnoreCase))
                {
                    try
                    {
                        using var error = JsonDocument.Parse(errors);
                        if (error.RootElement.TryGetProperty("error", out var value) && value.GetString() is { Length: > 0 and < 240 } message)
                            throw new ArgumentException(message);
                    }
                    catch (JsonException) { }
                }
                throw new SuiteOperationException("组件操作未完成。请用 Get-QPetSuiteStatus.ps1 检查端口、受管进程与安装状态。");
            }
            return text.TrimStart('\uFEFF').Trim();
        }
        catch (OperationCanceledException) when (!ct.IsCancellationRequested)
        {
            throw new SuiteOperationException("组件操作超时，请刷新状态后重试；已保存的设置仍保留。");
        }
        finally
        {
            if (!process.HasExited) process.Kill(entireProcessTree: true);
        }
    }

    private static async Task<string> ReadBoundedAsync(StreamReader reader, CancellationToken ct)
    {
        var result = new StringBuilder();
        var buffer = new char[4096];
        int read;
        while ((read = await reader.ReadAsync(buffer.AsMemory(), ct)) > 0)
        {
            if (result.Length + read > 1024 * 1024) throw new SuiteOperationException("组件输出超过允许大小。");
            result.Append(buffer, 0, read);
        }
        return result.ToString();
    }
}
