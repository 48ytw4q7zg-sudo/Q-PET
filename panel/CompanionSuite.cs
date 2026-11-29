using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using QPet.Social;

namespace QPet;

// Only fixed, non-sensitive messages may be supplied to this exception.
internal sealed class SuiteOperationException(string message) : IOException(message);

// This local control surface only invokes the installed, fixed suite entry points.
// Neither an executable, a script path, nor arbitrary command-line text comes from HTTP.
internal sealed class CompanionSuite(string dataDirectory)
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);
    private readonly SemaphoreSlim operation = new(1, 1);
    private static readonly string[] Components = ["All", "llbot", "astrbot", "maibot"];
    private readonly string dataRoot = Path.GetFullPath(dataDirectory);

    internal string Root
    {
        get
        {
            var configured = Environment.GetEnvironmentVariable("Q_PET_SUITE_ROOT");
            if (!string.IsNullOrWhiteSpace(configured)) return AbsoluteDirectory(configured);
            var location = Path.Combine(dataRoot, "suite-location.json");
            if (File.Exists(location))
            {
                var value = ReadObject(location);
                if (value["root"]?.GetValue<string>() is { Length: > 0 } path)
                    return AbsoluteDirectory(path);
            }
            return Path.Combine(dataRoot, "suite");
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

    internal string? PythonExecutable()
    {
        try
        {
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
        string Text(JsonObject? obj, string key, string fallback = "") =>
            obj?[key] is JsonValue field && field.TryGetValue<string>(out var text) ? text : fallback;
        bool Flag(JsonObject? obj, string key) => obj?[key] is JsonValue field && field.TryGetValue<bool>(out var flag) && flag;
        int Number(JsonObject? obj, string key, int fallback) =>
            obj?[key] is JsonValue field && field.TryGetValue<int>(out var number) ? number : fallback;
        string[] Groups(JsonObject? obj, string key) => (obj?[key] as JsonArray)?.OfType<JsonValue>()
            .Select(v => v.TryGetValue<string>(out var text) ? text : "")
            .Where(v => v.Length > 0).ToArray() ?? [];
        return new
        {
            schemaVersion = 1,
            qq = new { enabled = Flag(qq, "enabled"), botQQ = Text(qq, "botQQ"), ownerQQ = Text(qq, "ownerQQ"),
                qpetGroups = Groups(qq, "qpetGroups"), astrbotGroups = Groups(qq, "astrbotGroups"), maibotGroups = Groups(qq, "maibotGroups"),
                qqPath = Text(qq, "qqPath") },
            cooperation = new { enabled = Flag(cooperation, "enabled"), botQQ = Text(cooperation, "botQQ"),
                ownerQQ = Text(cooperation, "ownerQQ"), groups = Groups(cooperation, "groups"),
                astrbotAgentUrl = Text(cooperation, "astrbotAgentUrl"), hasBridgeToken = Text(cooperation, "bridgeToken").Length > 0 },
            model = new { enabled = Flag(model, "enabled"), baseUrl = Text(model, "baseUrl", "http://127.0.0.1:8317/v1"),
                id = Text(model, "id", ""), maxTokens = Number(model, "maxTokens", 4096),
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
        if (!OperatingSystem.IsWindows() || !Installed)
            return new { available = OperatingSystem.IsWindows(), installed = false, root = Root, configuration,
                components = Array.Empty<object>(), message = "先运行仓库根目录的 Install-QPetSuite.cmd，完成后在这里填写统一配置。" };
        var result = await PowerShellAsync("Get-QPetSuiteStatus.ps1", ["-Json"], ct);
        using var parsed = JsonDocument.Parse(result);
        return new { available = true, installed = true, root = Root, configuration,
            status = parsed.RootElement.Clone(), message = "端口状态表示服务监听；QQ 在线和模型回答请分别验收。" };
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
            ValidateModelSelection(patch, ReadObject(ConfigFile));
            var python = PythonExecutable();
            if (python is null)
                throw new SuiteOperationException("一体化 Python 运行时缺失，请重新运行安装入口修复。");
            var script = Path.Combine(Root, "control", "tools", "suite", "configure.py");
            if (!File.Exists(script)) throw new SuiteOperationException("一体化配置器缺失，请重新运行安装入口修复。");
            // Validate first, so an invalid form never stops healthy companions.
            await RunAsync(python, ["-I", "-X", "utf8", script, "--root", Root, "validate", "--stdin"],
                patch.GetRawText(), TimeSpan.FromSeconds(30), ct);
            await PowerShellAsync("Stop-QPetSuite.ps1", ["-Component", "All", "-Json"], ct);
            await RunAsync(python, ["-I", "-X", "utf8", script, "--root", Root, "apply", "--stdin"],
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

    private void RequireInstalled()
    {
        if (!OperatingSystem.IsWindows()) throw new ArgumentException("一体化组件管理需要 Windows。");
        if (!Installed) throw new ArgumentException("请先运行 Install-QPetSuite.cmd 完成一体化安装。");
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
