using System.Text.Json.Nodes;

namespace QPet.Integration;

internal sealed record ToolCall(string TaskId, string Tool, JsonObject? Arguments, CooperationScope Scope);

// Holds the state of one cooperative message until the final QQ receipt arrives.
internal sealed class CompanionOrchestrator
{
    private readonly ScopeRegistry scopes = new();
    private readonly QqOutbox outbox = new();
    private readonly Dictionary<string, ToolCall> tools = new(StringComparer.Ordinal);
    private readonly object gate = new();

    internal CooperationScope BindScope(JsonObject? scope) => scopes.Register(scope);

    internal OutboxResult DeliveryStatus(string taskId) => outbox.Get(taskId);

    internal OutboxResult AcceptReply(JsonObject envelope)
    {
        var taskId = envelope["taskId"]?.GetValue<string>() ?? throw new InvalidDataException("缺少任务标识。");
        var status = envelope["status"]?.GetValue<string>() switch
        {
            "generated" => "generated",
            "sent" => "sent",
            "failed" => "failed",
            _ => throw new InvalidDataException("无效的投递状态。")
        };
        long? messageId = envelope["qqMessageId"] is JsonValue id && id.TryGetValue<long>(out var number) ? number : null;
        return outbox.Mark(taskId, new(status, messageId));
    }

    internal ToolCall RegisterTool(string taskId, string tool, JsonObject? arguments, CooperationScope scope)
    {
        if (string.IsNullOrWhiteSpace(taskId) || taskId.Length > 128 || string.IsNullOrWhiteSpace(tool) || tool.Length > 64)
            throw new InvalidDataException("工具调用参数无效。");
        var call = new ToolCall(taskId, tool, arguments, scope);
        lock (gate)
        {
            if (tools.Count >= 256 && !tools.ContainsKey(taskId)) throw new InvalidDataException("工具任务数量已达上限。");
            tools[taskId] = call;
        }
        return call;
    }
}