using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace QPet.Integration;

internal sealed record CooperationScope(string Kind, string Id, string BotQq)
{
    internal string Key => BotQq + ":" + Kind + ":" + Id;
    internal string AstrSessionId => "qpet-" + Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(Key))).ToLowerInvariant()[..40];
    internal JsonObject ToJson() => new() { ["kind"] = Kind, ["id"] = Id, ["botQQ"] = BotQq };
    internal static CooperationScope Parse(JsonObject? value)
    {
        var kind = value?["kind"]?.GetValue<string>() ?? "";
        var id = value?["id"]?.GetValue<string>() ?? "";
        var bot = value?["botQQ"]?.GetValue<string>() ?? "";
        if (kind is not ("private" or "group" or "desktop") || string.IsNullOrWhiteSpace(id) || id.Length > 64 || string.IsNullOrWhiteSpace(bot) || bot.Length > 64 || id.Contains(':') || bot.Contains(':')) throw new InvalidDataException("协作会话标识无效。");
        return new(kind, id, bot);
    }
}

// Only trusted ingress can create a scope; a bridge may bind an actual MaiBot
// stream but cannot use this callback to grant itself another QQ recipient.
internal sealed class ScopeRegistry
{
    private sealed record Binding(CooperationScope Scope, string MaiStreamId = "");
    private readonly Dictionary<string, Binding> bindings = new(StringComparer.Ordinal);
    private readonly object gate = new();
    private readonly string? file;
    internal ScopeRegistry(string? directory = null)
    {
        if (directory is null) return;
        Directory.CreateDirectory(directory);
        file = Path.Combine(directory, "cooperation-scopes.json");
        if (!File.Exists(file)) return;
        foreach (var entry in JsonSerializer.Deserialize<List<Binding>>(File.ReadAllText(file)) ?? [])
        {
            CooperationScope.Parse(entry.Scope.ToJson());
            if (bindings.Count >= 512) break;
            bindings[entry.Scope.Key] = entry;
        }
    }
    internal CooperationScope Register(CooperationScope scope)
    {
        CooperationScope.Parse(scope.ToJson());
        lock (gate)
        {
            if (bindings.ContainsKey(scope.Key)) return scope;
            if (bindings.Count >= 512) throw new InvalidDataException("协作会话数量已达上限。");
            bindings.Add(scope.Key, new(scope));
            Save();
            return scope;
        }
    }
    internal CooperationScope Bind(CooperationScope scope, string streamId)
    {
        if (string.IsNullOrWhiteSpace(streamId) || streamId.Length > 128) throw new InvalidDataException("MaiBot 会话标识无效。");
        lock (gate)
        {
            if (!bindings.TryGetValue(scope.Key, out var known) || known.Scope != scope) throw new InvalidDataException("Q-PET 尚未授权此会话。");
            if (bindings.Values.Any(x => x.MaiStreamId == streamId && x.Scope != scope)) throw new InvalidDataException("MaiBot 会话已属于其他聊天范围。");
            if (known.MaiStreamId.Length > 0 && known.MaiStreamId != streamId) throw new InvalidDataException("MaiBot 会话映射已改变，请先核对实例数据。");
            bindings[scope.Key] = new(scope, streamId);
            Save();
            return scope;
        }
    }
    internal CooperationScope ForMaiStream(string streamId)
    {
        lock (gate) return bindings.Values.FirstOrDefault(x => x.MaiStreamId.Length > 0 && x.MaiStreamId == streamId)?.Scope ?? throw new InvalidDataException("MaiBot 会话尚未绑定。");
    }
    internal CooperationScope ForAstrSession(string sessionId)
    {
        lock (gate) return bindings.Values.FirstOrDefault(x => x.Scope.AstrSessionId == sessionId)?.Scope ?? throw new InvalidDataException("AstrBot 会话不属于 Q-PET。");
    }
    private void Save()
    {
        if (file is null) return;
        File.WriteAllText(file + ".tmp", JsonSerializer.Serialize(bindings.Values));
        File.Move(file + ".tmp", file, true);
    }
}
