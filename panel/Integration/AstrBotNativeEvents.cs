using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using QPet.Social;

namespace QPet.Integration;

// This queue only accepts trusted OneBot ingress from the existing Q-PET socket.
// HTTP clients can claim an event, not inject one or choose its reply target.
internal sealed class AstrBotNativeEvents(Func<CooperationOptions> options)
{
    internal const string Protocol = "qpet-astrbot-native-v1";
    private static readonly TimeSpan Lifetime = TimeSpan.FromSeconds(30);
    private const int Limit = 128;
    private sealed record Entry(string Id, CooperationScope Scope, string Actor, string Token, JsonObject Event,
        DateTimeOffset Expires, CancellationToken Connection, Func<bool>? IsConnectionReady, bool Claimed = false);
    private readonly object gate = new();
    private readonly Dictionary<string, Entry> entries = new(StringComparer.Ordinal);
    private readonly Dictionary<string, DateTimeOffset> seen = new(StringComparer.Ordinal);

    private static string Id(JsonElement obj, string name) => obj.ValueKind == JsonValueKind.Object &&
        obj.TryGetProperty(name, out var v) && v.ValueKind is JsonValueKind.String or JsonValueKind.Number ? v.ToString() : "";
    private static bool Account(string value) => QqBridge.AccountId(value) && value[0] != '0';
    private static bool Allows(CooperationOptions setup, CooperationScope scope, string actor) =>
        setup.AstrNativeEvents && setup.Allows(scope) && Account(actor) &&
        actor != scope.BotQq && actor != "2854196310" && setup.BridgeToken.Length >= 32;

    internal void Offer(JsonElement raw, SocialSettings social, CancellationToken connection,
        DateTimeOffset? clock = null, Func<bool>? isConnectionReady = null)
    {
        if (connection.IsCancellationRequested || !social.QqEnabled || raw.ValueKind != JsonValueKind.Object) return;
        var setup = options();
        if (!setup.AstrNativeEvents || !setup.Enabled || !setup.QqEnabled) return;
        var now = clock ?? DateTimeOffset.UtcNow;
        string bot = Id(raw, "self_id"), actor = Id(raw, "user_id"), group = Id(raw, "group_id");
        string post = Id(raw, "post_type"), kind = group.Length != 0 ? "group" : "private";
        if (!Account(bot) || !Account(actor) || raw.TryGetProperty("group_id", out _) && !Account(group) ||
            raw.TryGetProperty("echo", out _) || !long.TryParse(Id(raw, "time"), out var time) ||
            time < now.AddMinutes(-3).ToUnixTimeSeconds() || time > now.AddSeconds(30).ToUnixTimeSeconds()) return;
        var scope = new CooperationScope(kind, kind == "group" ? group : actor, bot);
        if (!Allows(setup, scope, actor) ||
            (kind == "group" ? !social.Groups.Contains(group, StringComparer.Ordinal) : social.OwnerQq != actor)) return;
        var data = new JsonObject { ["post_type"] = post, ["self_id"] = bot, ["user_id"] = actor, ["time"] = time };
        if (kind == "group") data["group_id"] = group;
        string discriminator;
        if (post == "message")
        {
            if (Id(raw, "message_type") != kind) return;
            var sub = Id(raw, "sub_type");
            if (sub != (kind == "group" ? "normal" : "friend")) return;
            var messageId = Id(raw, "message_id");
            if (!QqBridge.MessageReceiptId(messageId) || !raw.TryGetProperty("sender", out var s) ||
                Id(s, "user_id") != actor || !raw.TryGetProperty("message", out var message) ||
                CleanMessage(message) is not { } segments) return;
            var name = Id(s, "card");
            if (string.IsNullOrWhiteSpace(name)) name = Id(s, "nickname");
            if (name.Length is 0 or >80 || name.Any(char.IsControl)) name = actor;
            data["sender"] = new JsonObject { ["user_id"] = actor, ["nickname"] = name };
            data["message_type"] = kind;
            data["sub_type"] = sub;
            data["message_id"] = messageId;
            data["message"] = segments;
            discriminator = "message:" + messageId;
        }
        else if (post == "notice")
        {
            var notice = Id(raw, "notice_type");
            var sub = Id(raw, "sub_type");
            if (notice == "notify" && sub == "poke" && social.QqPoke && Id(raw, "target_id") == bot)
                data["target_id"] = bot;
            else if (kind != "group" || !((notice == "group_increase" && sub is "approve" or "invite") ||
                (notice == "group_decrease" && sub == "leave"))) return;
            data["notice_type"] = notice;
            data["sub_type"] = sub;
            discriminator = $"notice:{notice}:{sub}:{actor}:{time}";
        }
        else return; // Requests, moderation, account events and self echoes are never bridged.
        var id = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(scope.Key + "\n" + discriminator))).ToLowerInvariant();
        lock (gate)
        {
            Prune(now);
            if (entries.Count >= Limit || seen.Count >= 2048 || seen.ContainsKey(id)) return;
            seen[id] = now.AddMinutes(4);
            entries[id] = new(id, scope, actor, setup.BridgeToken, data, now + Lifetime, connection, isConnectionReady);
        }
    }

    private static JsonArray? CleanMessage(JsonElement message)
    {
        var output = new JsonArray();
        var length = 0;
        bool AddText(string source)
        {
            length += source.Length;
            if (length > 8000 || source.Any(c => char.IsControl(c) && c is not ('\n' or '\r' or '\t')) ||
                source.Contains("[CQ:", StringComparison.OrdinalIgnoreCase)) return false;
            output.Add(new JsonObject { ["type"] = "text", ["data"] = new JsonObject { ["text"] = source } });
            return true;
        }
        if (message.ValueKind == JsonValueKind.String)
            return AddText(message.GetString()!) && length > 0 ? output : null;
        if (message.ValueKind != JsonValueKind.Array || message.GetArrayLength() is < 1 or > 32) return null;
        foreach (var item in message.EnumerateArray())
        {
            if (item.ValueKind != JsonValueKind.Object || !item.TryGetProperty("data", out var data) || data.ValueKind != JsonValueKind.Object) return null;
            switch (Id(item, "type"))
            {
                case "text":
                    if (!data.TryGetProperty("text", out var value) || value.ValueKind != JsonValueKind.String || !AddText(value.GetString()!)) return null;
                    break;
                case "at":
                    var target = Id(data, "qq");
                    if (target != "all" && !Account(target)) return null;
                    output.Add(new JsonObject { ["type"] = "at", ["data"] = new JsonObject { ["qq"] = target } });
                    break;
                default: return null; // No URL, media, local path, forward or quoted history reaches plugins.
            }
        }
        return output;
    }

    private void Prune(DateTimeOffset now)
    {
        foreach (var pair in entries.Where(p => p.Value.Expires <= now || p.Value.Connection.IsCancellationRequested).ToArray())
            entries.Remove(pair.Key);
        foreach (var pair in seen.Where(p => p.Value <= now).ToArray())
            seen.Remove(pair.Key);
    }

    private static bool Valid(Entry row, CooperationOptions current) =>
        !row.Connection.IsCancellationRequested && row.IsConnectionReady?.Invoke() != false && row.Expires > DateTimeOffset.UtcNow && row.Token == current.BridgeToken &&
        Allows(current, row.Scope, row.Actor);

    internal object? Claim()
    {
        var current = options();
        lock (gate)
        {
            Prune(DateTimeOffset.UtcNow);
            var row = entries.Values.FirstOrDefault(e => !e.Claimed && Valid(e, current));
            if (row is null) return null;
            entries[row.Id] = row with { Claimed = true };
            return new { protocol = Protocol, eventId = row.Id, oneBot = row.Event };
        }
    }

    internal (CooperationScope Scope, CancellationToken Connection)? ReplyScope(string id)
    {
        if (id.Length != 64 || id.Any(c => !char.IsAsciiHexDigitLower(c))) return null;
        var current = options();
        lock (gate)
            return entries.TryGetValue(id, out var row) && row.Claimed && Valid(row, current) ? (row.Scope, row.Connection) : null;
    }
}
