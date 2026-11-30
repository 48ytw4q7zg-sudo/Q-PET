using System.Text.Json.Nodes;

namespace QPet.Integration;

// The private configuration is reloaded for each operation; settings and token
// changes therefore take effect without retaining stale permissions in memory.
internal sealed record CooperationOptions
{
    internal bool Enabled { get; init; }
    internal string DialogueAgent { get; init; } = "maibot";
    internal string ToolAgent { get; init; } = "astrbot";
    internal bool QqEnabled { get; init; }
    internal string BotQq { get; init; } = "";
    internal string OwnerQq { get; init; } = "";
    internal HashSet<string> Groups { get; init; } = new(StringComparer.Ordinal);
    internal string BridgeToken { get; init; } = "";
    internal int BridgePort { get; init; } = 17670;
    internal int MaiPort { get; init; } = 17671;
    internal string AstrBotAgentUrl { get; init; } = "http://127.0.0.1:6185/";
    internal string AstrBotApiKey { get; init; } = "";
    internal string AstrBotKeyId { get; init; } = "";
    internal bool AstrNativeEvents { get; init; }
    internal string AstrBotConfigId { get; init; } = "default";
    internal bool VisionEnabled { get; init; } = true;
    internal bool SttEnabled { get; init; } = true;
    internal bool TtsEnabled { get; init; } = true;
    internal string? Error { get; init; }
    internal string MaiUrl => $"http://127.0.0.1:{MaiPort}/";

    internal bool Allows(CooperationScope scope) => Enabled && (scope.Kind switch
    {
        "desktop" => scope.Id == "desktop" && scope.BotQq == "qpet",
        "group" => QqEnabled && BotQq.Length > 0 && scope.BotQq == BotQq && Groups.Contains(scope.Id),
        "private" => QqEnabled && BotQq.Length > 0 && scope.BotQq == BotQq && OwnerQq.Length > 0 && scope.Id == OwnerQq && scope.Id != BotQq,
        _ => false
    });

    internal static CooperationOptions Load(string? file)
    {
        if (string.IsNullOrWhiteSpace(file) || !File.Exists(file)) return new();
        try
        {
            if (new FileInfo(file).Length > 1024 * 1024) throw new InvalidDataException("统一配置文件过大。");
            var root = JsonNode.Parse(File.ReadAllText(file)) as JsonObject ?? throw new InvalidDataException("统一配置格式无效。");
            var c = root["cooperation"] as JsonObject;
            var q = root["qq"] as JsonObject;
            var ports = root["ports"] as JsonObject;
            var agent = Text(c, "dialogueAgent", "maibot");
            var tool = Text(c, "toolAgent", "astrbot");
            if (agent is not ("maibot" or "astrbot" or "qpet") || tool is not ("astrbot" or "disabled")) throw new InvalidDataException("协作引擎配置无效。");
            var value = new CooperationOptions
            {
                Enabled = Flag(c, "enabled"), DialogueAgent = agent, ToolAgent = tool,
                QqEnabled = Flag(q, "enabled"), BotQq = Text(c, "botQQ", Text(q, "botQQ")),
                OwnerQq = Text(c, "ownerQQ", Text(q, "ownerQQ")),
                Groups = (c?["groups"] as JsonArray ?? []).Select(x => x?.GetValue<string>() ?? "").Where(x => x.Length > 0).ToHashSet(StringComparer.Ordinal),
                BridgeToken = Text(c, "bridgeToken"), BridgePort = Port(ports, "qpetBridge", 17670), MaiPort = Port(ports, "maiBridge", 17671),
                AstrBotAgentUrl = Text(c, "astrbotAgentUrl", $"http://127.0.0.1:{Port(ports, "astrbotWeb", 6185)}/"),
                AstrBotApiKey = Text(c, "astrbotApiKey"), AstrBotKeyId = Text(c, "astrbotKeyId"), AstrBotConfigId = Text(c, "astrbotConfigId", "default"),
                AstrNativeEvents = Flag(c, "astrbotNativeEvents"),
                VisionEnabled = root["capabilities"]?["vision"]?["mode"]?.ToString() != "disabled",
                SttEnabled = root["capabilities"]?["stt"]?["mode"]?.ToString() != "disabled",
                TtsEnabled = root["capabilities"]?["tts"]?["mode"]?.ToString() != "disabled"
            };
            if (value.Enabled && value.BridgeToken.Length < 32) throw new InvalidDataException("协作桥令牌尚未生成，请重新保存统一配置。");
            if (value.Enabled)
            {
                var suiteRoot = Path.GetDirectoryName(Path.GetDirectoryName(Path.GetFullPath(file)))!;
                var marker = Path.Combine(suiteRoot, "state", "install.json");
                var installed = File.Exists(marker) ? JsonNode.Parse(File.ReadAllText(marker)) as JsonObject : null;
                if (Text(installed, "sourceMode") != "Vendor") throw new InvalidDataException("协作模式需要 Vendor 源码安装；官方发布包没有 Q-PET 的可信上下文补丁，请运行 Install-QPetSuite.cmd。");
            }
            LoopbackRoot(value.AstrBotAgentUrl, "AstrBot");
            return value;
        }
        catch (Exception e) when (e is IOException or System.Text.Json.JsonException or InvalidOperationException or InvalidDataException or FormatException)
        { return new() { Error = "无法读取协作配置：" + e.Message }; }
    }
    internal static Uri LoopbackRoot(string value, string name)
    {
        if (!Uri.TryCreate(value, UriKind.Absolute, out var uri) || uri.Scheme != "http" || uri.Host != "127.0.0.1" || uri.UserInfo.Length != 0 || uri.Query.Length != 0 || uri.Fragment.Length != 0 || uri.AbsolutePath != "/")
            throw new InvalidDataException(name + " 地址必须是 http://127.0.0.1:端口/。");
        return uri;
    }
    private static bool Flag(JsonObject? obj, string key) => obj?[key] is JsonValue v && v.TryGetValue<bool>(out var value) && value;
    private static string Text(JsonObject? obj, string key, string fallback = "") => obj?[key] is JsonValue v && v.TryGetValue<string>(out var value) && !string.IsNullOrWhiteSpace(value) ? value.Trim() : fallback;
    private static int Port(JsonObject? obj, string key, int fallback) => obj?[key] is JsonValue v && v.TryGetValue<int>(out var value) && value is > 0 and <= 65535 ? value : fallback;
}
