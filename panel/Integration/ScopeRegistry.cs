using System.Text.Json.Nodes;

namespace QPet.Integration;

internal sealed record CooperationScope(string Kind, string Id, string BotQq)
{
    internal string Key => Kind + ":" + Id;
}

// Private, group and desktop conversations are deliberately isolated. The
// registry is bounded so an untrusted bridge cannot grow memory without limit.
internal sealed class ScopeRegistry
{
    private readonly Dictionary<string, CooperationScope> scopes = new(StringComparer.Ordinal);
    private readonly object gate = new();

    internal CooperationScope Register(JsonObject? value)
    {
        var kind = value?["kind"]?.GetValue<string>() switch
        {
            "private" => "private",
            "group" => "group",
            "desktop" => "desktop",
            _ => throw new InvalidDataException("协作会话类型无效。")
        };
        var id = value?["id"]?.GetValue<string>();
        if (string.IsNullOrWhiteSpace(id) || id.Length > 64)
            throw new InvalidDataException("协作会话标识无效。");
        var bot = value?["botQQ"]?.GetValue<string>() ?? "";
        var scope = new CooperationScope(kind, id, bot);
        lock (gate)
        {
            if (scopes.Count >= 512 && !scopes.ContainsKey(scope.Key)) throw new InvalidDataException("协作会话数量已达上限。");
            scopes[scope.Key] = scope;
        }
        return scope;
    }
}